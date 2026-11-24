r"""Live room scan: Spectacular AI tracking + mapping, shown building up in Rerun.

Usage: tools\sai_env\Scripts\python.exe tools\sai_live_scan.py <camera IP> [--record <folder>]
Close the Rerun window (or Ctrl+C here) to stop. On stop, the map is saved as <scan folder>\live_map.ply.

Applies the OAK-D Pro PoE (board NG9097) IMU orientation measured on 2026-11-07 (see
tools\sai_fix_recording.py). The accelerometer offset can't be removed live; the tracker estimates it.
"""
import argparse, os, subprocess, sys, threading, time
import numpy as np, depthai as dai, spectacularAI, rerun as rr

ap = argparse.ArgumentParser()
ap.add_argument("ip"); ap.add_argument("--record", help="also save raw data here for offline reprocessing")
ap.add_argument("--voxel", type=float, default=0.02, help="downsample each key frame's points to this size (m)")
ap.add_argument("--imu", type=str.upper, choices=["BNO086", "BMI270", "BMI270B"], help="override the IMU type (normally read from the camera)")
args = ap.parse_args()

# IMU -> left camera, in Spectacular AI's IMU axes (for the BNO086 it remaps raw (x,y,z) to (-y, x, z)).
# Measured 2026-11 with two still poses (upright, lens-down) using tools\imu_gravity.py. The two IMU chips
# used on this board are mounted differently:
#   BNO086 (older units): raw -> camera = (-x, +y, -z)
#   BMI270 (newer units): raw -> camera = (+y, +x, -z)
# The translation (IMU position) was measured on a BNO086 unit; a few mm off doesn't matter much.
_T = [0.052015, 0.0136676, 0.0021309]
IMU_TO_CAM_LEFT = {
    "BNO086": [[0, -1, 0, _T[0]], [-1, 0, 0, _T[1]], [0, 0, -1, _T[2]], [0, 0, 0, 1]],
    # Spectacular AI does not remap the BMI270's axes, so its measurement applies directly
    # (confirmed by a good live scan on a BMI270 unit, 2026-11-24).
    "BMI270": [[0, 1, 0, _T[0]], [1, 0, 0, _T[1]], [0, 0, -1, _T[2]], [0, 0, 0, 1]],
}
IMU_TO_CAM_LEFT["BMI270B"] = IMU_TO_CAM_LEFT["BMI270"]  # old test name

rr.init("OAK live scan")
# Own port, so it always opens a fresh window instead of joining a Rerun window that's already open.
rr.spawn(port=9877, executable_path=os.path.join(os.path.dirname(sys.executable), "rerun.exe"))
rr.log("world", rr.ViewCoordinates.RIGHT_HAND_Z_UP, static=True)  # Spectacular AI world: Z up (gravity)
time.sleep(2)

lock = threading.Lock()
kf_points = {}  # key frame id -> (points in camera frame, colours)
kf_pose = {}    # key frame id -> 4x4 camera-to-world
stats = {"kf": 0, "pts": 0}

def on_mapping(out):
    try:
        _on_mapping(out)
    except Exception as e:
        import traceback; traceback.print_exc(); sys.stdout.flush()

def _on_mapping(out):
    with lock:
        for kf_id in out.updatedKeyFrames:
            kf = out.map.keyFrames.get(kf_id)
            path = f"world/map/kf_{kf_id}"
            if not kf:  # key frame deleted by the optimiser
                kf_points.pop(kf_id, None); kf_pose.pop(kf_id, None)
                rr.log(path, rr.Clear(recursive=True), static=True); continue
            M = np.array(kf.frameSet.primaryFrame.cameraPose.getCameraToWorldMatrix())
            kf_pose[kf_id] = M
            # Pose refinements (loop closure etc.) only move the key frame; points are sent once.
            # Map data is logged as static: it runs on the SDK's callback thread, which has no "vio"
            # time set, so non-static data was invisible on the vio timeline. Static re-logs replace.
            rr.log(path, rr.Transform3D(translation=M[:3, 3], mat3x3=M[:3, :3]), static=True)
            pc = kf.pointCloud
            if kf_id not in kf_points and pc and not pc.empty():
                # Copy the data out; never modify the SDK's own point cloud (doing so crashed it).
                p = np.array(pc.getPositionData(), np.float32)
                c = np.array(pc.getRGB24Data(), np.uint8) if pc.hasColors() else None
                if args.voxel > 0 and len(p):
                    _, keep = np.unique(np.floor(p / args.voxel).astype(np.int32), axis=0, return_index=True)
                    p = p[keep]; c = c[keep] if c is not None else None
                kf_points[kf_id] = (p, c)
                rr.log(f"{path}/points", rr.Points3D(p, colors=c, radii=rr.Radius.ui_points(2.5)), static=True)
        stats["kf"] = len(kf_points); stats["pts"] = sum(len(v[0]) for v in kf_points.values())
        if out.finalMap: print("final map received", flush=True)

