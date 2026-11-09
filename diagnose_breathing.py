r"""Record ~20 s of per-frame numbers to find what is "breathing" in the live point cloud.

Usage: tools\pointcloud_viewer_env\Scripts\python.exe tools\diagnose_breathing.py <camera number> [mx id]
Writes cameras\<n>\breathing_<time>\frames.csv, a chart and a few snapshots. Read-only on the camera.
Keep the camera and scene still while it records.
"""
import csv, os, sys, time
import numpy as np, depthai as dai
from PIL import Image, ImageDraw

num = sys.argv[1]; want = sys.argv[2] if len(sys.argv) > 2 else None
W, H, FPS, SECONDS = 640, 400, 15, 20
end = time.time() + 60; m = []
while time.time() < end and not m:
    m = [i for i in dai.Device.getAllAvailableDevices() if not want or i.getDeviceId() == want]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")

out = os.path.join("cameras", num, "breathing_" + time.strftime("%Y%m%d_%H%M%S")); os.makedirs(out)
rows = []
with dai.Device(m[0]) as d:
    cal = d.readCalibration()
    p = dai.Pipeline(d)
    rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    lens = cal.getLensPosition(dai.CameraBoardSocket.CAM_A)
    if lens: rgb.initialControl.setManualFocus(lens)
    rgb.initialControl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    rgb_out = rgb.requestOutput((W, H), dai.ImgFrame.Type.RGB888i, fps=FPS)
    left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    st = p.create(dai.node.StereoDepth)
    st.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    st.setLeftRightCheck(True); st.setSubpixel(True)
    left.requestOutput((W, H), fps=FPS).link(st.left); right.requestOutput((W, H), fps=FPS).link(st.right)
    st.setDepthAlign(dai.CameraBoardSocket.CAM_A); st.setOutputSize(W, H)
    qd = st.depth.createOutputQueue(maxSize=30, blocking=False)
    qc = rgb_out.createOutputQueue(maxSize=30, blocking=False)
    ql = st.rectifiedLeft.createOutputQueue(maxSize=30, blocking=False)
    p.start(); d.setIrLaserDotProjectorIntensity(0.7)
    time.sleep(2)  # let exposure settle
    for q in (qd, qc, ql): q.tryGetAll()
    t0 = time.time(); snaps = {}
    while time.time() - t0 < SECONDS:
        fd = qd.get(); fc = qc.get(); fl = ql.get()
        D = np.array(fd.getFrame()).astype(np.float32)
        C = np.frombuffer(bytes(fc.getData()), np.uint8).reshape(H, -1)[:, :W * 3].reshape(H, W, 3)
        L = np.array(fl.getFrame())
        patch = D[H//2-20:H//2+20, W//2-20:W//2+20]; pv = patch[patch > 0]
        v = D[D > 0]
        rows.append(dict(t=round(time.time() - t0, 3), valid_pct=round(100 * (D > 0).mean(), 2),
                         centre_mm=round(float(np.median(pv)), 1) if pv.size else 0,
                         scene_median_mm=round(float(np.median(v)), 1) if v.size else 0,
                         p99_mm=round(float(np.percentile(v, 99)), 1) if v.size else 0,
                         max_mm=int(v.max()) if v.size else 0,
                         colour_mean=round(float(C.mean()), 2), left_mean=round(float(L.mean()), 2),
                         colour_exp_us=fc.getExposureTime().microseconds if hasattr(fc.getExposureTime(), "microseconds") else str(fc.getExposureTime()),
                         colour_iso=fc.getSensitivity(), colour_lens=fc.getLensPosition(),
                         left_exp_us=fl.getExposureTime().microseconds if hasattr(fl.getExposureTime(), "microseconds") else str(fl.getExposureTime()),
                         left_iso=fl.getSensitivity()))
        k = len(rows)
        if k in (1, 40, 80, 120):
            snaps[k] = (C.copy(), D.copy())
    p.stop()

with open(f"{out}/frames.csv", "w", newline="") as o:
    w = csv.DictWriter(o, fieldnames=rows[0].keys()); w.writeheader(); w.writerows(rows)

def depth_img(D, lo=500, hi=4000):
    x = np.clip((D - lo) / (hi - lo), 0, 1); g = (255 * (1 - x)).astype(np.uint8); g[D == 0] = 0
    return Image.fromarray(np.dstack((g, g // 2, 255 - g)) * (D[..., None] > 0))
for k, (C, D) in snaps.items():
    Image.fromarray(C).save(f"{out}/snap_{k:03d}_colour.png"); depth_img(D).save(f"{out}/snap_{k:03d}_depth.png")

# Simple chart: each series normalised to its own min-max, with the range printed.
keys = ["centre_mm", "scene_median_mm", "max_mm", "valid_pct", "colour_mean", "left_mean", "colour_exp_us", "left_exp_us"]
cw, rh = 900, 90; img = Image.new("RGB", (cw, rh * len(keys)), "white"); dr = ImageDraw.Draw(img)
for i, kname in enumerate(keys):
    s = np.array([float(r[kname]) if str(r[kname]).replace(".", "", 1).isdigit() else 0 for r in rows])
    lo, hi = s.min(), s.max(); y0 = i * rh
    dr.text((5, y0 + 2), f"{kname}: min {lo:.1f} max {hi:.1f} range {hi - lo:.1f}", fill="black")
    pts = [(5 + j * (cw - 10) / max(len(s) - 1, 1), y0 + rh - 8 - (0 if hi == lo else (v - lo) / (hi - lo)) * (rh - 25)) for j, v in enumerate(s)]
    dr.line(pts, fill="blue", width=2); dr.line([(0, y0 + rh - 1), (cw, y0 + rh - 1)], fill="#ccc")
img.save(f"{out}/chart.png")

a = lambda k: np.array([float(r[k]) for r in rows])
print("frames:", len(rows), "fps:", round(len(rows) / SECONDS, 1))
for k in ["centre_mm", "scene_median_mm", "p99_mm", "max_mm", "valid_pct", "colour_mean", "left_mean", "colour_iso", "colour_lens", "left_iso"]:
    s = a(k); print(f"{k:16s} mean {s.mean():9.1f}  std {s.std():7.2f}  min {s.min():9.1f}  max {s.max():9.1f}")
print("colour exposure values:", sorted({r['colour_exp_us'] for r in rows})[:10])
print("left exposure values:", sorted({r['left_exp_us'] for r in rows})[:10])
print("saved:", out)
