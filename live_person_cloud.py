r"""Live point cloud of a person, depth-keyed out of the room, for music-video style visuals.

Usage:
  tools\pointcloud_viewer_env\Scripts\python.exe tools\live_person_cloud.py <camera IP or MX>
      [--near 0.5] [--far 2.5]          keep only points between these distances (m) = depth key
      [--style colour|depth|tint]       real colour, depth gradient, or one tint colour
      [--tint 0,255,200] [--size 2.0]   tint colour and point size (screen pixels)
      [--fps 30] [--save <folder>]      save every frame as binary .ply (Houdini/Blender) to <folder>
Close the Rerun window or press Ctrl+C to stop. Close OAK Viewer first. Read-only on the camera.
"""
import argparse, os, subprocess, sys, threading, time
import numpy as np, depthai as dai, rerun as rr

ap = argparse.ArgumentParser()
ap.add_argument("camera"); ap.add_argument("--near", type=float, default=0.5); ap.add_argument("--far", type=float, default=2.5)
ap.add_argument("--style", choices=["colour", "depth", "tint"], default="colour")
ap.add_argument("--tint", default="0,255,200"); ap.add_argument("--size", type=float, default=2.0)
ap.add_argument("--fps", type=int, default=30); ap.add_argument("--save")
a = ap.parse_args()
W, H = 640, 400
tint = np.array([int(v) for v in a.tint.split(",")], np.uint8)

end = time.time() + 60; m = []
while time.time() < end and not m:
    m = [i for i in dai.Device.getAllAvailableDevices() if a.camera in (i.getDeviceId(), i.name)]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")

rr.init("OAK person cloud")
rr.spawn(port=9878, memory_limit="4GB", executable_path=os.path.join(os.path.dirname(sys.executable), "rerun.exe"))
try:
    import rerun.blueprint as rrb
    rr.send_blueprint(rrb.Blueprint(rrb.Spatial3DView(origin="world", name="person", background=[0, 0, 0])))
except Exception as e:
    print("(couldn't set black background:", e, ")")
rr.log("world", rr.ViewCoordinates.RUB, static=True)  # we flip to X right, Y up, Z toward viewer below
time.sleep(3)

def gradient(z):  # near = hot pink, far = cyan
    t = np.clip((z - a.near) / max(a.far - a.near, 1e-6), 0, 1)[:, None]
    return ((1 - t) * np.array([255, 40, 160]) + t * np.array([20, 220, 255])).astype(np.uint8)

def save_ply(path, P, C):
    v = np.empty(len(P), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
    v["x"], v["y"], v["z"] = P.T; v["red"], v["green"], v["blue"] = C.T
    with open(path, "wb") as f:
        f.write(f"ply\nformat binary_little_endian 1.0\nelement vertex {len(v)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n".encode())
        v.tofile(f)

alive = [True]
def watch_viewer():
    time.sleep(5)
    while alive[0]:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rerun.exe", "/NH"], capture_output=True, text=True)
        if "rerun.exe" not in r.stdout: alive[0] = False
        time.sleep(3)
threading.Thread(target=watch_viewer, daemon=True).start()
if a.save: os.makedirs(a.save, exist_ok=True)

with dai.Device(m[0]) as d:
    print("camera:", d.getDeviceId(), flush=True)
    cal = d.readCalibration()
    K = np.array(cal.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, W, H)); fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    p = dai.Pipeline(d)
    rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    lens = cal.getLensPosition(dai.CameraBoardSocket.CAM_A)
    if lens: rgb.initialControl.setManualFocus(lens)
    rgb.initialControl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    rgb_out = rgb.requestOutput((W, H), dai.ImgFrame.Type.RGB888i, fps=a.fps)
    left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    st = p.create(dai.node.StereoDepth)
    st.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    st.setLeftRightCheck(True); st.setSubpixel(True)
    left.requestOutput((W, H), fps=a.fps).link(st.left); right.requestOutput((W, H), fps=a.fps).link(st.right)
    st.setDepthAlign(dai.CameraBoardSocket.CAM_A); st.setOutputSize(W, H)
    qd = st.depth.createOutputQueue(maxSize=4, blocking=False)
    qc = rgb_out.createOutputQueue(maxSize=8, blocking=False)
    p.start(); d.setIrLaserDotProjectorIntensity(0.7)

    us, vs = np.meshgrid(np.arange(W), np.arange(H))
    recent, S, n, t0 = [], None, 0, time.time()
    print(f"streaming: depth key {a.near}-{a.far} m, style {a.style}" + (f", saving to {a.save}" if a.save else ""), flush=True)
    try:
        while alive[0] and p.isRunning():
            fr = qd.get()
            recent = (recent + qc.tryGetAll())[-8:]
            if not recent: continue
            ts = fr.getTimestamp()
            best = min(recent, key=lambda c: abs((c.getTimestamp() - ts).total_seconds()))
            col = np.frombuffer(bytes(best.getData()), np.uint8).reshape(H, -1)[:, :W * 3].reshape(H, W, 3)
            raw = np.array(fr.getFrame()).astype(np.float32)
            if S is None: S = raw.copy()
            steady = (raw > 0) & (S > 0) & (np.abs(raw - S) < 0.03 * raw)
            S = np.where(steady, 0.6 * S + 0.4 * raw, raw)
            keep = (S >= a.near * 1000) & (S <= a.far * 1000)
            z = S[keep] / 1000
            # X right, Y up, Z toward viewer (so the person stands upright in the viewer)
            P = np.column_stack(((us[keep] - cx) * z / fx, -(vs[keep] - cy) * z / fy, -z)).astype(np.float32)
            C = col[keep] if a.style == "colour" else gradient(z) if a.style == "depth" else np.broadcast_to(tint, (len(z), 3))
            rr.set_time("frame", sequence=n)
            rr.log("world/person", rr.Points3D(P, colors=C, radii=rr.Radius.ui_points(a.size)))
            if a.save: save_ply(os.path.join(a.save, f"frame_{n:05d}.ply"), P, np.ascontiguousarray(C))
            n += 1
            if n % (a.fps * 5) == 0:
                print(f"{n} frames, {n / (time.time() - t0):.1f} fps, {len(z):,} points", flush=True)
    except KeyboardInterrupt:
        pass
    alive[0] = False
    p.stop()
print(f"stopped after {n} frames" + (f"; .ply sequence in {a.save}" if a.save else ""))