pipeline = dai.Pipeline()
config = spectacularAI.depthai.Configuration()
config.ensureSufficientUsbSpeed = False
config.silenceUsbWarnings = True
config.useSlam = True
config.parameterSets.append("point-cloud")
if args.record: config.recordingFolder = args.record
vio = spectacularAI.depthai.Pipeline(pipeline, config, on_mapping)

alive = [True]
def watch_viewer():  # stop when the Rerun window is closed
    time.sleep(5)
    while alive[0]:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rerun.exe", "/NH"], capture_output=True, text=True)
        if "rerun.exe" not in r.stdout: alive[0] = False
        time.sleep(3)
threading.Thread(target=watch_viewer, daemon=True).start()

trail = []; n = 0; t0 = time.time(); last_status = None
with dai.Device(pipeline, dai.DeviceInfo(args.ip)) as device:
  imu_type = args.imu or str(device.getConnectedIMU()).upper()
  if imu_type not in IMU_TO_CAM_LEFT:
      sys.exit(f"Unknown IMU '{imu_type}'. Pass --imu BNO086 or --imu BMI270.")
  print("IMU:", imu_type, flush=True)
  vio.imuToCameraLeft = IMU_TO_CAM_LEFT[imu_type]
  with vio.startSession(device) as session:
    print("scanning: hold still 3 s, then move slowly. Close the Rerun window to stop.", flush=True)
    try:
        while alive[0]:
            if not session.hasOutput():
                time.sleep(0.005); continue
            out = session.getOutput(); n += 1
            status = str(out.status).split(".")[-1]
            if status != last_status: print("tracking status:", status, flush=True); last_status = status
            pose = out.getCameraPose(0)
            M = np.array(pose.getCameraToWorldMatrix())
            rr.set_time("vio", sequence=n)
            rr.log("world/camera", rr.Transform3D(translation=M[:3, 3], mat3x3=M[:3, :3]))
            if n == 1: rr.log("world/camera", rr.Pinhole(focal_length=400, width=640, height=400, image_plane_distance=0.2), static=True)
            if n % 3 == 0:
                trail.append(M[:3, 3].copy())
                rr.log("world/trail", rr.LineStrips3D([np.array(trail)], colors=[255, 80, 0]))
            if n % 150 == 0:
                print(f"{time.time() - t0:5.0f} s  vio {n / (time.time() - t0):.0f} Hz  key frames {stats['kf']}  points {stats['pts']:,}", flush=True)
    except KeyboardInterrupt:
        pass
    alive[0] = False

# Save what was mapped, in world coordinates
with lock:
    pts, cols = [], []
    for k, (p, c) in kf_points.items():
        M = kf_pose[k]; pts.append(p @ M[:3, :3].T + M[:3, 3])
        cols.append(c if c is not None else np.full((len(p), 3), 200, np.uint8))
if pts:
    P = np.concatenate(pts).astype("<f4"); C = np.concatenate(cols).astype("u1")
    folder = args.record or os.path.join("cameras", "scans_live"); os.makedirs(folder, exist_ok=True)
    out_p = os.path.join(folder, "live_map.ply")
    v = np.empty(len(P), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
    v["x"], v["y"], v["z"] = P.T; v["red"], v["green"], v["blue"] = C.T
    with open(out_p, "wb") as f:
        f.write(f"ply\nformat binary_little_endian 1.0\nelement vertex {len(v)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n".encode())
        v.tofile(f)
    print(f"saved {len(P):,} points to {out_p}")
print("stopped")
