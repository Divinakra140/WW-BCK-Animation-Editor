# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
bl_info = {
    'name': 'WW-BCK-Animation-Editor',
    'author': 'Divinakra',
    'version': (1, 1, 0),
    'blender': (2, 79, 0),
    'location': '3D View > side panel > WW Animation (in Blender 2.79: left side, press T)',
    'description': 'Opens the models of The Wind Waker with their bones, and edits or makes their animations (.bck)',
    'category': 'Import-Export',
}

import base64
import hashlib
import json
import os
import re
import struct
import tempfile
import zlib

import bpy
import numpy as np
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, IntProperty, PointerProperty, StringProperty
from mathutils import Matrix

from . import bones as bn
from . import curves as cv
from . import files as fs
from . import models

NEW = bpy.app.version >= (2, 80, 0)
Oops = fs.Oops
FPS = 30

# the game has y up, Blender has z up
SWAP = np.array([[1., 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])     # Blender to game
BACK = SWAP.T

# some characters have their head in another file
HEADS = {'p1.bdl': 'p1a_head.bdl', 'p2.bdl': 'p2head01.bdl', 'ym.bdl': 'ymhead01.bdl', 'cb.bdl': 'cb_face.bdl'}

# Link's animations are not in the file with his model
MORE = {'link.arc': ['LkAnm.arc', 'LkD00.arc', 'LkD01.arc']}

# the space the game has for one animation of Link. Most of his moves use the smallest one
LINK_ROOMS = 0x2400, 0x4800, 0xb400

LOOPS = [('0', 'Once, then hold the end', ''), ('1', 'Once, then back to the start', ''), ('2', 'Again and again', ''),
         ('3', 'Forward and back, once', ''), ('4', 'Forward and back, again and again', '')]

SOUNDS = fs.read_sounds()
NUMBERS = {n: v for v, n in SOUNDS.items()}


# ------------------------------------------------------------------------------- small helpers for all Blenders

def props(cls):
    """Blender 2.8 and newer want their properties written in another way than 2.79."""
    if NEW:
        notes = dict(cls.__dict__.get('__annotations__', {}))
        for k, v in list(cls.__dict__.items()):
            if type(v).__name__ == '_PropertyDeferred' or isinstance(v, tuple) and len(v) == 2 and callable(v[0]) and isinstance(v[1], dict):
                notes[k] = v
                delattr(cls, k)
        cls.__annotations__ = notes
    return cls


def link(context, obj):
    (context.scene.collection if NEW else context.scene).objects.link(obj)


def curves_of(data):
    a = data.animation_data
    if not a or not a.action:
        return []
    slot = getattr(a, 'action_slot', None)
    if slot is None:
        return a.action.fcurves
    # since Blender 4.4 one action can move several things, each has its own slot
    bags = [s.channelbag(slot) for l in a.action.layers for s in l.strips]
    return [f for b in bags if b for f in b.fcurves]


def to_blender(p):
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], -1)


def keys(data, path, a, limit, first=0, owner=None):
    """Writes the numbers of every step as a few keys with handles, so they are easy to change."""
    a = np.asarray(a, float).reshape(len(a), -1)
    many = a.shape[1] > 1
    full = data.path_from_id(path) if owner else path
    a = a.astype(float)
    if np.abs(a - a[0]).max() < limit / 5:
        setattr(data, path, a[0] if many else a[0, 0])
        data.keyframe_insert(path, frame=first)
        return
    cuts = [0] + cv.find_cuts(a, limit) + [len(a)]
    points = []
    for s, e in zip(cuts, cuts[1:]):
        k = cv.fit(a[s:e], limit)
        for i, (t, v, before, after) in enumerate(k):
            left = (t - k[i - 1][0]) / 3 if i else 1
            right = (k[i + 1][0] - t) / 3 if i + 1 < len(k) else 1
            points.append((s + t + first, v, before, after, left, right, i + 1 == len(k) and e < len(a)))
    setattr(data, path, a[0] if many else a[0, 0])
    data.keyframe_insert(path, frame=points[0][0])
    for f in curves_of(owner or data):
        if f.data_path != full:
            continue
        c = f.array_index if many else 0
        f.keyframe_points.add(len(points) - 1)
        for p, (t, v, before, after, left, right, cut) in zip(f.keyframe_points, points):
            p.co = t, v[c]
            p.handle_left_type = p.handle_right_type = 'FREE'
            p.handle_left = t - left, v[c] - before[c] * left
            p.handle_right = t + right, v[c] + after[c] * right
            p.interpolation = 'CONSTANT' if cut else 'BEZIER'
        f.update()


def move_mode(context, mode):
    if context.object and context.object.mode != mode:
        bpy.ops.object.mode_set(mode=mode)


def activate(context, obj):
    for x in context.scene.objects:
        x.select_set(x == obj) if NEW else setattr(x, 'select', x == obj)
    if NEW:
        context.view_layer.objects.active = obj
    else:
        context.scene.objects.active = obj


# ------------------------------------------------------------------------------- making things in Blender

def make_picture(p):
    data = p.png()
    mark = '%08x' % (zlib.crc32(data) & 0xffffffff)
    old = next((i for i in bpy.data.images if i.get('wwa_mark') == mark), None)
    if old:
        return old
    fd, path = tempfile.mkstemp('.png')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
        im = bpy.data.images.load(path)
        im.pack()
        im.name = 'wwa ' + p.name
        im['wwa_mark'] = mark
    finally:
        os.remove(path)
    return im


