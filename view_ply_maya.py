r"""Point cloud viewer with Maya-style navigation, for .ply files (scans, captures).

Usage: tools\pointcloud_viewer_env\Scripts\python.exe tools\view_ply_maya.py <file.ply> [--size 2] [--y-up]
Needs: pip install pyvista

Mouse (with or without Alt, like Maya):
  Alt + left-drag    tumble (turntable: the up axis stays up)
  Alt + middle-drag  track (pan)
  Alt + right-drag   dolly
  Scroll             dolly
Keys:
  F   set the pivot to the point under the mouse and fly to it
  A   frame the whole cloud (ignores stray far-away points)
  C   colour mode: the file's colours / ramp by height / ramp by distance
  M   meshes (sai_fuse.py): surface / points
  + / -   bigger / smaller points
  Up / Down          raise / lower the ceiling clip (lower it to hide the roof and see inside)
  PageUp / PageDown  raise / lower the floor clip
  (or drag the Ceiling / Floor sliders, top right)
  T   show / hide the camera path (if <name>_cameras.json from sai_colourize.py is next to the .ply)
  V   look through the recording camera (V again: back to the free view)
  Space   play / pause the walk in real time;  Left / Right  step one key frame;  Timeline slider scrubs
  Q   quit
Scans from Spectacular AI are Z-up (the default here); use --y-up for camera captures.
"""
import argparse, sys
import numpy as np
import pyvista as pv

ap = argparse.ArgumentParser()
ap.add_argument("ply")
ap.add_argument("--size", type=float, default=2.0, help="point size in pixels")
ap.add_argument("--y-up", action="store_true", help="treat +Y as up instead of +Z")
args = ap.parse_args()

cloud = pv.read(args.ply)
if cloud.n_points == 0: sys.exit("No points in " + args.ply)
pts = np.asarray(cloud.points)
print(f"{cloud.n_points:,} points")

# Frame the dense part, not the few stray points metres away.
lo, hi = np.percentile(pts, 1, axis=0), np.percentile(pts, 99, axis=0)
centre = (lo + hi) / 2
radius = float(np.linalg.norm(hi - lo)) / 2 or 1.0
up = (0, 1, 0) if args.y_up else (0, 0, 1)

pl = pv.Plotter(title="Point cloud - " + args.ply.replace("\\", "/").split("/")[-1])
pl.set_background("#202124")
rgb = "RGB" if "RGB" in cloud.point_data else None

# Colour modes (C cycles): the file's own colours, a ramp by height, a ramp by distance from the centre.
up_axis = 1 if args.y_up else 2
h = pts[:, up_axis]
cloud.point_data["height"] = np.clip((h - lo[up_axis]) / max(hi[up_axis] - lo[up_axis], 1e-6), 0, 1)
d = np.linalg.norm(pts - centre, axis=1)
cloud.point_data["distance"] = np.clip(d / max(np.percentile(d, 98), 1e-6), 0, 1)
modes = ([("original colour", dict(scalars=rgb, rgb=True))] if rgb else [("white", dict(color="white"))]) + [
    ("height ramp", dict(scalars="height", cmap="turbo", clim=[0, 1])),
    ("distance ramp", dict(scalars="distance", cmap="plasma", clim=[0, 1])),
]
mode = [0]
actor = [None]
# Meshes (e.g. fused_mesh.ply from sai_fuse.py) show as a surface; M switches to points and back.
has_faces = isinstance(cloud, pv.PolyData) and cloud.faces.size > 0
surface = [has_faces]
if has_faces: print(f"mesh: {cloud.n_cells:,} triangles (M: surface / points)")

# Height clipping (ceiling / floor), in metres along the up axis. At the slider ends nothing is cut.
h_lo, h_hi = float(lo[up_axis]), float(hi[up_axis])
clip = {"top": h_hi, "bot": h_lo}
step_m = (h_hi - h_lo) / 40  # one key press

