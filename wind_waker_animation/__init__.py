# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
bl_info = {
    'name': 'WW-BCK-Animation-Editor',
    'author': 'Divinakra',
    'version': (1, 7, 0),
    'blender': (2, 79, 0),
    'location': '3D View > side panel > WW Animation (in Blender 2.79: left side, press T)',
    'description': 'Opens the models of The Wind Waker with their bones, and edits or makes their animations (.bck)',
    'category': 'Import-Export',
}

import base64
import collections
import hashlib
import json
import math
import os
import re
import struct
import tempfile
import zlib

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty
from mathutils import Matrix

from . import bones as bn
from . import colors as cl
from . import curves as cv
from . import extras as ex
from . import files as fs
from . import folders
from . import models
from . import paint as pt

NEW = bpy.app.version >= (2, 80, 0)
Oops = fs.Oops
FOLDERS = folders.Folders(' animations', 'wind_waker_animation.json', '', Oops)
FPS = 30

# the game has y up, Blender has z up
SWAP = np.array([[1., 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])     # Blender to game
BACK = SWAP.T

# many characters have their head in another file: how its name starts. You see the first one of the file
HEADS = {
    'p1': 'p1[a-z]_head', 'p2': 'p2head', 'ym': 'ymhead', 'yw': 'ywhead', 'cb': 'cb_face', 'bj': 'bj[0-9]_face', 'bm': 'bmhead', 'by1': 'by_head', 'by2': 'by_head',
    'ko': 'kohead', 'ob': 'oba_head', 'sa': 'sa0', 'ub': 'ub0', 'ug': 'ug0', 'uk': 'ukhead', 'um': 'um0', 'uo': 'uo0', 'uw': 'uw0',
}
# the bone it hangs on, if that isn't called head
HEAD_BONES = {'cb': 'backbone'}

# Things with their own animations, and how the game puts them on a character: what it is, the model, its place (see
# bones.Together), how the name of its animation comes from the one of the body, the one it has when there is none, for
# which animations it is there at all, and how its own animations start, if others have the same number of joints
QUARTER = math.pi / 2
HERE = (0, 0, 0), (0, 0, 0)
ITEMS = {
    'co': [('pearl', 'co_peal.bdl', ('backbone',) + HERE + (False,), [('^co_wait00$', 'copeal_wait01'), ('^co_', 'copeal_')], None, '')],
    'tn_main': [('armour', 'tn_yoroi1.bmd', ('j_tn_mune1',) + HERE + (False,), [('^aat_', 'yat_'), ('^s_demo_m', 's_demo_y'), ('^a', 'y')], 'ykihon1', '^(a|s_)')],
    'wz': [('staff', 'wz_stick.bdl', ('wiz_tekubi_r1',) + HERE + (False,), [('^(attack|tame)', r'\1_s')], 'default_s1', '')],
    'pz': [('bow', 'bow.bdl', ('hand_l1',) + HERE + (False,), [('^', 'arrow_')], None, '')],
    'ji': [('spear', 'ji_yari.bdl', ('handr', (QUARTER, 0, math.pi), (-13, -4, 10), False), [('^ji_', 'jiyari_')], None, 'attack|guard|kama|inasi')],
    'ro': [('hat', 'ro_hat.bdl', ('head',) + HERE + (False,), [('^ro_wind$', 'hat_wid')], None, '')],
    'p2': [('book', 'p2book.bdl', ('backbone',) + HERE + (False,), [('^p2_m', 'p2book_')], None, '^p2_m')],
    'ko': [('bubble', 'ko_balloon.bdl', ('head2',) + HERE + (True,), [('^ko_', 'balloon_')], None, '^ko_(sleep04|bang)$')],
    'bgn_kumo1': [('head', 'bgn_head1.bdl', ('atama', (0, 0, 0), (0, 0, 100), False, 2.), [], 'bgn_head1', '')],
    'bkm': [('core', 'bkm_coa.bmd', ('',) + HERE + (False,), [], 'coa_wait', ''),
            ('dead core', 'bkm_coa_deadmodel.bmd', ('',) + HERE + (False,), [], None, '^$')],
    'bpw': [('lantern', 'bpw_kan1.bdl', ('j_bpw_item', (0, 0, math.pi), (0, 0, 0), False), [('^opening', 'opening_kan')], 'kan_default1', '')],
    'bst': [('left hand', 'lhand.bdl', ('', (0, -QUARTER / 2, 0), (1370, -200, 539), False), [], None, '', 'lh_'),
            ('right hand', 'rhand.bdl', ('', (0, QUARTER / 2, 0), (-1390, -200, 579), False), [], None, '', 'rh_')],
    'cb': [('leaves', 'pp.bdl', ('', (0, 0, 0), (0, 24.8, 1.5), False), [('^open$', 'm_open')], 'm_open', '^(open|fly)'),
           ('nut', 'cb_nut.bdl', ('',) + HERE + (False,), [('^sow$', 'nut_sow')], None, '^sow$')],
    'bj': [('leaves', 'pp.bdl', ('armr2', (-QUARTER, -QUARTER * 4 / 3, 0), (-1.5, 4.5, -4.2), True), [], 'open', '^fly')],
    'cc': [('drops', 'cc_ptcl.bdl', ('',) + HERE + (False,), [], None, '^$'), ('puddle', 'cc_beta.bdl', ('',) + HERE + (False,), [], None, '^$')],
    'kk': [('speech bubble', 'gfkds00.bmd', ('', (0, 0, 0), (0, 120, 30), False), [], 'gfkds00', '')],
    'st': [('loose head', 'headb.bdl', ('', (0, 0, 0), (150, 0, 60), False), [], None, '')],
    'vgsba': [('head', 'vgshd.bdl', ('head1',) + HERE + (False,), [('^vgsba$', 'vgshd')], None, ''),
              ('head 2', 'vgshf.bdl', ('head1',) + HERE + (False,), [('^vgsba$', 'vgshf')], None, ''),
              ('head 3', 'vgshn.bdl', ('head1',) + HERE + (False,), [('^vgsba$', 'vgshn')], None, ''),
              ('pearl', 'vgspd.bdl', ('',) + HERE + (False,), [('^vgsba$', 'vgspa')], None, ''),
              ('pearl 2', 'vgspf.bdl', ('',) + HERE + (False,), [], 'vgspa', ''),
              ('pearl 3', 'vgspn.bdl', ('',) + HERE + (False,), [], 'vgspa', '')],
    'ytrnd00': [('lower part', 'ywuwt00.bdl', ('',) + HERE + (False,), [('^ytrnd00$', 'ywuwt00')], None, '')],
    'bo_ue1': [('stem', 'bo_sita1.bdl', ('',) + HERE + (False,), [('_u1$', '_s1')], 'deru_s1', '')],
    'fn_body': [('head', 'fn_head_h.bdl', ('j_fn_gattai',) + HERE + (False,), [], None, '')],
    'hr': [('antennas', 'h_ant.bdl', ('head',) + HERE + (False,), [], 'h_ant', '^(?!r_)'),
           ('long antennas', 'r_ant.bdl', ('head',) + HERE + (False,), [], 'r_ant', '^r_')],
    'phb': [('propeller', 'php.bdl', ('connecta',) + HERE + (False,), [('^b', 'p')], 'pfly', '')],
    'shb': [('propeller', 'shp.bmd', ('connecta',) + HERE + (False,), [('^b', 'p')], 'pfly', '')],
}

# these are off until you switch them on
OFF = 'speech bubble', 'loose head'

# Link's animations are not in the file with his model
MORE = {'link.arc': ['LkAnm.arc', 'LkD00.arc', 'LkD01.arc']}

# files with a cutscene have many animations for characters whose model is in another file: a word in the name of the animation, and
# that file. Without a word here the file is called like the word
WHO = {'by': ['bms'], 'p1a': ['p1'], 'p1b': ['p1'], 'p1c': ['p1'], 'p2a': ['p2'], 'p2b': ['p2'], 'p2c': ['p2'], 'gn': ['gnd'], 'ganon': ['gnd'],
       'ka': ['kamome'], 'cl': ['link'], 'tengai': ['pz'], 'dk': ['dk', 'demo_dk']}
# the names of the actors in a scene, and the file with their model
CAST = {'Zl1': 'zl', 'Ls1': 'ls', 'Ba1': 'ba', 'P1a': 'p1', 'P1b': 'p1', 'P1c': 'p1', 'P2a': 'p2', 'P2b': 'p2', 'P2c': 'p2', 'p_zelda': 'pz', 'Gnd': 'gnd',
        'Md1': 'md', 'Dk': 'dk', 'Km1': 'km', 'Ym1': 'ym', 'Ym2': 'ym', 'Cb1': 'cb', 'De1': 'de', 'Jb1': 'jb', 'Hi1': 'hi', 'Tc': 'tc', 'Bms2': 'bms', 'Link': 'link'}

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


def leave_edit(context):
    """Buttons only work right when nothing is being edited any more, also not an object that isn't selected."""
    for x in [x for x in context.scene.objects if x.mode not in ('OBJECT', 'POSE')]:
        now = context.object
        if NEW:
            context.view_layer.objects.active = x
        else:
            context.scene.objects.active = x
        if bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode='OBJECT')
        if NEW:
            context.view_layer.objects.active = now
        else:
            context.scene.objects.active = now


def activate(context, obj):
    for x in context.scene.objects:
        x.select_set(x == obj) if NEW else setattr(x, 'select', x == obj)
    if NEW:
        context.view_layer.objects.active = obj
    else:
        context.scene.objects.active = obj


# ------------------------------------------------------------------------------- making things in Blender

def make_picture(p, double, edge, solid):
    data = p.png(double, solid)
    mark = '%08x%d' % (zlib.crc32(data) & 0xffffffff, edge)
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
        if not NEW:
            im.use_clamp_x = im.use_clamp_y = edge
    finally:
        os.remove(path)
    return im


