# OAK camera → TouchDesigner live point cloud

Built and tested 2026-11-08 with an OAK-D Pro PoE (autofocus) and TouchDesigner 2025.32460.

## Setup (once)

Install Python 3.12 and the camera library (DepthAI v3):
```
pip install depthai==3.11.0 numpy
```

## Start it

1. Close OAK Viewer. Start the camera sender. It runs the camera and streams to TouchDesigner on 127.0.0.1:7010 at about 28 fps:
   ```
   python oak_to_td.py <camera IP or MX ID>
   ```
   It prints `streaming 640x400 ...` and then `TouchDesigner connected`. Stop it with Ctrl+C.
2. In TouchDesigner, open Dialogs > Textport and run one or both builders. Each one deletes and rebuilds its own component, so re-running is safe:
   ```
   OAK_TD_DIR = r'C:/path/to/touchdesigner'   # the folder holding these scripts
   exec(open(OAK_TD_DIR + '/build_oak_pointcloud.py').read())
   exec(open(OAK_TD_DIR + '/build_oak_person.py').read())
   ```
   Expect `oak_rx: connected, N frames received`, `shader clip : compiled OK` and `shader colour : compiled OK`.
3. Save the project (File > Save). When you reopen it, start the sender first. The receiver reconnects by itself.

## Files

| File | What it does |
|---|---|
| `oak_to_td.py` | Runs the camera with DepthAI v3 in `pointcloud_viewer_env`. Colour and depth are 640×400 and aligned. Focus is locked to the EEPROM lens position, with 60 Hz anti-banding, IR dots at 0.7 and host smoothing. Each message is a header (`<4sIIffffd`: b'OAK1', w, h, fx, fy, cx, cy, time), then uint16 depth in mm, then uint8 RGB. |
| `oak_rx.py` | The TouchDesigner side, loaded into the `oak_rx` DAT. A background thread receives frames. It gives float32 XYZ+valid (X right, Y up, Z toward the viewer, camera at the origin) and RGBA, both flipped for TouchDesigner's bottom-up images. |
| `build_oak_pointcloud.py` | Builds `/project1/oak_pointcloud`, the full-featured scene cloud described below. |
| `build_oak_person.py` | Builds `/project1/oak_person`, the simpler depth-keyed person version (Look page: Near, Far, Style, Tint, Point size). |
| `oak_person_callbacks.py`, `test_pipeline_v2.py` | A DepthAI v2 pipeline for TouchDesigner's own OAK Device CHOP. It isn't used, because that CHOP can't see PoE cameras here (see below). |
| `build_log*.txt`, `td_params*.txt` | Written by the builders: anything that failed, and the real TouchDesigner parameter names. |

## oak_pointcloud network

`oak_rx` → Script TOPs `rgb` and `points` (one pixel = one point; re-cooked every frame by `every_frame`) → GLSL `clip` (crop, scan lines, dropout, jitter; alpha = keep) → GLSL `colour` (style, ramp, relighting) → `geo` instances one shape per point (position from `clip`, colour from `colour`) → `render` (with the light markers) → `ghost_max`/`ghost_feedback`/`ghost_fade` (trails) → `bloom_*` → `OUT`. The `view` container shows OUT and handles the mouse (`view_mouse`).

### Viewing

- `op('/project1/oak_pointcloud/view').openViewer()` opens the interactive view:
  - **left-drag** tumbles;
  - **Shift + left-drag** pans (moves the pivot);
  - **Ctrl + left-drag** dollies.
  - TouchDesigner viewers keep the middle and right buttons for themselves, so those aren't used.
- `OUT` is the clean output for recording, for example with a Movie File Out TOP.
- `op('/project1/oak_pointcloud/geo').openViewer()` opens TouchDesigner's own 3D viewer.
- If a TOP viewer shows a grey diagonal streak with a grid, it's in "View as Points" mode. Right-click the viewer and turn that off.

### Control pages (on `oak_pointcloud`)

| Page | Controls |
|---|---|
| Crop | Near, Far, left/right limit X, bottom/top limit Y (metres from the camera) |
| Points | Shape (square, circle, soft dot, cube, sphere), Point size, Glow (additive), Brightness |
| Colour | Real colour, ramp by depth, ramp by height, single tint, tint × brightness (scanner look). Edit the ramp in `colour_ramp` / `ramp_keys`. |
| Look | **House of Cards preset**, Reset to plain, scan line spacing, random dropout, depth jitter, bloom amount and size, ghost trail |
| Lights | Relight amount, Ambient, Shine, Surface smoothing (px), show markers, two point lights (position, colour, intensity) |
| Camera | Reset view, pivot X/Y/distance, camera distance, orbit, tilt, auto spin, field of view |

- **House of Cards preset** (after Radiohead's video): cyan tint × brightness, soft additive dots, every 3rd row, 25% flicker dropout, slight jitter, bloom, ghost 0.5, depth 0.3–1.6 m. It works best side-on at 0.6–1 m in a dim room. The IR dots keep the depth working in the dark.
- **Relighting** works out a surface direction per point from neighbouring points 'Surface smoothing' px away, then applies two point lights (diffuse + Blinn shine + falloff). Raise the smoothing if it looks speckly, because the depth noise is about ±5 mm. With depth jitter on, the lighting shimmers too.

## Problems solved along the way

- **TouchDesigner's OAK Device CHOP doesn't work with PoE here.** Its built-in depthai 2.30 finds nothing inside TouchDesigner, even after a restart, and connecting by IP fails with "Cannot find any device with given deviceInfo". The same library run as `C:\Program Files\Derivative\TouchDesigner\bin\python.exe` finds and streams the camera fine. The firewall allows TouchDesigner. That's why the sender approach is used.
- **OP-reference parameters on COMPs** (`instanceop`, `material`, Container `top`) resolve from the COMP's own network. Give the sibling's name ('key'), not '../key'.
- **A new GLSL TOP only offers one more input socket at a time.** Connecting to `inputConnectors[3]` failed, and connecting to the OP didn't add a 4th input. A shader that reads a missing input fails to compile, and TouchDesigner then shows a **red/blue checkerboard**. The colour shader is kept to 3 inputs. The builder now prints `shader ... compiled OK` or the error.
- **Panel mouse values:** use `u`/`v` while a button is held (`rollu`/`rollv` don't update during a drag). Take the drag start from the first movement after the press, or the view jumps. Panel Execute needs `panelvalue = '*'`.
- **Parameter names found:** the Switch SOP's input parameter isn't `index`. The builder tries `index`, `input`, `switch` and `select`, and logs the real names if none fit. The Circle TOP background alpha is `bgalpha`. The Constant MAT blend options are `zero, dcol, omdcol, sa, omsa, da, omda, sas, one, ...`.

## Ideas not done yet

- Record OUT with a Movie File Out TOP, or save .ply frames with `tools\live_person_cloud.py --save`.
- Audio-reactive control, for example an Audio Device In CHOP driving point size, dropout or bloom.
- A second camera with the sync adapter for more coverage of a person.
