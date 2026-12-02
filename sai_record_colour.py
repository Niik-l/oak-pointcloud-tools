r"""Record a Spectacular AI session (dense: grey stereo + depth + IMU) PLUS the colour camera, for colour scans.

Usage: tools\sai_env\Scripts\python.exe tools\sai_record_colour.py <camera IP or MX id> <output folder> [seconds] [delay seconds] [--ir 800] [--lock-colour] [--max-exposure-ms 8]

--ir <mA> turns on the OAK-D Pro's IR dot projector (0-1200 mA). The dots give the stereo cameras texture on
plain walls and ceilings, so the depth should be denser and less noisy indoors. The colour camera has an IR-cut
filter, so the dots should not show in the colour frames (check the first scan).
--lock-colour locks the colour camera's exposure and white balance after the first 2.5 s (while you hold still),
so the same wall has the same brightness from every view. Leave it off if you walk between very bright and dark areas.
--max-exposure-ms caps the colour exposure (default 8 ms) to keep colour frames sharp while walking.

The colour camera runs alongside at 1280x720, 15 fps, compressed to JPEG on the camera (so it doesn't slow the
stereo cameras down), with focus locked at the calibrated lens position. Saved into the output folder:
  colour\<seq>.jpg, colour_frames.csv (seq, host time, device time), oak_calibration.json (camera calibration)
Then process as usual (sai_fix_recording.py, sai-cli process) and colour the result with sai_colourize.py.
With a delay it waits first, beeps 3 times when recording starts (hold still 3 s) and twice at the end.
"""
import os, sys, time
try:
    import winsound
    beep = lambda n, f=1200: [winsound.Beep(f, 250) or time.sleep(0.1) for _ in range(n)]
except ImportError:
    beep = lambda n, f=0: None
import depthai as dai, spectacularAI

argv = sys.argv[1:]
ir = 0.0; max_exp_ms = 8.0; lock_colour = False
if "--ir" in argv:
    k = argv.index("--ir"); ir = float(argv[k + 1]); del argv[k:k + 2]
if "--max-exposure-ms" in argv:
    k = argv.index("--max-exposure-ms"); max_exp_ms = float(argv[k + 1]); del argv[k:k + 2]
if "--lock-colour" in argv:
    argv.remove("--lock-colour"); lock_colour = True
sys.argv = [sys.argv[0]] + argv
mx, out = sys.argv[1], sys.argv[2]
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 600
delay = float(sys.argv[4]) if len(sys.argv) > 4 else 0
COLOUR_FPS = 15

if os.path.exists(os.path.join(out, "data.jsonl")): sys.exit(f"{out} already has a recording; pick a new folder")
os.makedirs(os.path.join(out, "colour"), exist_ok=True)

if delay:
    print(f"starting in {delay:.0f} s ...", flush=True)
    t_end = time.time() + delay
    while time.time() < t_end:
        left = t_end - time.time()
        if left <= 5: beep(1, 800); time.sleep(max(0, min(1, left) - 0.25))
        else: time.sleep(1)

pipeline = dai.Pipeline()
config = spectacularAI.depthai.Configuration()
config.recordingFolder = out
config.recordingOnly = True
config.ensureSufficientUsbSpeed = False
config.silenceUsbWarnings = True
vio = spectacularAI.depthai.Pipeline(pipeline, config)

# Extra colour stream in the same pipeline: 1080p sensor scaled to 1280x720, JPEG-encoded on the camera.
cam = pipeline.create(dai.node.ColorCamera)
cam.setBoardSocket(dai.CameraBoardSocket.CAM_A)
cam.setResolution(dai.ColorCameraProperties.SensorResolution.THE_1080_P)
cam.setIspScale(2, 3)
cam.setFps(COLOUR_FPS)
enc = pipeline.create(dai.node.VideoEncoder)
enc.setDefaultProfilePreset(COLOUR_FPS, dai.VideoEncoderProperties.Profile.MJPEG)
enc.setQuality(90)
cam.video.link(enc.input)
xo = pipeline.create(dai.node.XLinkOut); xo.setStreamName("rgbjpg"); enc.bitstream.link(xo.input)
xi = pipeline.create(dai.node.XLinkIn); xi.setStreamName("rgbctrl"); xi.out.link(cam.inputControl)

n_col = 0
with dai.Device(pipeline, dai.DeviceInfo(mx)) as device, vio.startSession(device) as session:
    cal = device.readCalibration()
    if ir > 0:
        device.setIrLaserDotProjectorBrightness(ir); print(f"IR dot projector on ({ir:.0f} mA)", flush=True)
    cal.eepromToJsonFile(os.path.join(out, "oak_calibration.json"))
    ctrl = dai.CameraControl()
    lens = cal.getLensPosition(dai.CameraBoardSocket.CAM_A)
    if lens: ctrl.setManualFocus(lens)
    ctrl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    if max_exp_ms > 0: ctrl.setAutoExposureLimit(int(max_exp_ms * 1000))  # less motion blur while walking
    ctrl_q = device.getInputQueue("rgbctrl")
    ctrl_q.send(ctrl)
    q = device.getOutputQueue("rgbjpg", maxSize=30, blocking=False)
    csv = open(os.path.join(out, "colour_frames.csv"), "w")
    csv.write("seq,host_time_s,device_time_s\n")

    print(f"recording to {out} for up to {secs:.0f} s (Ctrl+C to stop); colour focus locked at {lens}", flush=True)
    beep(3)  # recording: hold still 3 s, then move slowly
    t0 = time.time(); last_print = 0; locked = False
    try:
        while time.time() - t0 < secs:
            for pkt in q.tryGetAll():
                seq = pkt.getSequenceNum()
                with open(os.path.join(out, "colour", f"{seq:06d}.jpg"), "wb") as f:
                    f.write(bytes(pkt.getData()))
                csv.write(f"{seq},{pkt.getTimestamp().total_seconds():.6f},{pkt.getTimestampDevice().total_seconds():.6f}\n")
                n_col += 1
            if lock_colour and not locked and time.time() - t0 > 2.5:
                lk = dai.CameraControl(); lk.setAutoExposureLock(True); lk.setAutoWhiteBalanceLock(True)
                ctrl_q.send(lk); locked = True; print("colour exposure and white balance locked", flush=True)
            el = int(time.time() - t0)
            if el >= last_print + 10:
                last_print = el; print(f"{el} s, {n_col} colour frames", flush=True)
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    csv.close(); t_stop = time.time()
beep(2, 600)
el = max(t_stop - t0, 1e-3)
print(f"stopped: {n_col} colour frames in {el:.0f} s ({n_col / el:.1f} fps, expected ~{COLOUR_FPS})", flush=True)
