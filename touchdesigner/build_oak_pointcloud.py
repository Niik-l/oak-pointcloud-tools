# Live point cloud of the scene in TouchDesigner, from the oak_to_td.py feed.
# Start the sender first:  python oak_to_td.py <camera IP or MX ID>
# Then in TouchDesigner's Textport:
#   OAK_TD_DIR = r'C:/path/to/touchdesigner'   # the folder holding these scripts
#   exec(open(OAK_TD_DIR + '/build_oak_pointcloud.py').read())
# Builds /project1/oak_pointcloud (replacing it). View: OUT (flat render) or geo (3D, mouse orbit).
#
#   oak_rx (receives frames) -> rgb, points (Script TOPs, one pixel = one point)
#   points -> clip (GLSL: depth + box crop, alpha = keep)
#   rgb + clip + colour_ramp -> colour (GLSL: real colour / ramp by depth / ramp by height / tint)
#   geo: one shape per point (square, circle, soft dot, cube, sphere); position from clip, colour from colour
#   cam orbits 'target'; render -> OUT
# Controls on oak_pointcloud's pages: Crop, Points, Colour, Camera. Edit ramp colours in colour_ramp.

import os
# Folder holding these scripts. Set OAK_TD_DIR in the Textport before exec() (see README);
# otherwise fall back to this file's folder, then the .toe's folder.
try:
    _here = os.path.dirname(os.path.abspath(__file__))
except NameError:
    _here = None
HERE = (globals().get('OAK_TD_DIR') or _here or project.folder).replace(chr(92), '/').rstrip('/')
log = []

def setp(o, name, value, expr=False):
    p = getattr(o.par, name, None)
    if p is None:
        log.append(f'MISSING PARAM {o.path}.{name}'); return
    try:
        if expr: p.expr = value
        else: p.val = value
    except Exception as e:
        log.append(f'FAILED {o.path}.{name} = {value!r}: {e}')

def make(where, optype, name, x, y):
    o = where.create(optype, name); o.nodeX, o.nodeY = x, y; return o

root = op('/project1')
if root.op('oak_pointcloud'):
    root.op('oak_pointcloud').destroy()
base = root.create(baseCOMP, 'oak_pointcloud')
base.nodeY = -300

# ---- controls -------------------------------------------------------------
def fpar(page, name, label, val, lo, hi):
    p = page.appendFloat(name, label=label)[0]; p.val = val; p.normMin, p.normMax = lo, hi

def mpar(page, name, label, names, labels):
    p = page.appendMenu(name, label=label)[0]; p.menuNames = names; p.menuLabels = labels

crop = base.appendCustomPage('Crop')
fpar(crop, 'Near', 'Near (m)', 0.3, 0, 5)
fpar(crop, 'Far', 'Far (m)', 5.0, 0.2, 10)
fpar(crop, 'Xmin', 'Left limit X (m)', -3.0, -5, 0)
fpar(crop, 'Xmax', 'Right limit X (m)', 3.0, 0, 5)
fpar(crop, 'Ymin', 'Bottom limit Y (m)', -2.0, -3, 0)
fpar(crop, 'Ymax', 'Top limit Y (m)', 2.0, 0, 3)

ptp = base.appendCustomPage('Points')
mpar(ptp, 'Shape', 'Shape', ['square', 'circle', 'softdot', 'cube', 'sphere'],
     ['Square', 'Circle', 'Soft dot', 'Cube', 'Sphere'])
fpar(ptp, 'Pointsize', 'Point size (m)', 0.006, 0.0005, 0.03)
ptp.appendToggle('Glow', label='Glow (additive)')[0].val = False
fpar(ptp, 'Brightness', 'Brightness', 1.0, 0, 2)

colp = base.appendCustomPage('Colour')
mpar(colp, 'Style', 'Colour', ['real', 'rampdepth', 'rampheight', 'tint', 'lumtint'],
     ['Real colour', 'Ramp by depth', 'Ramp by height', 'Single tint', 'Tint x brightness (scanner look)'])
