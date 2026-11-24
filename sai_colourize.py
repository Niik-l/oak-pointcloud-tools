r"""Build a dense point cloud in REAL COLOUR from a recording made with sai_record_colour.py.

Usage: tools\sai_env\Scripts\python.exe tools\sai_colourize.py <recording folder> <output.ply> [--cell 0.01]

Run sai_fix_recording.py on the folder first (it sets the IMU orientation). This replaces `sai-cli process`:
it replays the recording with the same settings, takes each key frame's dense points (measured from the
rectified left camera), finds the colour frame closest in time, projects the points into it with the
camera's factory calibration (left -> colour extrinsics, colour lens distortion) and keeps the real RGB.
Points the colour camera can't see are dropped. Overlapping key frames are merged on a --cell grid (m),
averaging their colours.
"""
import argparse, csv, os, sys
import numpy as np, cv2, depthai as dai, spectacularAI
from spectacularAI.cli.process.process import auto_config, parse_input_dir

ap = argparse.ArgumentParser()
ap.add_argument("input"); ap.add_argument("output")
ap.add_argument("--cell", type=float, default=0.01,
                help="merge grid size in metres (smaller = denser, bigger file; 0 = keep every point)")
ap.add_argument("--max-dt", type=float, default=0.1, help="max time between a key frame and its colour frame (s)")
ap.add_argument("--min-depth", type=float, default=0.3); ap.add_argument("--max-depth", type=float, default=6.0)
args = ap.parse_args()
rec = args.input

for f in ("calibration.json.orig", "oak_calibration.json", "colour_frames.csv"):
    if not os.path.exists(os.path.join(rec, f)):
        sys.exit(f"missing {f} in {rec}: record with sai_record_colour.py and run sai_fix_recording.py first")

# --- colour frames and calibration ---
rows = list(csv.DictReader(open(os.path.join(rec, "colour_frames.csv"))))
col_t = np.array([float(r["device_time_s"]) for r in rows]); col_seq = [int(r["seq"]) for r in rows]
first = cv2.imread(os.path.join(rec, "colour", f"{col_seq[0]:06d}.jpg"))
CW, CH = first.shape[1], first.shape[0]

cal = dai.CalibrationHandler(os.path.join(rec, "oak_calibration.json"))
K = np.array(cal.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, CW, CH))
dist = np.array(cal.getDistortionCoefficients(dai.CameraBoardSocket.CAM_A))
T_rgb_left = np.array(cal.getCameraExtrinsics(dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_A))
T_rgb_left[:3, 3] /= 100.0  # depthai extrinsics are in cm
R1 = np.array(cal.getStereoLeftRectificationRotation())  # raw left -> rectified left
# rectified-left point -> raw left -> colour camera
R_rgb_rect = T_rgb_left[:3, :3] @ R1.T
t_rgb_rect = T_rgb_left[:3, 3]
print(f"colour: {len(rows)} frames {CW}x{CH}, device time {col_t[0]:.1f}-{col_t[-1]:.1f} s; "
      f"left->colour offset {np.round(t_rgb_rect * 100, 2)} cm", flush=True)

# --- replay with the same settings as `sai-cli process` ---
device_preset, _ = parse_input_dir(rec)
already_rect = any("alreadyRectified" in l and "true" in l.lower() for l in open(os.path.join(rec, "vio_config.yaml")))
config = auto_config(device_preset or "oak-d", key_frame_distance=0.05, already_rectified=already_rect)
config["parameterSets"].append("point-cloud")

clouds = {}   # key frame id -> points in its camera frame (copied when first seen)
final = {}    # key frame id -> (camera-to-world 4x4, time)
lost = [0]; tracking = [False]

def on_mapping(out):
    try:
        for kf_id in out.updatedKeyFrames:
            kf = out.map.keyFrames.get(kf_id)
            if kf and kf_id not in clouds and kf.pointCloud and not kf.pointCloud.empty():
                clouds[kf_id] = np.array(kf.pointCloud.getPositionData(), np.float64)
        if out.finalMap:
            for kf_id, kf in out.map.keyFrames.items():
                pf = kf.frameSet.primaryFrame
                final[kf_id] = (np.array(pf.cameraPose.getCameraToWorldMatrix()), pf.cameraPose.pose.time)
    except Exception as e:
        print("mapping callback error:", e, flush=True); raise

def on_vio(o):
    was = tracking[0]; tracking[0] = o.status == spectacularAI.TrackingStatus.TRACKING
    if was and not tracking[0]: lost[0] += 1

