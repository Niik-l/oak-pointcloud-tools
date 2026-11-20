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

The scene has controls for cropping, point shapes, colour ramps, relighting, bloom, ghost trails, an orbit camera and a "House of Cards" preset. See [touchdesigner/README.md](touchdesigner/README.md) for the controls, the network layout and the manual steps.

## Other tools

Install what a tool needs into a Python 3.12 environment: `pip install depthai==3.11.0 numpy` for all of them, plus `rerun-sdk` for the Rerun viewers. The Spectacular AI tools use a separate environment with `spectacularAI` and DepthAI v2 (`depthai==2.33.0.0`).

| Script | What it does |
|---|---|
| `prelist_check.py` | Health check: cameras, calibration and alignment, autofocus sweep, IR dot projector and flood light, IMU, crash dump, optional soak test (`--soak-min 30`). Read-only. |
| `live_pointcloud_rerun.py` | Live coloured point cloud in the Rerun viewer. |
| `live_person_cloud.py` | Live depth-keyed "person" point cloud (near/far key, colour/depth/tint styles), optional `.ply` saving. |
| `capture_pointcloud.py` | Saves colour, left/right, depth and a coloured `.ply` point cloud. |
| `view_ply.py`, `view_pointclouds.py` | Open saved `.ply` point clouds in Rerun. |
| `diagnose_breathing.py` | Records per-frame depth statistics to track down a "breathing" point cloud. |
| `imu_gravity.py` | Averages the accelerometer while the camera sits still, to work out the IMU orientation. |
| `sai_record.py`, `sai_fix_recording.py`, `sai_live_scan.py` | Spectacular AI recording and live room scanning. The fix script corrects the IMU orientation for the OAK-D Pro PoE board (NG9097), which Spectacular AI doesn't know. |
| `flash_bootloader_usb.py` | Flashes the NETWORK bootloader bundled with your DepthAI version over USB, with the camera in USB recovery mode (on a programming board). Usage: `flash_bootloader_usb.py <MX ID>`. **This writes to the camera's flash.** Read it first and use it at your own risk. |

Each script's usage is at the top of the file. Close OAK Viewer before running any of them, since only one program can use the camera at a time.

## Licence

MIT. See [LICENSE](LICENSE).
