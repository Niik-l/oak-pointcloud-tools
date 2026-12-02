#!/bin/bash
# OAK camera -> TouchDesigner point cloud demo, for macOS.
# Double-click this file (the first time: right-click -> Open -> Open), or in Terminal:
#   bash start_demo_mac.command [camera IP or MX ID]
# It sets up Python the first time, finds the camera, opens TouchDesigner, copies the builder
# command to the clipboard, then runs the camera sender in this window (Ctrl+C or close the window to stop).

cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
VPY="$HERE/.venv/bin/python"
CAMERA="$1"

fail() { echo; echo "ERROR: $1"; echo; read -r -p "Press Enter to close."; exit 1; }

# 1. Python environment (first run only)
if [ ! -x "$VPY" ]; then
    echo "First run: setting up Python (a few minutes) ..."
    PY=""
    for c in python3.12 python3.13 python3.11 python3.10 python3; do
        p="$(command -v "$c" 2>/dev/null)" || continue
        if "$p" -c 'import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null; then PY="$p"; break; fi
    done
    if [ -n "$PY" ]; then
        echo "Using $PY"
        "$PY" -m venv "$HERE/.venv" || fail "Could not create the Python environment."
    else
        # No suitable Python: use uv (a small tool from astral.sh) to fetch Python 3.12 just for this folder.
        UV="$(command -v uv 2>/dev/null)"
        if [ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ]; then UV="$HOME/.local/bin/uv"; fi
        if [ -z "$UV" ]; then
            echo "Python 3.10-3.13 not found. Installing uv to fetch Python 3.12 ..."
            curl -LsSf https://astral.sh/uv/install.sh | sh || fail "Could not install uv. Install Python 3.12 from python.org and run this again."
            UV="$HOME/.local/bin/uv"
        fi
        "$UV" venv --python 3.12 --seed "$HERE/.venv" || fail "Could not create the Python environment."
    fi
    "$VPY" -m pip install --upgrade pip --quiet
    "$VPY" -m pip install -r "$HERE/requirements.txt" || { rm -rf "$HERE/.venv"; fail "Installing the camera library failed. Check the internet connection and try again."; }
    "$VPY" -c "import depthai, numpy; print('depthai', depthai.__version__, '- ready')" || fail "The camera library doesn't load."
fi

if pgrep -if "OAK Viewer" >/dev/null 2>&1; then
    echo "OAK Viewer is open. Quit it first (Cmd+Q): only one program can use the camera."
    read -r -p "Press Enter once it is closed. "
fi

# 2. Find the camera
if [ -z "$CAMERA" ]; then
    echo "Looking for OAK cameras on the network (up to 30 s) ..."
    echo "(If macOS asks to let Terminal or Python find devices on your local network, click Allow.)"
    LINES="$("$VPY" - <<'EOF'
import time, depthai as dai
end = time.time() + 30; found = []
while time.time() < end and not found:
    found = dai.Device.getAllAvailableDevices()
    if not found: time.sleep(1)
for d in found: print(d.getDeviceId(), d.name)
EOF
)"
    LINES="$(echo "$LINES" | sed '/^[[:space:]]*$/d')"
    N="$(echo -n "$LINES" | grep -c '^')"
    if [ "$N" -eq 0 ]; then
        fail "No camera found.
- Is the injector powered, with the camera plugged in? Give it a minute after power-on.
- Quit OAK Viewer, and check System Settings > Privacy & Security > Local Network allows Terminal.
- You can also give the camera IP:  bash start_demo_mac.command 169.254.1.222"
    elif [ "$N" -eq 1 ]; then
        CAMERA="$(echo "$LINES" | awk '{print $1}')"
    else
        echo "Several cameras found:"; echo "$LINES" | nl -w3 -s') '
        read -r -p "Which one? (number) " PICK
        CAMERA="$(echo "$LINES" | sed -n "${PICK}p" | awk '{print $1}')"
    fi
fi
echo "Camera: $CAMERA"

# 3. Open TouchDesigner
TOE="$HERE/oak_pointcloud.toe"
if [ -f "$TOE" ]; then
    echo "Opening oak_pointcloud.toe (it connects to the camera by itself) ..."
    open "$TOE"
else
    CMD="OAK_TD_DIR = r'$HERE'; exec(open(OAK_TD_DIR + '/build_oak_pointcloud.py').read()); op('/project1/oak_pointcloud/view').openViewer()"
    printf '%s' "$CMD" | pbcopy
    open -a TouchDesigner 2>/dev/null || echo "TouchDesigner wasn't found in Applications. Open it yourself."
    echo
    echo "When TouchDesigner has opened:"
    echo "  1. Open the Textport: Option+T  (or menu Dialogs > Textport and DATs)."
    echo "  2. Click in it, press Cmd+V, then Return. (The command is already copied.)"
    echo "  3. The point cloud window opens. Save with Cmd+S as oak_pointcloud.toe in this folder,"
    echo "     and next time it opens directly."
    echo
    echo "Command (if pasting doesn't work):"
    echo "  $CMD"
fi

# 4. Run the sender here
echo
echo "Starting the camera sender. Leave this window open; Ctrl+C here stops it."
"$VPY" "$HERE/oak_to_td.py" "$CAMERA"
echo; read -r -p "Sender stopped. Press Enter to close."
