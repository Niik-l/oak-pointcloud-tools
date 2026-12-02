r"""Fuse a colour recording into a clean surface (TSDF fusion, like handheld 3D scanners do).

Usage: tools\sai_env\Scripts\python.exe tools\sai_fuse.py <recording folder> <output folder> [--voxel 0.01]
Needs: pip install open3d (in the Spectacular AI environment)

Instead of averaging every depth point equally (sai_colourize.py), this keeps a grid of small voxels, each
holding its signed distance to the nearest surface plus a confidence weight. Every key frame's depth image
updates the voxels as a weighted average:
  - close readings count much more than far ones (stereo depth error grows with distance squared), so once
    a surface has been seen well, later poor views barely change it but still fill in gaps;
  - each reading also says "the space in front of this surface is empty", which pulls stray points out.
The surface is extracted from the grid at the zero crossing: a thin layer instead of a thick, fuzzy slab.

Outputs in <output folder>:
  fused_points.ply        coloured point cloud on the surface (opens in view_ply_maya.py)
  fused_mesh.ply          coloured triangle mesh (Blender / Maya / MeshLab, or view_ply_maya.py)
  fused_points_cameras.json, fused_mesh_cameras.json   camera path for the viewer

The Spectacular AI replay (the slow part) is cached in <recording folder>\keyframes_cache.npz, so re-running
with other settings takes only the fusion time. Run sai_fix_recording.py on the folder first.
"""
import argparse, csv, json, os, sys, time
import numpy as np, cv2

ap = argparse.ArgumentParser()
ap.add_argument("input"); ap.add_argument("output")
ap.add_argument("--voxel", type=float, default=0.01, help="voxel size in metres (0.005 = finer, ~8x the memory)")
ap.add_argument("--trunc", type=float, default=None, help="truncation distance in metres (default 4 voxels, at least 3 cm)")
ap.add_argument("--ref-depth", type=float, default=1.5,
                help="readings closer than this get full weight; beyond it weight falls with 1/depth^2")
ap.add_argument("--min-weight", type=float, default=0.3,
                help="surface needs at least this much evidence to be kept (1 = one close reading; higher = fewer but surer surfaces)")
ap.add_argument("--edge", type=float, default=0.03, help="drop pixels at depth jumps above this fraction (flying pixels)")
ap.add_argument("--min-depth", type=float, default=0.3); ap.add_argument("--max-depth", type=float, default=5.0)
ap.add_argument("--max-dt", type=float, default=0.1, help="max time between a key frame and its colour frame (s)")
ap.add_argument("--colour-sharpness", type=float, default=4.0,
                help="how strongly the closest view wins the colour (0 = plain average of all views, sharper when higher)")
ap.add_argument("--keep-uncoloured", action="store_true", help="keep surface the colour camera never saw (grey)")
ap.add_argument("--smooth", type=int, default=20,
                help="mesh smoothing passes (Taubin: evens out stereo noise without shrinking; 0 = off)")
ap.add_argument("--refine", action="store_true",
                help="line up overlapping key frames on their depth and correct the camera positions before fusing")
ap.add_argument("--refine-voxel", type=float, default=0.02, help="--refine: point spacing for lining up (m)")
ap.add_argument("--refine-max-depth", type=float, default=3.0, help="--refine: only use depth closer than this (m)")
ap.add_argument("--refine-loops", type=int, default=6, help="--refine: max revisit pairs per key frame")
ap.add_argument("--no-mesh", action="store_true", help="skip the mesh (points only)")
ap.add_argument("--replay", action="store_true", help="ignore the cache and replay the recording again")
args = ap.parse_args()
rec, out_dir = args.input, args.output
os.makedirs(out_dir, exist_ok=True)

for f in ("calibration.json.orig", "oak_calibration.json", "colour_frames.csv"):
    if not os.path.exists(os.path.join(rec, f)):
        sys.exit(f"missing {f} in {rec}: record with sai_record_colour.py and run sai_fix_recording.py first")

