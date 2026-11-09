r"""Pre-listing check for one OAK-D Pro PoE: everything a buyer will try, plus an optional soak test.

Usage: .venv\Scripts\python.exe -I tools\prelist_check.py <camera IP or MX> [--soak-min 30] [--out cameras\<n>]
Read-only: nothing is written to the camera (focus/IR changes are live settings, gone at power-off).
Close OAK Viewer first. Writes prelist_<time>.txt (and soak CSV) into --out if given.

Checks: identity + calibration in EEPROM, stored crash dump, chip temperature, IMU (gravity ~9.8 m/s^2,
gyro ~0 while still), autofocus (manual sweep changes sharpness, continuous AF moves the lens),
IR dot projector (depth fill on/off), IR flood light (mono brightness on/off), depth/colour fps,
then soak: stream everything for N minutes logging fps, temperature and stalls.
"""
import argparse, os, sys, time
import numpy as np, depthai as dai

ap = argparse.ArgumentParser()
ap.add_argument("camera"); ap.add_argument("--soak-min", type=float, default=0); ap.add_argument("--out")
a = ap.parse_args()
W, H = 640, 400
lines = []
def say(*x):
    s = " ".join(str(v) for v in x); print(s, flush=True); lines.append(s)
results = {}
def verdict(name, ok, detail):
    results[name] = ok; say(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")

end = time.time() + 60; m = []
while time.time() < end and not m:
    m = [i for i in dai.Device.getAllAvailableDevices() if a.camera in (i.getDeviceId(), i.name)]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")
stamp = time.strftime("%Y%m%d_%H%M%S")

def sharpness(img):  # mean squared gradient of the centre crop (grey)
    g = img.astype(np.float32).mean(2) if img.ndim == 3 else img.astype(np.float32)
    h, w = g.shape; c = g[h // 4: 3 * h // 4, w // 4: 3 * w // 4]
    return float((np.diff(c, axis=0) ** 2).mean() + (np.diff(c, axis=1) ** 2).mean())

def latest(q, timeout=3.0):
    t = time.time(); f = None
    while time.time() - t < timeout:
        x = q.tryGetAll()
        if x: f = x[-1]; break
        time.sleep(0.01)
    return f

def settle(q, secs):
    time.sleep(secs); return latest(q)

with dai.Device(m[0]) as d:
    say(f"pre-listing check {stamp}  camera {d.getDeviceId()}  {d.getDeviceName()}  at {m[0].name}")
    say(f"bootloader {d.getBootloaderVersion()}  depthai {dai.__version__}")
    # ---- identity / calibration / crash dump / temperature
    cal = d.readCalibration(); ee = cal.getEepromData()
    say(f"EEPROM: product '{ee.productName}', board '{ee.boardName}' rev '{ee.boardRev}', baseline {cal.getBaselineDistance():.2f} cm, "
        f"lens position {cal.getLensPosition(dai.CameraBoardSocket.CAM_A)}")
    sockets = [str(s).split('.')[-1] for s in d.getConnectedCameras()]
    verdict("cameras present", len(sockets) == 3, f"{sockets}, sensors {d.getCameraSensorNames()}")
    try:
        has = d.hasCrashDump()
        verdict("no stored crash dump", not has, "none stored" if not has else "camera has a crash dump (read it with getCrashDump)")
    except Exception as e:
        say(f"(crash dump check not available: {e})")
    say(f"IMU type: {d.getConnectedIMU()}  firmware {d.getIMUFirmwareVersion()}")

    # ---- pipeline: colour + both monos + depth + IMU
    p = dai.Pipeline(d)
    rgb = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_A)
    rgb.initialControl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    qc = rgb.requestOutput((W, H), dai.ImgFrame.Type.RGB888i, fps=30).createOutputQueue(maxSize=4, blocking=False)
    qctl = rgb.inputControl.createInputQueue()
    left = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.Camera).build(dai.CameraBoardSocket.CAM_C)
    lo = left.requestOutput((W, H), fps=30); ro = right.requestOutput((W, H), fps=30)
    st = p.create(dai.node.StereoDepth)
    st.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    st.setLeftRightCheck(True); st.setSubpixel(True)
    lo.link(st.left); ro.link(st.right)
    ql = lo.createOutputQueue(maxSize=4, blocking=False)
    qlctl = left.inputControl.createInputQueue()
    qd = st.depth.createOutputQueue(maxSize=4, blocking=False)
    imu = p.create(dai.node.IMU)
    imu.enableIMUSensor([dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], 100)
    imu.setBatchReportThreshold(5); imu.setMaxBatchReports(20)
    qi = imu.out.createOutputQueue(maxSize=50, blocking=False)
    p.start()
    d.setIrLaserDotProjectorIntensity(0.7); d.setIrFloodLightIntensity(0.0)
    time.sleep(3)

    t = d.getChipTemperature()
    verdict("chip temperature", t.average < 85, f"average {t.average:.1f} C (css {t.css:.1f}, mss {t.mss:.1f}, upa {t.upa:.1f}, dss {t.dss:.1f})")

    # ---- fps
    for q in (qd, qc): q.tryGetAll()
    n_d = n_c = 0; t0 = time.time()
    while time.time() - t0 < 5:
        n_d += len(qd.tryGetAll()); n_c += len(qc.tryGetAll()); time.sleep(0.01)
    verdict("stream rates", n_d / 5 > 25 and n_c / 5 > 25, f"depth {n_d / 5:.1f} fps, colour {n_c / 5:.1f} fps")

    # ---- IMU
    qi.tryGetAll(); acc, gyr = [], []; t0 = time.time()
    while time.time() - t0 < 3:
        for pk in qi.get().packets:
            acc.append((pk.acceleroMeter.x, pk.acceleroMeter.y, pk.acceleroMeter.z)); gyr.append((pk.gyroscope.x, pk.gyroscope.y, pk.gyroscope.z))
    A, G = np.array(acc), np.array(gyr); mag = float(np.linalg.norm(A.mean(0)))
    verdict("IMU", len(A) > 200 and 8.8 < mag < 10.8 and float(np.abs(G.mean(0)).max()) < 0.05,
            f"{len(A)} samples/3 s, accel {A.mean(0).round(2)} |g| {mag:.2f} m/s^2, gyro mean {G.mean(0).round(4)} rad/s (keep camera still)")

    # ---- IR: lock the left mono exposure (auto exposure would hide the extra IR light), then compare
    #      dots: fine texture (squared pixel-to-pixel differences) and brightness; flood: brightness.
    def mono_stats(n=8):
        means, tex = [], []
        for _ in range(n):
            g = np.array(ql.get().getFrame()).astype(np.float32)
            means.append(float(g.mean())); tex.append(float((np.diff(g, axis=1) ** 2).mean()))
        return float(np.median(means)), float(np.median(tex))
    def depth_valid(n=8):
        return float(np.median([(np.array(qd.get().getFrame()) > 0).mean() * 100 for _ in range(n)]))
    def ir(dots, flood):
        d.setIrLaserDotProjectorIntensity(dots); d.setIrFloodLightIntensity(flood)
        time.sleep(0.8); ql.tryGetAll(); qd.tryGetAll()
        return mono_stats() + (depth_valid(),)
    c = dai.CameraControl(); c.setManualExposure(4000, 400); qlctl.send(c); time.sleep(1)   # 4 ms, ISO 400
    base_ = ir(0.0, 0.0); dots_ = ir(0.7, 0.0); flood_ = ir(0.0, 1.0)
    c = dai.CameraControl(); c.setAutoExposureEnable(); qlctl.send(c)
    d.setIrFloodLightIntensity(0.0); d.setIrLaserDotProjectorIntensity(0.7)
    say(f"  IR off: mono mean {base_[0]:.1f}, texture {base_[1]:.0f}, depth {base_[2]:.1f}% | dots: {dots_[0]:.1f}, {dots_[1]:.0f}, {dots_[2]:.1f}% "
        f"| flood: {flood_[0]:.1f}, {flood_[1]:.0f}, {flood_[2]:.1f}%  (left mono at fixed 4 ms exposure)")
    verdict("IR dot projector", dots_[1] > base_[1] * 1.15 or dots_[0] > base_[0] + 3,
            f"texture x{dots_[1] / max(base_[1], 1e-6):.2f}, brightness +{dots_[0] - base_[0]:.1f}, depth {base_[2]:.1f}% -> {dots_[2]:.1f}%")
    verdict("IR flood light", flood_[0] > base_[0] + 3,
            f"brightness {base_[0]:.1f} -> {flood_[0]:.1f} (+{flood_[0] - base_[0]:.1f})")

    # ---- autofocus: manual sweep (sharpness should change), then continuous AF (lens should move)
    sweep = []
    for pos in (0, 60, 120, 180, 255):
        c = dai.CameraControl(); c.setManualFocus(pos); qctl.send(c)
        f = settle(qc, 0.8)
        if f is not None:
            img = np.frombuffer(bytes(f.getData()), np.uint8).reshape(H, -1)[:, :W * 3].reshape(H, W, 3)
            sweep.append((pos, f.getLensPosition(), sharpness(img)))
    spread = (max(s[2] for s in sweep) / max(min(s[2] for s in sweep), 1e-6)) if sweep else 0
    reported = sorted(set(s[1] for s in sweep))
    c = dai.CameraControl(); c.setAutoFocusMode(dai.CameraControl.AutoFocusMode.CONTINUOUS_VIDEO); qctl.send(c)
    time.sleep(0.5); c = dai.CameraControl(); c.setAutoFocusTrigger(); qctl.send(c)
    af_lens = []; t0 = time.time()
    while time.time() - t0 < 3:
        f = latest(qc, 1)
        if f is not None: af_lens.append(f.getLensPosition())
        time.sleep(0.1)
    say("  focus sweep (requested, reported lens, sharpness): " + ", ".join(f"({s[0]}, {s[1]}, {s[2]:.0f})" for s in sweep))
    say(f"  continuous AF lens positions: {sorted(set(af_lens))}")
    verdict("autofocus", len(reported) >= 3 and spread > 1.3,
            f"lens followed {len(reported)} of 5 manual positions, sharpness changed x{spread:.1f}; continuous AF settled at {af_lens[-1] if af_lens else '?'}")

    # ---- soak
    if a.soak_min > 0:
        say(f"soak test: {a.soak_min:.0f} min of colour + depth + IMU (camera may be moved/handled; keep the cable in)")
        csv = []; t0 = time.time(); last = time.time(); stalls = 0; worst_gap = 0.0; nd = nc = 0; tick = time.time()
        temps = []
        try:
            while time.time() - t0 < a.soak_min * 60:
                got = qd.tryGetAll(); gc = qc.tryGetAll(); qi.tryGetAll()
                now = time.time()
                if got or gc:
                    gap = now - last
                    if gap > 1.0: stalls += 1
                    worst_gap = max(worst_gap, gap); last = now
                nd += len(got); nc += len(gc)
                if now - tick >= 30:
                    tc = d.getChipTemperature().average; temps.append(tc)
                    row = f"{(now - t0) / 60:.1f},{nd / (now - tick):.1f},{nc / (now - tick):.1f},{tc:.1f},{stalls}"
                    csv.append(row); say(f"  {(now - t0) / 60:5.1f} min  depth {nd / (now - tick):4.1f} fps  colour {nc / (now - tick):4.1f} fps  {tc:.1f} C  stalls {stalls}")
                    nd = nc = 0; tick = now
                if not p.isRunning(): raise RuntimeError("pipeline stopped")
                time.sleep(0.005)
            verdict("soak", stalls == 0, f"{a.soak_min:.0f} min, stalls >1 s: {stalls}, worst gap {worst_gap:.2f} s, temperature {min(temps):.1f}-{max(temps):.1f} C")
        except Exception as e:
            verdict("soak", False, f"stopped after {(time.time() - t0) / 60:.1f} min: {e!r}")
        if a.out:
            os.makedirs(a.out, exist_ok=True)
            open(os.path.join(a.out, f"soak_{stamp}.csv"), "w").write("minutes,depth_fps,colour_fps,chip_temp_c,stalls\n" + "\n".join(csv))
    try:
        if d.hasCrashDump(): verdict("no crash dump after test", False, "a crash dump appeared during the test")
    except Exception:
        pass
    p.stop()

say("SUMMARY: " + ("ALL PASS" if all(results.values()) else "CHECK: " + ", ".join(k for k, v in results.items() if not v)))
if a.out:
    os.makedirs(a.out, exist_ok=True)
    open(os.path.join(a.out, f"prelist_{stamp}.txt"), "w").write("\n".join(lines) + "\n")
