r"""Fix a Spectacular AI recording from an OAK-D Pro PoE (board NG9097) before processing.

Usage: tools\sai_env\Scripts\python.exe tools\sai_fix_recording.py <recording folder> [bias_x bias_y bias_z]

Spectacular AI doesn't know board NG9097 and assumes the USB OAK-D's IMU orientation, which is
180 degrees off on this board (upside down and backwards). Measured on a test unit on 2026-11-07 with two
still poses (upright and lens-down) using tools\imu_gravity.py:
  raw IMU axes -> camera axes:  cam = (-x, +y, -z)
In the recording's own IMU axes (Spectacular AI remaps raw (x,y,z) to (-y, x, z)) that becomes
  imuToCamera rotation = [[0,-1,0],[-1,0,0],[0,0,-1]]
The accelerometer also had a constant offset (raw axes about -0.77, -1.21, -0.95 m/s^2). The default
bias below is that offset in the recording's axes; pass your own for another camera (measure it first).
Originals are kept as *.orig.
"""
import json, os, shutil, sys

rec = sys.argv[1]
bias = [float(v) for v in sys.argv[2:5]] if len(sys.argv) >= 5 else [1.21, -0.77, -0.95]
R = [[0, -1, 0], [-1, 0, 0], [0, 0, -1]]

cal_p, dat_p = os.path.join(rec, "calibration.json"), os.path.join(rec, "data.jsonl")
for p in (cal_p, dat_p):
    if os.path.exists(p + ".orig"): sys.exit(f"{p}.orig already exists: this recording was already fixed")
for p in (cal_p, dat_p): shutil.copy(p, p + ".orig")

cal = json.load(open(cal_p))
for cam in cal["cameras"]:
    M = cam["imuToCamera"]
    for i in range(3): M[i][:3] = R[i]
json.dump(cal, open(cal_p, "w"))

n = 0
with open(dat_p + ".orig") as src, open(dat_p, "w") as dst:
    for line in src:
        if '"accelerometer"' in line:
            d = json.loads(line)
            d["sensor"]["values"] = [v - b for v, b in zip(d["sensor"]["values"], bias)]
            line = json.dumps(d) + "\n"; n += 1
        dst.write(line)
print(f"fixed: imuToCamera rotation set for {len(cal['cameras'])} cameras; {n} accelerometer samples corrected by {bias}")