print("replaying (this takes a few minutes) ...", flush=True)
replay = spectacularAI.Replay(rec, mapperCallback=on_mapping, configuration=config, ignoreFolderConfiguration=True)
replay.setOutputCallback(on_vio)
replay.runReplay(); replay = None
if not final: sys.exit("mapping produced no key frames")
kf_t = np.array([t for _, t in final.values()])
print(f"{len(final)} key frames ({len(clouds)} with points), time {kf_t.min():.1f}-{kf_t.max():.1f} s, "
      f"lost tracking {lost[0]}x", flush=True)

# --- colour each key frame's points ---
cell = args.cell
acc = {}  # voxel key -> [sum xyz, sum rgb, n]  (kept as arrays per chunk, merged at the end)
keys_all, xyz_all, rgb_all = [], [], []
img_cache = {}
used = skipped = 0
for kf_id, (M, t) in final.items():
    p = clouds.get(kf_id)
    if p is None or not len(p): continue
    i = int(np.argmin(np.abs(col_t - t)))
    if abs(col_t[i] - t) > args.max_dt: skipped += 1; continue
    img = img_cache.get(i)
    if img is None:
        img = cv2.cvtColor(cv2.imread(os.path.join(rec, "colour", f"{col_seq[i]:06d}.jpg")), cv2.COLOR_BGR2RGB)
        img_cache = {i: img}  # only keep the latest
    z = p[:, 2]; p = p[(z > args.min_depth) & (z < args.max_depth)]
    pc = p @ R_rgb_rect.T + t_rgb_rect
    front = pc[:, 2] > 0.05; p, pc = p[front], pc[front]
    uv, _ = cv2.projectPoints(pc, np.zeros(3), np.zeros(3), K, dist)
    uv = np.round(uv.reshape(-1, 2)).astype(np.int64)
    ok = (uv[:, 0] >= 0) & (uv[:, 0] < CW) & (uv[:, 1] >= 0) & (uv[:, 1] < CH)
    p, uv = p[ok], uv[ok]
    if not len(p): continue
    rgb = img[uv[:, 1], uv[:, 0]].astype(np.float64)
    w = p @ M[:3, :3].T + M[:3, 3]
    if cell > 0: keys_all.append(np.floor(w / cell).astype(np.int64))
    xyz_all.append(w); rgb_all.append(rgb)
    used += 1

if not xyz_all: sys.exit("no points could be coloured (check the colour timestamps against the key frames)")
xyz = np.concatenate(xyz_all); rgb = np.concatenate(rgb_all)
if cell > 0:
    keys = np.concatenate(keys_all)
    _, inv, cnt = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    inv = inv.ravel()
    n = len(cnt)
    sx = np.zeros((n, 3)); sc = np.zeros((n, 3))
    for d in range(3):
        sx[:, d] = np.bincount(inv, xyz[:, d], n); sc[:, d] = np.bincount(inv, rgb[:, d], n)
    P = (sx / cnt[:, None]).astype(np.float32); C = np.clip(np.round(sc / cnt[:, None]), 0, 255).astype(np.uint8)
else:  # --cell 0: keep every point from every key frame (large, overlapping)
    P = xyz.astype(np.float32); C = np.clip(np.round(rgb), 0, 255).astype(np.uint8)

# drop stray far points like sai-cli does (99th percentile distance x 1.5)
d2 = (P.astype(np.float64) ** 2).sum(1); keep = d2 < np.quantile(d2, 0.99) * 1.5 ** 2
P, C = P[keep], C[keep]

os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
v = np.empty(len(P), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
v["x"], v["y"], v["z"] = P[:, 0], P[:, 1], P[:, 2]; v["red"], v["green"], v["blue"] = C[:, 0], C[:, 1], C[:, 2]
with open(args.output, "wb") as f:
    f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {len(v)}\n"
             "property float x\nproperty float y\nproperty float z\n"
             "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n").encode())
    f.write(v.tobytes())
print(f"coloured {used} key frames (skipped {skipped} without a colour frame within {args.max_dt}s); "
      f"wrote {len(v):,} points to {args.output}", flush=True)

# Camera path: every key frame's optimised pose (same coordinates as the cloud), for view_ply_maya.py.
import json
cams_path = os.path.splitext(args.output)[0] + "_cameras.json"
cams = sorted(({"time": float(t), "cam_to_world": M.tolist()} for M, t in final.values()), key=lambda c: c["time"])
json.dump({"camera_axes": "x right, y down, z forward", "key_frames": cams}, open(cams_path, "w"))
print(f"wrote {len(cams)} camera positions to {cams_path}", flush=True)