# ------------------------------------------------------------------ key frames (replay, or cache)
cache = os.path.join(rec, "keyframes_cache.npz")
if os.path.exists(cache) and not args.replay:
    print(f"using cached key frames: {cache}", flush=True)
    z = np.load(cache)
    D, SCALE, KD, M_all, T_all = z["depth"], z["scale"], z["K"], z["cam_to_world"], z["time"]
else:
    import spectacularAI
    from spectacularAI.cli.process.process import auto_config, parse_input_dir
    device_preset, _ = parse_input_dir(rec)
    already_rect = any("alreadyRectified" in l and "true" in l.lower() for l in open(os.path.join(rec, "vio_config.yaml")))
    config = auto_config(device_preset or "oak-d", key_frame_distance=0.05, already_rectified=already_rect)
    config["parameterSets"].append("point-cloud")
    depths, final = {}, {}
    lost = [0]; tracking = [False]

    def on_mapping(out):
        try:
            for kf_id in out.updatedKeyFrames:
                kf = out.map.keyFrames.get(kf_id)
                if not kf or kf_id in depths: continue
                fs = kf.frameSet
                if fs.depthFrame is not None and fs.depthFrame.image is not None:
                    uf = fs.getUndistortedFrame(fs.primaryFrame)
                    dfr = fs.getAlignedDepthFrame(uf)
                    depths[kf_id] = (np.array(dfr.image.toArray(), np.uint16), float(dfr.depthScale),
                                     np.array(uf.cameraPose.camera.getIntrinsicMatrix()))
            if out.finalMap:  # optimised poses after the whole recording
                for kf_id, kf in out.map.keyFrames.items():
                    pf = kf.frameSet.primaryFrame
                    final[kf_id] = (np.array(pf.cameraPose.getCameraToWorldMatrix()), pf.cameraPose.pose.time)
        except Exception as e:
            print("mapping callback error:", e, flush=True); raise

    def on_vio(o):
        was = tracking[0]; tracking[0] = o.status == spectacularAI.TrackingStatus.TRACKING
        if was and not tracking[0]: lost[0] += 1

    print("replaying (this takes a few minutes; cached afterwards) ...", flush=True)
    replay = spectacularAI.Replay(rec, mapperCallback=on_mapping, configuration=config, ignoreFolderConfiguration=True)
    replay.setOutputCallback(on_vio)
    replay.runReplay(); replay = None
    ids = sorted((k for k in final if k in depths), key=lambda k: final[k][1])
    if not ids: sys.exit("no key frames with depth images in this recording")
    D = np.stack([depths[k][0] for k in ids]); SCALE = np.array([depths[k][1] for k in ids])
    KD = np.stack([depths[k][2] for k in ids])
    M_all = np.stack([final[k][0] for k in ids]); T_all = np.array([final[k][1] for k in ids])
    print(f"{len(ids)} key frames with depth, lost tracking {lost[0]}x; caching ...", flush=True)
    np.savez(cache, depth=D, scale=SCALE, K=KD, cam_to_world=M_all, time=T_all)

N, H, W = D.shape
print(f"{N} key frames, depth {W}x{H}, time {T_all.min():.1f}-{T_all.max():.1f} s", flush=True)

# ------------------------------------------------------------------ colour frames and calibration
import depthai as dai
rows = list(csv.DictReader(open(os.path.join(rec, "colour_frames.csv"))))
col_t = np.array([float(r["device_time_s"]) for r in rows]); col_seq = [int(r["seq"]) for r in rows]
first = cv2.imread(os.path.join(rec, "colour", f"{col_seq[0]:06d}.jpg"))
CW, CH = first.shape[1], first.shape[0]
cal = dai.CalibrationHandler(os.path.join(rec, "oak_calibration.json"))
K_rgb = np.array(cal.getCameraIntrinsics(dai.CameraBoardSocket.CAM_A, CW, CH))
dist_rgb = np.array(cal.getDistortionCoefficients(dai.CameraBoardSocket.CAM_A))
T_rgb_left = np.array(cal.getCameraExtrinsics(dai.CameraBoardSocket.CAM_B, dai.CameraBoardSocket.CAM_A))
T_rgb_left[:3, 3] /= 100.0  # depthai extrinsics are in cm
R1 = np.array(cal.getStereoLeftRectificationRotation())
R_rgb_rect = T_rgb_left[:3, :3] @ R1.T; t_rgb_rect = T_rgb_left[:3, 3]