tint = colp.appendRGB('Tint', label='Tint')
for p, v in zip(tint, (0.0, 1.0, 0.78)): p.val = v

look = base.appendCustomPage('Look')
look.appendPulse('Houseofcards', label='House of Cards preset')
look.appendPulse('Resetlook', label='Reset to plain')
lp = look.appendInt('Lines', label='Scan line spacing (rows, 1 = off)')[0]; lp.val = 1; lp.normMin, lp.normMax = 1, 12
fpar(look, 'Dropout', 'Random dropout (0-1)', 0.0, 0, 0.9)
fpar(look, 'Jitter', 'Depth jitter (m)', 0.0, 0, 0.03)
fpar(look, 'Bloom', 'Bloom amount', 0.0, 0, 3)
fpar(look, 'Bloomsize', 'Bloom size (px)', 12.0, 1, 60)
fpar(look, 'Ghost', 'Ghost trail (0 off - 0.98 long)', 0.0, 0, 0.98)

lightp = base.appendCustomPage('Lights')
fpar(lightp, 'Relight', 'Relight amount (0 = unlit)', 0.0, 0, 1)
fpar(lightp, 'Ambient', 'Ambient', 0.15, 0, 1)
fpar(lightp, 'Specular', 'Shine (specular)', 0.3, 0, 2)
fpar(lightp, 'Smooth', 'Surface smoothing (px)', 3.0, 1, 8)
lightp.appendToggle('Showlights', label='Show light markers')[0].val = True
for i, (pos, col, inten) in enumerate((((-1.0, 0.8, -0.5), (1.0, 0.85, 0.7), 1.5),
                                       ((1.2, 0.3, -2.0), (0.3, 0.6, 1.0), 1.0)), 1):
    xyz = lightp.appendXYZ(f'L{i}pos', label=f'Light {i} position (m)')
    for p, v in zip(xyz, pos): p.val = v; p.normMin, p.normMax = -4, 4
    rgbp = lightp.appendRGB(f'L{i}col', label=f'Light {i} colour')
    for p, v in zip(rgbp, col): p.val = v
    fpar(lightp, f'L{i}int', f'Light {i} intensity', inten, 0, 5)

camp = base.appendCustomPage('Camera')
camp.appendPulse('Resetview', label='Reset view')
fpar(camp, 'Centre', 'Pivot distance in front of camera (m)', 2.0, 0.2, 6)
fpar(camp, 'Targetx', 'Pivot X (m)', 0.0, -3, 3)
fpar(camp, 'Targety', 'Pivot Y (m)', 0.0, -3, 3)
fpar(camp, 'Distance', 'Camera distance from pivot (m)', 2.0, 0.1, 8)
fpar(camp, 'Orbit', 'Orbit angle (deg)', 0.0, -180, 180)
fpar(camp, 'Pitch', 'Tilt angle (deg)', 0.0, -89, 89)
fpar(camp, 'Spin', 'Auto spin (deg/s)', 0.0, -90, 90)
fpar(camp, 'Fov', 'Field of view (deg)', 60.0, 10, 120)

# ---- feed -----------------------------------------------------------------
rx = make(base, textDAT, 'oak_rx', -600, 200)
rx.text = open(HERE + '/oak_rx.py').read()

def script_top(name, fn, fmt, y):
    cbd = make(base, textDAT, name + '_callbacks', -400, y - 100)
    cbd.text = ('def onSetupParameters(scriptOp):\n    return\n\n'
                'def onPulse(par):\n    return\n\n'
                'def onCook(scriptOp):\n'
                "    rx = op('oak_rx').module\n"
                '    rx.ensure()\n'
                '    a = rx.%s()\n'
                '    if a is not None:\n'
                '        scriptOp.copyNumpyArray(a)\n' % fn)
    t = make(base, scriptTOP, name, -200, y)
    setp(t, 'callbacks', cbd.name); setp(t, 'format', fmt)
    return t

