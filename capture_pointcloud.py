r"""Save colour, left, right, depth and a coloured point cloud from the connected OAK camera.

Usage: .venv\Scripts\python.exe tools\capture_pointcloud.py <camera number> [mx id]
Files go to cameras\<number>\capture_<time>\. Close OAK Viewer first.
"""
import json, os, struct, sys, time, zlib
import numpy as np, depthai as dai

num = sys.argv[1]; want = sys.argv[2] if len(sys.argv) > 2 else None
W, H, MAX_MM = 1280, 720, 10000
end = time.time() + 75; m = []
while time.time() < end and not m:
    f = dai.Device.getAllAvailableDevices()
    ids = {i.getDeviceId() for i in f}
    if len(ids) > 1 and not want: sys.exit(f"More than one camera found: {ids}")
    m = [i for i in f if not want or i.getDeviceId() == want]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")

def png(path, a):
    """8-bit grey, 16-bit grey or 8-bit RGB, using only the standard library."""
    h, w = a.shape[:2]
    if a.ndim == 3: bd, ct, body = 8, 2, a.astype(np.uint8)
    elif a.dtype == np.uint16: bd, ct, body = 16, 0, a.astype(">u2")
    else: bd, ct, body = 8, 0, a.astype(np.uint8)
    raw = b"".join(b"\0" + body[y].tobytes() for y in range(h))
    ch = lambda t, b: struct.pack(">I", len(b)) + t + b + struct.pack(">I", zlib.crc32(t + b))
    with open(path, "wb") as o:
        o.write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, bd, ct, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b""))

def nv12_rgb(fr):
    w, h, s = fr.getWidth(), fr.getHeight(), fr.getStride()
    d = np.frombuffer(bytes(fr.getData()), dtype=np.uint8)
    y = d[:s*h].reshape(h, s)[:, :w].astype(np.float32)
    uv = d[s*h:s*h + s*(h//2)].reshape(h//2, s)[:, :w].astype(np.float32) - 128
    u = np.repeat(np.repeat(uv[:, 0::2], 2, axis=0), 2, axis=1)[:h, :w]
    v = np.repeat(np.repeat(uv[:, 1::2], 2, axis=0), 2, axis=1)[:h, :w]
    return np.clip(np.dstack((y + 1.402*v, y - 0.344*u - 0.714*v, y + 1.772*u)), 0, 255).astype(np.uint8)

with dai.Device(m[0]) as d:
    mx = d.getDeviceId()
    c = d.readCalibration()
    K = np.array(c.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, W, H))
    p = dai.Pipeline(d)
    rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    rgb_out = rgb.requestOutput((W, H), dai.ImgFrame.Type.NV12)
    left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    st = p.create(dai.node.StereoDepth)
    left.requestOutput((1280, 800)).link(st.left); right.requestOutput((1280, 800)).link(st.right)
    st.setDepthAlign(dai.CameraBoardSocket.CAM_A); st.setOutputSize(W, H)
    q = {"rgb": rgb_out.createOutputQueue(), "depth": st.depth.createOutputQueue(), "left": st.rectifiedLeft.createOutputQueue(), "right": st.rectifiedRight.createOutputQueue()}
    p.start(); d.setIrLaserDotProjectorIntensity(0.7)
    for _ in range(60):
        fr = {k: v.get() for k, v in q.items()}
    I = nv12_rgb(fr["rgb"]); D = np.array(fr["depth"].getFrame()); L = np.array(fr["left"].getFrame()); R = np.array(fr["right"].getFrame())
    temp = round(d.getChipTemperature().average, 1)
    p.stop()

out = os.path.join("cameras", num, "capture_" + time.strftime("%Y%m%d_%H%M%S")); os.makedirs(out)
png(f"{out}/colour.png", I); png(f"{out}/left_rectified.png", L.astype(np.uint8)); png(f"{out}/right_rectified.png", R.astype(np.uint8)); png(f"{out}/depth_mm_16bit.png", D.astype(np.uint16))
dh, dw = D.shape
sx, sy = dw / W, dh / H
fx, fy, cx, cy = K[0,0]*sx, K[1,1]*sy, K[0,2]*sx, K[1,2]*sy
us, vs = np.meshgrid(np.arange(dw), np.arange(dh))
keep = (D > 0) & (D <= MAX_MM)
z = D[keep].astype(np.float32) / 1000
x = (us[keep] - cx) * z / fx; y = (vs[keep] - cy) * z / fy
col = I[(vs[keep] * I.shape[0] // dh), (us[keep] * I.shape[1] // dw)]
vert = np.empty(z.size, dtype=[("x","<f4"),("y","<f4"),("z","<f4"),("r","u1"),("g","u1"),("b","u1")])
vert["x"], vert["y"], vert["z"] = x, -y, -z
vert["r"], vert["g"], vert["b"] = col[:,0], col[:,1], col[:,2]
with open(f"{out}/pointcloud.ply", "wb") as o:
    o.write(f"ply\nformat binary_little_endian 1.0\ncomment OAK {mx}, metres, X right Y up Z toward viewer\nelement vertex {z.size}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n".encode())
    vert.tofile(o)
info = {"camera": num, "mx_id": mx, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "chip_temp_c": temp, "depth_size": [dw, dh], "colour_intrinsics_1280x720": K.tolist(), "valid_percent": round(100*float((D>0).mean()),1), "points_written_up_to_10m": int(z.size), "median_mm": int(np.median(D[keep])) if z.size else None, "ir_projector": 0.7, "filtering": "none", "distortion_corrected_in_point_cloud": False}
json.dump(info, open(f"{out}/capture_info.json","w"), indent=2)
print(json.dumps(info)); print("saved:", out); print(sorted(os.listdir(out)))
