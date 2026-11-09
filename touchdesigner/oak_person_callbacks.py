# Callbacks DAT for the OAK Device CHOP (TouchDesigner 2025, built-in depthai 2.30 = DepthAI v2 API).
# Same camera settings as tools\live_person_cloud.py: colour + depth aligned to colour, focus locked,
# 60 Hz anti-banding, IR dot projector on. Streams: "rgb" (colour) and "depth" (mm, aligned to rgb).
# The OAK Select TOP with Output Format = Point Cloud turns "depth" into XYZ points.
#
# me - this DAT, oakDeviceOp - the OAK Device CHOP

import depthai as dai

W, H = 640, 360        # colour 1920x1080 scaled 1/3; depth is aligned to it at the same size
FPS = 30
LENS = 128             # the test camera's calibrated lens position (read from its EEPROM). Other AF cameras differ.
IR_DOTS = 0.7          # IR dot projector, 0..1 (helps depth on plain surfaces / clothing)


def onInitialize(oakDeviceOp, callCount):
    return 0


def onInitializeFail(oakDeviceOp):
    print('OAK initialize failed on', oakDeviceOp.path, '- see the OAK Device CHOP errors (middle-click it)')
    return


def onReady(oakDeviceOp):
    device = oakDeviceOp.lockDevice()
    if device:
        try:
            device.setIrLaserDotProjectorIntensity(IR_DOTS)
        finally:
            oakDeviceOp.unlockDevice()
    return


def onStart(oakDeviceOp):
    return


def whileRunning(oakDeviceOp):
    return


def onDone(oakDeviceOp):
    return


def createPipeline(oakDeviceOp):
    return build_pipeline()


def build_pipeline():
    p = dai.Pipeline()

    rgb = p.create(dai.node.ColorCamera)
    rgb.setBoardSocket(dai.CameraBoardSocket.CAM_A)
    rgb.setResolution(dai.ColorCameraProperties.SensorResolution.THE_1080_P)
    rgb.setIspScale(1, 3)
    rgb.setPreviewSize(W, H)
    rgb.setInterleaved(False)
    rgb.setColorOrder(dai.ColorCameraProperties.ColorOrder.BGR)
    rgb.setFps(FPS)
    rgb.initialControl.setManualFocus(LENS)
    rgb.initialControl.setAntiBandingMode(dai.CameraControl.AntiBandingMode.MAINS_60_HZ)

    left = p.create(dai.node.MonoCamera)
    left.setBoardSocket(dai.CameraBoardSocket.CAM_B)
    right = p.create(dai.node.MonoCamera)
    right.setBoardSocket(dai.CameraBoardSocket.CAM_C)
    for m in (left, right):
        m.setResolution(dai.MonoCameraProperties.SensorResolution.THE_400_P)
        m.setFps(FPS)

    st = p.create(dai.node.StereoDepth)
    st.setDefaultProfilePreset(dai.node.StereoDepth.PresetMode.DEFAULT)
    st.setLeftRightCheck(True)
    st.setSubpixel(True)
    st.setDepthAlign(dai.CameraBoardSocket.CAM_A)
    st.setOutputSize(W, H)
    left.out.link(st.left)
    right.out.link(st.right)

    xr = p.create(dai.node.XLinkOut)
    xr.setStreamName("rgb")
    rgb.preview.link(xr.input)
    xd = p.create(dai.node.XLinkOut)
    xd.setStreamName("depth")
    st.depth.link(xd.input)
    return p
