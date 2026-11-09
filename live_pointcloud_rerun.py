r"""Live coloured point cloud from an OAK camera, shown in the Rerun viewer.

Usage: tools\pointcloud_viewer_env\Scripts\python.exe tools\live_pointcloud_rerun.py [mx id]
Close the Rerun window or press Ctrl+C here to stop. Close OAK Viewer first.
Read-only: nothing is written to the camera's flash.
In Rerun you can scrub back through the timeline, and File > Save to keep a clip.
"""
import os, sys, time
import numpy as np, depthai as dai, rerun as rr

want = sys.argv[1] if len(sys.argv) > 1 else None
W, H, FPS, MAX_MM = 640, 400, 15, 6000

end = time.time() + 60; m = []
while time.time() < end and not m:
    f = dai.Device.getAllAvailableDevices()
    m = [i for i in f if not want or i.getDeviceId() == want]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")
if len({i.getDeviceId() for i in m}) > 1: sys.exit("More than one camera found; pass the MX ID")

def rgb_array(fr):
    w, h = fr.getWidth(), fr.getHeight()
    d = np.frombuffer(bytes(fr.getData()), dtype=np.uint8)
    return d.reshape(h, -1)[:, :w * 3].reshape(h, w, 3)

# Start the Rerun window before connecting, so launching it can't stall the camera link.
rr.init(f"OAK live {m[0].getDeviceId()}")
rr.spawn(executable_path=os.path.join(os.path.dirname(sys.executable), "rerun.exe"))
time.sleep(3)

with dai.Device(m[0]) as d:
    mx = d.getDeviceId(); print("camera:", mx, flush=True)
    cal = d.readCalibration()
    K = np.array(cal.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, W, H))
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    p = dai.Pipeline(d)
    rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    # Lock focus at the lens position used for factory calibration (autofocus hunting makes colour "breathe"),
    # and match the 60 Hz mains lighting so exposure doesn't flicker.
    lens = cal.getLensPosition(dai.CameraBoardSocket.CAM_A)
    if lens: rgb.initialControl.setManualFocus(lens)
    rgb.initialControl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    print("colour focus locked at lens position:", lens or "n/a (fixed-focus camera)", flush=True)
    rgb_out = rgb.requestOutput((W, H), dai.ImgFrame.Type.RGB888i, fps=FPS)
    left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    st = p.create(dai.node.StereoDepth)
    st.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    st.setLeftRightCheck(True); st.setSubpixel(True)
    # Temporal filter left off: it halved the frame rate and depth noise is only about ±5 mm at 2.7 m.
    left.requestOutput((W, H), fps=FPS).link(st.left)
    right.requestOutput((W, H), fps=FPS).link(st.right)
    st.setDepthAlign(dai.CameraBoardSocket.CAM_A); st.setOutputSize(W, H)
    qd = st.depth.createOutputQueue(maxSize=4, blocking=False)
    qc = rgb_out.createOutputQueue(maxSize=8, blocking=False)
    import subprocess, threading
    # tasklist takes over a second, so check for the Rerun window in a background thread.
    alive = [True]
    def watch_viewer():
        while alive[0]:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq rerun.exe", "/NH"], capture_output=True, text=True)
            if "rerun.exe" not in r.stdout: alive[0] = False
            time.sleep(3)
    threading.Thread(target=watch_viewer, daemon=True).start()
    viewer_open = lambda: alive[0]
    recent = []  # recent colour frames, so each depth frame gets the colour frame closest in time
    p.start(); d.setIrLaserDotProjectorIntensity(0.7)

    rr.log("world", rr.ViewCoordinates.RDF, static=True)  # camera axes: X right, Y down, Z forward
    rr.log("world/camera", rr.Pinhole(image_from_camera=K, width=W, height=H), static=True)
    us, vs = np.meshgrid(np.arange(W), np.arange(H))
    colour = None; n = 0; t0 = time.time()
    S = None; SMOOTH = 0.7  # higher = smoother but slower to settle
    tsum = np.zeros(4); t_w = time.perf_counter()
    print("streaming; close the Rerun window or press Ctrl+C to stop", flush=True)
    try:
        while p.isRunning():
            fr = qd.get()
            recent = (recent + qc.tryGetAll())[-8:]
            if recent:
                ts = fr.getTimestamp()
                best = min(recent, key=lambda c: abs((c.getTimestamp() - ts).total_seconds()))
                colour = rgb_array(best)
            t_a = time.perf_counter()
            raw = np.array(fr.getFrame()).astype(np.float32)
            if n % 30 == 0 and n and not viewer_open(): break  # Rerun window closed: release the camera
            if colour is None or raw.shape != (H, W): continue
            # Host-side smoothing: average a pixel over time only while it changes by under 3%
            # (sensor noise); real movement is taken immediately, so people don't smear.
            if S is None: S = raw.copy()
            steady = (raw > 0) & (S > 0) & (np.abs(raw - S) < 0.03 * raw)
            S = np.where(steady, SMOOTH * S + (1 - SMOOTH) * raw, raw)
            D = S
            t_b = time.perf_counter()
            # Drop the few stray far points (they jump 3.9 m -> 6.9 m between frames), which made
            # Rerun's auto-fit view zoom in and out ("breathing").
            v = D[(D > 0) & (D <= MAX_MM)]
            far = min(MAX_MM, float(np.percentile(v, 99)) * 1.1) if v.size else MAX_MM
            keep = (D > 0) & (D <= far)
            z = D[keep].astype(np.float32) / 1000
            pts = np.column_stack(((us[keep] - cx) * z / fx, (vs[keep] - cy) * z / fy, z))
            t_c = time.perf_counter()
            rr.set_time("frame", sequence=n)
            rr.log("world/points", rr.Points3D(pts, colors=colour[keep], radii=0.004))
            rr.log("world/camera/colour", rr.Image(colour))
            t_d = time.perf_counter()
            tsum += np.array([t_a - t_w, t_b - t_a, t_c - t_b, t_d - t_c]); t_w = time.perf_counter()
            # Depth goes in its own 2D view, NOT under the camera: under the camera Rerun turns it into a
            # second, depth-coloured point cloud whose colour range rescales every frame (the "breathing").
            rr.log("depth", rr.DepthImage(D, meter=1000.0, depth_range=(300.0, float(MAX_MM))))
            n += 1
            if n % 75 == 0:
                ms = tsum / n * 1000
                print(f"{n} frames, {n / (time.time() - t0):.1f} fps, {keep.mean() * 100:.0f}% valid | ms per frame: wait+colour {ms[0]:.0f}, depth+smooth {ms[1]:.0f}, points {ms[2]:.0f}, rerun {ms[3]:.0f}", flush=True)
    except KeyboardInterrupt:
        pass
    p.stop()
print("stopped")
