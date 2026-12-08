"""StreetSmart Design 1 prototype: procedural 3D model, stills and exploded-view animation.

Builds the windshield unit from Design_1_Prototype_Wiring.pdf in Blender: Orange Pi 5 Max with heatsinks and fan,
add-on board on the 40-pin header, Arducam USB camera, GPS module, converter kit (trigger board, fuse, buck
converter, USB-C lead), LED button, Wi-Fi antenna, RTC battery, and the RAM twist-lock suction cup. The 3D-printed
shell is a concept (no CAD exists yet): base, lid, front bezel, sun shade and wedge mount plate.

Positions on the board come from Orange Pi's photo (wiring_diagram/photos/opi.jpg), scaled to 89 x 56.6 mm, so
they are approximate. Other parts use listing dimensions where known and estimates otherwise. Not to be used as CAD.

Usage (Blender 5.x):
  blender -b --factory-startup --python build_scene.py -- --mode blend
  blender -b --factory-startup --python build_scene.py -- --mode still --shot hero --samples 256
  blender -b --factory-startup --python build_scene.py -- --mode anim --frames 1-180
  blender -b --factory-startup --python build_scene.py -- --mode glb
"""
import argparse
import json
import math
import os
import random
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MM = 0.001

# Brand colours sampled from StreetSmart_logo.png
INK = "#0D0F12"
ORANGE = "#FF5A1F"
WHITE = "#FFFFFF"
SHELL = "#ECEBE7"   # warm white printed housing (the BOM asks for white or light grey, to reflect sun)

FPS = 30
F_END = 180  # explode sequence length (frames)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--mode", default="blend", choices=["blend", "still", "anim", "glb", "anchors"])
    p.add_argument("--shot", default="hero")
    p.add_argument("--out", default=os.path.join(HERE, "out"))
    p.add_argument("--samples", type=int, default=128)
    p.add_argument("--res", default="1920x1080")
    p.add_argument("--frames", default=f"1-{F_END}")
    p.add_argument("--frame", type=int, default=None)
    p.add_argument("--percent", type=int, default=100)
    p.add_argument("--step", type=int, default=1)
    return p.parse_args(argv)


# ----------------------------------------------------------------------------------------------------------------
# scene + collections
# ----------------------------------------------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
SCENE = bpy.context.scene
DEVICE = bpy.data.collections.new("Device")
RIG = bpy.data.collections.new("Rig")
SCRATCH = bpy.data.collections.new("Scratch")
for c in (DEVICE, RIG, SCRATCH):
    SCENE.collection.children.link(c)
RIG.hide_render = True
SCRATCH.hide_render = True


# ----------------------------------------------------------------------------------------------------------------
# materials
# ----------------------------------------------------------------------------------------------------------------
def lin(hexcol):
    h = hexcol.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return tuple((x / 12.92) if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c) + (1.0,)


MATS = {}


def principled(m):
    for n in m.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    raise RuntimeError("no principled")


def mat(name, color, rough=0.5, metal=0.0, coat=0.0, emit=None, estr=0.0, transmission=0.0, ior=1.45,
        spec=0.5, alpha=1.0):
    if name in MATS:
        return MATS[name]
    m = bpy.data.materials.new(name)
    try:
        m.use_nodes = True
    except Exception:
        pass
    b = principled(m)
    b.inputs["Base Color"].default_value = lin(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Specular IOR Level"].default_value = spec
    b.inputs["IOR"].default_value = ior
    if coat:
        b.inputs["Coat Weight"].default_value = coat
        b.inputs["Coat Roughness"].default_value = 0.08
    if emit:
        b.inputs["Emission Color"].default_value = lin(emit)
        b.inputs["Emission Strength"].default_value = estr
    if transmission:
        b.inputs["Transmission Weight"].default_value = transmission
    m.diffuse_color = lin(color)
    m.roughness = rough
    m.metallic = metal
    MATS[name] = m
    return m


def printed(name, color, rough=0.62, spec=0.32, sss=0.12):
    """ASA print: faint layer lines (0.2 mm) as a bump, satin finish with a little roughness variation, and a touch
    of subsurface scattering, which softens edges the way light-coloured plastic does."""
    m = mat(name, color, rough=rough, spec=spec)
    if getattr(m, "_layered", False):
        return m
    nt = m.node_tree
    b = principled(m)
    if sss:
        b.inputs["Subsurface Weight"].default_value = sss
        b.inputs["Subsurface Radius"].default_value = (1.0, 0.75, 0.55)
        b.inputs["Subsurface Scale"].default_value = 0.6 * MM
    tcn = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 700.0
    noise.inputs["Detail"].default_value = 4.0
    nt.links.new(tcn.outputs["Object"], noise.inputs["Vector"])
    rmap = nt.nodes.new("ShaderNodeMapRange")
    rmap.inputs["To Min"].default_value = rough - 0.07
    rmap.inputs["To Max"].default_value = rough + 0.07
    nt.links.new(noise.outputs["Fac"], rmap.inputs["Value"])
    nt.links.new(rmap.outputs["Result"], b.inputs["Roughness"])
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 2 * math.pi / (0.2 * MM)
    sine = nt.nodes.new("ShaderNodeMath")
    sine.operation = "SINE"
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.035
    bump.inputs["Distance"].default_value = 0.00003
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], mul.inputs[0])
    nt.links.new(mul.outputs[0], sine.inputs[0])
    nt.links.new(sine.outputs[0], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def perfboard_mat():
    """FR4 perfboard with tinned pads and holes on a 2.54 mm grid (object space, origin at a hole)."""
    name = "perfboard"
    if name in MATS:
        return MATS[name]
    m = mat(name, "#2F6B3A", rough=0.42, coat=0.3)
    nt = m.node_tree
    board = principled(m)
    out = [n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"][0]
    pad = nt.nodes.new("ShaderNodeBsdfPrincipled")
    pad.inputs["Base Color"].default_value = lin("#D8D2C4")
    pad.inputs["Metallic"].default_value = 1.0
    pad.inputs["Roughness"].default_value = 0.3
    hole = nt.nodes.new("ShaderNodeBsdfPrincipled")
    hole.inputs["Base Color"].default_value = lin("#0A0A0A")
    hole.inputs["Roughness"].default_value = 0.9
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs[0])

    def cell(axis):
        s = nt.nodes.new("ShaderNodeMath")
        s.operation = "MULTIPLY"
        s.inputs[1].default_value = 1 / (2.54 * MM)
        nt.links.new(sep.outputs[axis], s.inputs[0])
        f = nt.nodes.new("ShaderNodeMath")
        f.operation = "FRACT"
        nt.links.new(s.outputs[0], f.inputs[0])
        d = nt.nodes.new("ShaderNodeMath")
        d.operation = "SUBTRACT"
        d.inputs[1].default_value = 0.5
        nt.links.new(f.outputs[0], d.inputs[0])
        return d

    dx, dy = cell("X"), cell("Y")
    vec = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(dx.outputs[0], vec.inputs[0])
    nt.links.new(dy.outputs[0], vec.inputs[1])
    ln = nt.nodes.new("ShaderNodeVectorMath")
    ln.operation = "LENGTH"
    nt.links.new(vec.outputs[0], ln.inputs[0])
    is_pad = nt.nodes.new("ShaderNodeMath")
    is_pad.operation = "LESS_THAN"
    is_pad.inputs[1].default_value = 0.30
    nt.links.new(ln.outputs["Value"], is_pad.inputs[0])
    is_hole = nt.nodes.new("ShaderNodeMath")
    is_hole.operation = "LESS_THAN"
    is_hole.inputs[1].default_value = 0.14
    nt.links.new(ln.outputs["Value"], is_hole.inputs[0])
    m1 = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(is_pad.outputs[0], m1.inputs[0])
    nt.links.new(board.outputs[0], m1.inputs[1])
    nt.links.new(pad.outputs[0], m1.inputs[2])
    m2 = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(is_hole.outputs[0], m2.inputs[0])
    nt.links.new(m1.outputs[0], m2.inputs[1])
    nt.links.new(hole.outputs[0], m2.inputs[2])
    nt.links.new(m2.outputs[0], out.inputs["Surface"])
    return m


M = {}


def build_materials():
    M["shell"] = printed("ASA white", SHELL)
    M["shade"] = printed("ASA white (shade)", "#F2F1ED")
    M["lid"] = printed("ASA orange", ORANGE)
    M["mount"] = printed("ASA ink", "#1A1C20")
    M["bezel"] = mat("Bezel ink", INK, rough=0.22, coat=0.6)
    M["badge"] = mat("Badge ink", INK, rough=0.8, spec=0.2)   # matte: a glossy tile facing up mirrors the lights behind
    M["logo_white"] = mat("Logo white", WHITE, rough=0.35)
    M["logo_orange"] = mat("Logo orange", ORANGE, rough=0.35)
    M["pcb_blue"] = mat("PCB blue", "#1D4E9E", rough=0.32, coat=0.35)
    M["pcb_black"] = mat("PCB black", "#121314", rough=0.35, coat=0.35)
    M["pcb_gps"] = mat("PCB GPS blue", "#1F4F8F", rough=0.35, coat=0.3)
    M["metal"] = mat("Tinned steel", "#C4C8CD", rough=0.38, metal=1.0)
    M["steel"] = mat("Stainless", "#D2D4D7", rough=0.26, metal=1.0)
    M["gold"] = mat("Gold", "#E0B45A", rough=0.25, metal=1.0)
    M["chip"] = mat("IC epoxy", "#16171A", rough=0.45)
    M["soc_sub"] = mat("SoC substrate", "#2A3329", rough=0.4)
    M["soc_lid"] = mat("SoC lid", "#B9BDC2", rough=0.38, metal=1.0)
    M["plastic_black"] = mat("Black plastic", "#141518", rough=0.5)
    M["plastic_white"] = mat("White nylon", "#EDEAE2", rough=0.55)
    M["plastic_blue"] = mat("USB3 blue", "#1F63D6", rough=0.45)
    M["plastic_red"] = mat("DIP red", "#E0352B", rough=0.45)
    M["plastic_green"] = mat("Terminal green", "#2DBE5A", rough=0.45)
    M["dark"] = mat("Cavity", "#050505", rough=0.9)
    M["sink"] = mat("Anodized black", "#1B1C1F", rough=0.42, metal=0.85)
    M["pad_blue"] = mat("Thermal pad", "#7C93AA", rough=0.85)
    M["fan"] = mat("Fan black", "#101113", rough=0.55)
    M["fan_label"] = mat("Fan label", "#2A2B2E", rough=0.4)
    M["rubber"] = mat("Rubber", "#0E0F10", rough=0.62)
    M["ram_grey"] = mat("RAM composite", "#26282C", rough=0.5)
    M["lens_body"] = mat("Lens body", "#0B0B0C", rough=0.35)
    M["glass"] = mat("Lens glass", "#0A1830", rough=0.02, spec=1.0, coat=1.0)
    M["ceramic"] = mat("Label white", "#F1F0EC", rough=0.55)
    M["buck"] = mat("Potting black", "#121214", rough=0.38)
    M["label"] = mat("Label", "#E8E8E4", rough=0.5)
    M["coin"] = mat("Shrink yellow", "#F2C200", rough=0.4)
    M["wire_red"] = mat("Wire red", "#C8231F", rough=0.38)
    M["wire_black"] = mat("Wire black", "#18191B", rough=0.42)
    M["wire_yellow"] = mat("Wire yellow", "#F0B800", rough=0.38)
    M["wire_blue"] = mat("Wire blue", "#1F5FBF", rough=0.38)
    M["wire_grey"] = mat("Cable grey", "#2B2C2F", rough=0.5)
    M["resistor"] = mat("Resistor blue", "#6FA8DC", rough=0.45)
    M["band"] = mat("Resistor band", "#3A2414", rough=0.45)
    M["led"] = mat("LED ring", "#4FA3FF", rough=0.3, emit="#4FA3FF", estr=6.0)
    M["vhb"] = mat("VHB grey", "#5A5D62", rough=0.8)
    M["fuse"] = mat("Fuse grey", "#8D9096", rough=0.4, transmission=0.0)
    M["perf"] = perfboard_mat()


# ----------------------------------------------------------------------------------------------------------------
# geometry helpers (all sizes in mm)
# ----------------------------------------------------------------------------------------------------------------
GROUPS = {}


def group(name, parent=None):
    e = bpy.data.objects.new("G_" + name, None)
    e.empty_display_type = "PLAIN_AXES"
    e.empty_display_size = 0.01
    DEVICE.objects.link(e)
    if parent is not None:
        e.parent = parent
    GROUPS[name] = e
    return e


def finish(name, bm, mats, parent, coll=None, smooth=None):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name, me)
    (coll or DEVICE).objects.link(ob)
    if parent is not None:
        ob.parent = parent
    if smooth is not None:
        set_smooth(ob, smooth)
    return ob