def make_material(name, im):
    m = bpy.data.materials.new('wwa ' + name)
    if NEW:
        m.use_nodes = True
        t = m.node_tree
        s = next((n for n in t.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if im and s:
            n = t.nodes.new('ShaderNodeTexImage')
            n.image, n.location = im, (-300, 300)
            t.links.new(n.outputs['Color'], s.inputs['Base Color'])
            t.links.new(n.outputs['Alpha'], s.inputs['Alpha'])
            t.nodes.active = n
            if hasattr(m, 'blend_method'):
                m.blend_method = 'CLIP'
        if s and 'Roughness' in s.inputs:
            s.inputs['Roughness'].default_value = 1
    else:
        m.specular_intensity = 0
        m.use_transparent_shadows = True
        if im:
            x = bpy.data.textures.new('wwa ' + name, 'IMAGE')
            x.image = im
            slot = m.texture_slots.add()
            slot.texture, slot.texture_coords = x, 'UV'
            slot.use_map_alpha = True
            m.use_transparency, m.alpha = True, 0
    return m


def make_mesh(name, parts, faces):
    points = to_blender(np.concatenate([m.pose() for m, _ in parts]))
    mesh = bpy.data.meshes.new('wwa ' + name)
    tris, uvs, mats, images, at, first = [], [], [], [], 0, 0
    for (model, _), (f, uv, ma) in zip(parts, faces):
        tris += [[x + at for x in t] for t in f]
        uvs.append(uv)
        mats += [x + first for x in ma]
        for n, info in model.material:
            try:
                im = make_picture(model.picture(info)) if info else None
            except (ValueError, IndexError):
                im = None
            images.append(im)
            mesh.materials.append(make_material(n, im))
        at += len(model.which)
        first += len(model.material)
    mesh.from_pydata([tuple(p) for p in points.tolist()], [], tris)
    if tris:
        uv = np.concatenate(uvs)
        uv[:, 1] = 1 - uv[:, 1]
        if NEW:
            mesh.uv_layers.new(name='UVMap')
        else:
            mesh.uv_textures.new('UVMap')
        mesh.uv_layers[0].data.foreach_set('uv', uv.astype(np.float32).ravel())
        mesh.polygons.foreach_set('material_index', mats)
        mesh.polygons.foreach_set('use_smooth', [True] * len(tris))
        if not NEW:
            for face, m in zip(mesh.uv_textures[0].data, mats):
                face.image = images[m]
    mesh.update()
    return mesh


def make_rig(context, title, parts):
    """The bones of a model, and its skin that hangs on them."""
    first = parts[0][0]
    faces = [model.mesh() for model, _ in parts]
    skeleton = bn.Skeleton(first)
    arm = bpy.data.objects.new(title + ' bones', bpy.data.armatures.new(title + ' bones'))
    link(context, arm)
    activate(context, arm)
    bpy.ops.object.mode_set(mode='EDIT')
    edit, made = arm.data.edit_bones, [None] * len(skeleton.parent)
    for j in skeleton.order():
        b = made[j] = edit.new(first.joint_names[j] or 'bone %d' % j)
        b.head, b.tail = (0, 0, 0), (0, skeleton.long[j], 0)
        b.matrix = Matrix((BACK @ skeleton.rest[j]).tolist())
        if skeleton.parent[j] >= 0:
            b.parent = made[skeleton.parent[j]]
            if first.alone[j]:
                if hasattr(b, 'inherit_scale'):
                    b.inherit_scale = 'NONE_LEGACY'         # the way it always was
                else:
                    b.use_inherit_scale = False
    names = [b.name for b in made]
    bpy.ops.object.mode_set(mode='OBJECT')
    arm['wwa_kind'], arm['wwa_bones'] = 'bones', json.dumps(names)
    if NEW:
        arm.data.display_type, arm.show_in_front = 'STICK', True
    else:
        arm.data.draw_type, arm.show_x_ray = 'STICK', True
    points, weights = skeleton.skin(parts)
    mesh = make_mesh(title, parts, faces)
    mesh.vertices.foreach_set('co', to_blender(points).astype(np.float32).ravel())
    skin = bpy.data.objects.new(title + ' skin', mesh)
    link(context, skin)
    # only the bones can be clicked
    skin['wwa_kind'], skin.parent, skin.hide_select = 'skin', arm, True
    groups, same = [skin.vertex_groups.new(name=n) for n in names], {}
    for i, w in enumerate(weights):
        for j, k in w:
            same.setdefault((j, k), []).append(i)
    for (j, k), v in same.items():
        groups[j].add(v, k, 'ADD')
    skin.modifiers.new('bones', 'ARMATURE').object = arm
    return arm


def rest_of(arm):
    """How the bones really lie in Blender, in the directions of the game."""
    return [bn.rigid(SWAP @ np.array(arm.data.bones[n].matrix_local, float)) for n in json.loads(arm['wwa_bones'])]


def pose_keys(arm, m, exact):
    """Gives every bone its keys. m: own matrices [bone, frame, 4, 4]"""
    for n, a in zip(json.loads(arm['wwa_bones']), m):
        b = arm.pose.bones[n]
        b.rotation_mode = 'QUATERNION'
        size, turn, place = bn.apart(a)
        keys(b, 'rotation_quaternion', bn.quaternions(turn), exact * .4, 0, arm)
        # every bone has a key for its place, so moving it later doesn't change the frames before
        keys(b, 'location', place if np.abs(place).max() > .01 else place * 0, .01, 0, arm)
        if np.abs(size - 1).max() > .001:
            keys(b, 'scale', size, .001, 0, arm)
        else:
            b.scale = 1, 1, 1


def read_pose(context, arm, frames):
    """Where all bones are at these frames, with everything that pulls at them: [frame, bone, 4, 4]"""
    scene, names, old = context.scene, json.loads(arm['wwa_bones']), context.scene.frame_current
    gone = [n for n in names if n not in arm.data.bones]
    if gone:
        raise Oops('the bone "%s" is gone. The game needs all of them, with their old names' % gone[0])
    out = np.empty((len(frames), len(names), 4, 4))
    rest = arm.data.pose_position
    arm.data.pose_position = 'POSE'
    try:
        for k, f in enumerate(frames):
            scene.frame_set(f)
            a = arm.evaluated_get(context.evaluated_depsgraph_get()) if NEW else arm
            for i, n in enumerate(names):
                out[k, i] = SWAP @ np.array(a.pose.bones[n].matrix, float)
    finally:
        arm.data.pose_position = rest
        scene.frame_set(old)
    return out


def views(arm, height):
    """The models are big in Blender, so the views have to see far, and should look at the new one."""
    for screen in bpy.data.screens:
        for area in screen.areas:
            for v in area.spaces:
                if v.type != 'VIEW_3D':
                    continue
                v.clip_start, v.clip_end = 1, 200000
                if NEW:
                    v.shading.color_type = 'TEXTURE'
                else:
                    v.show_textured_solid = True
                if v.region_3d:
                    v.region_3d.view_location = arm.location[0], arm.location[1], height / 2
                    v.region_3d.view_distance = height * 2.5


# ------------------------------------------------------------------------------- the files

def own_folder(path):
    """Where your animations for this file go."""
    return os.path.splitext(path)[0] + ' animations'


def is_arc(path):
    return path.lower().endswith('.arc')


def in_game(path):
    """If this file is inside of an extracted game."""
    return bool(re.search(r'[\\/]files[\\/]res[\\/]', os.path.abspath(path), re.I))


def backups(path):
    """The copies of this file from before it was replaced, the oldest one first."""
    folder, (base, end) = os.path.join(own_folder(path), 'backup'), os.path.splitext(os.path.basename(path))
    out = []
    while os.path.isfile(os.path.join(folder, '%s%s%s' % (base, ' %d' % (len(out) + 1) if out else '', end))):
        out.append(os.path.join(folder, '%s%s%s' % (base, ' %d' % (len(out) + 1) if out else '', end)))
    return out


def as_it_was(path, name):
    """An animation the way it was before you replaced the file, or None."""
    for p in backups(path)[:1] + [path]:
        b = file_in(open_arc(p), name)
        if b is not None:
            return b


def file_in(arc, name):
    return next((fs.unpack_yaz0(f['data']) for f in arc.real() if f['name'].lower() == name.lower()), None)


def open_arc(path):
    if not os.path.isfile(path):
        raise Oops('%s isn\'t there any more: %s' % (os.path.basename(path), path))
    return fs.Arc(fs.read(path))


def look_at(b):
    """Only the beginning of a .bck: (joints, last frame), or None."""
    b = fs.unpack_yaz0(b, 64)
    if b[:8] != b'J3D1bck1' or len(b) < 0x30:
        return None
    length, joints = struct.unpack_from('>HH', b, 0x2a)
    return joints, length


def moves_in(path):
    """All animations of a file: [(name, where it is, is it yours, joints, last frame)]"""
    out = {}
    if is_arc(path):
        for f in open_arc(path).real():
            v = look_at(f['data']) if f['name'].lower().endswith('.bck') else None
            if v:
                out[f['name'].lower()] = (f['name'], path, False) + v
    elif path.lower().endswith('.bck') and os.path.isfile(path):
        v = look_at(fs.read(path))
        if v:
            out[os.path.basename(path).lower()] = (os.path.basename(path), path, False) + v
    own = own_folder(path)
    for n in sorted(os.listdir(own)) if not path.lower().endswith('.bck') and os.path.isdir(own) else []:
        v = look_at(fs.read(os.path.join(own, n))) if n.lower().endswith('.bck') and not n.startswith('.') else None
        if v:
            out[n.lower()] = (n, path, True) + v
    return [out[k] for k in sorted(out)]


def models_in(path):
    """The names of all models of a file."""
    if not is_arc(path):
        return [os.path.basename(path)]
    return sorted(f['name'] for f in open_arc(path).real() if f['name'].lower()[-4:] in ('.bdl', '.bmd'))


def read_model(path, name):
    b = file_in(open_arc(path), name) if is_arc(path) else fs.unpack_yaz0(fs.read(path))
    if not b:
        raise Oops('the model %s is not in %s' % (name, os.path.basename(path)))
    try:
        return models.Model(b)
    except (ValueError, IndexError, KeyError, struct.error):
        raise Oops('the model %s can\'t be read' % name)


def parts_of(path, name):
    """The model, and its head if that is another file: [(model, joint it hangs on)]"""
    out = [(read_model(path, name), None)]
    head = HEADS.get(name.lower())
    if head and is_arc(path):
        on = next((i for i, n in enumerate(out[0][0].joint_names) if 'head' in n.lower()), None)
        if on is not None and head in [n.lower() for n in models_in(path)]:
            out.append((read_model(path, head), on))
    return out


def best_model(path, moves):
    """The model that most animations of the file are made for."""
    names, best = models_in(path), None
    if not names:
        raise Oops('there is no model in %s. If it has the animations of a character, open the file with the model first, '
                   'and then use "More animations"' % os.path.basename(path))
    if len(names) == 1:
        return names[0]
    arc = open_arc(path)
    for n in names:
        b, p, count = file_in(arc, n), 32, 0
        while p + 10 <= len(b):
            tag, size = struct.unpack_from('>4sI', b, p)
            if tag == b'JNT1':
                count = struct.unpack_from('>H', b, p + 8)[0]
            if size < 8 or tag == b'JNT1':
                break
            p += size
        score = sum(m[3] == count for m in moves) if count > 1 else 0, count
        if best is None or score > best[0]:
            best = score, n
    return best[1]


# ------------------------------------------------------------------------------- the model and animation that are open

def rigs(scene):
    return [o for o in scene.objects if o.get('wwa_kind') == 'bones' and o.type == 'ARMATURE']


def rig(context):
    """The model you work on: the selected one, or the last one."""
    o = context.object
    if o and o.get('wwa_kind') == 'skin':
        o = o.parent
    if o and o.get('wwa_kind') == 'bones' and o.type == 'ARMATURE':
        return o
    return (rigs(context.scene) or [None])[-1]


def action_of(arm):
    a = arm.animation_data.action if arm and arm.animation_data else None
    return a if a and 'wwa_name' in a else None


def fill_list(arm):
    """Reads the list of animations again. Gives how many there are for other models."""
    mine, other = len(json.loads(arm['wwa_bones'])), 0
    now = arm.wwa_moves[arm.wwa_index].name if 0 <= arm.wwa_index < len(arm.wwa_moves) else ''
    arm.wwa_moves.clear()
    for path in json.loads(arm['wwa_sources']):
        try:
            found = moves_in(path)
        except (Oops, OSError):
            continue
        for name, p, own, joints, length in found:
            if joints != mine:
                other += 1
                continue
            m = arm.wwa_moves.add()
            m.name, m.path, m.own, m.length = name, p, own, length
    arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.name == now), 0)
    return other