# ------------------------------------------------------------------ fusion
import open3d as o3d, open3d.core as o3c
dev = o3c.Device("CPU:0")
voxel = args.voxel
trunc = args.trunc if args.trunc else max(4 * voxel, 0.03)
vbg = o3d.t.geometry.VoxelBlockGrid(("tsdf", "weight", "color", "cweight"),
                                    (o3c.float32, o3c.float32, o3c.float32, o3c.float32),
                                    ((1), (1), (3), (1)), voxel, 8, 200000, dev)

def clean_depth(d, scale):
    """Depth in metres with out-of-range and flying pixels set to 0."""
    z = d.astype(np.float32) * scale
    valid = (z > args.min_depth) & (z < args.max_depth)
    zp = np.pad(z, 1, mode="edge"); jump = np.zeros_like(z)
    for dy, dx in ((0, 1), (2, 1), (1, 0), (1, 2)):
        jump = np.maximum(jump, np.abs(zp[dy:dy + H, dx:dx + W] - z))
    valid &= jump < args.edge * np.maximum(z, 1e-3)
    return np.where(valid, z, 0).astype(np.float32)

# ------------------------------------------------------------------ pose refinement (--refine)
# Spectacular AI's camera positions are good to a centimetre or two, but that is enough for two passes over
# the same wall to land side by side ("orange peel"). Here every pair of overlapping key frames is lined up
# directly on their depth (point-to-plane ICP), and a pose graph moves all cameras at once so the pairs agree.
def refine_poses(M):
    reg = o3d.pipelines.registration
    ds = args.refine_voxel
    print(f"refining camera positions: building {N} depth clouds ({ds * 100:.0f} cm) ...", flush=True)
    clouds = []
    for i in range(N):
        z = clean_depth(D[i], SCALE[i]); z[z > args.refine_max_depth] = 0
        v, u = np.nonzero(z); zz = z[v, u].astype(np.float64); Kd = KD[i]
        P = np.column_stack(((u - Kd[0, 2]) * zz / Kd[0, 0], (v - Kd[1, 2]) * zz / Kd[1, 1], zz))
        pc = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(P)).voxel_down_sample(ds)
        pc.estimate_normals(o3d.geometry.KDTreeSearchParamHybrid(radius=ds * 3, max_nn=30))
        pc.orient_normals_towards_camera_location(np.zeros(3))
        clouds.append(pc)

    # Pairs: neighbours in time, plus revisits (camera within 1.2 m, looking within 45 degrees, later in the walk).
    pos = M[:, :3, 3]; fwd = M[:, :3, 2]
    pairs = [(i, j) for i in range(N) for j in (i + 1, i + 2, i + 3) if j < N]
    for i in range(N):
        cand = [j for j in range(i + 4, N)
                if np.linalg.norm(pos[i] - pos[j]) < 1.2 and fwd[i] @ fwd[j] > np.cos(np.radians(45))]
        if len(cand) > args.refine_loops:  # spread the revisits over the walk
            cand = [cand[k] for k in np.linspace(0, len(cand) - 1, args.refine_loops).round().astype(int)]
        pairs += [(i, j) for j in cand]

    loss = reg.TukeyLoss(k=ds)
    est = reg.TransformationEstimationPointToPlane(loss)
    graph = reg.PoseGraph()
    for i in range(N): graph.nodes.append(reg.PoseGraphNode(M[i]))
    before, after, kept = [], [], 0
    t1 = time.time()
    for n, (i, j) in enumerate(pairs):
        T0 = np.linalg.inv(M[j]) @ M[i]   # i's camera frame -> j's, from the current poses
        src, dst = clouds[i], clouds[j]
        ev = reg.evaluate_registration(src, dst, ds * 2, T0)
        if ev.fitness < 0.25:
            if j == i + 1:  # keep the chain connected with the original relative pose
                graph.edges.append(reg.PoseGraphEdge(i, j, T0, np.eye(6) * 1000, uncertain=False))
            continue
        T = T0
        for dist in (ds * 2.5, ds * 1.2):
            T = reg.registration_icp(src, dst, dist, T, est, reg.ICPConvergenceCriteria(max_iteration=30)).transformation
        ev2 = reg.evaluate_registration(src, dst, ds * 1.2, T)
        moved = np.linalg.norm(T[:3, 3] - T0[:3, 3])
        good = ev2.fitness > 0.3 and moved < 0.10   # a big jump means ICP slid along a featureless wall
        if not good:
            if j == i + 1: graph.edges.append(reg.PoseGraphEdge(i, j, T0, np.eye(6) * 1000, uncertain=False))
            continue
        info = reg.get_information_matrix_from_point_clouds(src, dst, ds * 1.2, T)
        graph.edges.append(reg.PoseGraphEdge(i, j, T, info, uncertain=(j > i + 3)))
        before.append(reg.evaluate_registration(src, dst, ds * 1.2, T0).inlier_rmse); after.append(ev2.inlier_rmse)
        kept += 1
        if (n + 1) % 300 == 0:
            print(f"  {n + 1}/{len(pairs)} pairs, {time.time() - t1:.0f} s", flush=True)
    print(f"  {kept} of {len(pairs)} pairs lined up; average gap between them "
          f"{np.mean(before) * 1000:.1f} mm -> {np.mean(after) * 1000:.1f} mm", flush=True)

    print("  optimising the pose graph ...", flush=True)
    reg.global_optimization(graph, reg.GlobalOptimizationLevenbergMarquardt(),
                            reg.GlobalOptimizationConvergenceCriteria(),
                            reg.GlobalOptimizationOption(max_correspondence_distance=ds * 1.2,
                                                         edge_prune_threshold=0.25, reference_node=0))
    M2 = np.stack([np.array(nd.pose) for nd in graph.nodes])
    # How well do the lined-up pairs agree with the final positions (the real test of the graph)?
    final_rmse = [reg.evaluate_registration(clouds[e.source_node_id], clouds[e.target_node_id], ds * 1.2,
                                            np.linalg.inv(M2[e.target_node_id]) @ M2[e.source_node_id]).inlier_rmse
                  for e in graph.edges if e.source_node_id + 3 < e.target_node_id]
    init_rmse = [reg.evaluate_registration(clouds[e.source_node_id], clouds[e.target_node_id], ds * 1.2,
                                           np.linalg.inv(M[e.target_node_id]) @ M[e.source_node_id]).inlier_rmse
                 for e in graph.edges if e.source_node_id + 3 < e.target_node_id]
    if final_rmse:
        print(f"  revisit pairs ({len(final_rmse)} kept after pruning): gap {np.mean(init_rmse) * 1000:.1f} mm "
              f"with the original positions -> {np.mean(final_rmse) * 1000:.1f} mm with the refined ones", flush=True)
    # Remove any overall shift/turn of the whole scan before reporting how far cameras moved
    a, b = M[:, :3, 3], M2[:, :3, 3]; ca, cb = a.mean(0), b.mean(0)
    U, _, Vt = np.linalg.svd((b - cb).T @ (a - ca)); Rr = U @ np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))]) @ Vt
    shift = np.linalg.norm((b - cb) @ Rr - (a - ca), axis=1)
    print(f"  cameras moved {np.median(shift) * 1000:.0f} mm on average (max {shift.max() * 1000:.0f} mm), "
          f"{time.time() - t1:.0f} s", flush=True)
    return M2

