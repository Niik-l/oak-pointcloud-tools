r"""Average the accelerometer for a few seconds while the camera sits still in a known pose.

Usage: .venv\Scripts\python.exe tools\imu_gravity.py <mx id> [seconds]
Read-only. Prints the mean acceleration vector (m/s^2) in the IMU's own axes and its magnitude.
"""
import sys, time
import numpy as np, depthai as dai

mx = sys.argv[1]; secs = float(sys.argv[2]) if len(sys.argv) > 2 else 4
end = time.time() + 60; m = []
while time.time() < end and not m:
    m = [i for i in dai.Device.getAllAvailableDevices() if i.getDeviceId() == mx]
    if not m: time.sleep(2)
if not m: sys.exit("Camera not found")
with dai.Device(m[0]) as d:
    p = dai.Pipeline(d)
    imu = p.create(dai.node.IMU)
    imu.enableIMUSensor([dai.IMUSensor.ACCELEROMETER_RAW, dai.IMUSensor.GYROSCOPE_RAW], 100)
    imu.setBatchReportThreshold(5); imu.setMaxBatchReports(20)
    q = imu.out.createOutputQueue(maxSize=50, blocking=False)
    p.start(); time.sleep(1); q.tryGetAll()
    acc, gyr = [], []; t0 = time.time()
    while time.time() - t0 < secs:
        for pk in q.get().packets:
            a = pk.acceleroMeter; g = pk.gyroscope
            acc.append((a.x, a.y, a.z)); gyr.append((g.x, g.y, g.z))
    p.stop()
a = np.array(acc); g = np.array(gyr)
print(f"samples {len(a)}")
print("accel mean (IMU axes):", a.mean(0).round(3), " magnitude:", round(float(np.linalg.norm(a.mean(0))), 3), " noise std:", a.std(0).round(3))
print("gyro mean (rad/s):", g.mean(0).round(4), " (should be near 0 when still)")
