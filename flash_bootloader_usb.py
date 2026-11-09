import sys, time
import depthai as dai

mx = sys.argv[1]
end = time.time() + 20; f = []
while time.time() < end and not f:
    f = [d for d in dai.Device.getAllAvailableDevices() if d.getDeviceId() == mx]
    if not f: time.sleep(2)
assert len(f) == 1, f"expected camera {mx} once, found {f}"
assert f[0].state == dai.XLinkDeviceState.X_LINK_UNBOOTED and f[0].protocol == dai.XLinkProtocol.X_LINK_USB_VSC, "camera is not in USB recovery"
print("embedded bootloader to flash:", dai.DeviceBootloader.getEmbeddedBootloaderVersion())

last = [-1]
def progress(p):
    pct = int(p * 100)
    if pct // 10 != last[0] // 10:
        print(f"progress {pct}%", flush=True); last[0] = pct

with dai.DeviceBootloader(f[0], True) as bl:
    print("running (over USB):", bl.getVersion(), bl.getType())
    t = time.time()
    ok, msg = bl.flashBootloader(memory=dai.DeviceBootloader.Memory.FLASH, type=dai.DeviceBootloader.Type.NETWORK, progressCallback=progress)
    print("flash result:", ok, repr(msg), f"in {time.time() - t:.1f}s", flush=True)