SOUND_NAME = re.compile(r'^(?:(\d+) )?(JA_\w+|0x[0-9A-Fa-f]+)$')


def sounds_now(scene, action):
    """The sounds of an animation, with what was done to their markers: [[frame, sound, other bytes]]"""
    old, out = json.loads(action.get('wwa_sounds', '[]')), []
    for m in scene.timeline_markers:
        x = SOUND_NAME.match(m.name)
        number = (NUMBERS.get(x.group(2)) if x.group(2)[:2] == 'JA' else int(x.group(2), 16)) if x else None
        if number is None:
            continue
        i = int(x.group(1) or 0) - 1
        frame, rest = m.frame, models.NEW_SOUND.hex()
        if 0 <= i < len(old):
            rest = old[i][2]
            if int(round(old[i][0])) == m.frame:
                frame = old[i][0]
        out.append([max(frame, 0), number, rest])
    return sorted(out)


def leave(scene, action):
    """Remembers what the timeline says about an animation, before another one is opened."""
    action['wwa_length'] = scene.frame_end
    action['wwa_sounds'] = json.dumps(sounds_now(scene, action))


def enter(scene, action):
    scene.wwa_now = action
    scene.render.fps, scene.render.fps_base = FPS, 1
    scene.frame_start, scene.frame_end = 0, int(action['wwa_length'])
    for m in [m for m in scene.timeline_markers if SOUND_NAME.match(m.name)]:
        scene.timeline_markers.remove(m)
    for i, (frame, number, _) in enumerate(json.loads(action['wwa_sounds'])):
        scene.timeline_markers.new('%d %s' % (i + 1, SOUNDS.get(number, '0x%X' % number)), frame=int(round(frame)))