def set_smooth(ob, angle=35):
    me = ob.data
    try:
        me.shade_smooth()
        me.set_sharp_from_angle(angle=math.radians(angle))
    except Exception:
        for p in me.polygons:
            p.use_smooth = True


def bevel_all(bm, w, segs=2, only=None):
    edges = [e for e in bm.edges if (only is None or only(e))]
    if w > 0 and edges:
        bmesh.ops.bevel(bm, geom=edges, offset=w * MM, segments=segs, affect="EDGES", profile=0.5,
                        clamp_overlap=True)


def box(name, x0, x1, y0, y1, z0, z1, m, parent=None, bevel=0.0, segs=2, coll=None, smooth=40):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(((x0 + x1) / 2 + v.co.x * (x1 - x0), (y0 + y1) / 2 + v.co.y * (y1 - y0),
                       (z0 + z1) / 2 + v.co.z * (z1 - z0))) * MM
    bevel_all(bm, bevel, segs)
    return finish(name, bm, [m], parent, coll, smooth if bevel else None)


def cyl(name, r, h0, h1, c, axis, m, parent=None, segs=40, r2=None, bevel=0.0, bsegs=2, coll=None, smooth=40):
    """Cylinder (or cone with r2) along axis 'X'/'Y'/'Z' from h0 to h1, centred at c (2 coords off-axis)."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segs, radius1=r * MM,
                          radius2=(r if r2 is None else r2) * MM, depth=(h1 - h0) * MM)
    for v in bm.verts:
        v.co.z += (h0 + h1) / 2 * MM
    bevel_all(bm, bevel, bsegs, only=lambda e: abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-9)
    orient(bm, axis, c)
    return finish(name, bm, [m], parent, coll, smooth)


def orient(bm, axis, c):
    """Map a mesh built along +Z onto axis, then shift by the off-axis centre c."""
    for v in bm.verts:
        x, y, z = v.co
        if axis == "Z":
            v.co = Vector((x + c[0] * MM, y + c[1] * MM, z))
        elif axis == "Y":
            v.co = Vector((x + c[0] * MM, z, -y + c[1] * MM))
        elif axis == "X":
            v.co = Vector((z, x + c[0] * MM, y + c[1] * MM))


def rrect_pts(w, d, r, cx=0.0, cy=0.0, segs=8):
    r = min(r, w / 2 - 1e-4, d / 2 - 1e-4)
    pts = []
    for (x, y, a0) in ((w / 2 - r, d / 2 - r, 0), (-w / 2 + r, d / 2 - r, 90), (-w / 2 + r, -d / 2 + r, 180),
                       (w / 2 - r, -d / 2 + r, 270)):
        for i in range(segs + 1):
            a = math.radians(a0 + 90 * i / segs)
            pts.append((cx + x + r * math.cos(a), cy + y + r * math.sin(a)))
    return pts


def prism(name, pts, h0, h1, m, axis="Z", parent=None, bevel=0.0, segs=2, coll=None, smooth=40, cap_bevel=True):
    """Extrude a 2D outline (mm) along axis from h0 to h1. For axis 'Y' the outline is in (x, z); 'X' in (y, z)."""
    bm = bmesh.new()
    vs = [bm.verts.new((x * MM, y * MM, h0 * MM)) for x, y in pts]
    f = bm.faces.new(vs)
    res = bmesh.ops.extrude_face_region(bm, geom=[f])
    for e in res["geom"]:
        if isinstance(e, bmesh.types.BMVert):
            e.co.z = h1 * MM
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    if bevel:
        bevel_all(bm, bevel, segs, only=lambda e: abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-9)
    for v in bm.verts:
        x, y, z = v.co
        if axis == "Y":
            v.co = Vector((x, z, y))
        elif axis == "X":
            v.co = Vector((z, x, y))
    return finish(name, bm, [m], parent, coll, smooth)


def rrect_box(name, w, d, z0, z1, r, m, cx=0.0, cy=0.0, parent=None, bevel=0.0, segs=2, coll=None, csegs=8):
    return prism(name, rrect_pts(w, d, r, cx, cy, csegs), z0, z1, m, parent=parent, bevel=bevel, segs=segs,
                 coll=coll)


def cutter(ob):
    """Move an object into the scratch collection so it can serve as a boolean operand."""
    for c in list(ob.users_collection):
        c.objects.unlink(ob)
    SCRATCH.objects.link(ob)
    ob.parent = None
    return ob


def join(objs, name=None):
    objs = [o for o in objs if o is not None]
    if len(objs) == 1:
        if name:
            objs[0].name = name
        return objs[0]
    bm = bmesh.new()
    mats = []
    for o in objs:
        me = o.data
        idx_map = {}
        for i, m in enumerate(me.materials):
            if m not in mats:
                mats.append(m)
            idx_map[i] = mats.index(m)
        tmp = bmesh.new()
        tmp.from_mesh(me)
        tmp.transform(o.matrix_basis)
        for f in tmp.faces:
            f.material_index = idx_map.get(f.material_index, 0)
        me2 = bpy.data.meshes.new("tmp")
        tmp.to_mesh(me2)
        tmp.free()
        bm.from_mesh(me2)
        bpy.data.meshes.remove(me2)
    first = objs[0]
    parent = first.parent
    coll = first.users_collection[0]
    smooth = any(p.use_smooth for p in first.data.polygons)
    for o in objs:
        me_old = o.data
        bpy.data.objects.remove(o, do_unlink=True)
        if me_old.users == 0:
            bpy.data.meshes.remove(me_old)
    me = bpy.data.meshes.new(name or "joined")
    bm.to_mesh(me)
    bm.free()
    for m in mats:
        me.materials.append(m)
    ob = bpy.data.objects.new(name or "joined", me)
    coll.objects.link(ob)
    ob.parent = parent
    if smooth:
        set_smooth(ob, 40)
    return ob


def boolean(ob, cutters, op="DIFFERENCE", smooth=40):
    cut = join([cutter(c) for c in cutters], name=ob.name + "_cut")
    if cut.name not in SCRATCH.objects:
        cutter(cut)
    mod = ob.modifiers.new("bool", "BOOLEAN")
    mod.operation = op
    mod.object = cut
    try:
        mod.solver = "EXACT"
        mod.material_mode = "TRANSFER"
    except Exception:
        pass
    apply_mods(ob)
    me = cut.data
    bpy.data.objects.remove(cut, do_unlink=True)
    bpy.data.meshes.remove(me)
    if smooth:
        set_smooth(ob, smooth)
    return ob


def apply_mods(ob):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    old = ob.data
    ob.modifiers.clear()
    ob.data = me
    me.name = ob.name
    if old.users == 0:
        bpy.data.meshes.remove(old)


def transform(ob, mat_mm):
    """Apply a 4x4 matrix given in mm space to the mesh data."""
    s = Matrix.Scale(MM, 4)
    ob.data.transform(s @ mat_mm @ s.inverted())


# ----------------------------------------------------------------------------------------------------------------
# logo: potrace polygons of the two halves of the S mark (logo/*.geojson, traced from StreetSmart_logo.png)
# ----------------------------------------------------------------------------------------------------------------
def load_logo():
    shapes = {}
    for part in ("white", "orange"):
        with open(os.path.join(HERE, "logo", part + ".geojson")) as f:
            d = json.load(f)
        rings = []
        for feat in d["features"]:
            for ring in feat["geometry"]["coordinates"]:
                pts = [(p[0], p[1]) for p in ring]
                if pts[0] == pts[-1]:
                    pts = pts[:-1]
                # thin the outline; potrace output is dense
                pts = pts[::2]
                rings.append(pts)
        shapes[part] = rings
    # mark extents in the 2200 px traced frame (y up)
    allp = [p for r in shapes["white"] + shapes["orange"] for p in r]
    xs, ys = [p[0] for p in allp], [p[1] for p in allp]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    h = max(ys) - min(ys)
    return shapes, (cx, cy, h)


LOGO = None


def logo_mark(name, height, matrix_mm, parent, depth=0.25, badge=None):
    """S mark of the given height (mm) built in XY (z up, from 0 to depth), placed by matrix_mm.
    badge=(size, radius, thickness) adds the dark rounded-square tile under the mark."""
    shapes, (cx, cy, h) = LOGO
    s = height / h
    objs = []
    if badge:
        size, rad, th = badge
        b = rrect_box(name + "_badge", size, size, -th, 0.0, rad, M["badge"], parent=parent, bevel=0.4, csegs=10)
        objs.append(b)
    for part, m in (("white", M["logo_white"]), ("orange", M["logo_orange"])):
        for i, ring in enumerate(shapes[part]):
            pts = [((x - cx) * s, (y - cy) * s) for x, y in ring]
            ob = prism(f"{name}_{part}{i}", pts, 0.0, depth, m, parent=parent, smooth=None)
            objs.append(ob)
    ob = join(objs, name)
    transform(ob, matrix_mm)
    return ob


# ----------------------------------------------------------------------------------------------------------------
# layout constants (mm). X: left(-) / right(+) across the car, Y: forward (+, toward the road), Z: up.
# ----------------------------------------------------------------------------------------------------------------
OX, OY = 68.5, 43.5          # outer half-width / half-depth of the shell
IX, IY = 66.0, 41.0          # inner half-width / half-depth
Z_BOT, Z_FLOOR = -2.5, 0.0   # base underside / floor top
Z_SPLIT = 36.0               # base rim = lid bottom
Z_ROOF_IN, Z_ROOF = 40.5, 43.0
Z_SHADE0, Z_SHADE1 = 46.5, 48.9
R_CORNER = 10.0

# Orange Pi 5 Max: photo-left edge at X0, photo-top edge (HDMI / USB-C side) at Y0, facing the front.
PX0, PY0 = -50.0, 29.0
PB_Z0, PB_Z1 = 8.0, 9.6      # board underside / top (on 8 mm posts, clear of the M.2 slot)
PW, PD = 89.0, 56.6

CAM_X, CAM_Z = 3.0, 20.0     # lens axis


def P(u, v):
    """Board photo coordinates (mm from the photo's top-left corner) -> world XY."""
    return PX0 + u, PY0 - v


def pbox(name, u0, u1, v0, v1, z0, z1, m, parent, bevel=0.0, segs=2):
    xa, ya = P(u0, v1)
    xb, yb = P(u1, v0)
    return box(name, xa, xb, ya, yb, z0, z1, m, parent, bevel=bevel, segs=segs)


HOLES_UV = [(23.3, 3.2), (81.0, 3.2), (23.3, 52.0), (81.0, 52.0)]
HOLES = [P(u, v) for u, v in HOLES_UV]


# ----------------------------------------------------------------------------------------------------------------
# parts
# ----------------------------------------------------------------------------------------------------------------
def build_pi(g):
    z0, z1 = PB_Z0, PB_Z1
    cx, cy = P(PW / 2, PD / 2)
    pcb = rrect_box("OPi PCB", PW, PD, z0, z1, 3.0, M["pcb_blue"], cx=cx, cy=cy, parent=g, csegs=6)
    holes = [cyl("h", 1.45, z0 - 1, z1 + 1, (x, y), "Z", M["dark"], segs=24) for x, y in HOLES]
    boolean(pcb, holes, smooth=None)
    for i, (x, y) in enumerate(HOLES):
        ring = cyl(f"OPi ring {i}", 3.0, z0 - 0.02, z1 + 0.03, (x, y), "Z", M["gold"], g, segs=32)
        boolean(ring, [cyl("hh", 1.45, z0 - 1, z1 + 1, (x, y), "Z", M["dark"], segs=24)], smooth=None)

    zt = z1
    # Ethernet 2.5G (silver shield), mouth on the -X face
    eth = pbox("RJ45", -4.2, 17.8, 1.2, 18.0, zt, zt + 13.5, M["metal"], g, bevel=0.3)
    ex, ey = P(-4.2, 9.6)
    boolean(eth, [box("c", ex - 1, ex + 9, ey - 6.2, ey + 6.2, zt + 2.0, zt + 10.0, M["dark"])])
    box("RJ45 led a", ex - 0.05, ex + 0.2, ey + 4.0, ey + 6.0, zt + 11.0, zt + 12.6, mat("LED green", "#7DFF6A", 0.3, emit="#7DFF6A", estr=1.5), g)
    box("RJ45 led b", ex - 0.05, ex + 0.2, ey - 6.0, ey - 4.0, zt + 11.0, zt + 12.6, mat("LED amber", "#FFB12A", 0.3, emit="#FFB12A", estr=1.5), g)
    # USB stacks: USB 3.0 (blue tongues) and USB 2.0 (black tongues)
    for name, (u0, u1, v0, v1), tongue in (("USB3", (-3.9, 14.8, 21.7, 36.3), M["plastic_blue"]),
                                           ("USB2", (-4.5, 14.4, 40.0, 54.6), M["plastic_black"])):
        sh = pbox(name, u0, u1, v0, v1, zt, zt + 15.6, M["metal"], g, bevel=0.3)
        mx, my = P(u0, (v0 + v1) / 2)
        cuts = []
        for k in range(2):
            zc = zt + 4.2 + k * 7.6
            cuts.append(box("c", mx - 1, mx + 12, my - 6.0, my + 6.0, zc - 2.6, zc + 2.6, M["dark"]))
        boolean(sh, cuts)
        for k in range(2):
            zc = zt + 4.2 + k * 7.6
            box(f"{name} tongue {k}", mx + 0.8, mx + 11.5, my - 5.4, my + 5.4, zc - 0.9, zc + 0.9, tongue, g)
    # USB-C DC_IN (mouth faces +Y)
    dx, dy = P(28.8, 1.0)
    dc = prism("USB-C DC_IN", rrect_pts(8.9, 3.2, 1.55, dx, zt + 1.6, 6), dy - 4.0, dy + 4.0, M["metal"], "Y", g)
    boolean(dc, [prism("c", rrect_pts(7.6, 2.0, 0.95, dx, zt + 1.6, 6), dy - 3.0, dy + 5.0, M["dark"], "Y")])
    box("USB-C tongue", dx - 3.0, dx + 3.0, dy - 2.0, dy + 3.4, zt + 1.35, zt + 1.85, M["plastic_black"], g)
    # HDMI x2 (mouth faces +Y)
    for name, u0, u1 in (("HDMI_TX2", 34.8, 50.4), ("HDMI_TX1", 63.3, 78.5)):
        hd = pbox(name, u0, u1, -3.0, 9.2, zt, zt + 6.0, M["metal"], g, bevel=0.25)
        hx = PX0 + (u0 + u1) / 2
        my = PY0 + 3.0
        trap = [(hx - 7.0, zt + 5.2), (hx + 7.0, zt + 5.2), (hx + 7.0, zt + 2.4), (hx + 5.6, zt + 1.0),
                (hx - 5.6, zt + 1.0), (hx - 7.0, zt + 2.4)]
        boolean(hd, [prism("c", trap, my - 6, my + 1, M["dark"], "Y")])
        box(name + " tongue", hx - 5.5, hx + 5.5, my - 5.5, my - 0.8, zt + 2.6, zt + 3.6, M["plastic_black"], g)
    # audio jack
    pbox("Audio jack", 53.8, 59.2, -1.2, 11.2, zt, zt + 5.2, M["plastic_black"], g, bevel=0.3)
    jx, jy = P(56.5, -1.2)
    jack = cyl("Audio barrel", 2.6, jy, jy + 1.5, (jx, zt + 2.6), "Y", M["plastic_black"], g, segs=24)
    boolean(jack, [cyl("c", 1.75, jy - 3, jy + 3, (jx, zt + 2.6), "Y", M["dark"], segs=24)])
    # power button by the corner
    pbox("PWR base", 83.6, 88.4, 0.4, 5.4, zt, zt + 1.6, M["plastic_black"], g)
    bx, by = P(86.0, 2.9)
    cyl("PWR cap", 2.0, zt + 1.6, zt + 3.4, (bx, by), "Z", M["plastic_black"], g, segs=24, bevel=0.3)
    # RK3588: substrate and metal lid
    pbox("RK3588 substrate", 35.8, 58.8, 19.3, 42.4, zt, zt + 1.0, M["soc_sub"], g)
    pbox("RK3588 lid", 37.0, 57.6, 20.5, 41.2, zt + 1.0, zt + 2.6, M["soc_lid"], g, bevel=0.6, segs=3)
    pbox("LPDDR5", 63.9, 78.2, 29.8, 42.4, zt, zt + 1.1, M["chip"], g, bevel=0.1)
    pbox("AP6611S", 15.1, 27.7, 36.3, 48.8, zt, zt + 2.0, M["metal"], g, bevel=0.25)
    pbox("RTL8125", 19.9, 26.0, 7.8, 14.6, zt, zt + 0.9, M["chip"], g, bevel=0.1)
    pbox("PMIC", 41.0, 47.0, 44.0, 48.5, zt, zt + 0.9, M["chip"], g, bevel=0.1)
    for nm, (u0, u1, v0, v1) in (("CAM0", (16.8, 19.9, 19.7, 28.5)), ("CAM2", (28.3, 36.8, 12.9, 15.6)),
                                 ("PCIE", (29.0, 32.4, 33.2, 41.7))):
        pbox(nm, u0, u1, v0, v1, zt, zt + 1.5, M["plastic_black"], g, bevel=0.15)
    pbox("LCD FPC", 83.0, 88.0, 18.0, 36.6, zt, zt + 2.0, M["plastic_black"], g, bevel=0.2)
    pbox("LCD latch", 83.3, 85.0, 18.4, 36.2, zt + 2.0, zt + 2.4, mat("FPC latch", "#5B4A3A", 0.5), g)
    pbox("RTC socket", 15.8, 24.0, 31.9, 35.0, zt, zt + 3.5, M["plastic_white"], g, bevel=0.2)
    pbox("BOOT", 79.0, 83.0, 39.0, 42.0, zt, zt + 1.2, M["metal"], g)
    bx, by = P(81.0, 40.5)
    cyl("BOOT cap", 0.8, zt + 1.2, zt + 1.7, (bx, by), "Z", M["plastic_black"], g, segs=16)
    fan_sock = pbox("FAN socket", 84.3, 88.3, 41.7, 48.8, zt, zt + 5.8, M["plastic_white"], g, bevel=0.2)
    fx, fy = P(86.3, 45.25)
    boolean(fan_sock, [box("c", fx - 1.4, fx + 1.4, fy - 3.0, fy + 3.0, zt + 1.5, zt + 7, M["dark"])])
    pbox("Crystal", 31.7, 33.6, 29.8, 31.9, zt, zt + 0.8, M["metal"], g)
    ux, uy = P(18.0, 53.0)
    cyl("Wi-Fi u.FL", 1.0, zt, zt + 1.2, (ux, uy), "Z", M["gold"], g, segs=20)
    # SOT row and inductors
    for k in range(6):
        u = 66.5 + k * 2.8
        pbox(f"SOT {k}", u, u + 1.6, 16.0, 18.2, zt, zt + 0.9, M["chip"], g)
    for k in range(4):
        for j in range(2):
            u, v = 22.8 + j * 3.0, 21.5 + k * 3.0
            pbox(f"Inductor {k}{j}", u, u + 2.4, v, v + 2.4, zt, zt + 1.3, mat("Inductor", "#3D3F44", 0.5), g,
                 bevel=0.2)
    # 40-pin header: pin 1 at the photo-right end, odd pins on the row nearer the chips
    pbox("40-pin header", 26.9, 77.7, 49.5, 54.6, zt, zt + 2.5, M["plastic_black"], g)
    pins = []
    for k in range(20):
        for row in range(2):
            u = 77.7 - 1.27 - k * 2.54
            v = 50.78 + row * 2.54
            x, y = P(u, v)
            pins.append(box("pin", x - 0.32, x + 0.32, y - 0.32, y + 0.32, zt, zt + 8.5, M["gold"]))
    pin_obj = join(pins, "40-pin header pins")
    pin_obj.parent = g
    # SMD scatter, kept off the large parts
    keep_out = [(-5, 18, 0, 18.5), (-5, 15, 21, 55), (24, 34, -3, 6), (34, 51, -3, 10), (53, 60, -3, 12),
                (63, 79, -3, 10), (35, 59.5, 19, 43), (63.5, 79, 29, 43), (14.5, 28.5, 35.5, 49.5),
                (19.5, 26.5, 7.5, 15), (16.5, 20.5, 19.5, 29), (28, 37, 12.5, 16), (28.5, 33, 33, 42),
                (82.5, 89, 0, 6), (82.5, 89, 17.5, 37), (15.5, 24.5, 31.5, 35.5), (78.5, 83.5, 38.5, 42.5),
                (84, 89, 41, 49.5), (26.5, 78, 49, 55), (20, 26.6, 0, 6.5), (78, 84, 0, 6.5), (20, 26.6, 49, 55.5),
                (78, 84, 48.6, 55.5), (22.5, 29, 21, 33), (66, 84, 15.5, 18.5), (40.5, 47.5, 43.5, 49)]
    rnd = random.Random(7)
    smd = []
    tries = 0
    smd_mats = [M["chip"], mat("Cap tan", "#9C7A4C", 0.5), mat("Res black", "#202020", 0.4), M["chip"]]
    while len(smd) < 230 and tries < 8000:
        tries += 1
        u, v = rnd.uniform(1, 88), rnd.uniform(1, 55.5)
        w, d = rnd.choice([(1.0, 0.5), (1.6, 0.8), (0.6, 0.3), (2.0, 1.25), (1.0, 0.5)])
        if rnd.random() < 0.5:
            w, d = d, w
        if any(a - 0.4 < u < b + 0.4 and c - 0.4 < v < e + 0.4 for a, b, c, e in keep_out):
            continue
        x, y = P(u, v)
        smd.append(box("smd", x - w / 2, x + w / 2, y - d / 2, y + d / 2, zt, zt + rnd.uniform(0.25, 0.6),
                       rnd.choice(smd_mats)))
    so = join(smd, "SMD parts")
    so.parent = g
    # underside: M.2 slot, microSD socket and card
    pbox("M.2 slot", 40.0, 62.0, 44.0, 48.0, z0 - 2.6, z0, M["plastic_black"], g)
    pbox("microSD socket", 74.0, 88.6, 35.0, 50.0, z0 - 1.6, z0, M["metal"], g)
    pbox("microSD card", 78.0, 90.6, 37.5, 48.5, z0 - 1.25, z0 - 0.45, M["plastic_white"], g, bevel=0.2)
    # board artwork (traces, vias, silkscreen) between the parts; no silkscreen under parts taller than 1 mm
    keep = []
    for ob in g.children:
        if ob is pcb or ob.type != "MESH":
            continue
        ws = [ob.matrix_world @ v.co for v in ob.data.vertices]
        if not ws or max(v.z for v in ws) < (z1 + 1.0) * MM:
            continue
        keep.append((min(v.x for v in ws) / MM - PX0, PY0 - max(v.y for v in ws) / MM,
                     max(v.x for v in ws) / MM - PX0, PY0 - min(v.y for v in ws) / MM))
    pcb.data.materials.clear()
    pcb.data.materials.append(pcb_material(keep))
    return pcb


def pcb_material(keepout):
    """Blue solder mask over procedural copper (pcb_texture.py), with silkscreen and bare via centres."""
    import pcb_texture
    img = pcb_texture.make_pcb_image(bpy, "OPi artwork", PW, PD, keepout=keepout)
    m = mat("OPi PCB", "#1D4E9E", rough=0.3, coat=0.35)
    nt = m.node_tree
    b = principled(m)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = img
    tex.interpolation = "Linear"
    nt.links.new(tc.outputs["Generated"], tex.inputs["Vector"])
    sep = nt.nodes.new("ShaderNodeSeparateColor")
    nt.links.new(tex.outputs["Color"], sep.inputs["Color"])
    def mix(fac, a, b):
        """A colour Mix node; its float and colour sockets share names, so pick them by type."""
        n = nt.nodes.new("ShaderNodeMix")
        n.data_type = "RGBA"
        ia = next(i for i in n.inputs if i.name == "A" and i.type == "RGBA")
        ib = next(i for i in n.inputs if i.name == "B" and i.type == "RGBA")
        for sock, v in ((ia, a), (ib, b)):
            if isinstance(v, str):
                sock.default_value = lin(v)
            else:
                nt.links.new(v, sock)
        nt.links.new(fac, n.inputs["Factor"])
        return next(o for o in n.outputs if o.type == "RGBA")

    col = mix(sep.outputs["Red"], "#1B4A96", "#3A7BD2")       # copper under the mask shows lighter
    col = mix(sep.outputs["Green"], col, "#EDEDE6")           # silkscreen
    col = mix(sep.outputs["Blue"], col, "#C9C2A8")            # bare tinned metal
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(sep.outputs["Blue"], b.inputs["Metallic"])
    height = nt.nodes.new("ShaderNodeMath")
    height.operation = "ADD"
    nt.links.new(sep.outputs["Red"], height.inputs[0])
    nt.links.new(sep.outputs["Green"], height.inputs[1])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.00002
    nt.links.new(height.outputs["Value"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def build_heatsinks(g):
    zt = PB_Z1
    # three stick-on heatsinks (N515 kit): SoC, LPDDR5, Ethernet controller
    for name, (u0, u1, v0, v1), h, nfins in (("SoC", (37.2, 57.4, 20.7, 41.0), 9.0, 8),
                                            ("RAM", (64.4, 77.7, 30.3, 41.9), 6.0, 6),
                                            ("ETH", (20.2, 25.7, 8.1, 14.3), 5.0, 3)):
        ztop = zt + (2.6 if name == "SoC" else 1.1 if name == "RAM" else 0.9)
        pbox(f"Pad {name}", u0, u1, v0, v1, ztop, ztop + 0.5, M["pad_blue"], g)
        base = pbox(f"Heatsink {name} base", u0, u1, v0, v1, ztop + 0.5, ztop + 2.0, M["sink"], g, bevel=0.2)
        parts = [base]
        span = u1 - u0
        t = 1.0 if name != "ETH" else 0.8
        for k in range(nfins):
            uu = u0 + (span - t) * k / (nfins - 1)
            parts.append(pbox("fin", uu, uu + t, v0, v1, ztop + 2.0, ztop + h, M["sink"], None, bevel=0.15))
        hs = join(parts, f"Heatsink {name}")
        hs.parent = g
    return None


SOC_X, SOC_Y = P(47.3, 30.85)
FAN_Z0, FAN_Z1 = 29.0, 39.0


def build_fan(g):
    x, y = SOC_X, SOC_Y
    frame = rrect_box("Fan frame", 30, 30, FAN_Z0, FAN_Z1, 2.5, M["fan"], cx=x, cy=y, parent=g, bevel=0.4)
    cuts = [cyl("c", 14.2, FAN_Z0 - 1, FAN_Z1 + 1, (x, y), "Z", M["dark"], segs=48)]
    for sx in (-1, 1):
        for sy in (-1, 1):
            cuts.append(cyl("c", 1.6, FAN_Z0 - 1, FAN_Z1 + 1, (x + sx * 12, y + sy * 12), "Z", M["dark"], segs=16))
    boolean(frame, cuts)
    # struts + hub on the intake side
    struts = []
    for k in range(3):
        a = math.radians(30 + 120 * k)
        s = box("strut", -0.8, 0.8, 0, 14.5, FAN_Z0, FAN_Z0 + 1.6, M["fan"])
        transform(s, Matrix.Translation((x, y, 0)) @ Matrix.Rotation(a, 4, "Z"))
        struts.append(s)
    st = join(struts, "Fan struts")
    st.parent = g
    cyl("Fan hub", 8.0, FAN_Z0 + 0.8, FAN_Z1 - 0.6, (x, y), "Z", M["fan"], g, segs=40, bevel=0.6)
    cyl("Fan label", 6.4, FAN_Z1 - 0.6, FAN_Z1 - 0.5, (x, y), "Z", M["fan_label"], g, segs=40)
    blades = []
    for k in range(7):
        bl = box("blade", 7.6, 13.9, -2.4, 2.4, -0.5, 0.5, M["fan"], bevel=0.3)
        transform(bl, Matrix.Translation((x, y, (FAN_Z0 + FAN_Z1) / 2)) @ Matrix.Rotation(2 * math.pi * k / 7, 4, "Z")
                  @ Matrix.Rotation(math.radians(35), 4, "X"))
        blades.append(bl)
    bo = join(blades, "Fan blades")
    bo.parent = g
    set_smooth(bo, 50)


ADD_U0, ADD_U1 = 26.9, 77.7
ADD_V0, ADD_V1 = 47.0 + 0.97, 67.3          # 8 rows; rows 2 and 3 sit over the header pins
ADD_Z0 = PB_Z1 + 2.5 + 8.5                   # female header on the male header's plastic
ADD_Z1 = ADD_Z0 + 1.6


def addon_xy(col, row):
    """Hole (col 0..19 from the photo-left end, row 0..7 from the chip side) -> world XY."""
    u = ADD_U0 + 1.27 + col * 2.54
    v = ADD_V0 + 1.27 + row * 2.54 - 0.97
    return P(u, v)


def build_addon(g):
    x0, y1 = P(ADD_U0, ADD_V0 - 0.97)
    x1, y0 = P(ADD_U1, ADD_V0 - 0.97 + 8 * 2.54)
    perf = box("Add-on perfboard", 0, x1 - x0, 0, y1 - y0, ADD_Z0, ADD_Z1, M["perf"], g, bevel=0.15)
    # origin at a hole centre so the procedural grid lines up
    perf.data.transform(Matrix.Translation((-1.27 * MM, -1.27 * MM, 0)))
    perf.location = ((x0 + 1.27) * MM, (y0 + 1.27) * MM, 0)
    xa, ya = P(ADD_U0, 50.78 - 1.27 + 2.54)
    xb, yb = P(ADD_U1, 50.78 - 1.27)
    box("Female header 2x20", xa, xb, ya, yb, PB_Z1 + 2.5, ADD_Z0, M["plastic_black"], g, bevel=0.15)
    # solder joints over the header pins
    blobs = []
    for col in range(20):
        for row in (1, 2):
            x, y = addon_xy(col, row)
            blobs.append(cyl("blob", 0.75, ADD_Z1, ADD_Z1 + 0.5, (x, y), "Z", M["metal"], segs=12, r2=0.35))
    jb = join(blobs, "Header solder")
    jb.parent = g
    # R1, R2 and Q1 on the overhang (rows 5-7)
    for name, col, row in (("R1 1k", 6, 5), ("R2 10k", 10, 6)):
        xa, ya = addon_xy(col, row)
        xb, _ = addon_xy(col + 4, row)
        zc = ADD_Z1 + 1.4
        body = cyl(name, 1.2, xa + 2.0, xb - 2.0, (ya, zc), "X", M["resistor"], g, segs=20, bevel=0.5)
        for k, off in enumerate((0.9, 1.7, 2.5, 4.0)):
            cyl(f"{name} band {k}", 1.22, xa + 2.0 + off, xa + 2.0 + off + 0.45, (ya, zc), "X", M["band"], g, segs=20)
        cyl(name + " lead", 0.25, xa, xb, (ya, zc), "X", M["metal"], g, segs=8)
        for xx in (xa, xb):
            cyl(name + " leg", 0.25, ADD_Z1, zc, (xx, ya), "Z", M["metal"], g, segs=8)
    qx, qy = addon_xy(15, 6)
    q = cyl("Q1 2N3904", 2.3, ADD_Z1 + 2.5, ADD_Z1 + 7.0, (qx, qy), "Z", M["chip"], g, segs=32)
    boolean(q, [box("c", qx - 3, qx + 3, qy - 3.5, qy - 1.2, ADD_Z1, ADD_Z1 + 8, M["chip"])])
    for k in (-1, 0, 1):
        cyl("Q1 leg", 0.22, ADD_Z1, ADD_Z1 + 2.6, (qx + k * 1.27, qy), "Z", M["metal"], g, segs=8)


CAM_Y0, CAM_Y1 = 35.5, 37.1                  # camera PCB (lens faces +Y)


def build_camera(g):
    x, z = CAM_X, CAM_Z
    pcb = prism("Camera PCB", rrect_pts(38, 38, 1.5, x, z, 4), CAM_Y0, CAM_Y1, M["pcb_black"], "Y", g)
    boolean(pcb, [cyl("c", 1.1, CAM_Y0 - 1, CAM_Y1 + 1, (x + sx * 16.5, z + sz * 16.5), "Y", M["dark"], segs=16)
                  for sx in (-1, 1) for sz in (-1, 1)], smooth=None)
    for sx in (-1, 1):
        for sz in (-1, 1):
            r = cyl("Camera ring", 1.9, CAM_Y1, CAM_Y1 + 0.04, (x + sx * 16.5, z + sz * 16.5), "Y", M["gold"], g, segs=20)
    holder_m = mat("Lens holder", "#202125", rough=0.62)
    box("Lens holder", x - 7.5, x + 7.5, CAM_Y1, CAM_Y1 + 7.0, z - 7.5, z + 7.5, holder_m, g, bevel=0.6, segs=2)
    for sx, sz in ((-1, 1), (1, -1)):
        box("Holder ear", x + sx * 7.5 - 2.6, x + sx * 7.5 + 2.6, CAM_Y1, CAM_Y1 + 1.6, z + sz * 7.5 - 2.6,
            z + sz * 7.5 + 2.6, holder_m, g, bevel=0.4)
        cyl("Holder screw", 1.1, CAM_Y1 + 1.6, CAM_Y1 + 2.4, (x + sx * 8.6, z + sz * 8.6), "Y", M["steel"], g, segs=16)
    cyl("M12 thread", 6.0, CAM_Y1 + 7.0, CAM_Y1 + 11.0, (x, z), "Y", M["lens_body"], g, segs=48)
    cyl("Lens barrel", 7.0, CAM_Y1 + 11.0, CAM_Y1 + 17.0, (x, z), "Y", M["lens_body"], g, segs=48, bevel=0.5)
    knurl = []
    for k in range(40):
        a = 2 * math.pi * k / 40
        b = box("knurl", -0.32, 0.32, CAM_Y1 + 11.6, CAM_Y1 + 16.4, 6.9, 7.35, M["lens_body"])
        transform(b, Matrix.Translation((x, 0, z)) @ Matrix.Rotation(a, 4, "Y"))
        knurl.append(b)
    kn = join(knurl, "Lens knurl")
    kn.parent = g
    cyl("Lens front", 6.4, CAM_Y1 + 17.0, CAM_Y1 + 17.6, (x, z), "Y", M["lens_body"], g, segs=48, r2=5.4)
    cyl("Lens glass", 4.6, CAM_Y1 + 17.0, CAM_Y1 + 17.8, (x, z), "Y", M["glass"], g, segs=48, r2=3.6)
    # back side: chips and the USB lead's connector
    box("Camera bridge IC", x - 4, x + 4, CAM_Y0 - 1.0, CAM_Y0, z - 2, z + 6, M["chip"], g, bevel=0.1)
    box("Camera connector", x - 3.5, x + 3.5, CAM_Y0 - 4.2, CAM_Y0, z - 15.5, z - 11.5, M["plastic_white"], g, bevel=0.2)
    box("Camera LDO", x + 7, x + 10, CAM_Y0 - 0.8, CAM_Y0, z - 9, z - 6, M["chip"], g)


def build_base(g):
    shell = rrect_box("Shell base", 2 * OX, 2 * OY, Z_BOT, Z_SPLIT, R_CORNER, M["shell"], parent=g, csegs=12)
    # round only the bottom edges: bevel then trim the top back flat
    me_bm = bmesh.new()
    me_bm.from_mesh(shell.data)
    bot = [e for e in me_bm.edges if abs(e.verts[0].co.z - Z_BOT * MM) < 1e-7 and abs(e.verts[1].co.z - Z_BOT * MM) < 1e-7]
    bmesh.ops.bevel(me_bm, geom=bot, offset=2.2 * MM, segments=4, affect="EDGES", profile=0.5, clamp_overlap=True)
    me_bm.to_mesh(shell.data)
    me_bm.free()
    cuts = [rrect_box("c", 2 * IX, 2 * IY, Z_FLOOR, Z_SPLIT + 5, R_CORNER - 2.5, M["shell"], csegs=12)]
    # bezel recess and camera window (front)
    cuts.append(prism("c", rrect_pts(118, 29, 6, CAM_X - 3, 18.5, 8), OY - 1.2, OY + 2, M["shell"], "Y"))
    cuts.append(cyl("c", 9.0, IY - 2, OY + 3, (CAM_X, CAM_Z), "Y", M["bezel"], segs=48))
    # back: trigger board USB-C opening, button hole
    cuts.append(prism("c", rrect_pts(11.0, 5.0, 2.2, 54.0, 4.8, 6), -OY - 2, -IY + 1, M["shell"], "Y"))
    cuts.append(cyl("c", 6.1, -OY - 2, -IY + 1, (54.0, 24.0), "Y", M["shell"], segs=40))
    # side vents
    for side in (-1, 1):
        for k in range(8):
            yy = -21 + 6 * k
            h0, h1 = (IX - 1, OX + 2) if side > 0 else (-OX - 2, -IX + 1)
            cuts.append(prism("c", rrect_pts(2.4, 13, 1.2, yy, 21.5, 4), h0, h1, M["shell"], "X"))
    boolean(shell, cuts)
    inner = []
    # board posts with pins through the mounting holes
    for (x, y) in HOLES:
        inner.append(cyl("post", 3.0, Z_FLOOR - 0.5, PB_Z0, (x, y), "Z", M["shell"], segs=32))
        inner.append(cyl("pin", 1.15, PB_Z0, PB_Z1 + 0.8, (x, y), "Z", M["shell"], segs=20, r2=0.9))
    # camera pocket ribs and corner pins
    for sx in (-1, 1):
        xx = CAM_X + sx * 20.2
        inner.append(box("rib", xx - 1.2, xx + 1.2, CAM_Y0 - 3.0, IY + 0.5, 5.0, 34, M["shell"]))
    # trigger board slot, fuse pocket, button boss
    inner.append(box("slot", 45.6, 46.8, -IY - 0.5, -7.0, Z_FLOOR - 0.5, 4.2, M["shell"]))
    inner.append(box("slot", 61.2, 62.4, -IY - 0.5, -7.0, Z_FLOOR - 0.5, 4.2, M["shell"]))
    for xx in (48.2, 59.8):
        inner.append(box("pocket", xx - 0.6, xx + 0.6, FUSE_Y0 + 3, FUSE_Y1 - 3, Z_FLOOR - 0.5, 4.0, M["shell"]))
    ob = join([shell] + [o for o in inner], "Shell base")
    ob.parent = g
    set_smooth(ob, 35)
    return ob


def build_lid(g):
    lid = rrect_box("Shell lid", 2 * OX, 2 * OY, Z_SPLIT, Z_ROOF, R_CORNER, M["lid"], parent=g, csegs=12)
    me_bm = bmesh.new()
    me_bm.from_mesh(lid.data)
    top = [e for e in me_bm.edges if abs(e.verts[0].co.z - Z_ROOF * MM) < 1e-7 and abs(e.verts[1].co.z - Z_ROOF * MM) < 1e-7]
    bmesh.ops.bevel(me_bm, geom=top, offset=1.6 * MM, segments=3, affect="EDGES", profile=0.5, clamp_overlap=True)
    me_bm.to_mesh(lid.data)
    me_bm.free()
    cuts = [rrect_box("c", 2 * IX, 2 * IY, Z_SPLIT - 1, Z_ROOF_IN, R_CORNER - 2.5, M["lid"], csegs=12)]
    # fan grille: hex pattern of holes over the fan
    for i in range(-5, 6):
        for j in range(-5, 6):
            hx = SOC_X + i * 3.6 + (j % 2) * 1.8
            hy = SOC_Y + j * 3.12
            if math.hypot(hx - SOC_X, hy - SOC_Y) < 12.6:
                cuts.append(cyl("c", 1.35, Z_ROOF_IN - 1, Z_ROOF + 1, (hx, hy), "Z", M["lid"], segs=12))
    boolean(lid, cuts)
    inner = []
    # fan pocket
    fp = rrect_box("fp", 34, 34, FAN_Z0 + 2.5, Z_ROOF_IN + 0.5, 3.5, M["lid"], cx=SOC_X, cy=SOC_Y)
    boolean(fp, [rrect_box("c", 30.4, 30.4, FAN_Z0, Z_ROOF_IN + 1, 2.6, M["lid"], cx=SOC_X, cy=SOC_Y)])
    inner.append(fp)
    # posts pressing the board rings (VHB squares at the tips), clear of the board's parts
    for (x, y) in HOLES:
        inner.append(cyl("post", 2.4, PB_Z1 + 0.6, Z_ROOF_IN + 0.5, (x, y), "Z", M["lid"], segs=28))
    # rib pressing the add-on board, buck cradle walls, GPS pocket
    x, _ = addon_xy(3, 0)
    xb, yy = addon_xy(16, 0)
    inner.append(box("rib", x, xb, yy - 0.8 - 3.0, yy + 0.8 - 3.0, ADD_Z1 + 0.2, Z_ROOF_IN + 0.5, M["lid"]))
    for xx in (46.4, 62.8):
        inner.append(box("cradle", xx - 0.8, xx + 0.8, -20, 40, 25.0, Z_ROOF_IN + 0.5, M["lid"]))
    gp = rrect_box("gp", 26, 24, 34.0, Z_ROOF_IN + 0.5, 2.0, M["lid"], cx=GPS_X, cy=GPS_Y)
    boolean(gp, [rrect_box("c", 22.6, 20.6, 33, Z_ROOF_IN + 1, 1.0, M["lid"], cx=GPS_X, cy=GPS_Y)])
    inner.append(gp)
    ob = join([lid] + inner, "Shell lid")
    ob.parent = g
    set_smooth(ob, 35)
    for i, (x, y) in enumerate(HOLES):
        box(f"VHB pad {i}", x - 2.0, x + 2.0, y - 2.0, y + 2.0, PB_Z1 + 0.05, PB_Z1 + 0.6, M["vhb"], g)
    return ob


def build_bezel(g):
    pts = rrect_pts(118, 29, 6, CAM_X - 3, 18.5, 10)
    bz = prism("Front bezel", pts, OY - 1.2, OY + 0.05, M["bezel"], "Y", g, smooth=None)
    boolean(bz, [cyl("c", 9.0, OY - 3, OY + 3, (CAM_X, CAM_Z), "Y", M["bezel"], segs=64)], smooth=None)
    ring = cyl("Window ring", 10.6, OY + 0.05, OY + 0.25, (CAM_X, CAM_Z), "Y", M["logo_orange"], g, segs=64)
    boolean(ring, [cyl("c", 9.6, OY - 1, OY + 1, (CAM_X, CAM_Z), "Y", M["logo_orange"], segs=64)], smooth=None)
    # S mark on the bezel, right of the lens: XY-built mark rotated to face +Y
    # reads correctly from the front: logo +X -> world -X, logo +Y -> world +Z, extrusion -> +Y
    m = (Matrix.Translation((47.0, OY + 0.05, 18.5)) @ Matrix.Rotation(math.pi, 4, "Z")
         @ Matrix.Rotation(math.radians(90), 4, "X"))
    logo_mark("Bezel logo", 13.0, m, g, depth=0.2)


def build_shade(g):
    cy = 5.0
    shade = rrect_box("Sun shade", 2 * OX + 5, 2 * OY + 16, Z_SHADE0, Z_SHADE1, 12, M["shade"], cy=cy, parent=g,
                      bevel=1.1, segs=3, csegs=12)
    parts = [shade]
    for xx in (-48.0, 48.0):
        parts.append(box("rib", xx - 2, xx + 2, -36, 36, Z_ROOF - 0.2, Z_SHADE0 + 0.2, M["shade"]))
    for yy in (-30.0, 30.0):
        parts.append(box("rib", -12, 12, yy - 2, yy + 2, Z_ROOF - 0.2, Z_SHADE0 + 0.2, M["shade"]))
    # dovetail rail for the mount plate
    trap = [(-7.0, Z_SHADE1 - 0.2), (7.0, Z_SHADE1 - 0.2), (10.0, Z_SHADE1 + 4.0), (-10.0, Z_SHADE1 + 4.0)]
    rail = prism("rail", trap, -13.0, 21.0, M["shade"], "Y")
    parts.append(rail)
    ob = join(parts, "Sun shade")
    ob.parent = g
    set_smooth(ob, 35)
    # badge on the shade, front left
    m = Matrix.Translation((-50.0, 38.0, Z_SHADE1 + 0.35)) @ Matrix.Rotation(math.pi, 4, "Z")
    logo_mark("Shade badge", 11.0, m, g, depth=0.25, badge=(19.0, 4.5, 0.35))


TILT = math.radians(28)            # windshield rake from horizontal (assumed; measure on the pilot car)
WEDGE_Y0, WEDGE_Y1 = -17.0, 23.0
WEDGE_FRONT_H = 6.0


def wedge_top(y):
    return Z_SHADE1 + WEDGE_FRONT_H + (WEDGE_Y1 - y) * math.tan(TILT)


def build_wedge(g):
    prof = [(WEDGE_Y0, Z_SHADE1), (WEDGE_Y1, Z_SHADE1), (WEDGE_Y1, wedge_top(WEDGE_Y1)), (WEDGE_Y0, wedge_top(WEDGE_Y0))]
    w = prism("Mount plate", prof, -32.0, 32.0, M["mount"], "X", g, smooth=None)
    me_bm = bmesh.new()
    me_bm.from_mesh(w.data)
    bevel_all(me_bm, 1.6, 3)
    me_bm.to_mesh(w.data)
    me_bm.free()
    trap = [(-7.5, Z_SHADE1 - 1), (7.5, Z_SHADE1 - 1), (10.5, Z_SHADE1 + 4.4), (-10.5, Z_SHADE1 + 4.4)]
    boolean(w, [prism("c", trap, WEDGE_Y0 - 2, WEDGE_Y1 + 2, M["mount"], "Y")], smooth=35)


def cup_matrix():
    yc = (WEDGE_Y0 + WEDGE_Y1) / 2
    return Matrix.Translation((0, yc, wedge_top(yc))) @ Matrix.Rotation(-TILT, 4, "X")


def build_cup(g):
    """RAM Twist-Lock suction cup base (RAP-224-1U), mounted upside down: cup face on the glass."""
    parts = []
    plate = rrect_box("RAM plate", 66, 28, 0.0, 3.5, 9, M["ram_grey"], bevel=0.8, segs=2, csegs=10)
    parts.append(plate)
    for sx in (-1, 1):
        parts.append(cyl("screw", 4.2, 3.5, 5.6, (sx * 24.28, 0), "Z", M["steel"], segs=32, bevel=0.8, bsegs=3))
    parts.append(cyl("RAM body", 16.0, 3.5, 17.0, (0, 0), "Z", M["ram_grey"], segs=48, bevel=1.0))
    parts.append(cyl("RAM collar", 22.0, 17.0, 26.5, (0, 0), "Z", M["rubber"], segs=64, bevel=1.4, bsegs=3))
    for x0, x1 in ((14.0, 33.0), (-33.0, -14.0)):
        parts.append(box("wing", x0, x1, -4.5, 4.5, 17.5, 26.0, M["rubber"], bevel=2.0, segs=3))
    parts.append(cyl("Cup cone", 22.0, 26.5, 36.0, (0, 0), "Z", M["rubber"], segs=72, r2=41.0))
    parts.append(cyl("Cup rim", 41.5, 35.2, 37.6, (0, 0), "Z", M["rubber"], segs=72, bevel=1.0, bsegs=3))
    parts.append(box("Cup tab", 36, 48, -6, 6, 35.6, 37.0, M["rubber"], bevel=0.8))
    ob = join(parts, "RAM suction cup")
    transform(ob, cup_matrix())
    ob.parent = g
    set_smooth(ob, 40)
    # screw tips through the wedge are hidden; screws are part of the cup group


BUCK_X0, BUCK_X1 = 48.0, 61.5
BUCK_Y0, BUCK_Y1 = -14.0, 32.0
BUCK_Z0, BUCK_Z1 = 14.0, 40.0


def build_buck(g):
    """PlusRoc 8-32 V -> 5 V 5 A converter, standing on its long edge in the lid's cradle (right column)."""
    body = box("Buck converter", BUCK_X0, BUCK_X1, BUCK_Y0, BUCK_Y1, BUCK_Z0, BUCK_Z1, M["buck"], g, bevel=1.2, segs=3)
    for y0, y1 in ((BUCK_Y0 - 8.0, BUCK_Y0 + 0.5), (BUCK_Y1 - 0.5, BUCK_Y1 + 8.0)):
        ear = box("Buck ear", BUCK_X1 - 2.6, BUCK_X1, y0, y1, BUCK_Z0 + 3.0, BUCK_Z1 - 3.0, M["buck"], g, bevel=0.5)
        yc = (y0 + y1) / 2 + (-1.5 if y0 < BUCK_Y0 else 1.5)
        boolean(ear, [cyl("c", 1.8, BUCK_X1 - 4, BUCK_X1 + 1, (yc, (BUCK_Z0 + BUCK_Z1) / 2), "X", M["buck"], segs=20)])
    # label on the inner face (faces -X)
    box("Buck label", BUCK_X0 - 0.12, BUCK_X0 + 0.1, BUCK_Y0 + 5, BUCK_Y1 - 5, BUCK_Z0 + 4, BUCK_Z1 - 4, M["label"], g)
    for k in range(3):
        zz = BUCK_Z1 - 7.5 - k * 4.2
        box("Buck label text", BUCK_X0 - 0.16, BUCK_X0 - 0.1, BUCK_Y0 + 9, BUCK_Y1 - 9 - k * 6, zz, zz + 1.6, M["chip"], g)
    # wire exit gland on the bottom edge
    box("Buck gland", BUCK_X0 + 2, BUCK_X1 - 2, 5.0, 17.0, BUCK_Z0 - 1.2, BUCK_Z0 + 0.2, M["buck"], g, bevel=0.4)


TRIG_X0, TRIG_X1 = 47.2, 60.8
TRIG_Y0, TRIG_Y1 = -40.6, -9.0
TRIG_Z0 = 2.0
TRIG_Z1 = TRIG_Z0 + 1.2


def build_trigger(g):
    """AITRIP USB-C PD trigger board set to 20 V; USB-C socket at the back wall opening."""
    xc = (TRIG_X0 + TRIG_X1) / 2
    box("Trigger PCB", TRIG_X0, TRIG_X1, TRIG_Y0 + 4, TRIG_Y1, TRIG_Z0, TRIG_Z1, M["pcb_blue"], g, bevel=0.2)
    usb = prism("Trigger USB-C", rrect_pts(8.9, 3.2, 1.55, xc, TRIG_Z1 + 1.6, 6), TRIG_Y0 - 1.2, TRIG_Y0 + 6.5,
                M["metal"], "Y", g)
    boolean(usb, [prism("c", rrect_pts(7.6, 2.0, 0.95, xc, TRIG_Z1 + 1.6, 6), TRIG_Y0 - 3, TRIG_Y0 + 5, M["dark"], "Y")])
    box("Trigger tongue", xc - 3.0, xc + 3.0, TRIG_Y0 - 0.8, TRIG_Y0 + 4.5, TRIG_Z1 + 1.35, TRIG_Z1 + 1.85, M["plastic_black"], g)
    box("DIP switch", xc - 4.6, xc + 4.6, -30.0, -22.0, TRIG_Z1, TRIG_Z1 + 3.8, M["plastic_red"], g, bevel=0.2)
    for k in range(3):
        xx = xc - 2.8 + k * 2.8
        box("DIP lever", xx - 0.7, xx + 0.7, -27.8 + (1.6 if k == 1 else 0), -25.8 + (1.6 if k == 1 else 0),
            TRIG_Z1 + 3.8, TRIG_Z1 + 4.6, M["plastic_white"], g)
    term = box("Screw terminal", xc - 5.0, xc + 5.0, -19.5, -10.5, TRIG_Z1, TRIG_Z1 + 10.0, M["plastic_green"], g, bevel=0.3)
    cuts = []
    for k in (-1, 1):
        cuts.append(cyl("c", 1.6, TRIG_Z1 + 7.4, TRIG_Z1 + 11, (xc + k * 2.5, -13.2), "Z", M["dark"], segs=20))
        cuts.append(box("c", xc + k * 2.5 - 1.6, xc + k * 2.5 + 1.6, -13.0, -9.0, TRIG_Z1 + 2.5, TRIG_Z1 + 5.5, M["dark"]))
    boolean(term, cuts)
    for k in (-1, 1):
        s = cyl("Terminal screw", 1.5, TRIG_Z1 + 7.4, TRIG_Z1 + 8.4, (xc + k * 2.5, -13.2), "Z", M["metal"], g, segs=20)
        box("Screw slot", xc + k * 2.5 - 1.4, xc + k * 2.5 + 1.4, -13.5, -12.9, TRIG_Z1 + 8.2, TRIG_Z1 + 8.45, M["dark"], g)


FUSE_X, FUSE_Y0, FUSE_Y1 = 54.0, 2.0, 24.0


def build_fuse(g):
    body = box("Fuse holder", FUSE_X - 4.6, FUSE_X + 4.6, FUSE_Y0, FUSE_Y1, 0.4, 7.4, M["plastic_black"], g, bevel=1.2, segs=3)
    box("Fuse cap", FUSE_X - 5.2, FUSE_X + 5.2, FUSE_Y0 + 4, FUSE_Y1 - 4, 7.0, 9.4, M["rubber"], g, bevel=1.0, segs=3)
    for y in (FUSE_Y0, FUSE_Y1):
        cyl("Fuse boot", 2.2, y - 3.0 if y == FUSE_Y0 else y, y + 3.0 if y == FUSE_Y1 else y, (FUSE_X, 3.6), "Y",
            M["plastic_black"], g, segs=24, r2=1.6 if y == FUSE_Y0 else None)


BTN_X, BTN_Z = 54.0, 24.0


def build_button(g):
    """uxcell 12 mm stainless button with blue ring LED, through the back wall, held by its nut."""
    y_out = -OY
    cyl("Button bezel", 8.0, y_out - 2.2, y_out, (BTN_X, BTN_Z), "Y", M["steel"], g, segs=64, bevel=0.6, bsegs=3)
    cyl("Button LED ring", 6.3, y_out - 2.32, y_out - 2.2, (BTN_X, BTN_Z), "Y", M["led"], g, segs=64)
    cyl("Button cap", 5.4, y_out - 2.6, y_out - 2.2, (BTN_X, BTN_Z), "Y", M["steel"], g, segs=64, bevel=0.3)
    cyl("Button body", 6.0, -IY - 0.2, -IY + 13.0, (BTN_X, BTN_Z), "Y", M["steel"], g, segs=48)
    nut_pts = [(BTN_X + 9.0 * math.cos(math.radians(30 + 60 * k)), BTN_Z + 9.0 * math.sin(math.radians(30 + 60 * k)))
               for k in range(6)]
    nut = prism("Button nut", nut_pts, -IY, -IY + 2.6, M["steel"], "Y", g)
    boolean(nut, [cyl("c", 6.0, -IY - 1, -IY + 4, (BTN_X, BTN_Z), "Y", M["steel"], segs=48)])
    cyl("Button back", 5.6, -IY + 13.0, -IY + 16.0, (BTN_X, BTN_Z), "Y", mat("Button seal", "#9ED6F0", 0.5), g, segs=48)
    for k in range(4):
        a = math.radians(45 + 90 * k)
        xx, zz = BTN_X + 3.2 * math.cos(a), BTN_Z + 3.2 * math.sin(a)
        box("Button tab", xx - 0.9, xx + 0.9, -IY + 16.0, -IY + 20.5, zz - 0.25, zz + 0.25, M["gold"], g)


GPS_X, GPS_Y = -46.0, 8.0


def build_gps(g):
    """Beitian BE-280 in the lid pocket, patch antenna facing up (sky)."""
    x, y = GPS_X, GPS_Y
    box("GPS PCB", x - 10.5, x + 10.5, y - 9.5, y + 9.5, 33.6, 34.8, M["pcb_gps"], g, bevel=0.2)
    box("GPS patch", x - 9.0, x + 9.0, y - 9.0, y + 9.0, 34.8, 39.4, M["ceramic"], g, bevel=0.5)
    box("GPS label bar", x - 7.0, x + 7.0, y - 7.5, y - 4.5, 39.4, 39.45, M["chip"], g)
    box("GPS JST", x - 3.5, x + 3.5, y - 11.5, y - 9.5, 32.0, 34.8, M["plastic_white"], g, bevel=0.2)


WIFI_X0, WIFI_X1 = -62.0, -30.0


def build_wifi(g):
    box("Wi-Fi antenna", WIFI_X0, WIFI_X1, -IY + 0.05, -IY + 0.45, 25.0, 33.0, M["pcb_black"], g, bevel=0.1)
    box("Wi-Fi antenna foam", WIFI_X0 + 1, WIFI_X1 - 1, -IY, -IY + 0.06, 25.5, 32.5, M["vhb"], g)


COIN_X, COIN_Y = -43.0, 19.5
COIN_Z0 = PB_Z1 + 13.5


def build_rtc(g):
    cyl("RTC CR2032", 10.4, COIN_Z0 + 0.05, COIN_Z0 + 3.7, (COIN_X, COIN_Y), "Z", M["coin"], g, segs=64, bevel=1.0, bsegs=3)


# right-angle plugs (they move out of their sockets in the exploded view)
def build_usbc_plug(g):
    dx, dy = P(28.8, 1.0)
    ym = dy + 4.0                                    # receptacle mouth
    box("USB-C lead shell", dx - 4.2, dx + 4.2, ym - 6.0, ym + 0.3, PB_Z1 + 0.4, PB_Z1 + 2.8, M["metal"], g, bevel=0.6)
    box("USB-C lead overmold", dx - 5.0, dx + 5.0, ym + 0.3, ym + 7.0, PB_Z1 - 1.2, PB_Z1 + 8.0, M["plastic_black"], g, bevel=1.6, segs=3)


def build_usba_plug(g):
    mx, my = P(-3.9, 29.0)
    zc = PB_Z1 + 4.2
    box("USB-A plug shell", mx - 0.3, mx + 11.0, my - 6.0, my + 6.0, zc - 2.25, zc + 2.25, M["metal"], g, bevel=0.3)
    box("USB-A plug tongue", mx - 0.2, mx + 10.0, my - 5.4, my + 5.4, zc - 0.5, zc + 0.6, M["plastic_white"], g)
    box("USB-A right-angle body", mx - 10.5, mx - 0.3, my - 8.0, my + 8.0, zc - 4.0, zc + 4.0, M["plastic_black"], g, bevel=1.6, segs=3)


# ----------------------------------------------------------------------------------------------------------------
# wires: NURBS curves whose control points are hooked to the groups they connect, so they stretch
# when the parts separate.
# ----------------------------------------------------------------------------------------------------------------
WIRES = []


def point_driver(name, ga, gb, t):
    if t <= 0.0:
        return ga
    if t >= 1.0:
        return gb
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.002
    RIG.objects.link(e)
    for gg, infl in ((ga, 1.0 - t), (gb, t)):
        c = e.constraints.new("COPY_LOCATION")
        c.target = gg
        c.use_offset = True
        c.influence = infl
    return e


def wire(name, pts, r, m, ga, gb, hold=2):
    """pts in mm. The first/last `hold` points ride rigidly with ga/gb, the rest are blended by arc length."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = r * MM
    cu.bevel_resolution = 3
    cu.use_fill_caps = True
    cu.resolution_u = 10
    sp = cu.splines.new("NURBS")
    sp.points.add(len(pts) - 1)
    for p, c in zip(sp.points, pts):
        p.co = (c[0] * MM, c[1] * MM, c[2] * MM, 1.0)
    sp.order_u = 4 if len(pts) >= 4 else len(pts)
    sp.use_endpoint_u = True
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(m)
    DEVICE.objects.link(ob)
    # arc-length parameter
    L = [0.0]
    for a, b in zip(pts, pts[1:]):
        L.append(L[-1] + (Vector(b) - Vector(a)).length)
    n = len(pts)
    for i in range(n):
        if i < hold:
            t = 0.0
        elif i >= n - hold:
            t = 1.0
        else:
            a0, a1 = L[hold - 1], L[n - hold]
            t = (L[i] - a0) / max(a1 - a0, 1e-6)
            t = t * t * (3 - 2 * t)
        drv = point_driver(f"{name}.p{i}", ga, gb, t)
        h = ob.modifiers.new(f"hook{i}", "HOOK")
        h.object = drv
        h.falloff_type = "NONE"
        h.vertex_indices_set([i])
    WIRES.append((ob, ga, gb))
    return ob


def bundle(name, pts, colors, r, ga, gb, spacing=None, up=(0, 0, 1)):
    """Parallel wires along one path, offset sideways from each other."""
    spacing = spacing or 2.05 * r
    n = len(colors)
    pv = [Vector(p) for p in pts]
    out = []
    for k, col in enumerate(colors):
        off = (k - (n - 1) / 2) * spacing
        q = []
        for i, p in enumerate(pv):
            t = (pv[min(i + 1, len(pv) - 1)] - pv[max(i - 1, 0)]).normalized()
            side = t.cross(Vector(up))
            if side.length < 1e-3:
                side = t.cross(Vector((1, 0, 0)))
            side.normalize()
            q.append(tuple(p + side * off))
        out.append(wire(f"{name} {k}", q, r, M["wire_" + col], ga, gb))
    return out


def build_wires():
    G = GROUPS
    # --- power: trigger (+) -> fuse -> converter red; trigger (-) -> converter black (GND not fused)
    xc = (TRIG_X0 + TRIG_X1) / 2
    tz = TRIG_Z1 + 5.0
    tz = TRIG_Z1 + 4.0
    wire("Wire trigger+ to fuse", [(xc - 2.5, -12.0, tz), (xc - 2.5, -8.5, tz), (FUSE_X - 2.0, -4.0, 4.6),
                                   (FUSE_X, FUSE_Y0 - 3.5, 3.6), (FUSE_X, FUSE_Y0 - 1.0, 3.6)],
         0.75, M["wire_red"], G["trigger"], G["fuse"])
    wire("Wire fuse to converter+", [(FUSE_X, FUSE_Y1 + 1.0, 3.6), (FUSE_X, FUSE_Y1 + 3.5, 3.6), (FUSE_X - 3.0, 29.0, 8.0),
                                     (50.5, 18.0, 11.0), (51.5, 8.5, BUCK_Z0 - 2.5), (51.5, 7.5, BUCK_Z0 - 0.4)],
         0.75, M["wire_red"], G["fuse"], G["buck"])
    wire("Wire trigger- to converter-", [(xc + 2.5, -12.0, tz), (xc + 2.5, -8.5, tz), (59.8, -2.0, 10.0),
                                         (59.5, 6.0, 11.5), (55.0, 10.5, BUCK_Z0 - 2.5), (55.0, 10.5, BUCK_Z0 - 0.4)],
         0.75, M["wire_black"], G["trigger"], G["buck"])
    # --- converter 5 V out -> USB-C lead -> board DC_IN (crosses behind the camera, above the HDMI ports)
    dx, dy = P(28.8, 1.0)
    ym = dy + 4.0
    bundle("Wire converter out", [(52.5, 14.5, BUCK_Z0 - 0.4), (52.5, 14.5, BUCK_Z0 - 3.0), (46.0, 22.0, 14.0),
                                  (40.0, 30.0, 22.0)], ["yellow", "black"], 0.75, G["buck"], G["usbc"])
    wire("USB-C lead", [(40.0, 30.0, 22.0), (30.0, 31.0, 27.0), (0.0, 31.0, 34.0), (-18.0, 31.0, 31.0),
                        (dx, ym + 3.5, PB_Z1 + 13.0), (dx, ym + 3.5, PB_Z1 + 7.4)], 1.6, M["wire_black"], G["usbc"], G["usbc"])
    # --- camera USB: right-angle USB-A on the lower USB 3.0 port, along the floor to the camera's connector
    mx, my = P(-3.9, 29.0)
    wire("Camera USB cable", [(mx - 6.0, my + 7.5, PB_Z1 + 4.2), (mx - 6.0, my + 10.0, PB_Z1 + 4.2),
                              (mx - 7.5, 20.0, 4.0), (-50.0, 34.0, 2.6), (-20.0, 33.8, 2.6), (-6.0, 30.0, 4.0),
                              (CAM_X, 28.5, CAM_Z - 13.5), (CAM_X, CAM_Y0 - 4.0, CAM_Z - 13.5)],
         1.5, M["wire_grey"], G["usba"], G["camera"])
    # --- add-on board wires
    top = ADD_Z1 + 0.2
    gx, gy = addon_xy(2, 7)
    bundle("Wire GPS", [(gx, gy, top), (gx, gy, top + 4.0), (gx - 8.0, gy + 6.0, 31.0), (-40.0, -12.0, 32.0),
                        (GPS_X, GPS_Y - 15.0, 32.5), (GPS_X, GPS_Y - 12.5, 33.4)],
           ["red", "black", "blue", "blue", "blue"], 0.42, G["addon"], G["gps"])
    fx, fy = addon_xy(18, 7)
    fan_c = (SOC_X + 13.0, SOC_Y - 13.0, FAN_Z0 + 3.0)
    bundle("Wire fan", [(fx, fy, top), (fx, fy, top + 4.0), (fx - 4.0, fy + 8.0, 30.0), (fan_c[0] + 3.0, fan_c[1] - 3.0, 31.0),
                        fan_c, (fan_c[0] - 1.0, fan_c[1] + 1.0, FAN_Z0 + 3.0)], ["red", "black"], 0.42, G["addon"], G["fan"])
    bx, by = addon_xy(13, 7)
    bundle("Wire button", [(bx, by, top), (bx, by, top + 3.5), (bx + 8.0, by - 0.5, 26.0), (40.0, -35.0, BTN_Z + 6.0),
                           (BTN_X - 4.0, -IY + 21.5, BTN_Z + 3.0), (BTN_X, -IY + 20.8, BTN_Z)],
           ["red", "blue", "blue", "black"], 0.42, G["addon"], G["button"])
    # --- RTC battery lead and Wi-Fi coax
    rx, ry = P(19.9, 33.4)
    bundle("Wire RTC", [(COIN_X + 8.0, COIN_Y - 6.0, COIN_Z0 + 1.6), (COIN_X + 12.0, COIN_Y - 9.0, COIN_Z0 + 1.0),
                        (-28.0, 3.0, 18.0), (rx, ry + 1.0, PB_Z1 + 7.0), (rx, ry, PB_Z1 + 3.6)],
           ["red", "black"], 0.35, G["rtc"], G["pi"])
    ux, uy = P(18.0, 53.0)
    wire("Wi-Fi coax", [(WIFI_X1 - 1.0, -IY + 1.0, 29.0), (WIFI_X1 + 3.0, -IY + 3.0, 28.0), (-34.0, -32.0, 18.0),
                        (ux, uy - 2.0, PB_Z1 + 5.0), (ux, uy, PB_Z1 + 1.4)], 0.55, M["wire_black"], G["wifi"], G["pi"])


# ----------------------------------------------------------------------------------------------------------------
# explode animation
# ----------------------------------------------------------------------------------------------------------------
# group: (offset mm at full explode, start frame, end frame)
EXPLODE = {
    # the top stack rises up and back, out of the camera's line of sight; the base drops straight down;
    # power parts slide out to +X, GPS / RTC / Wi-Fi to -X, the camera and bezel come forward
    "cup":       ((-12, -92, 110), 16, 76),
    "wedge":     ((-10, -92, 86), 20, 80),
    "shade":     ((-8, -82, 67), 24, 84),
    "lid":       ((-6, -70, 50), 28, 90),
    "base":      ((14, -4, -62), 30, 92),
    "bezel":     ((-34, 96, -26), 32, 94),
    "fan":       ((-2, -8, 40), 42, 104),
    "gps":       ((-58, -12, 34), 44, 106),
    "camera":    ((-26, 56, 16), 70, 126),
    "buck":      ((76, 4, 22), 50, 112),
    "heatsinks": ((-2, 0, 14), 54, 114),
    "addon":     ((-4, -22, 20), 56, 116),
    "pi":        ((0, 0, 0), 1, 2),
    "usbc":      ((0, 14, 6), 60, 120),
    "usba":      ((-22, 0, 0), 60, 120),
    "fuse":      ((74, 18, -2), 62, 122),
    "trigger":   ((66, -16, -16), 62, 124),
    "button":    ((14, -46, -6), 64, 124),
    "rtc":       ((-48, 8, 14), 66, 126),
    "wifi":      ((-62, -8, 0), 66, 126),
}


# parts that must lift clear before moving sideways: (intermediate offset mm, fraction of the move)
MIDS = {
    "lid":   ((0, 0, 34), 0.45),
    "shade": ((0, 0, 40), 0.42),
    "wedge": ((0, 0, 44), 0.40),
    "cup":   ((0, 0, 50), 0.40),
    "addon": ((0, 0, 12), 0.40),
}


def animate_explode():
    for name, (off, f0, f1) in EXPLODE.items():
        g = GROUPS[name]
        g.location = (0, 0, 0)
        g.keyframe_insert("location", frame=f0)
        if name in MIDS:
            mid, frac = MIDS[name]
            g.location = Vector(mid) * MM
            g.keyframe_insert("location", frame=round(f0 + frac * (f1 - f0)))
        g.location = Vector(off) * MM
        g.keyframe_insert("location", frame=f1)
    set_frame(1)


def set_frame(f):
    SCENE.frame_set(f)


# ----------------------------------------------------------------------------------------------------------------
# world, lights, camera
# ----------------------------------------------------------------------------------------------------------------
def build_world():
    w = bpy.data.worlds.new("World")
    SCENE.world = w
    try:
        w.use_nodes = True
    except Exception:
        pass
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    hdr = os.path.join(bpy.utils.system_resource("DATAFILES", path="studiolights/world"), "studio.exr")
    env.image = bpy.data.images.load(hdr)
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Rotation"].default_value[2] = math.radians(120)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["Generated"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], env.inputs["Vector"])
    bg_env = nt.nodes.new("ShaderNodeBackground")
    bg_env.inputs["Strength"].default_value = 0.12
    nt.links.new(env.outputs["Color"], bg_env.inputs["Color"])
    bg_cam = nt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs["Color"].default_value = lin(INK)
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(bg_env.outputs[0], mix.inputs[1])
    nt.links.new(bg_cam.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


FLOOR_FADE = (0.0, 0.17)    # m from the base centre: fades out gradually from the middle, gone outside


def build_floor():
    """Dark satin floor under the base that moves with it and fades to transparent toward its edges. The unit gets
    something to stand on (a contact shadow, a soft reflection, a pool of light) and the frames, rendered with a
    transparent background, still blend into the page colour. Not in the Device collection, so framing and the GLB
    ignore it."""
    m = bpy.data.materials.new("Floor")
    try:
        m.use_nodes = True
    except Exception:
        pass
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    b = nt.nodes.new("ShaderNodeBsdfPrincipled")
    b.inputs["Base Color"].default_value = lin("#15171B")
    b.inputs["Roughness"].default_value = 0.55
    b.inputs["Specular IOR Level"].default_value = 0.3
    b.inputs["Coat Weight"].default_value = 0.25
    b.inputs["Coat Roughness"].default_value = 0.2
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    ln = nt.nodes.new("ShaderNodeVectorMath")
    ln.operation = "LENGTH"
    nt.links.new(tc.outputs["Object"], ln.inputs[0])
    fade = nt.nodes.new("ShaderNodeMapRange")
    fade.interpolation_type = "SMOOTHSTEP"
    fade.inputs["From Min"].default_value, fade.inputs["From Max"].default_value = FLOOR_FADE
    fade.inputs["To Min"].default_value, fade.inputs["To Max"].default_value = 1.0, 0.0
    nt.links.new(ln.outputs["Value"], fade.inputs["Value"])
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(fade.outputs["Result"], mix.inputs["Fac"])
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(b.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    me = bpy.data.meshes.new("Floor")
    h = 0.6
    me.from_pydata([(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0)], [], [(0, 1, 2, 3)])
    me.materials.append(m)
    ob = bpy.data.objects.new("Floor", me)
    ob.location = (0, 0, (Z_BOT - 0.02) * MM)
    SCENE.collection.objects.link(ob)
    ob.parent = GROUPS["base"]   # the base stays on the floor while the other parts lift off it
    return ob


def area(name, loc, target, size, power, color=(1, 1, 1), shape="RECTANGLE", size_y=None):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = power
    ld.color = color
    ld.shape = shape
    ld.size = size
    if size_y:
        ld.size_y = size_y
    ob = bpy.data.objects.new(name, ld)
    SCENE.collection.objects.link(ob)
    ob.location = loc
    d = Vector(target) - Vector(loc)
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    return ob


LIGHT = 1.0
EXPOSURE = -0.9


def build_lights():
    """Studio setup: a soft key from front-left so the front and the right side read in different tones, a large
    top light for gradients on the white tops, a weak fill from the camera side, and two narrow strips behind for
    edge highlights against the dark page."""
    k = LIGHT
    area("Key", (-0.30, 0.36, 0.40), (0, 0, 0.03), 0.45, 12 * k, (1.0, 0.97, 0.93), size_y=0.30)
    area("Top", (0.03, -0.02, 0.60), (0, 0, 0.04), 0.60, 5.5 * k, (1, 1, 1), size_y=0.40)
    area("Fill", (0.50, 0.32, 0.26), (0, 0, 0.04), 0.50, 2.0 * k, (0.92, 0.96, 1.0))
    area("Rim L", (-0.36, -0.36, 0.26), (0, 0, 0.05), 0.40, 11 * k, (0.90, 0.95, 1.0), size_y=0.06)
    area("Rim R", (0.40, -0.30, 0.20), (0, 0, 0.05), 0.40, 7 * k, (1.0, 0.90, 0.82), size_y=0.06)


def build_camera_rig():
    tgt = bpy.data.objects.new("CamTarget", None)
    SCENE.collection.objects.link(tgt)
    cd = bpy.data.cameras.new("Camera")
    cd.lens = 70
    cd.sensor_width = 36
    cd.clip_start = 0.01
    cd.clip_end = 20
    cd.dof.use_dof = True
    cd.dof.focus_object = tgt
    cd.dof.aperture_fstop = 16.0
    cam = bpy.data.objects.new("Camera", cd)
    SCENE.collection.objects.link(cam)
    SCENE.camera = cam
    tr = cam.constraints.new("TRACK_TO")
    tr.target = tgt
    tr.track_axis = "TRACK_NEGATIVE_Z"
    tr.up_axis = "UP_Y"
    return cam, tgt


def place_camera(cam, tgt, az, el, dist, target_mm, frame=None, lens=None):
    """az: degrees from the front (+Y) toward +X; el: degrees above the horizon; dist in m."""
    t = Vector(target_mm) * MM
    a, e = math.radians(az), math.radians(el)
    cam.location = t + Vector((dist * math.cos(e) * math.sin(a), dist * math.cos(e) * math.cos(a), dist * math.sin(e)))
    tgt.location = t
    if lens:
        cam.data.lens = lens
    if frame is not None:
        cam.keyframe_insert("location", frame=frame)
        tgt.keyframe_insert("location", frame=frame)
        if lens:
            cam.data.keyframe_insert("lens", frame=frame)


SHOTS = {
    # name: (az, el, lens, fill, frame). Distance and target come from autoframe().
    "hero":          (38, 18, 70, 0.78, 1),
    "front":         (0, 5, 70, 0.78, 1),
    "back":          (145, 16, 70, 0.78, 1),
    "top":           (24, 58, 70, 0.78, 1),
    "exploded":      (30, 29, 70, 0.86, F_END),
    "exploded_side": (72, 18, 70, 0.92, F_END),
    "internals":     (32, 34, 70, 0.92, F_END),
}
# shots framed on a subset of groups
SHOT_GROUPS = {"internals": ["pi", "heatsinks", "addon", "camera", "buck", "trigger", "fuse", "button", "gps", "fan",
                             "rtc", "wifi", "usbc", "usba"]}

# animation camera keys: (frame, az, el, lens, fill); each key is auto-framed on the parts at that frame
CAM_KEYS = [
    (1, 40, 18, 70, 0.66),
    (70, 35, 25, 70, 0.86),
    (140, 30, 29, 70, 0.86),
    (F_END, 26, 30, 70, 0.86),
]


def scene_points(frame, groups=None):
    set_frame(frame)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    allowed = {GROUPS[g] for g in groups} if groups else None
    for ob in DEVICE.objects:
        if allowed is not None and ob.parent not in allowed:
            continue
        if ob.type != "MESH":   # evaluated curve bounds are unreliable; wires lie between parts anyway
            continue
        ev = ob.evaluated_get(dg)
        mw = ev.matrix_world
        pts.extend(mw @ Vector(c) for c in ev.bound_box)
    return pts


def autoframe(cam, tgt, az, el, lens, fill, frame, groups=None):
    """Choose camera distance and target so the parts at `frame` fill `fill` of the frame, centred."""
    from bpy_extras.object_utils import world_to_camera_view
    pts = scene_points(frame, groups)
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    target = (lo + hi) / 2
    dist = (hi - lo).length / 2 / (9.0 / lens) / fill
    rx, ry = SCENE.render.resolution_x, SCENE.render.resolution_y
    a, e = math.radians(az), math.radians(el)
    dirv = Vector((math.cos(e) * math.sin(a), math.cos(e) * math.cos(a), math.sin(e)))
    cam.data.lens = lens
    for _ in range(10):
        cam.location = target + dirv * dist
        tgt.location = target
        bpy.context.view_layer.update()
        pr = [world_to_camera_view(SCENE, cam, p) for p in pts]
        x0, x1 = min(p.x for p in pr), max(p.x for p in pr)
        y0, y1 = min(p.y for p in pr), max(p.y for p in pr)
        half_w = dist * 18.0 / lens
        half_h = half_w * ry / rx
        right = cam.matrix_world.col[0].xyz.normalized()
        up = cam.matrix_world.col[1].xyz.normalized()
        target += right * ((x0 + x1) / 2 - 0.5) * 2 * half_w + up * ((y0 + y1) / 2 - 0.5) * 2 * half_h
        scale = max((x1 - x0) / fill, (y1 - y0) / fill)
        dist *= scale ** 0.85
    print(f"autoframe f{frame} az{az} el{el}: dist={dist:.3f} target={tuple(round(v * 1000, 1) for v in target)} mm")
    return dist, target


def key_camera(cam, tgt, frame, dist, target, lens):
    a = cam.location.copy()
    cam.keyframe_insert("location", frame=frame)
    tgt.keyframe_insert("location", frame=frame)
    cam.data.keyframe_insert("lens", frame=frame)


# ----------------------------------------------------------------------------------------------------------------
# render settings
# ----------------------------------------------------------------------------------------------------------------
def setup_render(args):
    r = SCENE.render
    w, h = (int(x) for x in args.res.split("x"))
    r.resolution_x, r.resolution_y = w, h
    r.resolution_percentage = args.percent
    r.fps = FPS
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    SCENE.render.engine = "CYCLES"
    cy = SCENE.cycles
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "OPTIX"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = d.type == "OPTIX"
        cy.device = "GPU"
    except Exception as e:
        print("GPU setup failed, using CPU:", e)
    cy.samples = args.samples
    cy.use_adaptive_sampling = True
    cy.adaptive_threshold = 0.015
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
        cy.denoising_use_gpu = True
    except Exception:
        pass
    cy.max_bounces = 8
    cy.transparent_max_bounces = 8
    cy.caustics_reflective = False
    cy.caustics_refractive = False
    cy.blur_glossy = 1.0
    try:
        SCENE.view_settings.view_transform = "Khronos PBR Neutral"
    except Exception:
        SCENE.view_settings.view_transform = "AgX"
    SCENE.view_settings.look = "None"
    SCENE.view_settings.exposure = EXPOSURE
    SCENE.frame_start = 1
    SCENE.frame_end = F_END


# ----------------------------------------------------------------------------------------------------------------
def main():
    global LOGO
    args = parse_args()
    LOGO = load_logo()
    build_materials()
    names = ["base", "lid", "shade", "wedge", "cup", "bezel", "pi", "heatsinks", "fan", "addon", "camera", "buck",
             "trigger", "fuse", "button", "gps", "wifi", "rtc", "usbc", "usba"]
    for n in names:
        group(n)
    build_base(GROUPS["base"])
    build_lid(GROUPS["lid"])
    build_shade(GROUPS["shade"])
    build_wedge(GROUPS["wedge"])
    build_cup(GROUPS["cup"])
    build_bezel(GROUPS["bezel"])
    build_pi(GROUPS["pi"])
    build_heatsinks(GROUPS["heatsinks"])
    build_fan(GROUPS["fan"])
    build_addon(GROUPS["addon"])
    build_camera(GROUPS["camera"])
    build_buck(GROUPS["buck"])
    build_trigger(GROUPS["trigger"])
    build_fuse(GROUPS["fuse"])
    build_button(GROUPS["button"])
    build_gps(GROUPS["gps"])
    build_wifi(GROUPS["wifi"])
    build_rtc(GROUPS["rtc"])
    build_usbc_plug(GROUPS["usbc"])
    build_usba_plug(GROUPS["usba"])
    build_wires()
    build_floor()
    # scratch operands are no longer needed
    for o in list(SCRATCH.objects):
        bpy.data.objects.remove(o, do_unlink=True)
    animate_explode()
    build_world()
    build_lights()
    cam, tgt = build_camera_rig()
    setup_render(args)
    os.makedirs(args.out, exist_ok=True)

    if args.mode in ("anim", "blend", "glb", "anchors"):
        keys = []
        for f, az, el, lens, fill in CAM_KEYS:
            keys.append((f, autoframe(cam, tgt, az, el, lens, fill, f)))
        for (f, az, el, lens, fill), (_, (dist, target)) in zip(CAM_KEYS, keys):
            a_, e_ = math.radians(az), math.radians(el)
            cam.location = target + Vector((math.cos(e_) * math.sin(a_), math.cos(e_) * math.cos(a_), math.sin(e_))) * dist
            tgt.location = target
            cam.data.lens = lens
            key_camera(cam, tgt, f, dist, target, lens)
        set_frame(1)

    if args.mode == "still":
        az, el, lens, fill, frame = SHOTS[args.shot]
        if args.frame is not None:
            frame = args.frame
        autoframe(cam, tgt, az, el, lens, fill, frame, SHOT_GROUPS.get(args.shot))
        set_frame(frame)
        cam.data.dof.use_dof = frame == 1
        SCENE.render.filepath = os.path.join(args.out, f"{args.shot}.png")
        bpy.ops.render.render(write_still=True)
    elif args.mode == "anim":
        cam.data.dof.use_dof = False
        a, b = (int(x) for x in args.frames.split("-"))
        SCENE.frame_start, SCENE.frame_end = a, b
        SCENE.frame_step = args.step
        SCENE.render.filepath = os.path.join(args.out, "frames", "f_")
        bpy.ops.render.render(animation=True)
    elif args.mode == "blend":
        bpy.ops.wm.save_as_mainfile(filepath=os.path.join(args.out, "streetsmart_device.blend"))
    elif args.mode == "glb":
        import export_glb
        export_glb.export(SCENE, GROUPS, WIRES, EXPLODE, args.out, F_END)
    elif args.mode == "anchors":
        write_anchors(cam, os.path.join(args.out, "anchors.js"))


def write_anchors(cam, path):
    """Where each part lands in the last animation frame, for the web viewer's callouts: window.STREETSMART_ANCHORS =
    {frame: [w, h], parts: {group: {c: [x, y], box: [x0, y0, x1, y1]}}, all: [x0, y0, x1, y1]}, in 0..1 of the frame
    with y measured down from the top."""
    import json
    from bpy_extras.object_utils import world_to_camera_view

    def project(pts):
        pr = [world_to_camera_view(SCENE, cam, q) for q in pts]
        return [(q.x, 1.0 - q.y) for q in pr]

    parts, every = {}, []
    for g in GROUPS:
        pts = scene_points(F_END, [g])
        if not pts:
            continue
        lo = Vector((min(q.x for q in pts), min(q.y for q in pts), min(q.z for q in pts)))
        hi = Vector((max(q.x for q in pts), max(q.y for q in pts), max(q.z for q in pts)))
        (cx, cy), = project([(lo + hi) / 2])
        sp = project(pts)
        every += sp
        parts[g] = {"c": [round(cx, 4), round(cy, 4)],
                    "box": [round(min(q[0] for q in sp), 4), round(min(q[1] for q in sp), 4),
                            round(max(q[0] for q in sp), 4), round(max(q[1] for q in sp), 4)]}
    data = {"frame": [SCENE.render.resolution_x, SCENE.render.resolution_y], "parts": parts,
            "all": [round(min(q[0] for q in every), 4), round(min(q[1] for q in every), 4),
                    round(max(q[0] for q in every), 4), round(max(q[1] for q in every), 4)]}
    with open(path, "w") as f:
        f.write("// Made by build_scene.py --mode anchors: where each part sits in the last animation frame.\n")
        f.write("window.STREETSMART_ANCHORS = " + json.dumps(data, separators=(",", ":")) + ";\n")
    print(f"anchors: {len(parts)} parts -> {path}")


if __name__ == "__main__":
    main()
