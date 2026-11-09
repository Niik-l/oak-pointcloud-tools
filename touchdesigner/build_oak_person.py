# Builds the live "person point cloud" network inside TouchDesigner.
# In TouchDesigner: Dialogs > Textport, then paste:
#   OAK_TD_DIR = r'C:/path/to/touchdesigner'   # the folder holding these scripts
#   exec(open(OAK_TD_DIR + '/build_oak_person.py').read())
# It (re)creates /project1/oak_person. Anything that fails is printed and written to build_log.txt.
#
# Network:  oakdevice (camera, script = oak_person_callbacks.py)
#   -> rgb    (OAK Select TOP, colour)          -> colour (GLSL: real colour / depth gradient / tint)
#   -> points (OAK Select TOP, depth as XYZ)    -> key    (GLSL: alpha = 1 inside Near..Far, else 0)
#   -> geo instances one tiny square per pixel: position from key, size from key alpha, colour from colour
#   -> render (black background) -> OUT
# Controls are on oak_person's "Look" page: Near, Far, Style, Tint, Point size, Flip.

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
        log.append(f'MISSING PARAM {o.path}.{name}')
        return False
    try:
        if expr:
            p.expr = value
        else:
            p.val = value
        return True
    except Exception as e:
        log.append(f'FAILED {o.path}.{name} = {value!r}: {e}')
        return False

def make(parent_op, optype, name, x, y):
    o = parent_op.create(optype, name)
    o.nodeX, o.nodeY = x, y
    return o

root = op('/project1')
old = root.op('oak_person')
if old:
    old.destroy()
base = root.create(baseCOMP, 'oak_person')

# ---- controls -------------------------------------------------------------
page = base.appendCustomPage('Look')
page.appendFloat('Near', label='Near (m)')[0].val = 0.5
page.appendFloat('Far', label='Far (m)')[0].val = 2.5
sty = page.appendMenu('Style', label='Style')[0]
sty.menuNames = ['colour', 'depth', 'tint']
sty.menuLabels = ['Real colour', 'Depth gradient', 'Single tint']
tint = page.appendRGB('Tint', label='Tint')
for p, v in zip(tint, (0.0, 1.0, 0.78)):
    p.val = v
page.appendFloat('Pointsize', label='Point size (m)')[0].val = 0.004
page.appendToggle('Flip', label='Flip upside down')[0].val = False
for n, (lo, hi) in {'Near': (0, 5), 'Far': (0, 8), 'Pointsize': (0.0005, 0.02)}.items():
    p = getattr(base.par, n)
    p.normMin, p.normMax = lo, hi

# ---- camera ---------------------------------------------------------------
# TouchDesigner's OAK Device CHOP can't see PoE cameras here, so tools\touchdesigner\oak_to_td.py runs the
# camera and sends frames on 127.0.0.1:7010; oak_rx receives them; two Script TOPs turn them into images.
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
    setp(t, 'callbacks', cbd.name)
    setp(t, 'format', fmt)
    return t

rgb = script_top('rgb', 'colour', 'rgba8fixed', 300)
pts = script_top('points', 'points', 'rgba32float', 100)

# Re-cook the two Script TOPs every frame so new camera frames show up.
ex = make(base, executeDAT, 'every_frame', -600, 0)
ex.text = ("def onFrameStart(frame):\n"
           "    op('rgb').cook(force=True)\n"
           "    op('points').cook(force=True)\n"
           "    return\n")
setp(ex, 'framestart', True)
setp(ex, 'active', True)

# ---- key + colour (GLSL) --------------------------------------------------
key_px = make(base, textDAT, 'key_pixel', 0, 0)
key_px.text = '''uniform vec2 uRange;   // near, far (m)
out vec4 fragColor;
void main() {
    vec4 p = texture(sTD2DInputs[0], vUV.st);
    float d = abs(p.z);
    float keep = (d > 0.0 && d >= uRange.x && d <= uRange.y) ? 1.0 : 0.0;
    fragColor = TDOutputSwizzle(vec4(p.xyz, keep));
}
'''
key = make(base, glslTOP, 'key', 0, 100)
pts.outputConnectors[0].connect(key.inputConnectors[0])
setp(key, 'pixeldat', key_px.name)
setp(key, 'format', 'rgba32float')
setp(key, 'vec0name', 'uRange')
setp(key, 'vec0valuex', 'parent().par.Near', expr=True)
setp(key, 'vec0valuey', 'parent().par.Far', expr=True)