def settle(context, arm):
    """The timeline belongs to one animation. When another model or animation was chosen, it changes over."""
    scene, action = context.scene, action_of(arm)
    if action and scene.wwa_now != action:
        if scene.wwa_now and 'wwa_name' in scene.wwa_now:
            leave(scene, scene.wwa_now)
        enter(scene, action)
    return action


def use_action(context, arm, action):
    scene = context.scene
    if scene.wwa_now and 'wwa_name' in scene.wwa_now:
        leave(scene, scene.wwa_now)
        scene.wwa_now = None
    data = arm.animation_data or arm.animation_data_create()
    data.action = action
    # since Blender 4.4 an action has slots
    if getattr(data, 'action_slot', 1) is None and len(data.action_suitable_slots):
        data.action_slot = data.action_suitable_slots[0]
    for b in arm.pose.bones:
        b.rotation_mode = 'QUATERNION'
        b.location, b.rotation_quaternion, b.scale = (0, 0, 0), (1, 0, 0, 0), (1, 1, 1)


def new_action(context, arm, name, path, m, exact, length, loop, sounds, base):
    a = bpy.data.actions.new(name)
    a.use_fake_user = True
    use_action(context, arm, a)
    pose_keys(arm, m, exact)
    a['wwa_name'], a['wwa_path'], a['wwa_rig'] = name, path, arm['wwa_model']
    a['wwa_length'], a['wwa_sounds'], a['wwa_base'] = length, json.dumps(sounds), base
    a.wwa_loop = str(loop) if str(loop) in dict((x[0], 1) for x in LOOPS) else '2'
    enter(context.scene, a)
    context.scene.frame_set(0)
    return a


def skeleton_of(arm):
    model = read_model(arm['wwa_file'], arm['wwa_model'])
    if len(model.parent) != len(json.loads(arm['wwa_bones'])):
        raise Oops('the model in %s changed since you opened it. Please open it again' % os.path.basename(arm['wwa_file']))
    return bn.Skeleton(model)


def play_mode(context, arm):
    move_mode(context, 'OBJECT')
    activate(context, arm)
    bpy.ops.object.mode_set(mode='POSE')


def add_model(context, path, name, sources):
    parts = parts_of(path, name)
    if context.object:
        move_mode(context, 'OBJECT')
    right = max([o.location[0] + o.get('wwa_wide', 0) for o in rigs(context.scene)] or [None], key=lambda x: x if x is not None else 0)
    arm = make_rig(context, os.path.splitext(name)[0], parts)
    arm['wwa_file'], arm['wwa_model'], arm['wwa_sources'] = path, name, json.dumps(sources)
    p = parts[0][0].pose()
    wide = float(max(np.abs(p[:, 0]).max() * 1.5, 10)) if len(p) else 50
    arm['wwa_wide'] = wide
    if right is not None:
        arm.location[0] = right + wide
    views(arm, float(max(p[:, 1].max(), 20)) if len(p) else 100)
    return arm


# ------------------------------------------------------------------------------- saving

def saved_moves(path):
    """The .bck files in your folder for this .arc: {name: bytes}"""
    folder = own_folder(path)
    return {n: fs.read(os.path.join(folder, n)) for n in sorted(os.listdir(folder)) if n.lower().endswith('.bck') and not n.startswith('.')} \
        if os.path.isdir(folder) else {}


def new_file(path):
    """Where the separate .arc goes."""
    return os.path.join(own_folder(path), 'new', os.path.basename(path))


def into_arc(path, name, data, force):
    """The .arc with all your animations in it. Gives (the .arc or None, what to tell)."""
    arc, out, notes = open_arc(path), new_file(path), []
    before = {f['name'].lower() for f in open_arc(out).real()} if os.path.isfile(out) else set()
    there = {f['name'].lower() for f in arc.real()}
    # in the files of cutscenes the game looks for a movement by its name or number, everywhere else by its place in the list
    free = re.match(r'demo\d+\.arc$', os.path.basename(path), re.I)
    put, every = False, {n: b for n, b in saved_moves(path).items() if n.lower() != name.lower()}
    every[name] = data
    for n in sorted(every):
        now = n == name
        if n.lower() not in there and not (free or force and now or n.lower() in before or not arc.moves_others('bck')):
            if now:
                notes.append('%s is not in the .arc, because %s has no animation with this name, and a new one would break the others. '
                             'Use the name of the one you want to replace' % (n, os.path.basename(path)))
            continue
        arc.put(n, every[n])
        put = put or now
    return arc if put else None, notes


