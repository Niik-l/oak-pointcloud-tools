r"""Record a Spectacular AI session from an OAK PoE camera for offline processing.

Usage: tools\sai_env\Scripts\python.exe tools\sai_record.py <mx id> <output folder> [seconds]
Records raw cameras + IMU (no live tracking, so nothing is dropped). Stop early with Ctrl+C.
Afterwards run tools\sai_fix_recording.py on the folder, then `sai-cli process`.
"""
import sys, time
import depthai as dai, spectacularAI

mx, out = sys.argv[1], sys.argv[2]
secs = float(sys.argv[3]) if len(sys.argv) > 3 else 600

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
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            time.sleep(0.5)
            el = int(time.time() - t0)
            if el and el % 10 == 0: print(f"{el} s", flush=True); time.sleep(0.5)
    except KeyboardInterrupt:
        pass
print("stopped", flush=True)