if args.refine:
    M_all = refine_poses(M_all)

print(f"fusing at {voxel * 1000:.0f} mm voxels, truncation {trunc * 100:.1f} cm, "
      f"full weight closer than {args.ref_depth} m ...", flush=True)
t0 = time.time(); no_colour = 0
for i in range(N):
    z_img = clean_depth(D[i], SCALE[i])
    depth_t = o3d.t.geometry.Image(o3c.Tensor(z_img))
    Kd = KD[i].astype(np.float64); intr = o3c.Tensor(Kd)
    w2c = np.linalg.inv(M_all[i]); extr = o3c.Tensor(w2c)

    blocks = vbg.compute_unique_block_coordinates(depth_t, intr, extr, 1.0, args.max_depth, trunc_voxel_multiplier=trunc / voxel)
    vbg.hashmap().activate(blocks)
    buf, _ = vbg.hashmap().find(blocks)
    vcoords, vidx = vbg.voxel_coordinates_and_flattened_indices(buf)
    X = vcoords.numpy().astype(np.float64)
    pc = X @ w2c[:3, :3].T + w2c[:3, 3]           # voxel centres in the camera frame
    zc = pc[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        u = np.round(Kd[0, 0] * pc[:, 0] / zc + Kd[0, 2]).astype(np.int64)
        v = np.round(Kd[1, 1] * pc[:, 1] / zc + Kd[1, 2]).astype(np.int64)
    inview = (zc > 0) & (u >= 0) & (v >= 0) & (u < W) & (v < H)
    sel = np.nonzero(inview)[0]
    dr = z_img[v[sel], u[sel]]
    sdf = dr - zc[sel]
    ok = (dr > 0) & (sdf >= -trunc)
    sel, dr, sdf = sel[ok], dr[ok], sdf[ok]
    sdf = np.minimum(sdf, trunc) / trunc
    # Confidence: full weight up close, falling with 1/depth^2 beyond --ref-depth.
    w_obs = np.minimum(1.0, (args.ref_depth / dr) ** 2).astype(np.float32)

    idx = vidx.numpy()[sel]
    tsdf = vbg.attribute("tsdf").reshape((-1,)); wgt = vbg.attribute("weight").reshape((-1,))
    w_old = wgt[o3c.Tensor(idx)].numpy(); t_old = tsdf[o3c.Tensor(idx)].numpy()
    w_new = w_old + w_obs
    tsdf[o3c.Tensor(idx)] = o3c.Tensor(((t_old * w_old + sdf * w_obs) / w_new).astype(np.float32))
    wgt[o3c.Tensor(idx)] = o3c.Tensor(w_new.astype(np.float32))

    # Colour: every voxel in the band (the mesh blends neighbouring voxels, so all need a colour), projected
    # straight into the colour camera (~4 cm away, with lens distortion): more accurate than colouring depth pixels.
    j = int(np.argmin(np.abs(col_t - T_all[i])))
    if abs(col_t[j] - T_all[i]) <= args.max_dt:
        near = sdf < 0.999  # not the "empty space" voxels far in front
        if near.any():
            img = cv2.cvtColor(cv2.imread(os.path.join(rec, "colour", f"{col_seq[j]:06d}.jpg")), cv2.COLOR_BGR2RGB)
            pr = pc[sel[near]] @ R_rgb_rect.T + t_rgb_rect
            front = pr[:, 2] > 0.05
            uv, _ = cv2.projectPoints(pr[front], np.zeros(3), np.zeros(3), K_rgb, dist_rgb)
            uv = np.round(uv.reshape(-1, 2)).astype(np.int64)
            inimg = (uv[:, 0] >= 0) & (uv[:, 0] < CW) & (uv[:, 1] >= 0) & (uv[:, 1] < CH)
            cidx = idx[near][front][inimg]
            crgb = img[uv[inimg, 1], uv[inimg, 0]].astype(np.float32)
            # Nearer readings (and voxels right on the surface) colour more strongly. Raising the score to a
            # power makes the best view dominate instead of a blurry average of every view.
            cw_obs = ((w_obs[near][front][inimg] * (1.05 - np.abs(sdf[near][front][inimg]))) ** args.colour_sharpness).astype(np.float32)
            col = vbg.attribute("color").reshape((-1, 3)); cwt = vbg.attribute("cweight").reshape((-1,))
            ct = o3c.Tensor(cidx)
            cw_old = cwt[ct].numpy(); c_old = col[ct].numpy()
            cw_new = cw_old + cw_obs
            col[ct] = o3c.Tensor(((c_old * cw_old[:, None] + crgb * cw_obs[:, None]) / cw_new[:, None]).astype(np.float32))
            cwt[ct] = o3c.Tensor(cw_new.astype(np.float32))
    else:
        no_colour += 1
    if (i + 1) % 50 == 0 or i == N - 1:
        el = time.time() - t0
        print(f"  {i + 1}/{N} key frames, {vbg.hashmap().size():,} blocks, {el:.0f} s "
              f"(~{el / (i + 1) * (N - i - 1):.0f} s left)", flush=True)
if no_colour: print(f"  {no_colour} key frames had no colour frame within {args.max_dt} s (geometry only)")

# ------------------------------------------------------------------ extract
def write_points_ply(path, P, C):
    v = np.empty(len(P), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("red", "u1"), ("green", "u1"), ("blue", "u1")])
    v["x"], v["y"], v["z"] = P[:, 0], P[:, 1], P[:, 2]; v["red"], v["green"], v["blue"] = C[:, 0], C[:, 1], C[:, 2]
    with open(path, "wb") as f:
        f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {len(v)}\n"
                 "property float x\nproperty float y\nproperty float z\n"
                 "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n").encode())
        f.write(v.tobytes())

