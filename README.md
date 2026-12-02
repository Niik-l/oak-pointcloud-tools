# OAK-D Pro PoE point cloud tools

Python tools for the Luxonis **OAK-D Pro PoE** stereo depth camera: a live point cloud in **TouchDesigner**, live and saved point clouds in **Rerun**, a camera health check, and Spectacular AI room scanning.

Written and tested on Windows 11 with OAK-D Pro PoE (autofocus) cameras, DepthAI v3 and TouchDesigner 2025. Other OAK models with stereo depth should mostly work, but haven't been tested.

## TouchDesigner live point cloud: quick start

TouchDesigner's built-in OAK Device CHOP couldn't find PoE cameras in testing, so a small Python "sender" runs the camera and streams colour + depth into TouchDesigner over localhost.

You need: the camera, its M12-to-RJ45 cable, a PoE switch or injector, and TouchDesigner (the free licence is fine).

1. Install **Python 3.12** from [python.org](https://www.python.org/downloads/). Tick **"Add python.exe to PATH"** in the installer.
2. In the `touchdesigner` folder, double-click **`setup.bat`** (once). It creates a Python environment there and installs the camera library.
3. Plug in the camera, wait a minute, then double-click **`start_demo.bat`**. It:
   - finds the camera (asks you to pick one if there are several),
   - starts the sender in its own window,
   - opens TouchDesigner and copies the builder command to the clipboard.
4. In TouchDesigner, press **Alt+T** (Textport), then **Ctrl+V** and **Enter**. The point cloud view opens.
5. Save the project as `oak_pointcloud.toe` in the `touchdesigner` folder. From then on, `start_demo.bat` opens it directly.

You can also give the camera directly: `start_demo.bat 192.168.1.50` (IP) or `start_demo.bat <MX ID>`.

**On a Mac:** double-click **`start_demo_mac.command`** in the `touchdesigner` folder. The first time, macOS may block it: right-click it, choose **Open**, then **Open** again. It sets up Python by itself (fetching Python 3.12 if needed), finds the camera, opens TouchDesigner and copies the builder command. In TouchDesigner, open the Textport (**Option+T**, or Dialogs > Textport and DATs), press **Cmd+V** and **Return**. Leave the Terminal window open while you use it. If macOS asks to let Terminal find devices on the local network, click **Allow**. (Written for macOS but not yet tested on a Mac.)

The scene has controls for cropping, point shapes, colour ramps, relighting, bloom, ghost trails, an orbit camera and a "House of Cards" preset. See [touchdesigner/README.md](touchdesigner/README.md) for the controls, the network layout and the manual steps.

## Other tools

Install what a tool needs into a Python 3.12 environment: `pip install depthai==3.11.0 numpy` for all of them, plus `rerun-sdk` for the Rerun viewers. The Spectacular AI tools use a separate environment with `spectacularAI` and DepthAI v2 (`depthai==2.33.0.0`).

| Script | What it does |
|---|---|
| `prelist_check.py` | Health check: cameras, calibration and alignment, autofocus sweep, IR dot projector and flood light, IMU, crash dump, optional soak test (`--soak-min 30`). Read-only. |
| `live_pointcloud_rerun.py` | Live coloured point cloud in the Rerun viewer. |
| `live_person_cloud.py` | Live depth-keyed "person" point cloud (near/far key, colour/depth/tint styles), optional `.ply` saving. |
| `capture_pointcloud.py` | Saves colour, left/right, depth and a coloured `.ply` point cloud. |
| `view_ply_maya.py` | Point cloud viewer with **Maya-style navigation** (Alt + mouse buttons, turntable tumble, F to pivot). Ceiling/floor clipping, point size, colour ramps, and for colour scans the camera path with look-through-camera playback. Needs `pyvista`. |
| `view_ply.py`, `view_pointclouds.py` | Open saved `.ply` point clouds in Rerun. |
| `diagnose_breathing.py` | Records per-frame depth statistics to track down a "breathing" point cloud. |
| `imu_gravity.py` | Averages the accelerometer while the camera sits still, to work out the IMU orientation. |
| `sai_live_scan.py` | Live room scan with Spectacular AI: the map builds up in Rerun as you walk. Detects the IMU type and sets its orientation. |
| `sai_record.py`, `sai_record_colour.py` | Record a scan for offline processing (denser than live). The colour version also records the colour camera, JPEG-compressed on the camera so the stereo frame rate isn't affected. Optional start delay with beeps, for recording away from the PC. |
| `sai_fix_recording.py` | Sets the IMU orientation in a recording (`--imu BNO086` or `--imu BMI270`). |
| `sai_colourize.py` | Turns a colour recording into a dense point cloud in **real colour**, plus the camera path. Replaces `sai-cli process` for colour scans. |
| `sai_fuse.py` | Alternative to `sai_colourize.py`: merges the depth frames into one surface (TSDF fusion, like handheld 3D scanners) and writes a coloured point cloud plus a mesh. `--refine` lines up overlapping frames with ICP first. Needs `open3d`. M in the viewer switches between surface and points. |
| `flash_bootloader_usb.py` | Flashes the NETWORK bootloader bundled with your DepthAI version over USB, with the camera in USB recovery mode (on a programming board). Usage: `flash_bootloader_usb.py <MX ID>`. **This writes to the camera's flash.** Read it first and use it at your own risk. |

Each script's usage is at the top of the file. Close OAK Viewer before running any of them, since only one program can use the camera at a time.

## Room scanning in colour (Spectacular AI)

Walk around with the camera, then build a dense coloured point cloud of the room. Spectacular AI is free for non-commercial use only. It needs its own Python environment with DepthAI v2: `pip install spectacularAI depthai==2.33.0.0 opencv-python`. The viewer needs `pip install pyvista` in your main environment.

```
# 1. Record: 30 s to get into position, then 90 s. Three beeps = recording (hold still 3 s, then move slowly), two = done.
python sai_record_colour.py <camera IP> scans\room_1 90 30
# 2. Set the IMU orientation (BMI270 on newer units, BNO086 on older ones)
python sai_fix_recording.py scans\room_1 --imu BMI270
# 3. Build the colour point cloud (a few minutes). --full-depth uses every depth pixel (~12x denser);
#    --cell sets the merge grid in metres, --stride 2 is faster with fewer points.
python sai_colourize.py scans\room_1 scans\room_1_out\colour.ply --full-depth
# 4. View it (V looks through the recording camera, Space plays the walk back)
python view_ply_maya.py scans\room_1_out\colour.ply
```

For grey scans use `sai_record.py`, the same fix step, then `sai-cli process <folder> <folder>_out\cloud.ply`. Create the `_out` folder first, because `sai-cli` fails without it.

**IMU orientation.** Spectacular AI doesn't know this board (NG9097), and two IMU chips are fitted to it, mounted differently. The orientations were measured with `imu_gravity.py` in two still poses (upright, lens-down):

| IMU | Raw axes to camera axes | Matrix in Spectacular AI's IMU axes |
|---|---|---|
| BNO086 (older units) | (-x, +y, -z) | `[[0,-1,0],[-1,0,0],[0,0,-1]]` (SAI remaps this chip's axes) |
| BMI270 (newer units) | (+y, +x, -z) | `[[0,1,0],[1,0,0],[0,0,-1]]` (no remap) |

The live scan reads the IMU type from the camera. If your scan smears or the path jumps around, the orientation is wrong for your unit, so measure it with `imu_gravity.py`.

**Rerun window doesn't open?** Rerun uses ports 9876/9877. If another program is listening there (Blender add-ons often do), the scripts send their data to it and no window appears. Close that program first.

## Licence

MIT. See [LICENSE](LICENSE).
