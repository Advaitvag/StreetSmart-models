"""GLB export for the web viewer (called by build_scene.py --mode glb).

Parts keep their explode animation as node translations. The wires are hooked curves in Blender, which glTF
cannot carry, so each wire is baked to a mesh whose morph targets hold its shape at sample frames; the target
weights are animated so the wire stretches between parts the same way it does in the render. Everything ends
up in one animation clip ("explode", frames 1..F_END at 30 fps) that a page can play or scrub.
"""
import os

import bpy

SAMPLE_STEP = 5


def _set(scene, f):
    scene.frame_set(f)
    return bpy.context.evaluated_depsgraph_get()


def bake_wires(scene, wires, frames):
    baked = []
    for ob, _, _ in wires:
        ob.data.resolution_u = 6
        ob.data.bevel_resolution = 1
    for ob, _, _ in wires:
        dg = _set(scene, frames[0])
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), depsgraph=dg)
        me.name = ob.name
        mo = bpy.data.objects.new(ob.name, me)
        ob.users_collection[0].objects.link(mo)
        mo.shape_key_add(name="Basis", from_mix=False)
        keys = []
        for f in frames[1:]:
            dg = _set(scene, f)
            tmp = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), depsgraph=dg)
            if len(tmp.vertices) != len(me.vertices):
                raise RuntimeError(f"{ob.name}: vertex count changed at frame {f}")
            k = mo.shape_key_add(name=f"f{f:03d}", from_mix=False)
            for i, v in enumerate(tmp.vertices):
                k.data[i].co = v.co
            bpy.data.meshes.remove(tmp)
            keys.append(k)
        # hat-shaped weights: key i is 1 at its frame and fades to 0 at its neighbours' frames
        for i, k in enumerate(keys):
            j = i + 1
            k.value = 0.0
            k.keyframe_insert("value", frame=frames[j - 1])
            k.value = 1.0
            k.keyframe_insert("value", frame=frames[j])
            if j + 1 < len(frames):
                k.value = 0.0
                k.keyframe_insert("value", frame=frames[j + 1])
        mo.hide_render = True
        ob.hide_set(True)
        baked.append((ob, mo))
    return baked


def motion_frames(explode, f_end):
    lo = min(f0 for _, f0, _ in explode.values() if f0 > 2)
    hi = max(f1 for _, _, f1 in explode.values())
    frames = [1] + list(range(lo, hi, SAMPLE_STEP)) + [hi]
    return sorted(set(frames))


def export(scene, groups, wires, explode, out_dir, f_end):
    frames = motion_frames(explode, f_end)
    baked = bake_wires(scene, wires, frames)
    curves = {ob for ob, _ in baked}
    scene.frame_set(1)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    device = bpy.data.collections["Device"]
    # the rendered board artwork is a node mix glTF can't carry; export the plain solder-mask blue instead
    plain = bpy.data.materials.get("PCB blue")
    for o in device.objects:
        if plain and o.type == "MESH":
            for slot in o.material_slots:
                if slot.material and slot.material.name == "OPi PCB":
                    slot.material = plain
    for o in device.objects:
        if o in curves:
            continue
        o.select_set(True)
    path = os.path.join(out_dir, "streetsmart_device.glb")
    opts = dict(filepath=path, export_format="GLB", use_selection=True, export_apply=True, export_animations=True,
                export_animation_mode="SCENE", export_force_sampling=True, export_frame_range=True,
                export_morph=True, export_morph_normal=False, export_cameras=False, export_lights=False,
                export_yup=True, export_anim_scene_split_object=False, export_optimize_animation_size=True)
    known = bpy.ops.export_scene.gltf.get_rna_type().properties.keys()
    dropped = [k for k in opts if k not in known]
    if dropped:
        print("glTF exporter does not know:", dropped)
    bpy.ops.export_scene.gltf(**{k: v for k, v in opts.items() if k in known})
    print("wrote", path, os.path.getsize(path) // 1024, "KiB;", len(baked), "wires baked over", len(frames), "frames")