def colour_255(c):
    c = np.asarray(c, np.float64)
    if c.size and c.max() <= 1.0 + 1e-6: c = c * 255.0  # Open3D may hand colours back as 0..1
    return np.clip(np.round(c), 0, 255).astype(np.uint8)

cams = sorted(({"time": float(t), "cam_to_world": M.tolist()} for M, t in zip(M_all, T_all)), key=lambda c: c["time"])
def write_cams(ply):
    json.dump({"camera_axes": "x right, y down, z forward", "key_frames": cams},
              open(os.path.splitext(ply)[0] + "_cameras.json", "w"))

print("extracting surface ...", flush=True)
pcd = vbg.extract_point_cloud(weight_threshold=args.min_weight)
P = pcd.point.positions.numpy(); C = colour_255(pcd.point.colors.numpy())
seen = (C.astype(np.int32).sum(1) > 0) | args.keep_uncoloured  # surface the colour camera never saw comes out black: drop it
P, C = P[seen], C[seen]
pts_path = os.path.join(out_dir, "fused_points.ply")
write_points_ply(pts_path, P, C); write_cams(pts_path)
print(f"wrote {len(P):,} points to {pts_path}", flush=True)

if not args.no_mesh:
    mesh = vbg.extract_triangle_mesh(weight_threshold=args.min_weight).to_legacy()
    vc = colour_255(np.asarray(mesh.vertex_colors))
    mesh.vertex_colors = o3d.utility.Vector3dVector(vc / 255.0)
    if args.keep_uncoloured:
        vc[vc.astype(np.int32).sum(1) == 0] = 128
        mesh.vertex_colors = o3d.utility.Vector3dVector(vc / 255.0)
    else:
        mesh.remove_vertices_by_mask(vc.astype(np.int32).sum(1) == 0)  # never seen in colour
    mesh.remove_unreferenced_vertices()
    if args.smooth > 0:
        mesh = mesh.filter_smooth_taubin(number_of_iterations=args.smooth)
    mesh_path = os.path.join(out_dir, "fused_mesh.ply")
    o3d.io.write_triangle_mesh(mesh_path, mesh, write_ascii=False, compressed=False, write_vertex_normals=False)
    write_cams(mesh_path)
    print(f"wrote {len(mesh.triangles):,} triangles ({len(mesh.vertices):,} vertices) to {mesh_path}", flush=True)
print(f"done in {time.time() - t0:.0f} s", flush=True)
