r"""Open saved point clouds in Rerun. Each camera can be toggled in the left panel.

Usage: tools\pointcloud_viewer_env\Scripts\python.exe tools\view_pointclouds.py 8 9
Uses each camera's latest capture. Add --save file.rrd to write a file instead of opening a window.
"""
import glob, os, sys
import numpy as np, rerun as rr

args = sys.argv[1:]; save = None
if "--save" in args:
    i = args.index("--save"); save = args[i + 1]; del args[i:i + 2]
if not args: sys.exit("Give camera numbers, for example: 8 9")
rr.init("OAK point clouds")
rr.save(save) if save else rr.spawn(executable_path=os.path.join(os.path.dirname(sys.executable), "rerun.exe"))
rr.log("/", rr.ViewCoordinates.RIGHT_HAND_Y_UP, static=True)
for n in args:
    found = sorted(glob.glob(os.path.join("cameras", n, "capture_*", "pointcloud.ply")))
    if not found:
        print(f"camera {n}: no capture found"); continue
    b = open(found[-1], "rb").read(); start = b.index(b"end_header\n") + 11
    v = np.frombuffer(b[start:], dtype=[("x","<f4"),("y","<f4"),("z","<f4"),("r","u1"),("g","u1"),("b","u1")])
    pts = np.column_stack((v["x"], v["y"], v["z"])); col = np.column_stack((v["r"], v["g"], v["b"]))
    rr.log(f"camera_{n}/points", rr.Points3D(pts, colors=col, radii=rr.Radius.ui_points(1.0)), static=True)
    print(f"camera {n}: {len(pts):,} points from {found[-1]}")
