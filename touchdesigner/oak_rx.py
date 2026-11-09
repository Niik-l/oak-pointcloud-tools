# TouchDesigner side of oak_to_td.py: receives colour + depth on 127.0.0.1:7010 in a background thread
# and gives the Script TOPs numpy arrays. Loaded into the 'oak_rx' Text DAT by build_oak_person.py.
import socket, struct, sys, threading, time, types
import numpy as np

HOST, PORT = '127.0.0.1', 7010
HDR = struct.Struct('<4sIIffffd')

# Keep one receiver per TouchDesigner session, even if this DAT is reloaded.
S = sys.modules.get('_oak_rx_state')
if S is None:
    S = types.ModuleType('_oak_rx_state')
    S.frame, S.n, S.status, S.thread = None, 0, 'starting', None
    sys.modules['_oak_rx_state'] = S


def _recvn(s, n):
    buf = bytearray(n); view = memoryview(buf); got = 0
    while got < n:
        k = s.recv_into(view[got:], n - got)
        if not k:
            raise ConnectionError('sender closed')
        got += k
    return buf


def _loop():
    while True:
        try:
            s = socket.create_connection((HOST, PORT), timeout=2)
            s.settimeout(5)
            S.status = 'connected'
            while True:
                magic, w, h, fx, fy, cx, cy, ts = HDR.unpack(_recvn(s, HDR.size))
                if magic != b'OAK1':
                    raise ValueError('bad header')
                d = np.frombuffer(_recvn(s, w * h * 2), np.uint16).reshape(h, w)
                c = np.frombuffer(_recvn(s, w * h * 3), np.uint8).reshape(h, w, 3)
                S.frame = (w, h, fx, fy, cx, cy, d, c)
                S.n += 1
        except Exception as e:
            S.status = 'waiting for oak_to_td.py (%s)' % e.__class__.__name__
            time.sleep(1)


def ensure():
    if S.thread is None or not S.thread.is_alive():
        S.thread = threading.Thread(target=_loop, daemon=True)
        S.thread.start()


_cache = {'n': -1, 'pts': None, 'rgb': None, 'grid': None}


def _update():
    if S.frame is None or _cache['n'] == S.n:
        return
    w, h, fx, fy, cx, cy, d, c = S.frame
    if _cache['grid'] is None or _cache['grid'][0].shape != (h, w):
        _cache['grid'] = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    u, v = _cache['grid']
    z = d.astype(np.float32) / 1000.0
    pts = np.empty((h, w, 4), np.float32)
    pts[..., 0] = (u - cx) * z / fx      # X right
    pts[..., 1] = -(v - cy) * z / fy     # Y up
    pts[..., 2] = -z                     # Z toward the viewer (person is in front of a camera at 0,0,0)
    pts[..., 3] = (d > 0)
    rgb = np.empty((h, w, 4), np.uint8)
    rgb[..., :3] = c; rgb[..., 3] = 255
    # TouchDesigner images start at the bottom row
    _cache['pts'], _cache['rgb'], _cache['n'] = np.ascontiguousarray(pts[::-1]), np.ascontiguousarray(rgb[::-1]), S.n


def points():
    _update(); return _cache['pts']


def colour():
    _update(); return _cache['rgb']


def status():
    return '%s, %d frames received' % (S.status, S.n)