def visible_cloud():
    mask = np.ones(len(h), bool)
    if clip["top"] < h_hi - 1e-6: mask &= h <= clip["top"]
    if clip["bot"] > h_lo + 1e-6: mask &= h >= clip["bot"]
    if mask.all(): return cloud
    if surface[0]: return cloud.extract_points(mask, adjacent_cells=False)
    sub = pv.PolyData(pts[mask])
    for k in cloud.point_data.keys(): sub.point_data[k] = np.asarray(cloud.point_data[k])[mask]
    return sub

def show_mode(announce=True):
    size_now = actor[0].GetProperty().GetPointSize() if actor[0] else args.size
    if actor[0]: pl.remove_actor(actor[0])
    name, kw = modes[mode[0]]
    data = visible_cloud()
    if data.n_points == 0:
        actor[0] = None; pl.render(); return
    if surface[0]:
        actor[0] = pl.add_mesh(data, show_scalar_bar=False, reset_camera=False, ambient=0.35, diffuse=0.75, **kw)
        actor[0].GetProperty().SetPointSize(size_now)
    else:
        actor[0] = pl.add_points(data, point_size=size_now, render_points_as_spheres=False,
                                 show_scalar_bar=False, reset_camera=False, **kw)
    if announce: print("colour:", name, flush=True)
    pl.render()

def next_mode():
    mode[0] = (mode[0] + 1) % len(modes); show_mode()

def toggle_surface():
    if not has_faces: return
    surface[0] = not surface[0]; print("showing", "surface" if surface[0] else "points", flush=True); show_mode(False)

show_mode()
# Terrain style = Maya-like turntable: left tumble (up stays up), middle pan, right/scroll dolly.
pl.enable_terrain_style(mouse_wheel_zooms=True, shift_pans=True)

def frame_all():
    if "pov" in globals() and pov["on"]:  # leave the camera view first
        pov["on"] = pov["playing"] = False
        for a in cam_actors: a.SetVisibility(path_shown[0])
    cam = pl.camera
    cam.view_angle = 30.0
    view_dir = np.array([1.0, -1.4, 0.8]) if not args.y_up else np.array([1.0, 0.8, 1.4])
    view_dir /= np.linalg.norm(view_dir)
    cam.focal_point = centre
    cam.position = centre + view_dir * radius * 2.2
    cam.up = up
    pl.reset_camera_clipping_range(); pl.render()

def size(step):
    if actor[0] is None: return
    set_size(actor[0].GetProperty().GetPointSize() + step)

# Ceiling / floor sliders (top right) and keys: Up/Down move the ceiling, PageUp/PageDown move the floor.
sliders = {}
def set_clip(which, value, from_slider=False):
    value = float(np.clip(value, h_lo, h_hi))
    if which == "top": value = max(value, clip["bot"] + step_m / 2)
    else: value = min(value, clip["top"] - step_m / 2)
    if abs(value - clip[which]) < 1e-9 and not from_slider: return
    clip[which] = value
    if not from_slider and which in sliders: sliders[which].GetRepresentation().SetValue(value)
    show_mode(announce=False)

sliders["top"] = pl.add_slider_widget(lambda v: set_clip("top", v, True), rng=[h_lo, h_hi], value=h_hi,
                                      title="Ceiling clip (m)", pointa=(0.70, 0.93), pointb=(0.97, 0.93),
                                      style="modern", interaction_event="end", fmt="%.2f")
sliders["bot"] = pl.add_slider_widget(lambda v: set_clip("bot", v, True), rng=[h_lo, h_hi], value=h_lo,
                                      title="Floor clip (m)", pointa=(0.70, 0.80), pointb=(0.97, 0.80),
                                      style="modern", interaction_event="end", fmt="%.2f")