def make_material(name, im, edge):
    m = bpy.data.materials.new('wwa ' + name)
    if NEW:
        m.use_nodes = True
        t = m.node_tree
        s = next((n for n in t.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if im and s:
            n = t.nodes.new('ShaderNodeTexImage')
            n.image, n.location, n.extension = im, (-300, 300), 'EXTEND' if edge else 'REPEAT'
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
            x.image, x.extension = im, 'EXTEND' if edge else 'REPEAT'
            slot = m.texture_slots.add()
            slot.texture, slot.texture_coords = x, 'UV'
            slot.use_map_alpha = True
            m.use_transparency, m.alpha = True, 0
    return m


def make_mesh(name, parts, faces):
    points = to_blender(np.concatenate([m.pose() for m, _ in parts]))
    mesh = bpy.data.meshes.new('wwa ' + name)
    tris, uvs, mats, images, looks, at, first = [], [], [], [], [], 0, 0
    for (model, _), (f, uv, ma) in zip(parts, faces):
        tris += [[x + at for x in t] for t in f]
        uvs.append(uv)
        mats += [x + first for x in ma]
        for i, (n, info) in enumerate(model.material):
            im, edge, mine, look_of = None, False, np.repeat(np.array(ma, int) == i, 3), None
            try:
                p = model.picture(info) if info else None
                if p:
                    # behind the edge of a picture the game repeats it, mirrors it, or goes on with the color of the edge
                    past = [bool(mine.any() and np.abs(uv[mine, x] - .5).max() > .51) for x in (0, 1)]
                    double = [past[x] and p.wrap[x] == 2 for x in (0, 1)]
                    edge = all(p.wrap[x] == 0 or not past[x] for x in (0, 1))
                    im = make_picture(p, double, edge, i in model.solid)
                    uv[mine] *= [.5 if x else 1 for x in double]
                    look_of = double + [edge]
            except (ValueError, IndexError):
                im = None
            images.append(im)
            looks.append(look_of)
            mesh.materials.append(make_material(n, im, edge))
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
    pt.remember(mesh, looks)
    mesh.update()
    return mesh


def make_helpers(context, arm, names, model):
    """Blender can't pass on every size like the game does. These hidden bones do: for every bone one that knows its place, one
    that takes over its turn, and one that takes over its size. The last ones move the skin."""
    bpy.ops.object.mode_set(mode='EDIT')
    edit, made = arm.data.edit_bones, {}
    for n in names:
        for k in ('place', 'turn', 'size'):
            b = made[k, n] = edit.new('%s of %s' % (k, n))
            b.head, b.tail = (0, 0, 0), (0, edit[n].length, 0)
            b.matrix = edit[n].matrix
    for n, p, alone in zip(names, model.parent, model.alone):
        above = names[p] if p >= 0 else None
        if above:
            made['place', n].parent = made['size', above]
            made['turn', n].parent = made['turn' if alone else 'size', above]
        made['size', n].parent = made['turn', n]
    called = {k: b.name for k, b in made.items()}
    bpy.ops.object.mode_set(mode='OBJECT')
    group = arm.data.collections.new('helpers') if hasattr(arm.data, 'collections') else None
    for (k, n), name in sorted(called.items()):
        b = arm.pose.bones[name]
        steps = {'place': [('COPY_LOCATION', n, True)], 'turn': [('COPY_ROTATION', n, True), ('COPY_LOCATION', called['place', n], False)],
                 'size': [('COPY_SCALE', n, True)]}[k]
        for kind, other, own in steps:
            c = b.constraints.new(kind)
            c.target, c.subtarget = arm, other
            c.owner_space = c.target_space = 'LOCAL' if own else 'POSE'
        if group:
            for x in list(arm.data.bones[name].collections):
                x.unassign(arm.data.bones[name])
            group.assign(arm.data.bones[name])
        else:
            arm.data.bones[name].layers = [i == 31 for i in range(32)]
        for x in (arm.data.bones[name], b):
            if hasattr(x, 'hide'):
                x.hide = True
    if group:
        group.is_visible = False
    arm['wwa_helpers'] = json.dumps([called['size', n] for n in names])


def make_rig(context, title, parts, joined=None):
    """The bones of a model, and its skin that hangs on them. joined: the same model together with its arms and wings"""
    first = joined or parts[0][0]
    faces = [model.mesh() for model, _ in parts]
    if title.lower() in ex.APART:
        faces[0] = ex.only(parts[0][0], faces[0], ex.APART[title.lower()], False)
    skeleton = bn.Skeleton(first)
    helped = skeleton.shears()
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
    count = len(parts[0][0].parent)
    arm['wwa_kind'], arm['wwa_bones'] = 'bones', json.dumps(names[:count])
    if joined:
        arm['wwa_limbs'] = json.dumps([[kind, [names[i] for i in joined.new[kind]]] for kind in joined.limbs])
        for n in names:
            if n.startswith('place of the '):       # the game knows where that is, so nobody can move it
                b = arm.pose.bones[n]
                b.lock_location = b.lock_rotation = b.lock_scale = (True, True, True)
                b.lock_rotation_w = True
    if NEW:
        arm.data.display_type, arm.show_in_front = 'STICK', True
    else:
        arm.data.draw_type, arm.show_x_ray = 'STICK', True
    if helped:
        make_helpers(context, arm, names, first)
    make_skin(context, arm, names, title, parts, faces, *skeleton.skin(parts))
    for kind in joined.limbs if joined else []:
        model = joined.limbs[kind][0]
        faces = [model.mesh()]
        make_skin(context, arm, names, title + ' ' + kind, [(model, None)], faces, *joined.skin(kind, skeleton.joint))['wwa_limb'] = kind
    return arm


def make_skin(context, arm, names, title, parts, faces, points, weights):
    mesh = make_mesh(title, parts, faces)
    mesh.vertices.foreach_set('co', to_blender(points).astype(np.float32).ravel())
    skin = bpy.data.objects.new(title + ' skin', mesh)
    link(context, skin)
    # only the bones can be clicked
    skin['wwa_kind'], skin.parent, skin.hide_select = 'skin', arm, True
    groups, same = [skin.vertex_groups.new(name=n) for n in json.loads(arm.get('wwa_helpers', '[]')) or names], {}
    for i, w in enumerate(weights):
        for j, k in w:
            if j >= 0:
                same.setdefault((j, k), []).append(i)
    for (j, k), v in same.items():
        groups[j].add(v, k, 'ADD')
    skin.modifiers.new('bones', 'ARMATURE').object = arm
    return skin


def limbs_of(arm):
    """The arms and wings that are on this body: {arm or wing: names of the bones}"""
    return dict(json.loads(arm.get('wwa_limbs', '[]')))


def bones_of(arm):
    """The names of all bones, in the order of the skeleton."""
    return json.loads(arm['wwa_bones']) + [n for _, names in json.loads(arm.get('wwa_limbs', '[]')) for n in names]


def show_limbs(arm, kinds):
    """The game shows either the arms or the wings, and some things are only there for a few animations."""
    for k, names in limbs_of(arm).items():
        off = k not in kinds
        for n in names:
            for b in (arm.data.bones.get(n), arm.pose.bones.get(n)):
                if hasattr(b, 'hide'):
                    b.hide = off
        for o in arm.children:
            if o.get('wwa_limb') == k:
                hide(o, off or k in json.loads(arm.get('wwa_off', '[]')))
    arm['wwa_now'] = json.dumps(list(kinds))


def hide(o, off):
    o.hide_render = off
    setattr(o, 'hide_viewport' if NEW else 'hide', off)


def is_hidden(o):
    return o.hide_viewport if NEW else o.hide


def wear(context, arm, what, on):
    """Shows or hides something the character wears or holds. It is made when it is needed for the first time."""
    extra = next((e for e in extras_of(arm['wwa_file'], arm['wwa_model'], read_model(arm['wwa_file'], arm['wwa_model']), arm.get('wwa_head')) if e[0] == what), None)
    skin = next((o for o in arm.children if o.get('wwa_extra') == what), None)
    if extra and on and skin is None and what == 'body':
        skin = next(o for o in arm.children if o.get('wwa_kind') == 'skin' and not o.get('wwa_limb') and not o.get('wwa_extra'))
        skin['wwa_extra'] = what
    if extra and on and skin is None:
        skeleton, names = skeleton_of(arm), bones_of(arm)
        parts, faces, p, w = [], [], [], []
        for file, only, place in ex.pieces(extra[1], extra[2]):
            model = read_model(arm['wwa_file'], file)
            face = model.mesh()
            if only:
                face = ex.only(model, face, [only])
            for piece in ex.lay(place, model, skeleton.model.joint_names, skeleton.joint):
                a, b = ex.points(*piece, joints=skeleton.joint)
                parts.append((model, None))
                table = place[0] if isinstance(place, list) else place
                faces.append(ex.only(model, face, table) if isinstance(table, dict) else face)
                p.append(a)
                w += b
        skin = make_skin(context, arm, names, '%s %s' % (os.path.splitext(arm['wwa_model'])[0], what), parts, faces, np.concatenate(p), w)
        skin['wwa_extra'] = what
    if skin is not None:
        hide(skin, not on)
    elif what in limbs_of(arm):
        off = set(json.loads(arm.get('wwa_off', '[]')))
        arm['wwa_off'] = json.dumps(sorted(off - {what} if on else off | {what}))
        show_limbs(arm, json.loads(arm['wwa_now']))


def worn(arm):
    """[(what the character can wear or hold, if you see it now)]"""
    off = json.loads(arm.get('wwa_off', '[]'))
    out = [(k, k not in off) for k in json.loads(arm.get('wwa_now', '[]')) if k in limbs_of(arm) and k not in LIMBS]
    for k in json.loads(arm.get('wwa_extras', '[]')):
        skin = next((o for o in arm.children if o.get('wwa_extra') == k), None)
        out.append((k, skin is not None and not is_hidden(skin)))
    return out


def rest_of(arm):
    """How the bones really lie in Blender, in the directions of the game."""
    return [bn.rigid(SWAP @ np.array(arm.data.bones[n].matrix_local, float)) for n in bones_of(arm)]


def pose_keys(arm, m, exact):
    """Gives every bone its keys. m: own matrices [bone, frame, 4, 4]"""
    for n, a in zip(bones_of(arm), m):
        b = arm.pose.bones[n]
        b.rotation_mode = 'QUATERNION'
        size, turn, place = bn.apart(a)
        keys(b, 'rotation_quaternion', bn.quaternions(turn), exact * .4, 0, arm)
        # every bone has a key for its place, so moving it later doesn't change the frames before
        keys(b, 'location', place if np.abs(place).max() > .01 else place * 0, .01, 0, arm)
        if np.abs(size - 1).max() > .001:
            keys(b, 'scale', size, exact * 1.8, 0, arm)
        else:
            b.scale = 1, 1, 1


def read_pose(context, arm, frames, own=None):
    """Where all bones are at these frames, with everything that pulls at them: [frame, bone, 4, 4]. own: a list that gets how
    every bone moves by itself, in the same way."""
    scene, names, old = context.scene, bones_of(arm), context.scene.frame_current
    gone = [n for n in names if n not in arm.data.bones]
    if gone:
        raise Oops('the bone "%s" is gone. The game needs all of them, with their old names' % gone[0])
    bones, names = names, json.loads(arm.get('wwa_helpers', '[]')) or names
    out = np.empty((len(frames), len(names), 4, 4))
    # if something else moves a bone, its own movement says nothing
    free = [not len(arm.pose.bones[n].constraints) for n in bones]
    alone = np.full((len(frames), len(bones), 4, 4), np.nan)
    rest = arm.data.pose_position
    arm.data.pose_position = 'POSE'
    try:
        for k, f in enumerate(frames):
            scene.frame_set(f)
            a = arm.evaluated_get(context.evaluated_depsgraph_get()) if NEW else arm
            for i, n in enumerate(names):
                out[k, i] = SWAP @ np.array(a.pose.bones[n].matrix, float)
            for i, n in enumerate(bones) if own is not None else ():
                if free[i]:
                    alone[k, i] = np.array(a.pose.bones[n].matrix_basis, float)
    finally:
        arm.data.pose_position = rest
        scene.frame_set(old)
    if own is not None:
        own.append(alone)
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
    """Where your animations for this file are, or where they will go."""
    return FOLDERS.place(path) or FOLDERS.beside(path)


def make_folder(path):
    """The same, but the folder is there afterwards."""
    folder = FOLDERS.place(path)
    if not folder:
        raise Oops('nothing was saved. Press "Save for the game" and pick a folder for your animations first')
    if not os.path.isdir(folder):
        os.makedirs(folder)
    FOLDERS.note(path, folder)
    return folder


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


# unpacking takes long, so models stay in here until their file changes
READ = {}


def read_model(path, name):
    now = os.stat(path) if os.path.isfile(path) else None
    key = path, name.lower(), now and (now.st_mtime, now.st_size)
    if key not in READ:
        if len(READ) > 99:
            READ.clear()
        READ[key] = file_in(open_arc(path), name) if is_arc(path) else fs.unpack_yaz0(fs.read(path))
    b = READ[key]
    if not b:
        raise Oops('the model %s is not in %s' % (name, os.path.basename(path)))
    try:
        return models.Model(b)
    except (ValueError, IndexError, KeyError, struct.error):
        raise Oops('the model %s can\'t be read' % name)


def parts_of(path, name):
    """The model, and the parts of it that are other files: [(model, joint it hangs on)]"""
    out = [(read_model(path, name), None)]
    if not is_arc(path):
        return out
    body, others = os.path.splitext(name)[0].lower(), models_in(path)
    joints = [(n or '').lower() for n in out[0][0].joint_names]
    if body == 'st':        # the skeleton knight has no skin at all, every bone has its own file
        return out + [(read_model(path, 'st_' + n + '.bdl'), i) for i, n in enumerate(joints) if 'st_' + n + '.bdl' in [o.lower() for o in others]]
    return out


def extras_of(path, name, model, head):
    """Everything without its own animations that this character can wear or hold: [[what it is, the file, where, if you see it
    from the start]]. head: the head is there already, with its own bones."""
    body, there = os.path.splitext(name)[0].lower(), {n.lower(): n for n in models_in(path)} if is_arc(path) else {}
    out = [[k, [there[f.partition(':')[0]] + ''.join(f.partition(':')[1:]) for f in files.split()], place, seen]
           for k, files, place, seen in ex.EXTRAS.get(body, []) if all(f.partition(':')[0] in there for f in files.split())]
    used, counts = {f.partition(':')[0].lower() for _, files, _, _ in ex.EXTRAS.get(body, []) for f in files.split()}, joints_in(path)
    for n in sorted(counts):
        # the same body in another look
        if n != name and len(model.parent) == counts[n] > 1 and n.lower() not in used and not any(x[0] == n.lower() for x in items_of(name).values()):
            m = read_model(path, n)
            if m.joint_names == model.joint_names and all(np.abs(np.array(a, float) - np.array(b, float)).max() < .01 for a, b in zip(m.rest, model.rest)):
                out.append(['body %d' % (2 + sum(e[0].startswith('body ') for e in out)), [n], 'same', False])
    if any(e[0] == 'body 2' for e in out):
        out.insert(0, ['body', [], 'same', True])
    first, on = head_of(path, name, model) if there else (None, None)
    if first:
        heads = [first] + [n for n in models_in(path) if n != first and re.match(HEADS[body], n, re.I)]
        for i, n in enumerate(heads[1:] if head else heads, 1 + bool(head)):
            out.append(['head %d' % i if i > 1 else 'head', [n], (on, ex.HERE), i == 1])
    # the ones of a kind replace each other, so only one of them is there
    seen = set()
    for e in out:
        e[3], _ = e[3] and kind_of(e[0]) not in seen, seen.add(kind_of(e[0])) if e[3] else None
    return out


def kind_of(what):
    """Someone has only one head and one hat. "head 2" is another one."""
    return re.sub(r' \d+$', '', what)


def head_of(path, name, model):
    """The file with the head of this model, and the joint it hangs on, or (None, None)"""
    body = os.path.splitext(name)[0].lower()
    head = next((n for n in models_in(path) if body in HEADS and re.match(HEADS[body], n, re.I)), None)
    on = next((i for i, n in enumerate(model.joint_names) if HEAD_BONES.get(body, 'head') in (n or '').lower()), None)
    return (head, on) if head and on is not None else (None, None)


LIMBS = 'arm', 'wing'
WORDS = {'arm': 'arms', 'wing': 'wings'}
MANY = 'arm', 'wing', 'leaves', 'antennas', 'long antennas'


def items_of(model):
    """What the game puts on this character: {kind: (model, place, names, the one without a name, when)}"""
    return {x[0]: x[1:6] for x in ITEMS.get(os.path.splitext(model)[0].lower(), [])}


def joined_of(path, name, body):
    """The body together with everything of the file that hangs on it and has its own animations, or None."""
    if not is_arc(path):
        return None
    base, end = os.path.splitext(name)
    there, moves = {n.lower(): n for n in models_in(path)}, moves_in(path)
    limbs = [(k, read_model(path, there[(base + k + end).lower()]), None) for k in LIMBS if (base + k + end).lower() in there]
    head, on = head_of(path, name, body)
    if head:
        model, start = read_model(path, head), head_start(head)
        # the hair of some heads has its own animations
        if any(m[0].lower().startswith(start) and m[3] == len(model.parent) for m in moves):
            limbs.append(('head', model, (body.joint_names[on].lower(),) + HERE + (False,)))
    try:
        joined = bn.Together(body, limbs) if limbs else None
    except ValueError:
        joined, limbs = None, []
    for kind, (file, place, _, _, _) in sorted(items_of(name).items()):
        if file in there:
            more = limbs + [(kind, read_model(path, there[file]), place)]
            try:
                joined, limbs = bn.Together(body, more), more
            except (ValueError, StopIteration):
                continue
    return joined


def head_start(head):
    """How the names of the animations of this head start: bmhead01.bdl and bmhead01_talk01, sa01_head.bdl and sa01head_talk01"""
    return os.path.splitext(head)[0].lower().replace('_', '') + '_'


def partner(arm, name, kind):
    """The game finds the movement of the arms or wings by its name: bm02_talk01 and bmarm02_talk01. One with a name of
    your own gets the word behind it."""
    title, body = os.path.splitext(name)[0], os.path.splitext(arm['wwa_model'])[0]
    if kind in items_of(arm['wwa_model']):
        for a, b in items_of(arm['wwa_model'])[kind][2]:
            if re.search(a, title, re.I):
                return re.sub(a, b, title, flags=re.I) + '.bck'
        return '%s_%s.bck' % (title, kind.replace(' ', '_'))
    m = re.match('^(%s)(\\d*_.*)$' % re.escape(body), name, re.I)
    if m and kind == 'head':
        return arm['wwa_head'] + m.group(2)[1:] if m.group(2)[0] == '_' else m.group(1) + 'head' + m.group(2)
    return m.group(1) + kind + m.group(2) if m else '%s_%s.bck' % (title, kind)


def names_of(path):
    """All files that can be used together with an animation: {small letters: name}"""
    if not is_arc(path):
        return {n.lower(): n for n in os.listdir(os.path.dirname(path) or '.')}
    there = {f['name'].lower(): f['name'] for f in open_arc(path).real()}
    there.update({n.lower(): n for n in saved_moves(path)})
    return there


def partners(arm, path, name, there=None):
    """What plays along with a movement of the body: {kind: (its name, if it is only for this one)}. A thing that is there but
    has no movement has no name."""
    there = names_of(path) if there is None else there
    out, limbs, items = {}, limbs_of(arm), items_of(arm['wwa_model'])
    for k in LIMBS:
        n = partner(arm, name, k)
        if k in limbs and n.lower() in there and not out:
            out[k] = there[n.lower()], True
    for k in [x for x in limbs if x not in LIMBS]:
        n = partner(arm, name, k).lower()
        if n in there and n != name.lower():
            out[k] = there[n], True
        elif k in items:
            other, when = items[k][3:]
            if re.search(when, os.path.splitext(name)[0], re.I):
                out[k] = there.get('%s.bck' % other), False
        else:
            # some movements have none for the head. Then the head does what it does when the character waits
            wait = arm['wwa_head'] + 'wait01.bck'
            if wait in there and re.match('^%s\\d*_' % re.escape(os.path.splitext(arm['wwa_model'])[0]), name, re.I):
                out[k] = there[wait], False
    return out


def alone_of(arm, joints, name):
    """The kind of thing a movement is made for, if it isn't one of the body, or None."""
    sizes, items, title = json.loads(arm.get('wwa_sizes', '{}')), items_of(arm['wwa_model']), name.lower()
    base = os.path.splitext(arm['wwa_model'])[0].lower()
    starts = {x[0]: x[6] for x in ITEMS.get(base, []) if len(x) > 6}
    for k, n in sizes.items():
        if n == joints and (title.startswith(starts[k]) if k in starts else k in items or title.startswith(arm['wwa_head'] if k == 'head' else base + k) or re.search('_%s\\.bck$' % k, title)):
            return k
    return None


COUNTS = {}


def joints_in(path):
    """How many joints every model of the file has: {name: number}"""
    if not is_arc(path):
        return {}
    now = os.stat(path)
    key = path, now.st_mtime, now.st_size
    if key not in COUNTS:
        arc, out = open_arc(path), {}
        for n in models_in(path):
            b, p = file_in(arc, n), 32
            while p + 10 <= len(b):
                tag, size = struct.unpack_from('>4sI', b, p)
                if tag == b'JNT1':
                    out[n] = struct.unpack_from('>H', b, p + 8)[0]
                if size < 8 or tag == b'JNT1':
                    break
                p += size
        if len(COUNTS) > 20:
            COUNTS.clear()
        COUNTS[key] = out
    return COUNTS[key]


def others_of(path, name):
    """The models of the file that are not a part of this character and nothing it wears: other characters, and things that lie
    around or fly through the air. They stand on their own."""
    model, there = read_model(path, name), models_in(path)
    base, end = os.path.splitext(name.lower())
    joined = joined_of(path, name, model)
    mine = {name.lower()} | {base + k + end for k in LIMBS} | {x[0] for x in items_of(name).values()}
    mine |= {f.partition(':')[0].lower() for e in extras_of(path, name, model, joined and 'head' in joined.limbs) for f in e[1]}
    if len(parts_of(path, name)) > 1:
        mine |= {n.lower() for n in there if n.lower().startswith(base + '_')}
    first = head_of(path, name, model)[0]
    # another head can have hair with more joints than the first one, and animations that are only for it
    for n, joints in joints_in(path).items():
        if first and n not in (first, name) and n.lower() in mine and joints != joints_in(path).get(first) and \
                any(m[0].lower().startswith(head_start(n)) and m[3] == joints for m in moves_in(path)):
            mine.discard(n.lower())
    return [n for n in there if n.lower() not in mine and n != first]


def guests_of(path):
    """The characters of other files that have animations in this one, the one with the most first: [(their .arc, their model)].
    They are looked for in the same folder."""
    if not is_arc(path):
        return []
    folder, me = os.path.dirname(path), os.path.basename(path).lower()
    beside = {n[:-4].lower(): os.path.join(folder, n) for n in os.listdir(folder) if n.lower().endswith('.arc') and not n.startswith('.') and n.lower() != me}
    home = next((k[:-4] for k, v in MORE.items() if me in [n.lower() for n in v]), None)
    mine, found, cast, every = set(joints_in(path).values()), {}, None, {}

    def fits(names, joints, near=0):
        for file in names:
            if file not in beside:
                continue
            good = [n for n, count in joints_in(beside[file]).items() if abs(count - joints) == near and count > 2]
            if good:
                # the one with the name of the file, or the biggest
                if file not in every:       # unpacking takes long, and Link has hundreds of animations
                    every[file] = {f['name']: len(f['data']) for f in open_arc(beside[file]).real()}
                sizes = every[file]
                return beside[file], min(good, key=lambda n: (n.lower()[:-4] != file, -sizes.get(n, 0), n))
        return None
    for name, _, _, joints, _ in moves_in(path):
        if joints in mine:
            continue
        words = [x for w in re.split(r'[_.\-]+', name[:-4].lower()) for x in (w, w.strip('0123456789')) if x]
        files = [f for w in words for f in WHO.get(w, [w])] if not home else [home]
        who = fits(files, joints)
        if not who and not home:
            if cast is None:
                scene = b''.join(fs.unpack_yaz0(f['data']) for f in open_arc(path).real() if f['name'].lower().endswith('.stb'))
                cast = [CAST[n] for n in sorted(CAST) if n.encode() + b'\0' in scene]
            who = fits(cast, joints) or fits(files, joints, 1)
        if who:
            found[who] = found.get(who, 0) + 1
    return sorted(found, key=lambda x: (-found[x], x))


def neighbours(path, name, guest=None):
    """What the list "Also in this file" shows: [[model, its file]]. guest: the file this character is a guest in."""
    out = [[n, path] for n in others_of(path, name)]
    for p in (guest or path,):
        out += [[n, p] for n in models_in(p)] if guest else []
        out += [[n, q] for q, n in guests_of(p)]
    return [x for i, x in enumerate(out) if x != [name, path] and x not in out[:i]]


def best_model(path, moves):
    """The model that most animations of the file are made for."""
    names, best = models_in(path), None
    if not names:
        raise Oops('there is no model in %s. If it has the animations of a character, open the file with the model first, '
                   'and then use "More animations"' % os.path.basename(path))
    if len(names) == 1:
        return names[0]
    arc, counts = open_arc(path), joints_in(path)
    for n in names:
        b, count = file_in(arc, n), counts.get(n, 0)
        fit = sum(m[3] == count for m in moves)
        score = fit if count > 1 else 0, fit, count, len(b)
        if best is None or score > best[0]:
            best = score, n
    # not the arms or wings of a character, but the body they belong to
    body = re.sub(r'(arm|wing)(\.bdl|\.bmd)$', r'\2', best[1], flags=re.I)
    body = body if body in names else best[1]
    # and not a thing, but the character it hangs on
    return next((n for n in names if n != body and (any(x[0] == body.lower() for x in items_of(n).values()) or
                 any(body.lower() in [f.partition(':')[0] for f in e[1].split()] for e in ex.EXTRAS.get(os.path.splitext(n)[0].lower(), [])))), body)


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


# the color movements that were read, and the model of every skeleton that shows one
PAINTS, PAINTED = {}, {}


def colors_in(path):
    """All color movements (.brk) of a file: {name: movement}"""
    if not is_arc(path) or not os.path.isfile(path):
        return {}
    own = own_folder(path)
    mine = [os.path.join(own, n) for n in sorted(os.listdir(own)) if n.lower().endswith('.brk') and not n.startswith('.')] if os.path.isdir(own) else []
    key = tuple((p, os.stat(p).st_mtime, os.stat(p).st_size) for p in [path] + mine)
    if key not in PAINTS:
        out = PAINTS[key] = {}
        for name, b in [(f['name'], f['data']) for f in open_arc(path).real()] + [(os.path.basename(p), fs.read(p)) for p in mine]:
            if name.lower().endswith('.brk'):
                try:
                    b = fs.unpack_yaz0(b)
                    m = cl.Colors(b)
                    m.bytes = b
                    out[next((n for n in out if n.lower() == name.lower()), name)] = m
                except (ValueError, IndexError, struct.error):
                    pass
    return PAINTS[key]


def find_colors(arm):
    """The color movements for this model: [[name, file]]"""
    model, out = read_model(arm['wwa_file'], arm['wwa_model']), []
    for path in json.loads(arm['wwa_sources']):
        try:
            out += [[n, path] for n, m in sorted(colors_in(path).items()) if pt.names_in(m, model)]
        except (Oops, OSError):
            pass
        out += [[a['wwa_brk'], path] for a in bpy.data.actions if a.get('wwa_brk') and a.get('wwa_path') == path and a.get('wwa_rig') == arm['wwa_model'] and
                [a['wwa_brk'], path] not in out]            # new ones that were not saved yet
    return out


def color_of(arm, action):
    """[name, file] of the color movement that plays along. In the game it mostly has the same name as the animation"""
    there, now = json.loads(arm.get('wwa_colors', '[]')), action.get('wwa_color') if action else ''
    if now is None:
        now = os.path.splitext(action['wwa_name'])[0].lower() + '.brk'
    return next((x for x in there if x[0].lower() == now.lower()), None)


def show_colors(scene, live=False):
    """live: shows what you just picked, also without a key"""
    for arm in rigs(scene):
        if arm.get('wwa_colors', '[]') == '[]':
            continue
        skin = next((o for o in arm.children if o.get('wwa_kind') == 'skin' and not o.get('wwa_limb') and o.get('wwa_extra', 'body') == 'body'), None)
        if skin is None or skin.type != 'MESH' or skin.mode == 'EDIT':
            continue
        pick = color_of(arm, action_of(arm))
        edit = edit_of(arm, pick)
        use_colors(arm, edit)
        m = Edited(arm, edit, live) if edit else colors_in(pick[1]).get(pick[0]) if pick else None
        f = max(scene.frame_current, 0)
        if m:
            f = f % max(m.length, 1) if m.loop == 2 else min(f, m.length)
        if edit:
            SEEN[arm.data.name] = line_values(arm, scene)
        now, key = repr((pick, sorted((k, sorted(v.items())) for k, v in m.at(f).items()) if edit else f if m else 0)), 'mesh ' + skin.data.name
        if pt.LAST.get(key) == now or not m and 'ww_color' not in skin.data:
            continue
        skin.data['ww_color'], pt.LAST[key] = 1, now
        pt.paint(skin.data, painted_model(arm), 0, m, f)


def line_values(arm, scene):
    """What the keys say at this frame, and what the colors are"""
    return ([round(f.evaluate(scene.frame_current), 4) for f in curves_of(arm.data)],
            [round(x, 4) for t in arm.data.wwa_tints for x in list(t.color) + [t.alpha]])


@persistent
def on_frame(scene, *_):
    try:
        show_colors(scene)
    except (Oops, OSError):
        pass


@persistent
def on_change(*_):
    """When you move a color key or undo something, you see it right away."""
    scene = bpy.context.scene
    if BUSY or not SEEN or not scene:
        return
    for arm in rigs(scene):
        if arm.data.name in SEEN:
            old, new = SEEN[arm.data.name], line_values(arm, scene)
            if old != new:
                SEEN[arm.data.name] = new
                try:
                    show_colors(scene, old[0] == new[0])
                except (Oops, OSError):
                    pass


def changes():
    return bpy.app.handlers.depsgraph_update_post if NEW else bpy.app.handlers.scene_update_post


def frames():
    """Blender 2.79 only shows new pictures while it plays if it gets them before it goes to the next frame."""
    return bpy.app.handlers.frame_change_post if NEW else bpy.app.handlers.frame_change_pre


@persistent
def on_load(*_):
    pt.LAST.clear()
    PAINTED.clear()
    CHOICES.clear()
    SEEN.clear()


# ------------------------------------------------------------------------------- changing colors

# not empty while the add-on writes the colors itself, and what the color keys said the last time
BUSY, SEEN = [], {}
CHOICES = {}


def edit_of(arm, pick):
    """The keys of a color animation that you are changing, or None."""
    return next((a for a in bpy.data.actions if a.get('wwa_brk') == pick[0] and a.get('wwa_path') == pick[1] and
                 a.get('wwa_rig') == arm['wwa_model']), None) if pick else None


def colors_now(arm):
    """The color animation you are changing right now, or None."""
    return edit_of(arm, color_of(arm, action_of(arm))) if arm and action_of(arm) else None


class Edited:
    """The color keys in Blender, used like a .brk."""

    def __init__(self, arm, action, live=False):
        self.length, self.loop, self.live = action.wwa_end, int(action.wwa_loop), live
        self.tints = arm.data.wwa_tints
        self.curves = {(f.data_path, f.array_index): f for f in curves_of(arm.data)}

    def curve(self, i, c):
        return self.curves.get(('wwa_tints[%d].%s' % (i, 'color' if c < 3 else 'alpha'), c % 3))

    def value(self, i, c, f):
        """From 0 to 255. c: red, green, blue or alpha"""
        line, t = None if self.live else self.curve(i, c), self.tints[i]
        v = 255 * (line.evaluate(f) if line else t.color[c] if c < 3 else t.alpha)
        low, high = cl.used_by(t.kind)
        return min(max(v, low), high)

    def at(self, f):
        out = {}
        for i, t in enumerate(self.tints):
            out.setdefault(t.material, {})[t.kind, t.number] = tuple(int(round(self.value(i, c, f))) for c in range(4))
        return out

    def keyed(self, i, what, f):
        """(is there a key at this frame, does what you see still need one)"""
        t, cs = self.tints[i], range(3) if what == 'color' else (3,)
        lines = [(self.curve(i, c), t.color[c] if c < 3 else t.alpha) for c in cs]
        return any(k.co[0] == f for l, _ in lines if l for k in l.keyframe_points), any(l is None or abs(l.evaluate(f) - v) > .002 for l, v in lines)


def write_line(line, points):
    """Gives a curve the keys of a .brk: [(frame, number, slope before, slope after)]"""
    line.keyframe_points.add(len(points) - len(line.keyframe_points))
    for i, (p, (t, v, before, after)) in enumerate(zip(line.keyframe_points, points)):
        left = (t - points[i - 1][0]) / 3 if i else 1
        right = (points[i + 1][0] - t) / 3 if i + 1 < len(points) else 1
        p.co = t, v / 255
        p.handle_left_type = p.handle_right_type = 'FREE'
        p.handle_left, p.handle_right = (t - left, (v - before * left) / 255), (t + right, (v + after * right) / 255)
        p.interpolation = 'BEZIER'
    line.update()


def use_colors(arm, action):
    """The color keys belong to the bones of the model, so you see them in the timeline together with the others."""
    data, now = arm.data, arm.data.animation_data.action if arm.data.animation_data else None
    if now == action and (action is None or len(data.wwa_tints) == len(json.loads(action['wwa_rows']))):
        return
    BUSY.append(1)
    try:
        there = data.animation_data or data.animation_data_create()
        there.action = action
        if action and getattr(there, 'action_slot', 1) is None and len(there.action_suitable_slots):
            there.action_slot = there.action_suitable_slots[0]
        data.wwa_tints.clear()
        for material, kind, number, rgb, alpha in json.loads(action['wwa_rows']) if action else []:
            t = data.wwa_tints.add()
            t.material, t.kind, t.number, t.rgb, t.has_alpha = material, kind, number, rgb, alpha
        back_to_keys(arm, action)
    finally:
        BUSY.pop()


def back_to_keys(arm, action):
    """Every color gets what its keys say at this frame."""
    BUSY.append(1)
    try:
        e, f = Edited(arm, action) if action else None, bpy.context.scene.frame_current
        for i, t in enumerate(arm.data.wwa_tints):
            v = [e.value(i, c, f) / 255 for c in range(4)]
            t.color, t.alpha = v[:3], v[3]
    finally:
        BUSY.pop()


def note_rows(arm, action):
    action['wwa_rows'] = json.dumps([[t.material, t.kind, t.number, t.rgb, t.has_alpha] for t in arm.data.wwa_tints])


def painted_model(arm):
    key = arm['wwa_file'], arm['wwa_model']
    if key not in PAINTED:
        PAINTED[key] = read_model(*key)
    return PAINTED[key]


def used_colors(arm, material):
    """What a material does with its colors: {(kind, number): [red, green and blue, alpha]}, and how they are without a .brk"""
    model = painted_model(arm)
    i = next((i for i, x in enumerate(model.material) if x[0] == material), None)
    try:
        mixer = cl.Mixer(model, i) if i is not None else None
    except (ValueError, IndexError, struct.error):
        mixer = None
    return (mixer.used(), mixer) if mixer else ({}, None)


def color_choices(arm):
    """Every color of the model that changes something you can see: [(material, kind, number)]"""
    key = arm['wwa_file'], arm['wwa_model']
    if key in CHOICES:
        return CHOICES[key]
    out, model = CHOICES.setdefault(key, []), painted_model(arm)
    for name, info in model.material:
        used, mixer = used_colors(arm, name) if info and name else ({}, None)
        if not used or any(x[0] == name for x in out):
            continue
        p = model.picture(info)
        small = models.Picture(p.name, p.rgba[::max(1, p.rgba.shape[0] // 8), ::max(1, p.rgba.shape[1] // 8)], p.wrap)
        for (kind, number), (rgb, alpha) in used.items():
            old = list((mixer.color if kind == 'color' else mixer.constant)[number])
            looks = []
            for v in (0, 90, 255):
                looks += [mixer.picture(small, {(kind, number): x}) for x in ([v] * 3 + old[3:], old[:3] + [v], [v] * 4)]
            if any((x != looks[0]).any() for x in looks):
                out.append((name, kind, number))
    return out


def tint_title(t):
    return '%s, %s %d' % (t.material, 'color' if t.kind == 'color' else 'fixed color', t.number + 1)


def remove_curves(data, gone):
    a = data.animation_data.action
    slot = getattr(data.animation_data, 'action_slot', None)
    bags = [s.channelbag(slot) for l in a.layers for s in l.strips] if slot else [a]
    for path, c in [(f.data_path, f.array_index) for f in gone]:
        for b in bags:
            f = b.fcurves.find(path, index=c) if b else None
            if f:
                b.fcurves.remove(f)


def key_tint(arm, i, what, frame):
    data = arm.data
    data.wwa_tints[i].keyframe_insert(what, frame=frame)


def tint_changed(what):
    def changed(self, context):
        if BUSY:
            return
        # Blender can give another handle than the one in the list, so look it up
        arm = next((o for o in rigs(context.scene) if o.data == self.id_data), None)
        action = colors_now(arm)
        if not action:
            return
        i, f = next((i for i, t in enumerate(arm.data.wwa_tints) if (t.material, t.kind, t.number) == (self.material, self.kind, self.number)), None), context.scene.frame_current
        if i is not None and context.scene.tool_settings.use_keyframe_insert_auto and f <= action.wwa_end:
            key_tint(arm, i, what, f)
        show_colors(context.scene, True)
    return changed


@props
class WWA_Tint(bpy.types.PropertyGroup):
    material = StringProperty()
    kind = StringProperty()
    number = IntProperty()
    rgb = BoolProperty(default=True)
    has_alpha = BoolProperty(default=True)
    color = FloatVectorProperty(name='Color', size=3, subtype='COLOR_GAMMA', min=-4.02, max=4.01, soft_min=0, soft_max=1, update=tint_changed('color'),
                                description='Pick a color, then make a key with the button next to it')
    alpha = FloatProperty(name='Alpha', min=-4.02, max=4.01, soft_min=0, soft_max=1, update=tint_changed('alpha'),
                          description='For most things 0 is invisible and 1 is all there, but for a few it is the other way around. You see it right away')


def start_colors(arm, name, path, m, base):
    """Turns a color animation into keys that you can change."""
    BUSY.append(1)
    try:
        use_colors(arm, None)
        a = bpy.data.actions.new(name)
        a.use_fake_user = True
        a['wwa_brk'], a['wwa_path'], a['wwa_rig'], a['wwa_rows'] = name, path, arm['wwa_model'], '[]'
        a['wwa_base'] = base64.b64encode(base).decode('ascii') if base else ''
        a.wwa_loop = str(m.loop) if str(m.loop) in [x[0] for x in LOOPS] else '2'
        a.wwa_end = m.length
        use_colors(arm, a)
        for (material, kind, number), lines in m.tracks.items():
            used = used_colors(arm, material)[0].get((kind, number), (False, False))
            add_tint(arm, a, material, kind, number, lines, *used)
        note_rows(arm, a)
        back_to_keys(arm, a)
    finally:
        BUSY.pop()
    return a


def add_tint(arm, action, material, kind, number, lines, rgb, alpha):
    data = arm.data
    i = len(data.wwa_tints)
    t = data.wwa_tints.add()
    t.material, t.kind, t.number, t.rgb, t.has_alpha = material, kind, number, bool(rgb), bool(alpha)
    for what in ('color', 'alpha'):
        key_tint(arm, i, what, 0)
    for f in curves_of(data):
        if f.data_path == 'wwa_tints[%d].color' % i:
            write_line(f, lines[f.array_index])
        elif f.data_path == 'wwa_tints[%d].alpha' % i:
            write_line(f, lines[3])


def lines_of(arm, action):
    """The keys the way the game wants them, and if anything is different from the file: (tracks, changed)"""
    e, base, out = Edited(arm, action), cl.Colors(base64.b64decode(action['wwa_base'])) if action['wwa_base'] else None, collections.OrderedDict()
    changed = base is None or base.length != e.length or base.loop != e.loop
    for i, t in enumerate(e.tints):
        old, (low, high) = base.tracks.get((t.material, t.kind, t.number)) if base else None, cl.used_by(t.kind)
        out[t.material, t.kind, t.number] = lines = []
        for c in range(4):
            v = [e.value(i, c, f) for f in range(e.length + 1)]
            if old and (base.length == e.length or old[c][-1][0] <= e.length) and all(
                    abs(min(max(base.value(old[c], f), low), high) - x) < .02 for f, x in enumerate(v)):
                lines.append(old[c])            # you didn't touch it, so it keeps the exact numbers of the game
            else:
                lines.append([int(round(x)) for x in v])
                changed = True
    return out, changed or list(out) != list(base.tracks)


def colors_sign(arm, action):
    """Changes when the colors change. Says if they are still like you saved them."""
    e = Edited(arm, action)
    v = [[t.material, t.kind, t.number] + [round(e.value(i, c, f), 2) for c in range(4) for f in range(e.length + 1)] for i, t in enumerate(e.tints)]
    return hashlib.md5(json.dumps([e.length, e.loop, v]).encode()).hexdigest()


def colors_changed(arm, action):
    return lines_of(arm, action)[1] and action.get('wwa_same') != colors_sign(arm, action)


def pack_colors(arm, action):
    """The bytes of the .brk, or None if it is still the same."""
    tracks, changed = lines_of(arm, action)
    if not changed or action.get('wwa_same') == colors_sign(arm, action):
        return None
    if not tracks:
        raise Oops('%s has no colors yet. Press "Add a color" first, or pick "No colors"' % action['wwa_brk'])
    for key, lines in tracks.items():
        tracks[key] = [x if isinstance(x[0], tuple) else cl.fit(x, key[1]) for x in lines]
    try:
        return cl.pack(tracks, action.wwa_end, int(action.wwa_loop))
    except (ValueError, struct.error):
        raise Oops('this color animation is too long for one file. Make it shorter')


def nearly(arm, path, joints):
    """If an animation has one joint more or less than this model, and no other model of the file has as many. The game plays them."""
    mine = len(json.loads(arm['wwa_bones']))
    return path in (arm['wwa_file'], arm.get('wwa_guest')) and mine > 2 and abs(joints - mine) == 1 and joints not in joints_in(path).values()


def fill_list(arm):
    """Reads the list of animations again. Gives how many there are for other models."""
    mine, other = len(json.loads(arm['wwa_bones'])), 0
    arm['wwa_colors'] = json.dumps(find_colors(arm))
    now = arm.wwa_moves[arm.wwa_index].name if 0 <= arm.wwa_index < len(arm.wwa_moves) else ''
    arm.wwa_moves.clear()
    for path in json.loads(arm['wwa_sources']):
        try:
            found = moves_in(path)
            there = names_of(path) if limbs_of(arm) else {}
        except (Oops, OSError):
            continue
        # what plays along with a movement of the body has no line of its own
        along = {n.lower() for m in found if m[3] == mine for n, only in partners(arm, path, m[0], there).values() if only} if limbs_of(arm) else ()
        for name, p, own, joints, length in found:
            if joints != mine and name.lower() in along:
                continue
            if joints != mine and not alone_of(arm, joints, name) and not nearly(arm, p, joints):
                other += 1
                continue
            m = arm.wwa_moves.add()
            m.name, m.path, m.own, m.length, m.joints = name, p, own, length, joints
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
    show_limbs(arm, limbs_in(action))
    for b in arm.pose.bones:
        b.rotation_mode = 'QUATERNION'
        b.location, b.rotation_quaternion, b.scale = (0, 0, 0), (1, 0, 0, 0), (1, 1, 1)


def limbs_in(action):
    """What plays along with this animation: {kind: [its name, if it is only for this one, the file]}"""
    return json.loads(action.get('wwa_limbs', '{}')) if action else {}


def new_action(context, arm, name, path, m, exact, length, loop, sounds, base, limbs=None, alone=None):
    a = bpy.data.actions.new(name)
    a.use_fake_user = True
    if limbs:
        a['wwa_limbs'] = json.dumps(limbs)
    if alone:
        a['wwa_alone'] = alone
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
    if limbs_of(arm):
        model = joined_of(arm['wwa_file'], arm['wwa_model'], model) or model
    if len(model.parent) != len(bones_of(arm)):
        raise Oops('the model in %s changed since you opened it. Please open it again' % os.path.basename(arm['wwa_file']))
    skeleton = bn.Skeleton(model)
    skeleton.helped = 'wwa_helpers' in arm
    return skeleton


def play_mode(context, arm):
    move_mode(context, 'OBJECT')
    activate(context, arm)
    bpy.ops.object.mode_set(mode='POSE')


def first_limbs(arm):
    """What you see on a character without an animation: the arms and not the wings, and what is always there."""
    limbs, items = limbs_of(arm), items_of(arm['wwa_model'])
    return [k for k in LIMBS if k in limbs][:1] + [k for k in limbs if k not in LIMBS and (k not in items or not items[k][4])]


def add_model(context, path, name, sources, guest=None):
    """guest: another file with animations for this model"""
    joined, parts = joined_of(path, name, read_model(path, name)), parts_of(path, name)
    head = joined and 'head' in joined.limbs
    if context.object:
        move_mode(context, 'OBJECT')
    right = max([o.location[0] + o.get('wwa_wide', 0) for o in rigs(context.scene)] or [None], key=lambda x: x if x is not None else 0)
    arm = make_rig(context, os.path.splitext(name)[0], parts, joined)
    arm['wwa_file'], arm['wwa_model'], arm['wwa_sources'] = path, name, json.dumps(sources)
    limbs = list(joined.limbs) if joined else []
    arm['wwa_off'] = json.dumps([k for k in limbs if k in OFF or kind_of(k) != k and kind_of(k) in limbs])
    if joined:
        arm['wwa_sizes'] = json.dumps({k: joined.size(k) for k in joined.limbs})
        if head and 'head' not in items_of(name):
            arm['wwa_head'] = head_start(head_of(path, name, parts[0][0])[0])
    show_limbs(arm, first_limbs(arm))
    extras = extras_of(path, name, parts[0][0], arm.get('wwa_head'))
    arm['wwa_extras'] = json.dumps([e[0] for e in extras])
    if guest:
        arm['wwa_guest'] = guest
    arm['wwa_others'] = json.dumps(neighbours(path, name, guest))
    for e in extras:
        if e[3]:
            wear(context, arm, e[0], True)
    activate(context, arm)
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


def saved_files(path):
    """Everything you saved for this .arc, also the colors."""
    folder, out = own_folder(path), saved_moves(path)
    for n in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if n.lower().endswith('.brk') and not n.startswith('.'):
            out[n] = fs.read(os.path.join(folder, n))
    return out


def new_file(path):
    """Where the separate .arc goes."""
    return os.path.join(own_folder(path), 'new', os.path.basename(path))


def into_arc(path, new, force):
    """The .arc with all your animations in it. new: {name: bytes}. Gives (the .arc or None, what to tell)."""
    arc, out, notes = open_arc(path), new_file(path), []
    before = {f['name'].lower() for f in open_arc(out).real()} if os.path.isfile(out) else set()
    there = {f['name'].lower() for f in arc.real()}
    # in the files of cutscenes the game looks for a movement by its name or number, everywhere else by its place in the list
    free = re.match(r'demo\d+\.arc$', os.path.basename(path), re.I)
    put, every = False, {n: b for n, b in saved_files(path).items() if n.lower() not in [x.lower() for x in new]}
    every.update(new)
    for n in sorted(every):
        now = n in new
        if n.lower() not in there and not (free or force and now or n.lower() in before or not arc.moves_others(n[-3:].lower())):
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
            safe = os.path.join(make_folder(path), 'backup', '%s%s%s' % (base, ' %d' % (len(have) + 1) if have else '', end))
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


def save_limb(arm, path, name, joined, limb, numbers, old, own, end, action, base):
    """The movement of the arms, the head or a thing, that is a file of its own: ({name: bytes}, warnings). Nothing if it is still the same."""
    there, word = partners(arm, path, name), WORDS.get(limb, limb)
    size, turn, place, same = joined.split(limb, numbers, numbers[3], old if own else None, end)
    mine = [i for _, i in joined.mine(limb)]
    still = all((i, k) in numbers[3] for i in mine for k in range(3))
    title, alone = there.get(limb, (None, True))
    new = not any(m.name.lower() == name.lower() for m in arm.wwa_moves)
    if new and not alone:       # a new one gets its own file, and doesn't touch the one that others share
        title, alone = None, True
    if limb not in LIMBS:
        # without something to compare it with, only what moves says something
        moves = not still if base and base.length == end else not old and any(np.ptp(x[:, i], axis=0).max() > .01 for x in numbers[:3] for i in mine)
        if not alone or not title and not new:
            uses = '. It uses %s, like others do, so change the %s there' % (title, word) if title else ', so your movement of it isn\'t saved'
            return {}, ['%s has no movement of its own for the %s%s' % (name, word, uses)] if moves else []
        if not title and not moves and limb != 'head':
            return {}, []
    other = next((k for k in LIMBS if k in there and k != limb), None)
    if limb in LIMBS and other:
        return {}, ['In %s the game shows the %s, so your movement of the %s is not used there' % (name, WORDS[other], word)]
    loop = int(action.wwa_loop)
    if old and own and base and loop == base.loop:
        loop = old.loop         # a few play in another way than the body
    was = limbs_in(action)[limb][0]
    if still and old and own and title and title.lower() == was.lower() and loop == old.loop and old.length == end:
        return {}, []
    title = title or partner(arm, name, limb)
    return {title: bn.pack_bck(size, turn, place, loop, bn.Skeleton(joined.limbs[limb][0]).exact(), old.sound if old and own else None, same)}, []


def clean(title):
    """The name without .bck, if the game can use it."""
    title = re.sub(r'\.bck$', '', title.strip(), flags=re.I)
    if not re.match(r'^[a-zA-Z0-9_]{1,40}$', title):
        raise Oops('the name can only have letters, numbers and _')
    return title


def needs_folder(path, where, backup):
    """If you have to pick a folder first. To replace a file without a backup, you don't."""
    return not FOLDERS.place(path) and (where != 'game' or backup)


def same_moves(a, b):
    """If two animations move every bone in the same way, with the same sounds."""
    if (a.length, a.loop, a.count, a.sound) != (b.length, b.loop, b.count, b.sound):
        return False
    return all(np.array_equal(x, y) for f in range(a.length + 1) for x, y in zip(a.at(f), b.at(f)))


def put_away(scene, jobs, where, force, backup):
    """Writes the files, and the new .arc. jobs: [[the .arc, {name: bytes}]]. Gives (what to tell, warnings)."""
    ready, warn, said = [], [], []
    for path, new in jobs:      # nothing is written before everything is ready
        arc, more = into_arc(path, new, force) if where != 'bck' and is_arc(path) else (None, [])
        if where == 'game' and not backup and not FOLDERS.place(path) and (arc is None or more):
            # without a folder, the animation is only written into the .arc file
            raise Oops('nothing was saved. %s' % (more[0] if more else '%s can\'t be replaced' % os.path.basename(path)))
        if needs_folder(path, where, backup):
            raise Oops('nothing was saved. Please pick a folder for your animations first')
        ready.append((path, new, arc))
        warn += more
    for path, new, arc in ready:
        folder, file = make_folder(path) if where != 'game' or backup or FOLDERS.place(path) else None, os.path.basename(path)
        replaced = arc is not None and where == 'game'
        if replaced:
            safe = replace_file(scene, path, arc.build(), backup)
            text = 'It is in %s now.' % path
            text += ' The old one is in %s' % safe if safe else ''
            if not in_game(path):
                warn.append('This file is not inside of an extracted game, so copy it into yours')
            if folder:
                FOLDERS.note(path, folder)
        for n in sorted(new) if folder else []:
            fs.write(os.path.join(folder, n), new[n])
        if not replaced and arc is not None:
            out = new_file(path)
            if not os.path.isdir(os.path.dirname(out)):
                os.makedirs(os.path.dirname(out))
            fs.write(out, arc.build())
            text = 'Your game is not changed yet. Copy the new %s into it, from %s' % (file, os.path.dirname(out))
        elif not replaced:
            text = 'It is in %s' % folder
        said.append(text)
    return '. '.join(x.rstrip('.') for x in said), warn


def save_colors(context, arm, where, force, backup=True):
    """Like save_move, for a model that has only colors and no animations."""
    edit = colors_now(arm)
    paint = pack_colors(arm, edit) if edit else None
    if not paint:
        raise Oops('nothing was saved, because you haven\'t changed the colors yet')
    said, warn = put_away(context.scene, [[edit['wwa_path'], {edit['wwa_brk']: paint}]], where, force, backup)
    edit['wwa_base'], edit['wwa_same'] = base64.b64encode(paint).decode('ascii'), colors_sign(arm, edit)
    said = 'Saved %s, %d frames, %.1f KB. ' % (edit['wwa_brk'], edit.wwa_end, len(paint) / 1024.) + said
    return said + ''.join('. ' + w for w in warn), bool(warn)


def save_move(context, arm, title, where, force, backup=True):
    """Writes the .bck and the new .arc. where: copy, game or bck. Gives (what to tell, is it a warning)."""
    action, scene = settle(context, arm), context.scene
    if action.get('wwa_only'):
        return save_colors(context, arm, where, force, backup)
    title = clean(title)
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
    joined, others, last, single = limbs_of(arm) and skeleton.model, [], length, action.get('wwa_alone')
    if single and any(m.name.lower() == name.lower() and m.path == path and not alone_of(arm, m.joints, m.name) for m in arm.wwa_moves):
        raise Oops('%s is an animation of the whole character, and this one is only for the %s. Take another name' % (name, WORDS.get(single, single)))
    for k, (_, own, b) in sorted(limbs_in(action).items()) if joined and not single else []:
        old = models.Movement(base64.b64decode(b)) if b else None
        # a few of them are longer or shorter than the movement of the body
        end = old.length if old and own and base and base.length == length else length
        others.append((k, old, own, end))
        last = max(last, end)
    both = joined.movement(base, [(k, old, own) for k, old, own, _ in others if old]) if joined and base and not single else base
    if single:
        both = joined.movement(bn.Pose(joined, still_pose(arm, path), length), [(single, base, True)] if base else [])
    own = []
    numbers = skeleton.from_bones(read_pose(context, arm, range(last + 1), own), rest_of(arm), both, own[0])
    arms, warn = {}, []
    try:
        if single:
            if base and base.length == length and any((i, k) not in numbers[3] for i in range(joined.count) for k in range(3)):
                warn.append('This animation is only for the %s, so what you changed on the rest of the character isn\'t saved' % WORDS.get(single, single))
            numbers = joined.split(single, numbers, numbers[3], base, length)
            skeleton = bn.Skeleton(joined.limbs[single][0])
        elif joined:
            for k, old, own, end in others:
                more, w = save_limb(arm, path, name, joined, k, numbers, old, own, end, action, base)
                arms.update(more)
                warn += w
            numbers = tuple(x[:length + 1, :joined.count] for x in numbers[:3]) + (
                {k: v for k, v in numbers[3].items() if k[0] < joined.count} if base and base.length == length else {},)
        data = skeleton.pack(*numbers, loop=int(action.wwa_loop), sound=(kind, sounds) if sounds or base and base.sound else None)
        if action.get('wwa_more'):
            data = bn.with_joints(data, read_model(arm['wwa_file'], arm['wwa_model']), base64.b64decode(action['wwa_more']))
    except (ValueError, struct.error):
        raise Oops('this animation is too long for one file. Make it shorter')
    old = base64.b64decode(action['wwa_base']) if base and not action.get('wwa_more') else None
    if old and same_moves(models.Movement(data), base):
        data = old          # nothing moved, so it stays exactly the file of the game
    room = link_room(path, name) if is_arc(path) else None
    if room and len(data) > LINK_ROOMS[-1]:
        raise Oops('this animation needs %.1f KB, and the game never has more than %d KB for one animation of Link. Make it shorter' %
                   (len(data) / 1024, LINK_ROOMS[-1] // 1024))
    if room and len(data) > room:
        warn.append('It has %.1f KB, but the game may only have %d KB for this one, and then it breaks. Make it shorter or simpler' % (len(data) / 1024, room // 1024))
    new = dict(arms)
    new[name] = data
    jobs, edit = [[path, new]], colors_now(arm)
    paint = pack_colors(arm, edit) if edit else None
    if paint:           # most of the time the colors are in the same file
        if edit['wwa_path'] == path:
            new[edit['wwa_brk']] = paint
        else:
            jobs.append([edit['wwa_path'], {edit['wwa_brk']: paint}])
    said, more = put_away(scene, jobs, where, force, backup)
    warn += more
    if paint:
        edit['wwa_base'], edit['wwa_same'] = base64.b64encode(paint).decode('ascii'), colors_sign(arm, edit)
    action['wwa_name'], action['wwa_path'] = name, path
    leave(scene, action)
    enter(scene, action)
    fill_list(arm)
    arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.name == name and m.path == path), arm.wwa_index)
    said = 'Saved %s, %d frames, %.1f KB. ' % (' and '.join([name] + sorted(arms) + ([edit['wwa_brk']] if paint else [])), length, sum(len(x) for _, y in jobs for x in y.values()) / 1024.) + said
    return said + ''.join('. ' + w for w in warn), bool(warn)


# ------------------------------------------------------------------------------- buttons

class Button:
    bl_options = {'REGISTER', 'UNDO'}
    kind = 'INFO'

    def execute(self, context):
        try:
            leave_edit(context)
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
    joints = IntProperty()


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


def add_guest(context, path, name, guest):
    """A character from another file, together with its animations in this one."""
    folder = os.path.dirname(path)
    more = [os.path.join(folder, n) for n in MORE.get(os.path.basename(path).lower(), [])]
    return add_model(context, path, name, [path] + [p for p in more if os.path.isfile(p) and p != guest] + [guest], guest)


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
        if models_in(path):
            arm = add_model(context, path, best_model(path, [m for p in sources for m in moves_in(p)]), sources)
        else:
            guests = guests_of(path)
            if not guests:
                best_model(path, [])        # that says what to do
            arm = add_guest(context, guests[0][0], guests[0][1], path)
        other = fill_list(arm)
        if arm.get('wwa_guest'):
            arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.path == path), 0)
        play_mode(context, arm)
        if len(sources) == 1 and os.path.basename(path).lower() in MORE:
            self.kind = 'WARNING'
            return 'Opened Link, but LkAnm.arc with his animations is not in the same folder. Use "More animations" to pick it'
        return 'Opened %s with %d bones and %d animations%s' % (arm['wwa_model'], len(json.loads(arm['wwa_bones'])), len(arm.wwa_moves),
                                                               ' (%d more are for other models, see "Also in this file")' % other if other else '')


# Blender forgets the words in a list if nobody else keeps them
# lists that Blender shows have to stay in here
LISTS = {}


@props
class WWA_OT_model(WithModel, bpy.types.Operator):
    """Opens this model next to the other one, with its own bones and animations"""
    bl_idname = 'wwa.model'
    bl_label = 'Open this model'
    model = StringProperty()
    file = StringProperty()

    def go(self, context):
        old = rig(context)
        path, guest = self.file or old['wwa_file'], old.get('wwa_guest') or old['wwa_file']
        there = next((o for o in rigs(context.scene) if o['wwa_file'] == path and o['wwa_model'] == self.model and
                      (path == old['wwa_file'] or path == guest or o.get('wwa_guest') == guest)), None)
        if there:
            move_mode(context, 'OBJECT')
            play_mode(context, there)
            return '%s was open already. It is selected now' % self.model
        if path == old['wwa_file']:
            arm = add_model(context, path, self.model, json.loads(old['wwa_sources']), old.get('wwa_guest'))
        elif path == guest:
            arm = add_model(context, path, self.model, [path])
        else:
            arm = add_guest(context, path, self.model, guest)
        fill_list(arm)
        arm.wwa_index = next((i for i, m in enumerate(arm.wwa_moves) if m.path == guest), 0)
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


def read_move(path, name, own, original=False):
    """The bytes of an animation: yours, the one in the file, or the one from before the file was replaced."""
    if own and not original:
        return fs.read(os.path.join(own_folder(path), name))
    if not is_arc(path):
        return fs.unpack_yaz0(fs.read(path))
    return as_it_was(path, name) if original else file_in(open_arc(path), name)


def still_pose(arm, path):
    """How a character stands while only its head or a thing moves: like at the start of the animation in which it waits."""
    mine = len(json.loads(arm['wwa_bones']))
    for m in moves_in(path):
        if m[3] == mine and 'wait' in m[0].lower():
            return models.Movement(read_move(path, m[0], False))
    return None


def load_move(context, arm, item, original=False):
    """Reads an animation and gives it to the bones."""
    name, path = item.name, item.path
    b = read_move(path, name, item.own, original)
    if b is None:
        raise Oops('%s is only in your own folder, the game has no original of it' % name)
    try:
        move = models.Movement(b)
    except (ValueError, IndexError, struct.error):
        raise Oops('%s can\'t be read' % name)
    more = nearly(arm, path, move.count) and not (limbs_of(arm) and alone_of(arm, move.count, name)) and b
    if more:
        b = bn.with_joints(b, read_model(arm['wwa_file'], arm['wwa_model']))
        move = models.Movement(b)
    skeleton, both, limbs, single = skeleton_of(arm), move, {}, limbs_of(arm) and alone_of(arm, move.count, name)
    if single:
        # only for the head or a thing. The character stands still
        both = skeleton.model.movement(bn.Pose(skeleton.model, still_pose(arm, path), move.length), [(single, move, True)])
        limbs = {k: ('', True, '') for k in first_limbs(arm) + [single] if single not in LIMBS or k not in LIMBS or k == single}
    elif limbs_of(arm):
        # the arms, the head and the things play along, with their own animations
        there, saved, others = partners(arm, path, name), [n.lower() for n in saved_moves(path)] if is_arc(path) else [], []
        for k, (title, only) in there.items():
            limbs[k] = title or '', only, ''
            if not title:
                continue
            b2 = read_move(path if is_arc(path) else os.path.join(os.path.dirname(path), title), title, title.lower() in saved, original)
            try:
                others.append((k, models.Movement(b2), only))
                limbs[k] = title, only, base64.b64encode(b2).decode('ascii')
            except (TypeError, ValueError, IndexError, struct.error):
                pass
        for k in first_limbs(arm):
            if k == 'head' or k in LIMBS and not any(x in limbs for x in LIMBS):
                limbs.setdefault(k, ('', True, ''))
        both = skeleton.model.movement(move, others)
    m = skeleton.to_bones(both, range(both.length + 1), rest_of(arm))[0]
    sounds = [[f, n, rest.hex()] for f, n, rest in (move.sound[1] if move.sound else [])]
    action = new_action(context, arm, name, path, m, skeleton.exact(), move.length, move.loop, sounds,
                        base64.b64encode(b).decode('ascii'), limbs, single)
    if more:
        action['wwa_more'] = base64.b64encode(more).decode('ascii')
    return action


def opened(arm, item):
    """This animation, if it was opened before in this .blend file."""
    return next((a for a in bpy.data.actions if a.get('wwa_name') == item.name and a.get('wwa_path') == item.path and
                 a.get('wwa_rig') == arm['wwa_model'] and ('wwa_limbs' in a) == bool(limbs_of(arm))), None)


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
        on_frame(context.scene)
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
        limbs, there = {}, partners(arm, path, title + '.bck') if limbs_of(arm) else {}
        now = [k for k in limbs_in(action_of(arm)) if k in LIMBS]
        limb = ([k for k in LIMBS if k in there] or now or [k for k in LIMBS if k in limbs_of(arm)])[:1]
        for k in limb + [x for x in limbs_of(arm) if x not in LIMBS and (x in first_limbs(arm) or x in there or x in limbs_in(action_of(arm)))]:
            limbs[k] = '', True, ''
        new_action(context, arm, title + '.bck', path, m, skeleton.exact(), self.length, 0, [], '', limbs)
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


class Picker(Button):
    bl_options = {'INTERNAL', 'UNDO'}

    def invoke(self, context, event):
        home = os.path.expanduser('~')
        self.directory = os.path.join(FOLDERS.now() or next((p for p in (os.path.join(home, 'Documents'), home) if os.path.isdir(p)), ''), '')
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def go(self, context):
        FOLDERS.pick(bpy.path.abspath(self.directory))
        for arm in rigs(context.scene):
            fill_list(arm)
        if self.then:
            said, warning = save_move(context, rig(context), **json.loads(self.then))
            self.kind = 'WARNING' if warning else 'INFO'
            return said
        return 'New animations are saved in %s from now on' % FOLDERS.now()



@props
class WWA_OT_folder(Picker, bpy.types.Operator):
    """The folder where your animations are saved. Click to pick another one. What you have in the old one stays there, and the add-on still finds it"""
    bl_idname = 'wwa.folder'
    bl_label = 'Save my animations here'
    directory = StringProperty(subtype='DIR_PATH')
    filter_folder = BoolProperty(default=True, options={'HIDDEN'})
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})      # what you chose in the save window, if it asked for this folder


@props
class WWA_OT_backup(Picker, bpy.types.Operator):
    """The folder for the backup. The new .arc file goes right where the old one is"""
    bl_idname = 'wwa.backup'
    bl_label = 'Use as backup folder'
    directory = StringProperty(subtype='DIR_PATH')
    filter_folder = BoolProperty(default=True, options={'HIDDEN'})
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})


NOTHING = 'Nothing was saved. The .arc file is the way it was'


@props
class WWA_OT_now(WithMove, bpy.types.Operator):
    """Goes on with what you chose above"""
    bl_idname = 'wwa.now'
    bl_label = 'Save for the game'
    bl_options = {'INTERNAL'}
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def go(self, context):
        then = json.loads(self.then)
        arm = rig(context)
        path = target_of(arm, clean(then['title']) + '.bck', action_of(arm)['wwa_path'])
        need = needs_folder(path, then['where'], then['backup'])
        if need:
            op = bpy.ops.wwa.backup if then['where'] == 'game' else bpy.ops.wwa.folder
        else:
            op = bpy.ops.wwa.sure if then['where'] == 'game' and not then['backup'] else bpy.ops.wwa.write
        folders.close_window(context, op, then=self.then)


class WWA_OT_wait(folders.Wait, bpy.types.Operator):
    """Keeps the window open until you choose something"""
    bl_idname = 'wwa.wait'


@props
class WWA_OT_sure(WithMove, bpy.types.Operator):
    """Asks one more time before the file is replaced without a backup"""
    bl_idname = 'wwa.sure'
    bl_label = 'Are you sure?'
    bl_options = {'INTERNAL'}
    place = FloatProperty(min=0, max=1, get=folders.look, options={'HIDDEN', 'SKIP_SAVE'})
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def invoke(self, context, event):
        return folders.open_window(self, context, wide(context, 440), bpy.ops.wwa.wait, must=True)

    def cancel(self, context):
        folders.went_away(bpy.ops.wwa.nothing)

    def draw(self, context):
        folders.draw_sure(self.layout, self, 'wwa.answer', self.then)

    def go(self, context):
        pass


@props
class WWA_OT_answer(WithMove, bpy.types.Operator):
    """Replaces the file without a backup, or leaves everything the way it is"""
    bl_idname = 'wwa.answer'
    bl_label = 'Are you sure?'
    bl_options = {'INTERNAL'}
    yes = BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def go(self, context):
        if self.yes:
            folders.close_window(context, bpy.ops.wwa.write, then=self.then)
            return
        folders.close_window(context)
        return NOTHING


class WWA_OT_nothing(Button, bpy.types.Operator):
    """Says that nothing was saved"""
    bl_idname = 'wwa.nothing'
    bl_label = 'Nothing was saved'
    bl_options = {'INTERNAL'}

    def go(self, context):
        return NOTHING


@props
class WWA_OT_write(WithMove, bpy.types.Operator):
    """Saves what you chose in the window"""
    bl_idname = 'wwa.write'
    bl_label = 'Save for the game'
    bl_options = {'INTERNAL', 'UNDO'}
    then = StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    def go(self, context):
        said, warning = save_move(context, rig(context), **json.loads(self.then))
        self.kind = 'WARNING' if warning else 'INFO'
        return said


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
    place = FloatProperty(min=0, max=1, get=folders.look, options={'HIDDEN', 'SKIP_SAVE'})
    backup = BoolProperty(name='Keep a backup of the old file (a good idea)', default=True, description='Puts a copy of the old file into your folder first')
    force = BoolProperty(name='Add it even if the others move', description='Only for people who change the code of the game too. A new animation moves '
                         'the files behind it to another place in the .arc, and the game finds most of them by their place')

    def target(self, context):
        """(name of the .bck, the file it belongs to, what to make)"""
        name, arm = re.sub(r'\.bck$', '', self.title.strip(), flags=re.I) + '.bck', rig(context)
        path = target_of(arm, name, action_of(arm)['wwa_path'])
        return name, path, self.where if is_arc(path) else 'bck'

    def invoke(self, context, event):
        self.title, self.backup, self.force = os.path.splitext(action_of(rig(context))['wwa_name'])[0], True, False
        return folders.open_window(self, context, wide(context, 440), bpy.ops.wwa.wait, field=True)

    def cancel(self, context):
        folders.went_away(bpy.ops.wwa.nothing)

    def check(self, context):
        return True         # Blender 2.79 only shows what changed in the window if this says so

    def draw(self, context):
        self.draw_choice(context)
        folders.draw_place(self.layout, self)

    def draw_choice(self, context):
        l, arm = self.layout, rig(context)
        l.label(text='Save for the game')
        only = action_of(arm).get('wwa_only')
        kind = '.brk' if only else '.bck'
        if not only:
            l.prop(self, 'title')
        name, path, where = self.target(context)
        ask, lost = needs_folder(path, where, self.backup), FOLDERS.lost()
        then = {'title': self.title, 'where': where, 'force': self.force, 'backup': self.backup}
        if not is_arc(path):
            if ask:
                l.label(text='Next, you choose a folder for your animations.', icon='FILE_FOLDER')
            folders.main_button(l, 'wwa.now', 'Choose where to save the ' + kind if ask else 'Make the ' + kind, then)
            return
        file, folder = os.path.basename(path), own_folder(path)
        there = any(m.name.lower() == name.lower() and m.path == path for m in arm.wwa_moves)
        edit = colors_now(arm)
        edit = edit if edit and len(arm.data.wwa_tints) and colors_changed(arm, edit) else None
        fits = not edit or edit['wwa_brk'] in colors_in(edit['wwa_path'])
        if only and not edit:
            l.label(text='You haven\'t changed the colors yet, so there is nothing to save.', icon='INFO')
            return
        if only:
            there = True
            l.label(text='%s %s %s' % (edit['wwa_brk'], 'replaces the old one in' if fits else 'is not in', file), icon='FILE_TICK' if fits else 'QUESTION')
        else:
            l.label(text='%s in %s' % ('It replaces the old one' if there else 'This name is not', file), icon='FILE_TICK' if there else 'QUESTION')
        if edit and not only:
            l.label(text='The colors are saved with it, in %s%s' % (edit['wwa_brk'], '' if edit['wwa_path'] == path else ' in ' + os.path.basename(edit['wwa_path'])),
                    icon='FILE_TICK' if fits else 'QUESTION')
        if not there or not fits:
            l.prop(self, 'force')
        there = partners(arm, path, name) if limbs_of(arm) else {}
        for k in there if not action_of(arm).get('wwa_alone') else ():
            if there[k][1]:
                l.label(text='The %s %s saved with it, in %s' % (WORDS.get(k, k), 'are' if k in MANY else 'is', there[k][0]), icon='FILE_TICK')
        c = l.column(align=True)
        if only:
            c.prop_enum(self, 'where', 'copy')
            c.prop_enum(self, 'where', 'game')
            c.prop_enum(self, 'where', 'bck', text='Only make the .brk file')
        else:
            c.prop(self, 'where', expand=True)
        b = l.box().column()
        if ask and lost:
            b.label(text='The folder you picked before isn\'t there right now:', icon='ERROR')
            folders.show_path(b, lost)
        if self.where == 'copy' and ask:
            b.label(text='Next, you choose a folder for your animations.', icon='FILE_FOLDER')
            b.label(text='The new %s goes in there, together with your %s files.' % (file, kind))
            b.label(text='You only choose it once, and you can change it later in the panel.')
            b.label(text='Your game doesn\'t change until you copy the new file into it yourself.')
        elif self.where == 'copy':
            b.label(text='The new %s goes into the folder "new" in' % file, icon='FILE_FOLDER')
            folders.show_path(b, folder)
            b.label(text='Your game doesn\'t change until you copy it into the game yourself.')
        elif self.where == 'game':
            b.label(text='This writes over %s.' % file, icon='ERROR')
            b.label(text='You can\'t undo this in Blender. The file is in')
            folders.show_path(b, os.path.dirname(path))
            if not in_game(path):
                b.label(text='That is not inside of an extracted game, so you still have to copy it there.', icon='QUESTION')
            folders.draw_backup(b, self)
            if ask:
                b.label(text='Next, you choose a folder for the backup and your %s files.' % kind, icon='FILE_FOLDER')
                b.label(text='The .arc itself stays where it is. You only choose this folder once.')
            elif FOLDERS.place(path):
                b.label(text='Your %s files%s go into' % (kind, ' and the backup' if self.backup else ''), icon='FILE_FOLDER')
                folders.show_path(b, folder)
            if not self.backup:
                b.label(text='Without a backup, what is in the file now is gone.', icon='ERROR')
        elif ask:
            b.label(text='Next, you choose a folder for your animations.', icon='FILE_FOLDER')
            b.label(text='You only choose it once, and you can change it later in the panel.')
        else:
            b.label(text='It goes into', icon='FILE_FOLDER')
            folders.show_path(b, folder)
        more = len([n for n in saved_files(path) if n.lower() not in (name.lower(), edit['wwa_brk'].lower() if edit else '')])
        if more and self.where != 'bck':
            b.label(text='The other %d you saved for this file go in too.' % more if more > 1 else 'The other one you saved for this file goes in too.')
        folders.main_button(l, 'wwa.now', {
            'copy': 'Choose where to save the new .arc' if ask else 'Make the new .arc',
            'bck': 'Choose where to save the ' + kind if ask else 'Make the ' + kind,
            'game': 'Permanently replace .arc' if not self.backup else 'Choose a backup .arc location' if ask else 'Back up and replace .arc'}[where], then)

    def go(self, context):
        arm = rig(context)
        _, path, where = self.target(context)
        if needs_folder(path, where, self.backup):
            raise Oops('nothing was saved. Please pick a folder for your animations first')
        said, warning = save_move(context, arm, self.title, where, self.force, self.backup)
        self.kind = 'WARNING' if warning else 'INFO'
        return said


@props
class WWA_OT_wear(WithModel, bpy.types.Operator):
    """Shows or hides this. It moves along with the bone it hangs on"""
    bl_idname = 'wwa.wear'
    bl_label = 'Show or hide'
    what = StringProperty()

    def go(self, context):
        arm = rig(context)
        mode = arm.mode
        on = not dict(worn(arm)).get(self.what)
        move_mode(context, 'OBJECT')
        if on:      # only one head at a time
            for k, seen in worn(arm):
                if seen and k != self.what and kind_of(k) == kind_of(self.what):
                    wear(context, arm, k, False)
        wear(context, arm, self.what, on)
        activate(context, arm)
        move_mode(context, mode)


def follow(arm):
    """Without bone animations, the timeline is as long as the colors."""
    action, scene = action_of(arm), bpy.context.scene
    if action and action.get('wwa_only') and scene.wwa_now == action:
        pick = color_of(arm, action)
        edit = edit_of(arm, pick)
        m = colors_in(pick[1]).get(pick[0]) if pick and not edit else None
        end = edit.wwa_end if edit else m.length if m else action['wwa_length']
        action['wwa_length'] = scene.frame_end = max(end, 1)
        if pick:
            action['wwa_path'] = pick[1]


def end_changed(self, context):
    for arm in rigs(context.scene):
        if colors_now(arm) == self:
            follow(arm)


class WWA_OT_only(WithModel, bpy.types.Operator):
    """This model has no bone animations, but its colors can change over time. This lets you see and change them"""
    bl_idname = 'wwa.only'
    bl_label = 'Open the colors'

    @classmethod
    def poll(cls, context):
        arm = rig(context)
        return arm is not None and not len(arm.wwa_moves)

    def go(self, context):
        arm = rig(context)
        there = json.loads(arm.get('wwa_colors', '[]'))
        if not there and not color_choices(arm):
            raise Oops('this model has no colors that can change')
        settle(context, arm)
        a = next((a for a in bpy.data.actions if a.get('wwa_only') and a.get('wwa_path') in [arm['wwa_file']] + [x[1] for x in there] and
                  a.get('wwa_rig') == arm['wwa_model']), None)
        if a:
            use_action(context, arm, a)
            enter(context.scene, a)
        else:
            skeleton = skeleton_of(arm)
            title = os.path.splitext(arm['wwa_model'])[0]
            a = new_action(context, arm, title, arm['wwa_file'], skeleton.to_bones(None, [0], rest_of(arm))[0], skeleton.exact(), 30, 0, [], '')
            a['wwa_only'] = 1
            a['wwa_color'] = next((n for n, _ in there if n.lower() == title.lower() + '.brk'), there[0][0] if there else '')
        follow(arm)
        play_mode(context, arm)
        context.scene.frame_set(0)
        on_frame(context.scene)
        return 'Press play, or pick another one under "Colors"' if there else 'Press "New color animation" to make one'


def color_items(self, context):
    arm = rig(context)
    there = json.loads(arm.get('wwa_colors', '[]')) if arm else []
    LISTS['color'] = [('none', 'No colors', 'The normal look')] + [(n, n, '') for n in sorted({n for n, _ in there})]
    return LISTS['color']


@props
class WWA_OT_color(WithMove, bpy.types.Operator):
    """Picks the color animation (.brk) that plays together with this animation"""
    bl_idname = 'wwa.color'
    bl_label = 'Colors'
    bl_property = 'name'
    name = EnumProperty(items=color_items, name='Colors')

    def go(self, context):
        action_of(rig(context))['wwa_color'] = '' if self.name == 'none' else self.name
        follow(rig(context))
        on_frame(context.scene)


class WithColors(Button):
    @classmethod
    def poll(cls, context):
        return colors_now(rig(context)) is not None


class WWA_OT_color_edit(WithMove, bpy.types.Operator):
    """Turns this color animation into keys, so you can change it. Your file only changes when you save"""
    bl_idname = 'wwa.color_edit'
    bl_label = 'Change these colors'

    def go(self, context):
        arm = rig(context)
        pick = color_of(arm, action_of(arm))
        if not pick:
            raise Oops('please pick a color animation first')
        if not edit_of(arm, pick):
            m = colors_in(pick[1])[pick[0]]
            start_colors(arm, pick[0], pick[1], m, m.bytes)
        on_frame(context.scene)
        return 'Go to a frame, pick a color and press the button next to it to make a key'


@props
class WWA_OT_color_new(WithMove, bpy.types.Operator):
    """Starts a new color animation (.brk) for this model"""
    bl_idname = 'wwa.color_new'
    bl_label = 'New color animation'
    title = StringProperty(name='Name', description='Letters, numbers and _. To replace a color animation of the game, use its name')
    length = IntProperty(name='Last frame', default=30, min=1, max=30000, description='The game plays 30 frames in a second')

    def invoke(self, context, event):
        arm = rig(context)
        name = os.path.splitext(action_of(arm)['wwa_name'])[0]
        self.title = name if not any(x[0].lower() == name.lower() + '.brk' for x in json.loads(arm['wwa_colors'])) else 'my_colors'
        self.length = max(context.scene.frame_end, 1)
        return context.window_manager.invoke_props_dialog(self)

    def go(self, context):
        arm, action = rig(context), action_of(rig(context))
        name = re.sub(r'\.brk$', '', self.title.strip(), flags=re.I)
        if not re.match(r'^[a-zA-Z0-9_]{1,40}$', name):
            raise Oops('the name can only have letters, numbers and _')
        name += '.brk'
        old = next((x for x in json.loads(arm['wwa_colors']) if x[0].lower() == name.lower()), None)
        if edit_of(arm, old):
            raise Oops('you are already changing %s. Pick it in the list of colors' % old[0])
        if not color_choices(arm):
            raise Oops('this model has no colors that can change')
        path = old[1] if old else action['wwa_path'] if is_arc(action['wwa_path']) else arm['wwa_file']
        m = colors_in(path).get(old[0]) if old else None
        empty = cl.Colors.empty(self.length, 0)
        start_colors(arm, old[0] if old else name, path, empty, m.bytes if m else None)
        arm['wwa_colors'] = json.dumps(find_colors(arm))
        action['wwa_color'] = old[0] if old else name
        follow(arm)
        on_frame(context.scene)
        return 'Now press "Add a color" and choose what changes its color'


@props
class WWA_OT_color_fresh(WithColors, bpy.types.Operator):
    """Reads these colors from the file again. What you changed in Blender and didn't save is lost"""
    bl_idname = 'wwa.color_fresh'
    bl_label = 'Start the colors over'
    which = EnumProperty(name='Read', items=[('own', 'The last one you saved', 'If you never saved it, this is the one of the game'),
                                             ('game', 'The original of the game', 'The one in the .arc file you opened, or in its backup if you replaced it')])

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def go(self, context):
        arm = rig(context)
        old = colors_now(arm)
        name, path = old['wwa_brk'], old['wwa_path']
        m = colors_in(path).get(name) if self.which == 'own' else None
        b = m.bytes if m else as_it_was(path, name) if self.which == 'game' else None
        use_colors(arm, None)
        bpy.data.actions.remove(old)
        if b:
            start_colors(arm, name, path, cl.Colors(b), b)
        arm['wwa_colors'] = json.dumps(find_colors(arm))
        on_frame(context.scene)
        return '%s is the way it was in the file again' % name if b else '%s was only in Blender, so it is gone' % name


@props
class WWA_OT_color_key(WithColors, bpy.types.Operator):
    """Makes a key at this frame, so the color stays. If there is a key already and nothing changed, it takes the key away"""
    bl_idname = 'wwa.color_key'
    bl_label = 'Make a color key'
    number = IntProperty(options={'HIDDEN'})
    what = StringProperty(options={'HIDDEN'})

    def go(self, context):
        arm, f = rig(context), context.scene.frame_current
        action = colors_now(arm)
        if not 0 <= f <= action.wwa_end:
            raise Oops('the colors end at frame %d. Go to an earlier frame, or raise "Last color frame"' % action.wwa_end)
        e = Edited(arm, action)
        there, new = e.keyed(self.number, self.what, f)
        lines = [e.curve(self.number, c) for c in (range(3) if self.what == 'color' else (3,))]
        if there and not new:
            if any(x is None or len(x.keyframe_points) < 2 for x in lines):
                raise Oops('this is the only key of this color, so it stays')
            for x in lines:
                for k in [k for k in x.keyframe_points if k.co[0] == f]:
                    x.keyframe_points.remove(k)
                x.update()
            back_to_keys(arm, action)
        else:
            key_tint(arm, self.number, self.what, f)
        on_frame(context.scene)


def add_items(self, context):
    arm = rig(context)
    there = {(t.material, t.kind, t.number) for t in arm.data.wwa_tints} if arm else set()
    LISTS['add'] = [('|'.join((m, k, str(n))), '%s, %s %d' % (m, 'color' if k == 'color' else 'fixed color', n + 1), '')
                    for m, k, n in (color_choices(arm) if arm else []) if (m, k, n) not in there] or [('none', 'Every color is already there', '')]
    return LISTS['add']


@props
class WWA_OT_color_add(WithColors, bpy.types.Operator):
    """Adds another color of the model that can change over time"""
    bl_idname = 'wwa.color_add'
    bl_label = 'Add a color'
    bl_property = 'which'
    which = EnumProperty(items=add_items, name='Color')

    def go(self, context):
        if self.which == 'none':
            return
        arm = rig(context)
        action, (material, kind, number) = colors_now(arm), self.which.rsplit('|', 2)
        number = int(number)
        used, mixer = used_colors(arm, material)
        now = (mixer.color if kind == 'color' else mixer.constant)[number]
        BUSY.append(1)
        try:
            add_tint(arm, action, material, kind, number, [[(0, int(v), 0, 0)] for v in now], *used[kind, number])
            note_rows(arm, action)
            back_to_keys(arm, action)
        finally:
            BUSY.pop()
        on_frame(context.scene)


@props
class WWA_OT_color_remove(WithColors, bpy.types.Operator):
    """Takes this color out of the color animation. The model shows its normal color again"""
    bl_idname = 'wwa.color_remove'
    bl_label = 'Take this color out'
    number = IntProperty(options={'HIDDEN'})

    def go(self, context):
        arm, n = rig(context), self.number
        action, data = colors_now(arm), arm.data
        place = re.compile(r'^wwa_tints\[(\d+)\]\.(\w+)$')
        gone = [f for f in curves_of(data) if place.match(f.data_path) and int(place.match(f.data_path).group(1)) == n]
        remove_curves(data, gone)
        for f in curves_of(data):
            x = place.match(f.data_path)
            if x and int(x.group(1)) > n:
                f.data_path = 'wwa_tints[%d].%s' % (int(x.group(1)) - 1, x.group(2))
        BUSY.append(1)
        try:
            data.wwa_tints.remove(n)
            note_rows(arm, action)
            back_to_keys(arm, action)
        finally:
            BUSY.pop()
        on_frame(context.scene)


def draw_colors(layout, context, arm, action):
    """The part of the panel for the colors."""
    s, pick = context.scene, color_of(arm, action)
    edit = edit_of(arm, pick)
    b = layout.box()
    if json.loads(arm['wwa_colors']):
        r = b.row(align=True)
        r.operator_menu_enum('wwa.color', 'name', text='Colors: ' + (pick[0] if pick else 'none'), icon='COLOR')
        if edit:
            r.operator('wwa.color_fresh', text='', icon='FILE_REFRESH')
    if not edit:
        c = b.column(align=True)
        if pick:
            c.operator('wwa.color_edit', icon='COLOR')
        c.operator('wwa.color_new', icon='ACTION')
        return
    e, f, open_ = Edited(arm, edit), s.frame_current, False
    for i, t in enumerate(arm.data.wwa_tints):
        c = b.column(align=True)
        r = c.row(align=True)
        r.label(text=tint_title(t))
        r.operator('wwa.color_remove', text='', icon='X', emboss=False).number = i
        if not t.rgb and not t.has_alpha:
            c.label(text='This model doesn\'t show it')
        for what in [w for w, on in (('color', t.rgb), ('alpha', t.has_alpha)) if on]:
            there, new = e.keyed(i, what, f)
            r = c.row(align=True)
            r.prop(t, what, text='' if what == 'color' else 'Alpha', slider=what == 'alpha')
            k = r.operator('wwa.color_key', text='', icon=('DECORATE_KEYFRAME' if there else 'DECORATE_ANIMATE') if NEW else 'SPACE2' if there else 'SPACE3')
            k.number, k.what = i, what
            open_ = open_ or new
    if open_:
        b.label(text='Press the button next to it to keep it', icon='ERROR')
    if f > edit.wwa_end:
        b.label(text='The colors end at frame %d' % edit.wwa_end, icon='ERROR')
    c = b.column(align=True)
    c.operator_menu_enum('wwa.color_add', 'which', icon='ZOOMIN' if not NEW else 'ADD')
    c.prop(edit, 'wwa_end')
    c.prop(edit, 'wwa_loop', text='')


class WWA_PT_panel(bpy.types.Panel):
    bl_label = 'Animation editor'
    bl_idname = 'WWA_PT_panel'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI' if NEW else 'TOOLS'
    bl_category = 'WW Animation'

    def draw(self, context):
        s, l, arm = context.scene, self.layout, rig(context)
        c = l.column(align=True)
        c.operator('wwa.open', icon='FILE_FOLDER' if NEW else 'FILESEL')
        if not arm:
            return
        c = l.column(align=True)
        c.label(text='%s, %s' % (os.path.basename(arm['wwa_file']), arm['wwa_model']), icon='OUTLINER_OB_ARMATURE')
        c.template_list('WWA_UL_moves', '', arm, 'wwa_moves', arm, 'wwa_index', rows=8)
        if len(arm.wwa_moves):
            r = c.row(align=True)
            r.operator('wwa.load', icon='PLAY')
            r.operator('wwa.fresh', text='', icon='FILE_REFRESH')
        else:
            c.operator('wwa.only', icon='COLOR')
        c = l.column(align=True)
        c.operator('wwa.new', icon='ACTION')
        c.operator('wwa.more', icon='ACTION')
        things = worn(arm)
        if things:
            b = l.box()
            b.prop(s, 'wwa_things', icon='TRIA_DOWN' if s.wwa_things else 'TRIA_RIGHT', emboss=False)
            c = b.column_flow(columns=2, align=True)
            for k, seen in things if s.wwa_things else ():
                eye = ('HIDE_OFF' if seen else 'HIDE_ON') if NEW else 'RESTRICT_VIEW_OFF' if seen else 'RESTRICT_VIEW_ON'
                c.operator('wwa.wear', text=k, icon=eye).what = k
        others = json.loads(arm.get('wwa_others', '[]'))
        if others:
            b = l.box()
            b.prop(s, 'wwa_others', icon='TRIA_DOWN' if s.wwa_others else 'TRIA_RIGHT', emboss=False)
            c = b.column_flow(columns=2, align=True)
            for n, path in others if s.wwa_others else ():
                other = '' if path == arm.get('wwa_guest', arm['wwa_file']) else ' (%s)' % os.path.basename(path)
                b = c.operator('wwa.model', text=os.path.splitext(n)[0] + other, icon='OUTLINER_OB_ARMATURE')
                b.model, b.file = n, path
        a = action_of(arm)
        if not a:
            return
        b, only = l.box(), a.get('wwa_only')
        b.label(text='Now: only the colors' if only else 'Now: ' + a['wwa_name'], icon='PLAY')
        if s.wwa_now != a:
            b.label(text='Press "%s" to go on' % ('Open the colors' if only else 'Open this animation'))
            return
        c = b.column(align=True)
        if not only:
            c.prop(s, 'frame_end', text='Last frame')
        c.label(text='%.2f seconds' % (s.frame_end / float(FPS)))
        if not only:
            b.prop(a, 'wwa_loop', text='')
            c = b.column(align=True)
            c.operator('wwa.loop', icon='FILE_REFRESH')
            c.operator('wwa.sound', icon='SPEAKER')
        b.prop(s.tool_settings, 'use_keyframe_insert_auto', text='Make keys by itself')
        draw_colors(l, context, arm, a)
        c = l.column(align=True)
        if FOLDERS.picked():
            c.label(text='Saved in:')
            c.operator('wwa.folder', text=FOLDERS.title(), icon='FILE_FOLDER')
        r = l.row()
        r.scale_y = 1.6
        r.operator('wwa.save', icon='FILE_TICK')


PROMPT = folders.prompts({'WWA_OT_backup': 'Choosing backup folder', 'WWA_OT_folder': 'Choosing the folder for your animations'})
CLASSES = [WWA_Move, WWA_UL_moves, WWA_OT_open, WWA_OT_model, WWA_OT_more, WWA_OT_load, WWA_OT_fresh, WWA_OT_new, WWA_OT_loop,
           WWA_OT_sound, WWA_OT_folder, WWA_OT_save, WWA_OT_backup, WWA_OT_now, WWA_OT_wait, WWA_OT_sure, WWA_OT_answer, WWA_OT_nothing, WWA_OT_write, WWA_OT_wear, WWA_Tint, WWA_OT_only, WWA_OT_color,
           WWA_OT_color_edit, WWA_OT_color_new, WWA_OT_color_fresh, WWA_OT_color_key, WWA_OT_color_add, WWA_OT_color_remove, WWA_PT_panel]


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    for t in folders.file_window_tops():
        t.prepend(PROMPT)
    bpy.types.Object.wwa_moves = CollectionProperty(type=WWA_Move)
    bpy.types.Object.wwa_index = IntProperty()
    bpy.types.Action.wwa_loop = EnumProperty(name='Play it', items=LOOPS, default='2',
                                             description='How the game plays it. For some characters the code of the game decides this itself')
    bpy.types.Scene.wwa_things = BoolProperty(name='What it wears and holds', default=True, description='Opens or closes this list')
    bpy.types.Scene.wwa_others = BoolProperty(name='Also in this file', default=False, description='Opens or closes this list')
    bpy.types.Scene.wwa_now = PointerProperty(type=bpy.types.Action)
    bpy.types.Armature.wwa_tints = CollectionProperty(type=WWA_Tint)
    bpy.types.Action.wwa_end = IntProperty(name='Last color frame', min=0, max=30000, update=end_changed, description='The colors can be longer or shorter than the animation. The game plays 30 frames in a second')
    frames().append(on_frame)
    changes().append(on_change)
    bpy.app.handlers.load_post.append(on_load)


def unregister():
    for t in folders.file_window_tops():
        t.remove(PROMPT)
    frames().remove(on_frame)
    changes().remove(on_change)
    del bpy.types.Armature.wwa_tints, bpy.types.Action.wwa_end
    bpy.app.handlers.load_post.remove(on_load)
    del bpy.types.Object.wwa_moves, bpy.types.Object.wwa_index, bpy.types.Action.wwa_loop, bpy.types.Scene.wwa_now, bpy.types.Scene.wwa_things, bpy.types.Scene.wwa_others
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