rgb = script_top('rgb', 'colour', 'rgba8fixed', 300)
pts = script_top('points', 'points', 'rgba32float', 100)
ex = make(base, executeDAT, 'every_frame', -600, 0)
ex.text = ("def onFrameStart(frame):\n"
           "    op('rgb').cook(force=True)\n"
           "    op('points').cook(force=True)\n"
           "    return\n")
setp(ex, 'framestart', True); setp(ex, 'active', True)

def uniform(glsl, i, name, x=None, y=None, z=None):
    setp(glsl, f'vec{i}name', name)
    for comp, e in zip('xyz', (x, y, z)):
        if e is not None: setp(glsl, f'vec{i}value{comp}', e, expr=True)

# ---- crop -----------------------------------------------------------------
clip_px = make(base, textDAT, 'clip_pixel', 0, 0)
clip_px.text = '''uniform vec2 uDepth;   // near, far (m)
uniform vec2 uX;       // left, right limits (m)
uniform vec2 uY;       // bottom, top limits (m)
uniform vec4 uLook;    // scan line spacing (rows), dropout 0-1, depth jitter (m), time (s)
out vec4 fragColor;
float hash(vec2 q) { return fract(sin(dot(q, vec2(12.9898, 78.233))) * 43758.5453); }
void main() {
    vec4 p = texture(sTD2DInputs[0], vUV.st);
    float d = -p.z;    // distance in front of the camera
    bool keep = p.a > 0.5 && d >= uDepth.x && d <= uDepth.y
             && p.x >= uX.x && p.x <= uX.y && p.y >= uY.x && p.y <= uY.y;
    float row = floor(vUV.t * uTD2DInfos[0].res.w);
    if (uLook.x > 1.5 && mod(row, floor(uLook.x)) > 0.5) keep = false;       // scan lines
    float frame = floor(uLook.w * 30.0);
    if (hash(vUV.st + frame * 0.137) < uLook.y) keep = false;                // flickering dropout
    vec3 pos = p.xyz;
    pos.z += (hash(vUV.st * 7.3 + frame * 0.311) - 0.5) * 2.0 * uLook.z;     // depth jitter
    fragColor = TDOutputSwizzle(vec4(pos, keep ? 1.0 : 0.0));
}
'''
clip = make(base, glslTOP, 'clip', 0, 100)
pts.outputConnectors[0].connect(clip.inputConnectors[0])
setp(clip, 'pixeldat', clip_px.name); setp(clip, 'format', 'rgba32float')
uniform(clip, 0, 'uDepth', 'parent().par.Near', 'parent().par.Far')
uniform(clip, 1, 'uX', 'parent().par.Xmin', 'parent().par.Xmax')
uniform(clip, 2, 'uY', 'parent().par.Ymin', 'parent().par.Ymax')
setp(clip, 'vec3name', 'uLook')
setp(clip, 'vec3valuex', 'parent().par.Lines', True); setp(clip, 'vec3valuey', 'parent().par.Dropout', True)
setp(clip, 'vec3valuez', 'parent().par.Jitter', True); setp(clip, 'vec3valuew', 'absTime.seconds', True)

# ---- colour ---------------------------------------------------------------
keys = make(base, tableDAT, 'ramp_keys', 0, 650)
keys.clear()
for row in (['pos', 'r', 'g', 'b', 'a'],
            [0.0, 1.0, 0.16, 0.63, 1], [0.5, 0.45, 0.2, 1.0, 1], [1.0, 0.08, 0.86, 1.0, 1]):
    keys.appendRow(row)
ramp = make(base, rampTOP, 'colour_ramp', 0, 500)
setp(ramp, 'dat', keys.name)
setp(ramp, 'type', 'horizontal')
setp(ramp, 'outputresolution', 'custom'); setp(ramp, 'resolutionw', 256); setp(ramp, 'resolutionh', 1)