# Camera path: <name>_cameras.json next to the .ply (written by sai_colourize.py). T toggles it.
import json, os
cam_actors = []
cams_file = os.path.splitext(args.ply)[0] + "_cameras.json"
if os.path.exists(cams_file):
    kfs = json.load(open(cams_file))["key_frames"]
    Ms = [np.array(k["cam_to_world"]) for k in kfs]
    pos = np.array([M[:3, 3] for M in Ms])
    if len(pos) >= 2:
        path = pv.Spline(pos, max(len(pos) * 8, 50)) if len(pos) >= 4 else pv.lines_from_points(pos)
        cam_actors.append(pl.add_mesh(path, color="#ff7a00", line_width=3, reset_camera=False))
    # Small camera pyramids (x right, y down, z forward), at most ~35 so it stays readable.
    s = max(radius * 0.018, 0.02)
    corners = np.array([[-1, -0.6, 1.2], [1, -0.6, 1.2], [1, 0.6, 1.2], [-1, 0.6, 1.2]]) * s
    pts_f, lines = [], []
    for M in Ms[::max(1, len(Ms) // 35)]:
        base = len(pts_f)
        pts_f.append(M[:3, 3])
        pts_f.extend(corners @ M[:3, :3].T + M[:3, 3])
        lines += [[2, base, base + i] for i in range(1, 5)]
        lines += [[2, base + i, base + 1 + i % 4] for i in range(1, 5)]
    fr = pv.PolyData(np.array(pts_f)); fr.lines = np.array(lines).ravel()
    cam_actors.append(pl.add_mesh(fr, color="#ffd27a", line_width=1, reset_camera=False))
    cam_actors.append(pl.add_mesh(pv.Sphere(radius=s * 0.6, center=pos[0]), color="#3ddc84", reset_camera=False))
    cam_actors.append(pl.add_mesh(pv.Sphere(radius=s * 0.6, center=pos[-1]), color="#ff4d4d", reset_camera=False))
    print(f"camera path: {len(pos)} key frames (green = start, red = end); T toggles it", flush=True)

path_shown = [True]
def toggle_path():
    path_shown[0] = not path_shown[0]
    for a in cam_actors: a.SetVisibility(path_shown[0] and not pov["on"])
    pl.render()
pl.add_key_event("t", toggle_path); pl.add_key_event("T", toggle_path)

# Look through the recording camera and play back the walk: V toggles, Space plays, Left/Right step,
# the Timeline slider scrubs. Poses between key frames are interpolated.
pov = {"on": False, "t": 0.0, "playing": False, "saved": None, "slider": None}
if os.path.exists(cams_file) and len(kfs) >= 2:
    kf_t = np.array([k["time"] for k in kfs]); kf_t -= kf_t[0]
    kf_fwd = np.array([M[:3, 2] for M in Ms]); kf_up = np.array([-M[:3, 1] for M in Ms])
    V_FOV = 53.0  # vertical field of view of the 640x400 stereo camera (fy = 400 px)

    def pose_at(t):
        t = float(np.clip(t, 0, kf_t[-1]))
        i = int(np.clip(np.searchsorted(kf_t, t) - 1, 0, len(kf_t) - 2))
        a = (t - kf_t[i]) / max(kf_t[i + 1] - kf_t[i], 1e-6)
        p = (1 - a) * pos[i] + a * pos[i + 1]
        f = (1 - a) * kf_fwd[i] + a * kf_fwd[i + 1]; f /= np.linalg.norm(f)
        u = (1 - a) * kf_up[i] + a * kf_up[i + 1]; u /= np.linalg.norm(u)
        return p, f, u

    def apply_pov():
        p, f, u = pose_at(pov["t"])
        cam = pl.camera
        cam.position = p; cam.focal_point = p + f * 0.5; cam.up = u; cam.view_angle = V_FOV
        pl.reset_camera_clipping_range(); pl.render()

    def set_time(t, from_slider=False):
        pov["t"] = float(np.clip(t, 0, kf_t[-1]))
        if not from_slider and pov["slider"] is not None: pov["slider"].GetRepresentation().SetValue(pov["t"])
        if pov["on"]: apply_pov()

    def toggle_pov():
        pov["on"] = not pov["on"]
        if pov["on"]:
            pov["saved"] = (pl.camera.position, pl.camera.focal_point, pl.camera.up, pl.camera.view_angle)
            for a in cam_actors: a.SetVisibility(False)
            apply_pov(); print("camera view: on (V to leave, Space to play)", flush=True)
        else:
            pov["playing"] = False
            if pov["saved"]:
                p, fp, u, va = pov["saved"]
                pl.camera.position, pl.camera.focal_point, pl.camera.up, pl.camera.view_angle = p, fp, u, va
            for a in cam_actors: a.SetVisibility(path_shown[0])
            pl.reset_camera_clipping_range(); pl.render(); print("camera view: off", flush=True)

    def toggle_play():
        if not pov["on"]: toggle_pov()
        if pov["t"] >= kf_t[-1] - 1e-3: set_time(0)  # at the end: start again
        pov["playing"] = not pov["playing"]

    def step_kf(d):
        i = int(np.searchsorted(kf_t, pov["t"] + (1e-3 if d > 0 else -1e-3)))
        i = int(np.clip(i if d > 0 else i - 1, 0, len(kf_t) - 1))
        if not pov["on"]: toggle_pov()
        set_time(kf_t[i])

    TICK_MS = 33
    def on_tick(_step):
        if not pov["playing"]: return
        nt = pov["t"] + TICK_MS / 1000
        if nt >= kf_t[-1]: nt = kf_t[-1]; pov["playing"] = False
        set_time(nt)

    pov["slider"] = pl.add_slider_widget(lambda v: set_time(v, True), rng=[0, float(kf_t[-1])], value=0.0,
                                         title="Timeline (s)", pointa=(0.03, 0.93), pointb=(0.45, 0.93),
                                         style="modern", interaction_event="always", fmt="%.1f")
    pl.add_key_event("v", toggle_pov); pl.add_key_event("V", toggle_pov)
    pl.add_key_event("space", toggle_play)
    pl.add_key_event("Right", lambda: step_kf(1)); pl.add_key_event("Left", lambda: step_kf(-1))
    try:
        pl.add_timer_event(max_steps=10**9, duration=TICK_MS, callback=on_tick)
    except Exception as e:  # e.g. off-screen rendering has no interactor
        print("playback timer unavailable:", e, flush=True)

size_slider = [None]
def set_size(v, from_slider=False):
    if actor[0] is None: return
    actor[0].GetProperty().SetPointSize(float(np.clip(v, 1, 12)))
    if not from_slider and size_slider[0] is not None: size_slider[0].GetRepresentation().SetValue(float(np.clip(v, 1, 12)))
    pl.render()
size_slider[0] = pl.add_slider_widget(lambda v: set_size(v, True), rng=[1, 12], value=args.size,
                                      title="Point size", pointa=(0.70, 0.67), pointb=(0.97, 0.67),
                                      style="modern", interaction_event="always", fmt="%.0f")

pl.add_key_event("Up", lambda: set_clip("top", clip["top"] + step_m))
pl.add_key_event("Down", lambda: set_clip("top", clip["top"] - step_m))
pl.add_key_event("Prior", lambda: set_clip("bot", clip["bot"] + step_m))   # Page Up
pl.add_key_event("Next", lambda: set_clip("bot", clip["bot"] - step_m))    # Page Down

pl.add_key_event("c", next_mode)
pl.add_key_event("m", toggle_surface); pl.add_key_event("M", toggle_surface)
pl.add_key_event("C", next_mode)

pl.add_key_event("a", frame_all)
pl.add_key_event("A", frame_all)
pl.add_key_event("plus", lambda: size(1)); pl.add_key_event("equal", lambda: size(1))
pl.add_key_event("minus", lambda: size(-1))
# "f" (fly to the point under the mouse) is built in; it moves the pivot there, like Maya's F.
pl.add_text("Alt+LMB tumble   Alt+MMB track   Alt+RMB/scroll dolly\nF pivot to point   A frame all   C colour mode   +/- point size   M surface/points\n"
            "Up/Down ceiling clip   PgUp/PgDn floor clip (or the sliders)   T camera path\n"
            "V look through camera   Space play/pause   Left/Right step   Timeline slider scrubs",
            position="lower_left", font_size=8, color="#bbbbbb")
frame_all()
pl.show()
