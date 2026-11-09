r"""Send the OAK camera's colour + depth into TouchDesigner (localhost TCP), for the oak_person network.

TouchDesigner's own OAK Device CHOP can't see PoE cameras on this PC (its depthai finds nothing inside
TouchDesigner, although the same library finds the camera outside it), so this script runs the camera
instead and TouchDesigner's oak_rx DAT receives the frames.

Usage (OAK Viewer closed; TouchDesigner can be open):
  tools\pointcloud_viewer_env\Scripts\python.exe tools\touchdesigner\oak_to_td.py <camera IP or MX> [--fps 30] [--port 7010]
Ctrl+C to stop. Read-only on the camera.

Each message: header '<4sIIffffd' (b'OAK1', width, height, fx, fy, cx, cy, timestamp s)
              + depth uint16 mm (h x w, smoothed, aligned to colour) + colour uint8 RGB (h x w x 3).
"""
import argparse, socket, struct, sys, threading, time
import numpy as np, depthai as dai

ap = argparse.ArgumentParser()
ap.add_argument("camera"); ap.add_argument("--fps", type=int, default=30); ap.add_argument("--port", type=int, default=7010)
a = ap.parse_args()
W, H = 640, 400
HDR = struct.Struct("<4sIIffffd")

client = [None]
def accept_loop(srv):
    while True:
        c, addr = srv.accept()
        c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        old, client[0] = client[0], c
        if old:
            try: old.close()
            except OSError: pass
        print("TouchDesigner connected", flush=True)

srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", a.port)); srv.listen(1)
threading.Thread(target=accept_loop, args=(srv,), daemon=True).start()

end = time.time() + 60; m = []
while time.time() < end and not m:
    m = [i for i in dai.Device.getAllAvailableDevices() if a.camera in (i.getDeviceId(), i.name)]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")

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
    print(f"streaming {W}x{H} on 127.0.0.1:{a.port}, waiting for TouchDesigner (Ctrl+C to stop)", flush=True)

    recent, S, n, sent, t0 = [], None, 0, 0, time.time()
    try:
        while p.isRunning():
            fr = qd.get()
            recent = (recent + qc.tryGetAll())[-8:]
            if not recent: continue
            ts = fr.getTimestamp()
            best = min(recent, key=lambda c: abs((c.getTimestamp() - ts).total_seconds()))
            col = np.frombuffer(bytes(best.getData()), np.uint8).reshape(H, -1)[:, :W * 3]
            raw = np.array(fr.getFrame()).astype(np.float32)
            if S is None: S = raw.copy()
            steady = (raw > 0) & (S > 0) & (np.abs(raw - S) < 0.03 * raw)
            S = np.where(steady, 0.6 * S + 0.4 * raw, raw)
            n += 1
            c = client[0]
            if c:
                msg = HDR.pack(b"OAK1", W, H, fx, fy, cx, cy, ts.total_seconds()) + S.astype(np.uint16).tobytes() + np.ascontiguousarray(col).tobytes()
                try:
                    c.sendall(msg); sent += 1
                except OSError:
                    client[0] = None; print("TouchDesigner disconnected", flush=True)
            if n % (a.fps * 5) == 0:
                print(f"{n} frames, {n / (time.time() - t0):.1f} fps, {sent} sent to TouchDesigner", flush=True)
    except KeyboardInterrupt:
        pass
    p.stop()
print("stopped")