col_px = make(base, textDAT, 'colour_pixel', 0, 400)
col_px.text = '''uniform vec2 uRange;   // near, far (m)
uniform float uStyle;  // 0 real colour, 1 depth gradient, 2 tint
uniform vec3 uTint;
out vec4 fragColor;
void main() {
    vec4 c = texture(sTD2DInputs[0], vUV.st);
    vec4 k = texture(sTD2DInputs[1], vUV.st);
    float t = clamp((abs(k.z) - uRange.x) / max(uRange.y - uRange.x, 1e-6), 0.0, 1.0);
    vec3 grad = mix(vec3(1.0, 0.157, 0.627), vec3(0.078, 0.863, 1.0), t);  // pink near -> cyan far
    vec3 col = uStyle < 0.5 ? c.rgb : (uStyle < 1.5 ? grad : uTint);
    fragColor = TDOutputSwizzle(vec4(col, 1.0));
}
'''
colour = make(base, glslTOP, 'colour', 200, 300)
rgb.outputConnectors[0].connect(colour.inputConnectors[0])
key.outputConnectors[0].connect(colour.inputConnectors[1])
setp(colour, 'pixeldat', col_px.name)
setp(colour, 'outputresolution', 'input')
setp(colour, 'vec0name', 'uRange')
setp(colour, 'vec0valuex', 'parent().par.Near', expr=True)
setp(colour, 'vec0valuey', 'parent().par.Far', expr=True)
setp(colour, 'vec1name', 'uStyle')
setp(colour, 'vec1valuex', 'parent().par.Style.menuIndex', expr=True)
setp(colour, 'vec2name', 'uTint')
setp(colour, 'vec2valuex', 'parent().par.Tintr', expr=True)
setp(colour, 'vec2valuey', 'parent().par.Tintg', expr=True)
setp(colour, 'vec2valuez', 'parent().par.Tintb', expr=True)

# ---- instanced points -----------------------------------------------------
geo = make(base, geometryCOMP, 'geo', 400, 100)
for c in list(geo.children):
    c.destroy()
sq = geo.create(rectangleSOP, 'square')
setp(sq, 'sizex', 'parent(2).par.Pointsize', expr=True)
setp(sq, 'sizey', 'parent(2).par.Pointsize', expr=True)
sq.render = sq.display = True
mat = make(base, constantMAT, 'mat', 400, -50)
setp(geo, 'material', mat.name)
setp(geo, 'instancing', True)
setp(geo, 'instanceop', key.name)   # COMP OP-params resolve from the COMP's own network (like 'mat')
setp(geo, 'instancetx', 'r'); setp(geo, 'instancety', 'g'); setp(geo, 'instancetz', 'b')
setp(geo, 'instancesx', 'a'); setp(geo, 'instancesy', 'a'); setp(geo, 'instancesz', 'a')
setp(geo, 'instancecolorop', colour.name)
for n in ('instanceop', 'instancecolorop'):
    if getattr(geo.par, n).eval() is None:
        log.append(f'{n} did not resolve')
setp(geo, 'instancer', 'r'); setp(geo, 'instanceg', 'g'); setp(geo, 'instanceb', 'b')
# Points arrive as X right, Y up, Z toward the viewer (camera at 0,0,0 looking down -Z), so no flip is needed.
setp(geo, 'rx', "180 if parent().par.Flip else 0", expr=True)

cam = make(base, cameraCOMP, 'cam', 400, -200)
setp(cam, 'tz', 0)
light = make(base, lightCOMP, 'light', 600, -200)

render = make(base, renderTOP, 'render', 600, 100)
setp(render, 'camera', cam.name); setp(render, 'geometry', geo.name); setp(render, 'lights', light.name)
setp(render, 'outputresolution', 'custom'); setp(render, 'resolutionw', 1920); setp(render, 'resolutionh', 1080)
setp(render, 'bgcolorr', 0); setp(render, 'bgcolorg', 0); setp(render, 'bgcolorb', 0); setp(render, 'bgcolora', 1)
out = make(base, nullTOP, 'OUT', 800, 100)
render.outputConnectors[0].connect(out.inputConnectors[0])

# ---- record parameter names for checking ----------------------------------
names = []
for o in (rgb, pts, key, colour, geo, render, ex):
    names.append(f'## {o.path} ({o.OPType})')
    for p in o.pars():
        try:
            pg = p.page.name if p.page else ''
            if pg != 'Common':
                names.append(f'  [{pg}] {p.name} = {p.eval()!r}')
        except Exception as e:
            names.append(f'  {p.name}: ({e})')
open(HERE + '/td_params.txt', 'w').write('\n'.join(names))

# ---- start receiving ------------------------------------------------------
rx.module.ensure()
run("print('oak_rx:', op('%s').module.status())" % rx.path, delayFrames=240)

open(HERE + '/build_log.txt', 'w').write('\n'.join(log) or 'no problems')
print('\n'.join(log) or 'oak_person built, no problems')
print('Open /project1/oak_person/OUT to see it. Controls: oak_person > Look page.')
