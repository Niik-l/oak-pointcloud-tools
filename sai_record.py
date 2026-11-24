r"""Record a Spectacular AI session from an OAK PoE camera for offline processing.

Usage: tools\sai_env\Scripts\python.exe tools\sai_record.py <camera IP or MX id> <output folder> [seconds] [delay seconds]
Records raw cameras + IMU (no live tracking, so nothing is dropped). Stop early with Ctrl+C.
With a delay, it waits first (time to walk to another room), beeps 3 times when recording starts
(hold still 3 s), and beeps twice at the end.
Afterwards run tools\sai_fix_recording.py on the folder, then `sai-cli process`.
"""
import sys, time
try:
    import winsound
    beep = lambda n, f=1200: [winsound.Beep(f, 250) or time.sleep(0.1) for _ in range(n)]
except ImportError:
    beep = lambda n, f=0: print('' * n, end='', flush=True)
import depthai as dai, spectacularAI

mx, out = sys.argv[1], sys.argv[2]
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 600
delay = float(sys.argv[4]) if len(sys.argv) > 4 else 0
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
# Colour is off: config.useColor means "track with the colour camera" and fails here, and the built-in
# recorder's 1080p colour video drops the stereo cameras to ~3 fps on this PoE camera.
vio = spectacularAI.depthai.Pipeline(pipeline, config)

with dai.Device(pipeline, dai.DeviceInfo(mx)) as device, vio.startSession(device) as session:
    print(f"recording to {out} for up to {secs:.0f} s (Ctrl+C to stop)", flush=True)
    beep(3)  # recording: hold still 3 s, then move slowly
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(0.5)
            el = int(time.time() - t0)
            if el and el % 10 == 0: print(f"{el} s", flush=True); time.sleep(0.5)
    except KeyboardInterrupt:
        pass
beep(2, 600)
print("stopped", flush=True)