col_px = make(base, textDAT, 'colour_pixel', 200, 500)
col_px.text = '''uniform vec2 uDepth;    // near, far (m)
uniform vec2 uY;        // bottom, top (m)
uniform vec2 uStyle;    // style (0 real, 1 ramp depth, 2 ramp height, 3 tint, 4 tint x brightness), brightness
uniform vec3 uTint;
uniform vec4 uL1;       // light 1 position xyz (m), intensity
uniform vec3 uL1c;      // light 1 colour
uniform vec4 uL2;
uniform vec3 uL2c;
uniform vec4 uLit;      // relight amount, ambient, specular, normal step (px)
uniform vec3 uCam;      // virtual camera position (for the shine)
out vec4 fragColor;
vec3 P(vec2 uv) { return texture(sTD2DInputs[1], uv).xyz; }   // positions from 'clip'
vec3 shade(vec3 base, vec3 p0, vec3 n, vec3 v, vec4 L, vec3 lc) {
    vec3 l = L.xyz - p0; float dist = max(length(l), 1e-4); l /= dist;
    float diff = max(dot(n, l), 0.0);
    float spec = pow(max(dot(n, normalize(l + v)), 0.0), 32.0) * uLit.z;
    float fall = 1.0 / (1.0 + 0.3 * dist * dist);
    return lc * L.w * fall * (base * diff + spec);
}
void main() {
    vec4 c = texture(sTD2DInputs[0], vUV.st);
    vec4 p = texture(sTD2DInputs[1], vUV.st);
    float td = clamp((-p.z - uDepth.x) / max(uDepth.y - uDepth.x, 1e-6), 0.0, 1.0);
    float th = clamp((p.y - uY.x) / max(uY.y - uY.x, 1e-6), 0.0, 1.0);
    vec3 col = c.rgb;
    if (uStyle.x > 0.5 && uStyle.x < 1.5) col = texture(sTD2DInputs[2], vec2(td, 0.5)).rgb;
    else if (uStyle.x > 1.5 && uStyle.x < 2.5) col = texture(sTD2DInputs[2], vec2(th, 0.5)).rgb;
    else if (uStyle.x > 2.5 && uStyle.x < 3.5) col = uTint;
    else if (uStyle.x > 3.5) col = uTint * (0.25 + 1.5 * dot(c.rgb, vec3(0.299, 0.587, 0.114)));
    if (uLit.x > 0.001) {
        // surface direction from neighbouring points
        vec2 px = uTD2DInfos[1].res.xy * uLit.w;
        vec3 p0 = P(vUV.st);
        vec3 dx = P(vUV.st + vec2(px.x, 0.0)) - P(vUV.st - vec2(px.x, 0.0));
        vec3 dy = P(vUV.st + vec2(0.0, px.y)) - P(vUV.st - vec2(0.0, px.y));
        vec3 n = cross(dx, dy);
        n = length(n) > 1e-10 ? normalize(n) : vec3(0.0, 0.0, 1.0);
        if (dot(n, -p0) < 0.0) n = -n;          // face the real camera
        vec3 v = normalize(uCam - p0);
        vec3 lit = col * uLit.y + shade(col, p0, n, v, uL1, uL1c) + shade(col, p0, n, v, uL2, uL2c);
        col = mix(col, lit, uLit.x);
    }
    fragColor = TDOutputSwizzle(vec4(col * uStyle.y, 1.0));
}
'''
colour = make(base, glslTOP, 'colour', 200, 300)
rgb.outputConnectors[0].connect(colour.inputConnectors[0])
clip.outputConnectors[0].connect(colour.inputConnectors[1])
ramp.outputConnectors[0].connect(colour.inputConnectors[2])
if len(colour.inputs) != 3: log.append(f'colour has {len(colour.inputs)} inputs, expected 3')
try:
    colour.seq.vec.numBlocks = max(colour.seq.vec.numBlocks, 10)
except Exception as e:
    log.append(f'colour uniform slots: {e}')