def replace_file(scene, path, data, backup):
    """Writes over the .arc you opened. Gives where the copy of the old one is, or None."""
    wrote, old, safe = json.loads(scene.get('wwa_wrote', '{}')), fs.read(path), None
    # no new copy for each save, only when the file is not the one that was written here the last time
    if backup and wrote.get(path) != hashlib.md5(old).hexdigest():
        have = backups(path)
        safe = next((p for p in have if fs.read(p) == old), None)
        if safe is None:
            base, end = os.path.splitext(os.path.basename(path))
            safe = os.path.join(own_folder(path), 'backup', '%s%s%s' % (base, ' %d' % (len(have) + 1) if have else '', end))
            if not os.path.isdir(os.path.dirname(safe)):
                os.makedirs(os.path.dirname(safe))
            fs.write(safe, old)
            if fs.read(safe) != old:
                raise Oops('the backup could not be written, so %s was not changed' % os.path.basename(path))
    fs.write(path, data)
    wrote[path] = hashlib.md5(data).hexdigest()
    scene['wwa_wrote'] = json.dumps(wrote)
    return safe


def target_of(arm, name, path=''):
    """The file an animation with this name belongs to: where it is now, or the file of the model."""
    every = [m.path for m in arm.wwa_moves if is_arc(m.path)]
    same = [m.path for m in arm.wwa_moves if m.name.lower() == name.lower() and is_arc(m.path)]
    if path in same or not same and is_arc(path):
        return path
    # something new goes where the most animations of this model are
    return (same or sorted(set(every), key=every.count, reverse=True) or [arm['wwa_file']])[0]


def link_room(path, name):
    """The bytes the game has for this animation of Link, or None if it isn't his."""
    if not re.match(r'(lkanm|lkd0\d)\.arc$', os.path.basename(path), re.I):
        return None
    if os.path.basename(path).lower() != 'lkanm.arc':
        return LINK_ROOMS[-1]
    old = as_it_was(path, name)
    return next((x for x in LINK_ROOMS if old is None or len(old) <= x), LINK_ROOMS[-1])


