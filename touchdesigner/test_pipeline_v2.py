r"""Check the TouchDesigner camera pipeline outside TouchDesigner, using TouchDesigner's own Python/depthai.

Usage (TouchDesigner and OAK Viewer closed):
  "C:\Program Files\Derivative\TouchDesigner\bin\python.exe" -I tools\touchdesigner\test_pipeline_v2.py <camera IP>
"""
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import builtins
builtins.parent = lambda: None  # the callbacks file references TouchDesigner's parent(); not used here
import depthai as dai
import numpy as np
import oak_person_callbacks as cb

print("depthai", dai.__version__)
with dai.Device(cb.build_pipeline(), dai.DeviceInfo(sys.argv[1])) as d:
    d.setIrLaserDotProjectorIntensity(cb.IR_DOTS)
    print("camera", d.getMxId(), "lens position in EEPROM:", d.readCalibration().getLensPosition(dai.CameraBoardSocket.CAM_A))
    qr = d.getOutputQueue("rgb", 4, False); qd = d.getOutputQueue("depth", 4, False)
    t0 = time.time(); n = 0
    while time.time() - t0 < 5:
        f = qd.get(); n += 1
    c = qr.get().getFrame(); z = f.getFrame()
    v = z[z > 0]
    print(f"rgb {c.shape}, depth {z.shape} {z.dtype}, {n / 5:.1f} fps, valid {100 * len(v) / z.size:.0f}%, median {np.median(v) / 1000:.2f} m")