setp(colour, 'pixeldat', col_px.name)
setp(colour, 'outputresolution', 'input')
setp(colour, 'format', 'rgba16float')
uniform(colour, 0, 'uDepth', 'parent().par.Near', 'parent().par.Far')
uniform(colour, 1, 'uY', 'parent().par.Ymin', 'parent().par.Ymax')
uniform(colour, 2, 'uStyle', 'parent().par.Style.menuIndex', 'parent().par.Brightness')
uniform(colour, 3, 'uTint', 'parent().par.Tintr', 'parent().par.Tintg', 'parent().par.Tintb')
for i, slot in ((1, 4), (2, 6)):
    uniform(colour, slot, f'uL{i}', f'parent().par.L{i}posx', f'parent().par.L{i}posy', f'parent().par.L{i}posz')
    setp(colour, f'vec{slot}valuew', f'parent().par.L{i}int', True)
    uniform(colour, slot + 1, f'uL{i}c', f'parent().par.L{i}colr', f'parent().par.L{i}colg', f'parent().par.L{i}colb')
uniform(colour, 8, 'uLit', 'parent().par.Relight', 'parent().par.Ambient', 'parent().par.Specular')
setp(colour, 'vec8valuew', 'parent().par.Smooth', True)
uniform(colour, 9, 'uCam', "op('cam').par.tx", "op('cam').par.ty", "op('cam').par.tz")

# ---- point shapes ---------------------------------------------------------
dot = make(base, circleTOP, 'softdot', 200, -150)
setp(dot, 'outputresolution', 'custom'); setp(dot, 'resolutionw', 64); setp(dot, 'resolutionh', 64)
setp(dot, 'radiusx', 0.45); setp(dot, 'radiusy', 0.45); setp(dot, 'softness', 0.45)
setp(dot, 'bgalpha', 0)

geo = make(base, geometryCOMP, 'geo', 400, 100)
for c in list(geo.children): c.destroy()
S = 'parent(2).par.Pointsize'
shapes = []
r = geo.create(rectangleSOP, 'square'); setp(r, 'sizex', S, True); setp(r, 'sizey', S, True); shapes.append(r)
c = geo.create(circleSOP, 'circle'); setp(c, 'type', 'poly'); setp(c, 'divs', 12)
setp(c, 'radx', S + ' / 2', True); setp(c, 'rady', S + ' / 2', True); shapes.append(c)
b = geo.create(boxSOP, 'cube'); setp(b, 'sizex', S, True); setp(b, 'sizey', S, True); setp(b, 'sizez', S, True); shapes.append(b)
s = geo.create(sphereSOP, 'sphere'); setp(s, 'type', 'polygon'); setp(s, 'rows', 6); setp(s, 'cols', 8)
setp(s, 'radx', S + ' / 2', True); setp(s, 'rady', S + ' / 2', True); setp(s, 'radz', S + ' / 2', True); shapes.append(s)
sw = geo.create(switchSOP, 'shape')
for i, sop in enumerate(shapes):
    sop.nodeX, sop.nodeY = i * 150, 200
    sop.outputConnectors[0].connect(sw.inputConnectors[i])
# menu: square, circle, soft dot (= textured square), cube, sphere -> switch inputs 0,1,0,2,3
sw_par = next((n for n in ('index', 'input', 'switch', 'select') if hasattr(sw.par, n)), None)
if sw_par is None:
    log.append('switch SOP params: ' + ', '.join(p.name for p in sw.pars() if p.page and p.page.name != 'Common'))
else:
    setp(sw, sw_par, '[0, 1, 0, 2, 3][parent(2).par.Shape.menuIndex]', True)
sw.render = sw.display = True

mat = make(base, constantMAT, 'mat', 400, -50)
setp(mat, 'colormap', "'softdot' if parent().par.Shape == 'softdot' else ''", True)
setp(mat, 'blending', "parent().par.Glow or parent().par.Shape == 'softdot'", True)
setp(mat, 'srcblend', 'sa')
setp(mat, 'destblend', "'one' if parent().par.Glow else 'omsa'", True)
setp(mat, 'depthtest', "not (parent().par.Glow or parent().par.Shape == 'softdot')", True)
for n in ('srcblend', 'destblend'):
    p = getattr(mat.par, n, None)
    if p is not None: log.append(f'{n} options: {list(p.menuNames)}')