def save_move(context, arm, title, where, force, backup=True):
    """Writes the .bck and the new .arc. where: copy, game or bck. Gives (what to tell, is it a warning)."""
    action, scene = settle(context, arm), context.scene
    title = re.sub(r'\.bck$', '', title.strip(), flags=re.I)
    if not re.match(r'^[a-zA-Z0-9_]{1,40}$', title):
        raise Oops('the name can only have letters, numbers and _')
    name, length = title + '.bck', scene.frame_end
    # the name stays written like in the game
    name = next((m.name for m in arm.wwa_moves if m.name.lower() == name.lower()), name)
    path = target_of(arm, name, action['wwa_path'])
    skeleton = skeleton_of(arm)
    base = models.Movement(base64.b64decode(action['wwa_base'])) if action.get('wwa_base') else None
    if not len(curves_of(arm)):
        raise Oops('this animation has no keys. Turn some bones and press I')
    sounds = [(f, n, bytes.fromhex(rest)) for f, n, rest in sounds_now(scene, action)]
    kind = base.sound[0] if base and base.sound else 0xc00
    numbers = skeleton.from_bones(read_pose(context, arm, range(length + 1)), rest_of(arm), base)
    try:
        data = skeleton.pack(*numbers, loop=int(action.wwa_loop), sound=(kind, sounds) if sounds or base and base.sound else None)
    except (ValueError, struct.error):
        raise Oops('this animation is too long for one file. Make it shorter')
    room, warn = link_room(path, name) if is_arc(path) else None, []
    if room and len(data) > LINK_ROOMS[-1]:
        raise Oops('this animation needs %.1f KB, and the game never has more than %d KB for one animation of Link. Make it shorter' %
                   (len(data) / 1024, LINK_ROOMS[-1] // 1024))
    if room and len(data) > room:
        warn.append('It has %.1f KB, but the game may only have %d KB for this one, and then it breaks. Make it shorter or simpler' % (len(data) / 1024, room // 1024))
    folder, file = own_folder(path), os.path.basename(path)
    arc, more = into_arc(path, name, data, force) if where != 'bck' and is_arc(path) else (None, [])
    warn += more
    replaced = arc is not None and where == 'game'
    if replaced:
        safe = replace_file(scene, path, arc.build(), backup)
        said = 'It is in %s now.' % path
        said += ' The old one is in %s' % safe if safe else ''
        if not in_game(path):
            warn.append('This file is not inside of an extracted game, so copy it into yours')
    # your folder has the newest one too, but it isn't made only for a file that was replaced
    if not replaced or any(n.lower() == name.lower() for n in saved_moves(path)):
        if not os.path.isdir(folder):
            os.makedirs(folder)
        fs.write(os.path.join(folder, name), data)
    if not replaced and arc is not None:
        out = new_file(path)
        if not os.path.isdir(os.path.dirname(out)):
            os.makedirs(os.path.dirname(out))
        fs.write(out, arc.build())
        said = 'Your game is not changed yet. Copy the new %s into it, from %s' % (file, os.path.dirname(out))
    elif not replaced:
        said = 'It is in %s' % folder
    action['wwa_name'], action['wwa_path'] = name, path
    leave(scene, action)
    enter(scene, action)
    fill_list(arm)
    arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.name == name and m.path == path), arm.wwa_index)
    said = 'Saved %s, %d frames, %.1f KB. ' % (name, length, len(data) / 1024.) + said
    return said + ''.join('. ' + w for w in warn), bool(warn)


# ------------------------------------------------------------------------------- buttons

class Button:
    bl_options = {'REGISTER', 'UNDO'}
    kind = 'INFO'

    def execute(self, context):
        try:
            r = self.go(context)
        except (Oops, OSError) as e:
            s = str(e)
            self.report({'ERROR'}, s[:1].upper() + s[1:] + '.')
            return {'CANCELLED'}
        if r:
            self.report({self.kind}, r)
        return {'FINISHED'}


class WithModel(Button):
    @classmethod
    def poll(cls, context):
        return rig(context) is not None


class WithMove(Button):
    @classmethod
    def poll(cls, context):
        return action_of(rig(context)) is not None


@props
class WWA_Move(bpy.types.PropertyGroup):
    name = StringProperty()
    path = StringProperty()
    own = BoolProperty()
    length = IntProperty()


class WWA_UL_moves(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        now = action_of(data)
        is_now = now is not None and now['wwa_name'] == item.name and now['wwa_path'] == item.path
        # in Blender 2.79 the panel is narrow, and the name is what counts
        r = layout.split(factor=.8) if NEW else layout.split(percentage=.8)
        r.label(text=os.path.splitext(item.name)[0], icon='PLAY' if is_now else 'FILE_TICK' if item.own else 'ACTION')
        s = r.row()
        s.alignment = 'RIGHT'
        s.label(text='%d' % item.length)


@props
class WWA_OT_open(Button, bpy.types.Operator):
    """Opens a model of the game with its bones and animations. Pick an .arc file from files/res/Object of your extracted game, or a .bdl or .bmd model"""
    bl_idname = 'wwa.open'
    bl_label = 'Open a model'
    filepath = StringProperty(subtype='FILE_PATH')
    filter_glob = StringProperty(default='*.arc;*.bdl;*.bmd', options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def go(self, context):
        path = os.path.abspath(bpy.path.abspath(self.filepath))
        if not os.path.isfile(path) or path.lower()[-4:] not in ('.arc', '.bdl', '.bmd'):
            raise Oops('please pick an .arc file, or a .bdl or .bmd model')
        folder, sources = os.path.dirname(path), [path]
        for n in MORE.get(os.path.basename(path).lower(), []):
            if os.path.isfile(os.path.join(folder, n)):
                sources.append(os.path.join(folder, n))
        moves = [m for p in sources for m in moves_in(p)]
        arm = add_model(context, path, best_model(path, moves), sources)
        other = fill_list(arm)
        play_mode(context, arm)
        if len(sources) == 1 and os.path.basename(path).lower() in MORE:
            self.kind = 'WARNING'
            return 'Opened Link, but LkAnm.arc with his animations is not in the same folder. Use "More animations" to pick it'
        return 'Opened %s with %d bones and %d animations%s' % (arm['wwa_model'], len(json.loads(arm['wwa_bones'])), len(arm.wwa_moves),
                                                               ' (%d more are for other models)' % other if other else '')


# Blender forgets the words in a list if nobody else keeps them
LISTS = {}


def model_items(self, context):
    arm = rig(context)
    if arm and LISTS.get('of') != arm['wwa_file']:
        try:
            LISTS['model'], LISTS['of'] = [(n, n, '') for n in models_in(arm['wwa_file'])], arm['wwa_file']
        except (Oops, OSError):
            LISTS['model'] = []
    return LISTS.get('model') or [('-', 'the file is gone', '')]


@props
class WWA_OT_model(WithModel, bpy.types.Operator):
    """Shows another model of the same .arc file, with its own bones and animations"""
    bl_idname = 'wwa.model'
    bl_label = 'Another model of this file'
    model = EnumProperty(name='Model', items=model_items)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def go(self, context):
        old = rig(context)
        if self.model == '-':
            raise Oops('%s isn\'t there any more' % os.path.basename(old['wwa_file']))
        arm = add_model(context, old['wwa_file'], self.model, json.loads(old['wwa_sources']))
        fill_list(arm)
        play_mode(context, arm)
        return 'Opened %s with %d bones and %d animations' % (self.model, len(json.loads(arm['wwa_bones'])), len(arm.wwa_moves))


@props
class WWA_OT_more(WithModel, bpy.types.Operator):
    """Adds the animations of another .arc file, or a single .bck, to the list. Only the ones that fit this model are shown"""
    bl_idname = 'wwa.more'
    bl_label = 'More animations'
    filepath = StringProperty(subtype='FILE_PATH')
    filter_glob = StringProperty(default='*.arc;*.bck', options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def go(self, context):
        arm, path = rig(context), os.path.abspath(bpy.path.abspath(self.filepath))
        if not os.path.isfile(path) or path.lower()[-4:] not in ('.arc', '.bck'):
            raise Oops('please pick an .arc file or a .bck file')
        found, mine = moves_in(path), len(json.loads(arm['wwa_bones']))
        if not found:
            raise Oops('there are no animations in %s' % os.path.basename(path))
        fit = [m for m in found if m[3] == mine]
        if not fit:
            raise Oops('no animation in %s fits this model. The model has %d bones, and they are made for %s' % (
                os.path.basename(path), mine, ', '.join(str(x) for x in sorted({m[3] for m in found})[:6])))
        sources = json.loads(arm['wwa_sources'])
        if path not in sources:
            arm['wwa_sources'] = json.dumps(sources + [path])
        fill_list(arm)
        arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.path == path), arm.wwa_index)
        return 'Added %d animations from %s' % (len(fit), os.path.basename(path))


def load_move(context, arm, item, original=False):
    """Reads an animation and gives it to the bones."""
    name, path = item.name, item.path
    if item.own and not original:
        b = fs.read(os.path.join(own_folder(path), name))
    else:
        b = (as_it_was if original else lambda p, n: file_in(open_arc(p), n))(path, name) if is_arc(path) else fs.unpack_yaz0(fs.read(path))
    if b is None:
        raise Oops('%s is only in your own folder, the game has no original of it' % name)
    try:
        move = models.Movement(b)
    except (ValueError, IndexError, struct.error):
        raise Oops('%s can\'t be read' % name)
    skeleton = skeleton_of(arm)
    m = skeleton.to_bones(move, range(move.length + 1), rest_of(arm))[0]
    sounds = [[f, n, rest.hex()] for f, n, rest in (move.sound[1] if move.sound else [])]
    return new_action(context, arm, name, path, m, skeleton.exact(), move.length, move.loop, sounds, base64.b64encode(b).decode('ascii'))


def opened(arm, item):
    """This animation, if it was opened before in this .blend file."""
    return next((a for a in bpy.data.actions if a.get('wwa_name') == item.name and a.get('wwa_path') == item.path and
                 a.get('wwa_rig') == arm['wwa_model']), None)


class WithItem(WithModel):
    @classmethod
    def poll(cls, context):
        arm = rig(context)
        return arm is not None and 0 <= arm.wwa_index < len(arm.wwa_moves)


@props
class WWA_OT_load(WithItem, bpy.types.Operator):
    """Lets the bones do the animation that is selected in the list. If you opened it before, you get it back the way you left it"""
    bl_idname = 'wwa.load'
    bl_label = 'Open this animation'

    def go(self, context):
        arm = rig(context)
        item = arm.wwa_moves[arm.wwa_index]
        settle(context, arm)
        a = opened(arm, item)
        if a:
            use_action(context, arm, a)
            enter(context.scene, a)
            context.scene.frame_set(0)
        else:
            a = load_move(context, arm, item)
        play_mode(context, arm)
        n = len(json.loads(a['wwa_sounds']))
        return 'Opened %s, %.2f seconds%s' % (item.name, a['wwa_length'] / float(FPS), ', with %d sounds in the timeline' % n if n else '')


@props
class WWA_OT_fresh(WithItem, bpy.types.Operator):
    """Reads the selected animation from the file again. What you changed in Blender and didn't save is lost"""
    bl_idname = 'wwa.fresh'
    bl_label = 'Start over'
    which = EnumProperty(name='Read', items=[('own', 'The last one you saved', 'If you never saved it, this is the one of the game'),
                                             ('game', 'The original of the game', 'The one in the .arc file you opened, or in its backup if you replaced it')])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def go(self, context):
        arm = rig(context)
        item = arm.wwa_moves[arm.wwa_index]
        name = item.name
        settle(context, arm)
        old = opened(arm, item)
        load_move(context, arm, item, self.which == 'game')
        if old:
            title = old.name
            bpy.data.actions.remove(old)
            action_of(arm).name = title
        play_mode(context, arm)
        return '%s is the way it was in the file again' % name


@props
class WWA_OT_new(WithModel, bpy.types.Operator):
    """Starts a new animation for this model"""
    bl_idname = 'wwa.new'
    bl_label = 'New animation'
    title = StringProperty(name='Name', default='my_move', description='Letters, numbers and _. To replace an animation of the game, use its name')
    length = IntProperty(name='Last frame', default=30, min=1, max=30000, description='The game plays 30 frames in a second')
    start = EnumProperty(name='Start with', items=[('now', 'The pose you see now', ''), ('rest', 'The resting pose of the model', '')])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def go(self, context):
        arm, scene = rig(context), context.scene
        title = re.sub(r'\.bck$', '', self.title.strip(), flags=re.I)
        if not re.match(r'^[a-zA-Z0-9_]{1,40}$', title):
            raise Oops('the name can only have letters, numbers and _')
        settle(context, arm)
        skeleton, rest, pose = skeleton_of(arm), rest_of(arm), None
        if self.start == 'now':
            pose = Still(*[x[0] for x in skeleton.from_bones(read_pose(context, arm, [scene.frame_current]), rest)[:3]])
        m = skeleton.to_bones(pose, [0], rest)[0]
        path = target_of(arm, title + '.bck')
        new_action(context, arm, title + '.bck', path, m, skeleton.exact(), self.length, 0, [], '')
        play_mode(context, arm)
        return 'Go to a later frame, turn some bones and press I to make a key'


class Still:
    """One pose, used like a movement."""

    def __init__(self, *v):
        self.v, self.count = v, len(v[0])

    def at(self, f):
        return self.v


class WWA_OT_loop(WithMove, bpy.types.Operator):
    """Gives the last frame the same pose as the first one, so an animation that plays again and again doesn't jump"""
    bl_idname = 'wwa.loop'
    bl_label = 'Make the end like the start'

    def go(self, context):
        arm = rig(context)
        settle(context, arm)
        end, turns = context.scene.frame_end, {}
        for f in curves_of(arm):
            turns.setdefault(f.data_path, []).append(f)
        for path, group in turns.items():
            a = [f.evaluate(0) for f in group]
            if path.endswith('rotation_quaternion') and sum(x * f.evaluate(end) for x, f in zip(a, group)) < 0:
                a = [-x for x in a]         # the same turn, but without going all the way around
            for f, x in zip(group, a):
                f.keyframe_points.insert(end, x)
                f.update()
        context.scene.frame_set(context.scene.frame_current)
        return 'Frame %d is the same as frame 0 now' % end


def sound_items(self, context):
    if 'sound' not in LISTS:
        LISTS['sound'] = [(n, n[6:], '') for n in sorted(NUMBERS) if n[:6] == 'JA_SE_']
    return LISTS['sound']


@props
class WWA_OT_sound(WithMove, bpy.types.Operator):
    """Adds a sound of the game at this frame. It becomes a marker in the timeline that you can move or delete"""
    bl_idname = 'wwa.sound'
    bl_label = 'Add a sound'
    bl_property = 'sound'
    sound = EnumProperty(name='Sound', items=sound_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'FINISHED'}

    def go(self, context):
        settle(context, rig(context))
        context.scene.timeline_markers.new(self.sound, frame=context.scene.frame_current)
        return '%s plays at frame %d' % (self.sound, context.scene.frame_current)


def wide(context, n):
    """Blender 2.79 counts the width of a window in dots, so on a sharp screen the words would be cut off."""
    if bpy.app.version >= (2, 80, 0):
        return n
    y = context.user_preferences.system
    return int(n * getattr(y, 'pixel_size', 1) * y.dpi / 72 * 1.1)


@props
class WWA_OT_save(WithMove, bpy.types.Operator):
    """Saves this animation for the game. You choose if you want a separate .arc file, or if the one you opened gets replaced"""
    bl_idname = 'wwa.save'
    bl_label = 'Save for the game'
    title = StringProperty(name='Name', description='The game finds its animations by their place in the .arc file. To replace one, use its name')
    where = EnumProperty(name='Save', items=[
        ('copy', 'Make a separate .arc file', 'The file you opened stays the way it is. You copy the new one into your game yourself'),
        ('game', 'Replace the .arc file I opened', 'Writes over the file you opened, so there is no second one'),
        ('bck', 'Only make the .bck file', 'No .arc file')])
    backup = BoolProperty(name='Keep a backup of the old file (a good idea)', default=True, description='Puts a copy of the old file into your folder first')
    sure = BoolProperty(name='Yes, I\'m sure', default=False, options={'SKIP_SAVE'})
    force = BoolProperty(name='Add it even if the others move', description='Only for people who change the code of the game too. A new animation moves '
                         'the files behind it to another place in the .arc, and the game finds most of them by their place')

    def invoke(self, context, event):
        self.title, self.sure, self.backup, self.force = os.path.splitext(action_of(rig(context))['wwa_name'])[0], False, True, False
        return context.window_manager.invoke_props_dialog(self, width=wide(context, 440))

    def draw(self, context):
        l, arm = self.layout, rig(context)
        l.prop(self, 'title')
        name = re.sub(r'\.bck$', '', self.title.strip(), flags=re.I) + '.bck'
        path = target_of(arm, name, action_of(arm)['wwa_path'])
        if not is_arc(path):
            return
        file, folder = os.path.basename(path), os.path.basename(own_folder(path))
        there = any(m.name.lower() == name.lower() and m.path == path for m in arm.wwa_moves)
        l.label(text='%s in %s' % ('It replaces the old one' if there else 'This name is not', file), icon='FILE_TICK' if there else 'QUESTION')
        if not there:
            l.prop(self, 'force')
        l.column(align=True).prop(self, 'where', expand=True)
        b = l.box().column()
        if self.where == 'copy':
            b.label(text='The new %s goes into the folder "%s", in "new".' % (file, folder), icon='FILE_FOLDER')
            b.label(text='Your game doesn\'t change until you copy it into the game yourself.')
        elif self.where == 'game':
            b.label(text='Are you sure? %s will never be the same again.' % file, icon='ERROR')
            b.label(text='You can\'t undo this in Blender. The file is in')
            b.label(text=os.path.dirname(path))
            if not in_game(path):
                b.label(text='That is not inside of an extracted game, so you still have to copy it there.', icon='QUESTION')
            b.prop(self, 'backup')
            if self.backup:
                b.label(text='The backup goes into the folder "%s", in "backup".' % folder)
            else:
                b.label(text='Without a backup, the old file is gone.', icon='ERROR')
            l.prop(self, 'sure')
        else:
            b.label(text='It goes into the folder "%s".' % folder, icon='FILE_FOLDER')
        more = len([n for n in saved_moves(path) if n.lower() != name.lower()])
        if more and self.where != 'bck':
            b.label(text='The other %d you saved for this file go in too.' % more if more > 1 else 'The other one you saved for this file goes in too.')

    def go(self, context):
        arm = rig(context)
        if self.where == 'game' and not self.sure:
            raise Oops('nothing was saved. To replace the file, tick "Yes, I\'m sure", or choose a separate .arc file')
        said, warning = save_move(context, arm, self.title, self.where, self.force, self.backup)
        self.kind = 'WARNING' if warning else 'INFO'
        return said


class WWA_PT_panel(bpy.types.Panel):
    bl_label = 'Animation editor'
    bl_idname = 'WWA_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI' if NEW else 'TOOLS'
    bl_category = 'WW Animation'

    def draw(self, context):
        s, l, arm = context.scene, self.layout, rig(context)
        l.operator('wwa.open', icon='FILE_FOLDER' if NEW else 'FILESEL')
        if not arm:
            return
        c = l.column(align=True)
        c.label(text='%s, %s' % (os.path.basename(arm['wwa_file']), arm['wwa_model']), icon='OUTLINER_OB_ARMATURE')
        c.template_list('WWA_UL_moves', '', arm, 'wwa_moves', arm, 'wwa_index', rows=8)
        r = c.row(align=True)
        r.operator('wwa.load', icon='PLAY')
        r.operator('wwa.fresh', text='', icon='FILE_REFRESH')
        c = l.column(align=True)
        c.operator('wwa.new', icon='ACTION')
        c.operator('wwa.more', icon='ACTION')
        if is_arc(arm['wwa_file']):
            c.operator('wwa.model', icon='OUTLINER_OB_ARMATURE')
        a = action_of(arm)
        if not a:
            return
        b = l.box()
        b.label(text='Now: ' + a['wwa_name'], icon='PLAY')
        if s.wwa_now != a:
            b.label(text='Press "Open this animation" to go on')
            return
        c = b.column(align=True)
        c.prop(s, 'frame_end', text='Last frame')
        c.label(text='%.2f seconds' % (s.frame_end / float(FPS)))
        b.prop(a, 'wwa_loop', text='')
        c = b.column(align=True)
        c.operator('wwa.loop', icon='FILE_REFRESH')
        c.operator('wwa.sound', icon='SPEAKER')
        b.prop(s.tool_settings, 'use_keyframe_insert_auto', text='Make keys by itself')
        r = l.row()
        r.scale_y = 1.6
        r.operator('wwa.save', icon='FILE_TICK')


CLASSES = [WWA_Move, WWA_UL_moves, WWA_OT_open, WWA_OT_model, WWA_OT_more, WWA_OT_load, WWA_OT_fresh, WWA_OT_new, WWA_OT_loop,
           WWA_OT_sound, WWA_OT_save, WWA_PT_panel]


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.wwa_moves = CollectionProperty(type=WWA_Move)
    bpy.types.Object.wwa_index = IntProperty()
    bpy.types.Action.wwa_loop = EnumProperty(name='Play it', items=LOOPS, default='2',
                                             description='How the game plays it. For some characters the code of the game decides this itself')
    bpy.types.Scene.wwa_now = PointerProperty(type=bpy.types.Action)


def unregister():
    del bpy.types.Object.wwa_moves, bpy.types.Object.wwa_index, bpy.types.Action.wwa_loop, bpy.types.Scene.wwa_now
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
