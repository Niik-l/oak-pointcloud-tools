r"""Open any ASCII or binary PLY point cloud (x y z [red green blue]) in Rerun.

Usage: tools\pointcloud_viewer_env\Scripts\python.exe tools\view_ply.py <file.ply> [more.ply ...]
"""
import os, sys
import numpy as np, rerun as rr

def load_ply(path):
    with open(path, "rb") as f:
        props, n, fmt = [], 0, "ascii"
        while True:
            line = f.readline().decode().strip()
            if line.startswith("format"): fmt = line.split()[1]
            elif line.startswith("element vertex"): n = int(line.split()[2])
            elif line.startswith("property"): props.append((line.split()[1], line.split()[2]))
            elif line == "end_header": break
        names = [p[1] for p in props]
        if fmt == "ascii":
            a = np.loadtxt(f, max_rows=n, dtype=np.float32)
            col = lambda k: a[:, names.index(k)]
        else:
            tmap = {"float": "<f4", "uchar": "u1", "uint8": "u1", "double": "<f8", "int": "<i4"}
            a = np.fromfile(f, dtype=[(nm, tmap[t]) for t, nm in props], count=n)
            col = lambda k: a[k]
    xyz = np.column_stack([col("x"), col("y"), col("z")]).astype(np.float32)
    rgb = np.column_stack([col("red"), col("green"), col("blue")]).astype(np.uint8) if "red" in names else None
    return xyz, rgb

rr.init("PLY viewer")
rr.spawn(executable_path=os.path.join(os.path.dirname(sys.executable), "rerun.exe"))
for p in sys.argv[1:]:
    xyz, rgb = load_ply(p)
    print(f"{p}: {len(xyz)} points, extent {np.ptp(xyz, 0).round(2)} m", flush=True)
    rr.log(os.path.splitext(os.path.basename(p))[0], rr.Points3D(xyz, colors=rgb, radii=rr.Radius.ui_points(1.0)), static=True)