setp(geo, 'material', mat.name)
setp(geo, 'instancing', True)
setp(geo, 'instanceop', clip.name)
setp(geo, 'instancetx', 'r'); setp(geo, 'instancety', 'g'); setp(geo, 'instancetz', 'b')
setp(geo, 'instancesx', 'a'); setp(geo, 'instancesy', 'a'); setp(geo, 'instancesz', 'a')
setp(geo, 'instancecolorop', colour.name)
setp(geo, 'instancer', 'r'); setp(geo, 'instanceg', 'g'); setp(geo, 'instanceb', 'b')
for n in ('instanceop', 'instancecolorop'):
    if getattr(geo.par, n).eval() is None: log.append(f'{n} did not resolve')

# ---- orbiting camera ------------------------------------------------------
target = make(base, nullCOMP, 'target', 400, -200)
setp(target, 'tx', 'parent().par.Targetx', expr=True)
setp(target, 'ty', 'parent().par.Targety', expr=True)
setp(target, 'tz', '-parent().par.Centre', expr=True)
cam = make(base, cameraCOMP, 'cam', 600, -200)
YAW = "math.radians(parent().par.Orbit + absTime.seconds * parent().par.Spin)"
PIT = "math.radians(max(-89, min(89, parent().par.Pitch)))"
setp(cam, 'tx', f"parent().par.Targetx + parent().par.Distance * math.sin({YAW}) * math.cos({PIT})", expr=True)
setp(cam, 'ty', f"parent().par.Targety + parent().par.Distance * math.sin({PIT})", expr=True)
setp(cam, 'tz', f"-parent().par.Centre + parent().par.Distance * math.cos({YAW}) * math.cos({PIT})", expr=True)
setp(cam, 'lookat', target.name)
setp(cam, 'fov', 'parent().par.Fov', expr=True)
setp(cam, 'near', 0.01)

render = make(base, renderTOP, 'render', 600, 100)
setp(render, 'camera', cam.name); setp(render, 'geometry', geo.name)
setp(render, 'outputresolution', 'custom'); setp(render, 'resolutionw', 1920); setp(render, 'resolutionh', 1080)
setp(render, 'bgcolorr', 0); setp(render, 'bgcolorg', 0); setp(render, 'bgcolorb', 0); setp(render, 'bgcolora', 1)
# ---- light markers (small glowing spheres where the lights are) ----------
markers = []
for i in (1, 2):
    lg = make(base, geometryCOMP, f'light{i}', 400 + 200 * i, -400)
    for c in list(lg.children): c.destroy()
    sp = lg.create(sphereSOP, 'ball'); setp(sp, 'radx', 0.03); setp(sp, 'rady', 0.03); setp(sp, 'radz', 0.03)
    sp.render = sp.display = True
    lm = make(base, constantMAT, f'light{i}_mat', 400 + 200 * i, -550)
    for ch in 'rgb':
        setp(lm, f'color{ch}', f'parent().par.L{i}col{ch}', True)
    setp(lg, 'material', lm.name)
    for ax in 'xyz':
        setp(lg, f't{ax}', f'parent().par.L{i}pos{ax}', True)
    setp(lg, 'render', 'parent().par.Showlights', True)
    markers.append(lg.name)
setp(render, 'geometry', ' '.join([geo.name] + markers))

# ---- ghost trails: keep the brighter of (new frame, faded previous result) --
ghost = make(base, compositeTOP, 'ghost_max', 800, 250)
fb = make(base, feedbackTOP, 'ghost_feedback', 600, 400)
render.outputConnectors[0].connect(fb.inputConnectors[0])
setp(fb, 'top', ghost.name)
fade = make(base, levelTOP, 'ghost_fade', 800, 400)
fb.outputConnectors[0].connect(fade.inputConnectors[0])
setp(fade, 'brightness1', 'parent().par.Ghost', True)
render.outputConnectors[0].connect(ghost.inputConnectors[0])
fade.outputConnectors[0].connect(ghost.inputConnectors[1])
setp(ghost, 'operand', 'maximum')

