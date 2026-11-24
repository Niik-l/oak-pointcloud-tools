r"""Record a Spectacular AI session (dense: grey stereo + depth + IMU) PLUS the colour camera, for colour scans.

Usage: tools\sai_env\Scripts\python.exe tools\sai_record_colour.py <camera IP or MX id> <output folder> [seconds] [delay seconds]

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
    cal.eepromToJsonFile(os.path.join(out, "oak_calibration.json"))
    ctrl = dai.CameraControl()
    lens = cal.getLensPosition(dai.CameraBoardSocket.CAM_A)
    if lens: ctrl.setManualFocus(lens)
    ctrl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)
    device.getInputQueue("rgbctrl").send(ctrl)
    q = device.getOutputQueue("rgbjpg", maxSize=30, blocking=False)
    csv = open(os.path.join(out, "colour_frames.csv"), "w")
    csv.write("seq,host_time_s,device_time_s\n")

    print(f"recording to {out} for up to {secs:.0f} s (Ctrl+C to stop); colour focus locked at {lens}", flush=True)
    beep(3)  # recording: hold still 3 s, then move slowly
    t0 = time.time(); last_print = 0
    try:
        while time.time() - t0 < secs:
            for pkt in q.tryGetAll():
                seq = pkt.getSequenceNum()
                with open(os.path.join(out, "colour", f"{seq:06d}.jpg"), "wb") as f:
                    f.write(bytes(pkt.getData()))
                csv.write(f"{seq},{pkt.getTimestamp().total_seconds():.6f},{pkt.getTimestampDevice().total_seconds():.6f}\n")
                n_col += 1
            el = int(time.time() - t0)
            if el >= last_print + 10:
                last_print = el; print(f"{el} s, {n_col} colour frames", flush=True)
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    csv.close()
beep(2, 600)
print(f"stopped: {n_col} colour frames", flush=True)