# ---- bloom: image + (blurred image x amount) ------------------------------
blur = make(base, blurTOP, 'bloom_blur', 1000, 0)
ghost.outputConnectors[0].connect(blur.inputConnectors[0])
setp(blur, 'size', 'parent().par.Bloomsize', True)
bl = make(base, levelTOP, 'bloom_level', 1200, 0)
blur.outputConnectors[0].connect(bl.inputConnectors[0])
setp(bl, 'brightness1', 'parent().par.Bloom', True)
comp = make(base, compositeTOP, 'bloom_add', 1400, 100)
ghost.outputConnectors[0].connect(comp.inputConnectors[0])
bl.outputConnectors[0].connect(comp.inputConnectors[1])
setp(comp, 'operand', 'add')
out = make(base, nullTOP, 'OUT', 1600, 100)
comp.outputConnectors[0].connect(out.inputConnectors[0])

# ---- presets --------------------------------------------------------------
pe = make(base, parameterexecuteDAT, 'presets', -600, -200)
pe.text = '''HOUSE_OF_CARDS = dict(Shape='softdot', Pointsize=0.0045, Glow=True, Brightness=1.0, Style='lumtint',
                      Tintr=0.35, Tintg=0.85, Tintb=1.0, Lines=3, Dropout=0.25, Jitter=0.004,
                      Bloom=1.2, Bloomsize=10, Near=0.3, Far=1.6, Ghost=0.5, Relight=0.0)
PLAIN = dict(Shape='square', Pointsize=0.006, Glow=False, Brightness=1.0, Style='real',
             Lines=1, Dropout=0.0, Jitter=0.0, Bloom=0.0, Bloomsize=12, Near=0.3, Far=5.0, Ghost=0.0, Relight=0.0)

VIEW = dict(Centre=2.0, Targetx=0.0, Targety=0.0, Distance=2.0, Orbit=0.0, Pitch=0.0, Spin=0.0)

def onPulse(par):
    preset = {'Houseofcards': HOUSE_OF_CARDS, 'Resetlook': PLAIN, 'Resetview': VIEW}.get(par.name)
    if preset:
        for k, v in preset.items():
            setattr(par.owner.par, k, v)
    return
'''
setp(pe, 'op', base.path); setp(pe, 'pars', 'Houseofcards Resetlook Resetview')
setp(pe, 'onpulse', True); setp(pe, 'valuechange', False); setp(pe, 'active', True)

# ---- interactive view: drag to orbit -------------------------------------
# Open 'view' (not OUT) to orbit with the mouse: left-drag = orbit / height, right-drag = zoom.
view = make(base, containerCOMP, 'view', 1800, 100)
setp(view, 'w', 960); setp(view, 'h', 540)
setp(view, 'top', out.name)   # COMP OP-params resolve from the COMP's own network
if view.par.top.eval() is None: log.append('view.top did not resolve')
setp(view, 'bgalpha', 1)
pex = make(base, panelexecuteDAT, 'view_mouse', 1800, -100)
pex.text = '''# View controls: left-drag tumble, Shift+left pan (moves the pivot), Ctrl+left dolly.
# Each drag starts from the current view (values captured on button press), so nothing jumps.
import math

def _vals(b):
    return dict(O=b.par.Orbit.eval(), P=b.par.Pitch.eval(), D=b.par.Distance.eval(),
                X=b.par.Targetx.eval(), Y=b.par.Targety.eval(), Z=b.par.Centre.eval())

def onValueChange(panelValue, prev):
    try:
        _handle(panelValue)
    except Exception as e:
        print('view_mouse error:', repr(e))
    return

def _handle(panelValue):
    b = parent()
    p = op('view').panel
    n = panelValue.name
    if n in ('lselect', 'mselect', 'rselect'):
        if panelValue.val:
            # TouchDesigner viewers keep middle/right clicks for themselves, so modifiers on the
            # left button do the work: Shift = pan, Ctrl = dolly (middle/right still work if they arrive)
            btn = n
            if n == 'lselect':
                if p.shift: btn = 'mselect'
                elif p.ctrl: btn = 'rselect'
            # mouse start point is taken from the first movement after the press (u/v may still
            # hold the previous click position at this moment)
            me.storage['drag'] = dict(btn=btn, src=n, u=None, v=None, **_vals(b))
        else:
            d = me.storage.get('drag')
            if d and d['src'] == n:
                me.storage['drag'] = None
        return
    if n == 'wheel' and panelValue.val != 0:
        b.par.Distance = max(0.05, b.par.Distance.eval() * (0.9 if panelValue.val > 0 else 1.1))
        return
    d = me.storage.get('drag')
    if not d or n not in ('u', 'v'):
        return
    if d['u'] is None:
        d['u'], d['v'] = float(p.u), float(p.v)
        me.storage['drag'] = d
        return
    du = float(p.u) - d['u']
    dv = float(p.v) - d['v']
    if d['btn'] == 'lselect':        # tumble
        b.par.Orbit = d['O'] - du * 360
        b.par.Pitch = max(-89, min(89, d['P'] - dv * 180))
    elif d['btn'] == 'mselect':      # pan: move the pivot along the camera's right / up directions
        yaw = math.radians(d['O']); pit = math.radians(d['P'])
        right = (math.cos(yaw), 0.0, -math.sin(yaw))
        up = (-math.sin(yaw) * math.sin(pit), math.cos(pit), -math.cos(yaw) * math.sin(pit))
        k = d['D'] * 1.2
        mx = -du * k * 16 / 9; my = -dv * k
        b.par.Targetx = d['X'] + mx * right[0] + my * up[0]
        b.par.Targety = d['Y'] + mx * right[1] + my * up[1]
        b.par.Centre = d['Z'] - (mx * right[2] + my * up[2])   # Centre is -z of the pivot
    elif d['btn'] == 'rselect':      # dolly
        b.par.Distance = max(0.05, d['D'] * math.exp(-(du + dv) * 3))
    return
'''
setp(pex, 'panels', view.name); setp(pex, 'valuechange', True); setp(pex, 'active', True)
setp(pex, 'panelvalue', '*')

rx.module.ensure()
run("print('oak_rx:', op('%s').module.status())" % rx.path, delayFrames=120)
run("for _n in ('clip', 'colour'):\n"
    "    _o = op('%s/' + _n); _e = (_o.errors() + ' ' + _o.warnings()).strip()\n"
    "    print('shader', _n, ':', _e if _e else 'compiled OK')" % base.path, delayFrames=150)
def check_errors():
    for o in base.findChildren(depth=None):
        try:
            e = o.errors()
            if e: log.append(f'ERROR {o.path}: {e}')
        except Exception:
            pass
check_errors()
dump = []
for o in (pe, pex, view, mat, dot, blur, bl, comp, fb, fade, ghost, colour):
    dump.append(f'## {o.path} ({o.OPType})')
    for p in o.pars():
        try:
            pgn = p.page.name if p.page else ''
            if pgn != 'Common' or o is mat:
                dump.append(f'  [{pgn}] {p.name} = {p.eval()!r}' + (f'  options {list(p.menuNames)}' if p.isMenu else ''))
        except Exception as e:
            dump.append(f'  {p.name}: ({e})')
open(HERE + '/td_params_pointcloud.txt', 'w').write('\n'.join(dump))
open(HERE + '/build_log_pointcloud.txt', 'w').write('\n'.join(log) or 'no problems')
print('\n'.join(log) or 'oak_pointcloud built, no problems')
view.openViewer()
print("Drag in the 'view' window: left = tumble, Shift+left = pan, Ctrl+left = zoom. Camera page > Reset view.")
