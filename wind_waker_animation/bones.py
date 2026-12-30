# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
"""The skeleton of a model for Blender, and writing movements (.bck). Knows nothing about Blender.

A bone of the game is a point with directions. A bone of Blender also has a length and always lies along its
own y. So every bone of Blender gets the directions of the game, only in another order, which keeps all numbers exact.
"""
import math
import re
import struct
from collections import OrderedDict

import numpy as np

from .curves import fit
from .models import Model, Movement, matrices, pack_sound


def angles(m, near=None):
    """x, y, z of turns for many matrices, where x is done first. Goes on smoothly from one to the next."""
    y = np.arcsin(np.clip(-m[:, 2, 0], -1, 1))
    x, z = np.arctan2(m[:, 2, 1], m[:, 2, 2]), np.arctan2(m[:, 1, 0], m[:, 0, 0])
    out, last = np.empty((len(m), 3)), np.zeros(3) if near is None else np.asarray(near, float)
    for i in range(len(m)):
        if abs(m[i, 2, 0]) > .9999995:
            # straight up or down x and z are the same turn, so z stays and x does the rest
            up = 1 if m[i, 2, 0] < 0 else -1
            ways = [(math.atan2(up * m[i, 0, 1], up * m[i, 0, 2]) + up * last[2], y[i], last[2])]
        else:
            ways = [(x[i], y[i], z[i]), (x[i] + math.pi, math.pi - y[i], z[i] + math.pi)]
        ways = [last + (np.array(v) - last + math.pi) % (2 * math.pi) - math.pi for v in ways]
        last = min(ways, key=lambda v: round(np.abs(v - last).sum(), 6))
        out[i] = last
    return out


def quaternions(m):
    """w, x, y, z of turns for many matrices, without jumps."""
    n = len(m)
    k = np.empty((n, 4, 4))
    a = m[:, :3, :3]
    k[:, 0, 0] = a[:, 0, 0] + a[:, 1, 1] + a[:, 2, 2]
    for i in range(3):
        j, l = (i + 1) % 3, (i + 2) % 3
        k[:, i + 1, i + 1] = a[:, i, i] - a[:, j, j] - a[:, l, l]
        k[:, 0, i + 1] = k[:, i + 1, 0] = a[:, l, j] - a[:, j, l]
        k[:, i + 1, j + 1] = k[:, j + 1, i + 1] = a[:, i, j] + a[:, j, i]
    q = np.linalg.eigh(k)[1][:, :, 3]
    q[0] *= -1 if q[0, np.argmax(np.abs(q[0]))] < 0 else 1
    if n > 1:
        q[1:] *= np.cumprod(np.where((q[1:] * q[:-1]).sum(1) < 0, -1., 1.))[:, None]
    return q


def apart(m):
    """Sizes, turns and places of matrices [..., 4, 4]. A mirrored one gets sizes below zero."""
    size = np.linalg.norm(m[..., :3, :3], axis=-2)
    size = np.where(np.linalg.det(m[..., :3, :3])[..., None] < 0, -size, size)
    turn = m[..., :3, :3] / np.where(np.abs(size) < 1e-9, 1e-9, size)[..., None, :]
    # the nearest real turn, if it is slanted
    slant = np.abs(np.swapaxes(turn, -1, -2) @ turn - np.eye(3)).max((-1, -2)) > 1e-7
    if slant.any():
        u, _, v = np.linalg.svd(turn[slant])
        u[..., 2] *= np.sign(np.linalg.det(u @ v))[:, None]
        turn[slant] = u @ v
    return size, turn, m[..., :3, 3]


def rigid(m):
    """The matrix without its size."""
    m = m.copy()
    x = m[:3, 0] / max(np.linalg.norm(m[:3, 0]), 1e-9)
    y = m[:3, 1] - x * (x @ m[:3, 1])
    y /= max(np.linalg.norm(y), 1e-9)
    m[:3, 0], m[:3, 1], m[:3, 2] = x, y, np.cross(x, y)
    return m


def turn_to(way):
    """The turn that lays the y of the bone along the direction of the game that points to the next joint."""
    k = np.zeros((4, 4))
    a = int(np.argmax(np.abs(way)))
    y = np.zeros(3)
    y[a] = -1. if way[a] < 0 else 1.
    x = np.zeros(3)
    x[(a + 1) % 3] = 1
    k[:3, 0], k[:3, 1], k[:3, 2], k[3, 3] = x, y, np.cross(x, y), 1
    return k


TINY = .0001


def sane(place):
    """Things that are hidden with a size of 0 can have a senseless place in the files of the game, trillions of units away."""
    return np.where(np.abs(place) < 1e7, place, 0)


class Skeleton:
    """rest: where the bones lie (in the directions of the game), long: their length."""

    def __init__(self, model):
        n = len(model.parent)
        self.model, self.parent = model, model.parent
        self.helped = False     # if there are helper bones, that squash things exactly like the game
        local = matrices(np.ones_like(model.rest[0]), model.rest[1], sane(model.rest[2]))
        used = {j for mix in model.mix for j, _ in mix}
        q = [None] * n
        for j in self.order():
            m = None
            if j in used and j < len(model.back) and abs(np.linalg.det(model.back[j])) > 1e-9:
                m = np.linalg.inv(model.back[j])
            # a joint without any size has no real place there
            if m is not None and np.abs(m[:3, 3]).max() < 1e5:
                q[j] = rigid(m)
            else:
                m = rigid(local[j])
                q[j] = m if self.parent[j] < 0 else q[self.parent[j]] @ m
        self.joint, self.rest, self.long = q, [None] * n, [0.] * n
        for j in self.order():
            ways = [(np.linalg.inv(q[j]) @ q[c])[:3, 3] for c in range(n) if self.parent[c] == j]
            way = max(ways, key=np.linalg.norm) if ways else np.zeros(3)
            size = np.abs(way).max() if ways else 0
            if size < .5:
                p = self.parent[j]
                way = (np.linalg.inv(q[j]) @ q[p])[:3, 3] * -1 if p >= 0 else np.array([1., 0, 0])
                size = max(self.long[p] * .5, 2) if p >= 0 else 8
            self.rest[j] = q[j] @ turn_to(way)
            self.long[j] = float(max(size, 1))

    def order(self):
        """Parents first."""
        out, todo = [], [j for j, p in enumerate(self.parent) if p < 0]
        while todo:
            j = todo.pop(0)
            out.append(j)
            todo += [c for c, p in enumerate(self.parent) if p == j]
        return out

    def skin(self, parts):
        """Where the points lie while the skeleton rests, and which bones move them: ([n, 3], [(bone, weight)] for every point)"""
        points, weights = [], []
        for model, on in parts:
            if on is not None:
                p = np.ones((len(model.local), 4))
                p[:, :3] = model.pose()
                points.append((p @ self.joint[on].T)[:, :3])
                weights += [[(on, 1.)]] * len(p)
                continue
            for d, v in zip(model.which, model.local):
                mixed, x = model.draw[d]
                points.append((v if mixed else self.joint[x] @ v)[None, :3])
                weights.append(model.mix[x] if mixed else [(x, 1.)])
        return np.concatenate(points), weights

    # K: from the directions of the joint to the directions of the bone, taken from what Blender really made
    def lean(self, rest):
        return [np.linalg.inv(a) @ b for a, b in zip(self.joint, rest)]

    def to_bones(self, movement, frames, rest):
        """Own matrices for every bone and frame, like Blender wants them, and where the bones are then: [bone, frame, 4, 4]"""
        k, n = self.lean(rest), len(self.parent)
        now, still = np.empty((n, len(frames), 4, 4)), self.model.rest
        pure = np.empty_like(now)
        for i, f in enumerate(frames):
            s, r, t = [x.copy() for x in still]
            if movement:
                m = min(movement.count, n)
                for a, b in zip((s, r, t), movement.at(f)):
                    a[:m] = b[:m]
            t = sane(t)
            # something of size 0 can't be turned any more, so it is only very small
            now[:, i] = self.model.own(np.where(np.abs(s) < TINY, TINY, s), r, t)
            if self.helped:
                pure[:, i] = matrices(np.where(np.abs(s) < TINY, TINY, s), r, t)
        out, pose = np.empty_like(now), np.empty_like(now)
        for j in self.order():
            p = self.parent[j]
            if p >= 0:
                now[j] = now[p] @ now[j]
            bone = now[j] @ k[j]
            if self.helped:
                # the bones get exactly what the joints have, and the helpers do the rest
                before = np.linalg.inv(rest[j]) @ (rest[p] @ np.linalg.inv(k[p]) if p >= 0 else np.eye(4))
                size, turn, place = apart(before @ pure[j] @ k[j])
                out[j], out[j, :, 3, 3] = 0, 1
                out[j, :, :3, :3], out[j, :, :3, 3] = turn * size[:, None, :], place
                pose[j] = bone
                continue
            above = pose[p] @ np.linalg.inv(rest[p]) @ rest[j] if p >= 0 else rest[j][None]
            around = above[:, :3, :3]
            if p >= 0 and self.model.alone[j]:
                # these bones don't take over the size in Blender either, but their place does
                around = pose[p][:, :3, :3] / np.maximum(np.linalg.norm(pose[p][:, :3, :3], axis=1), 1e-12)[:, None, :]
                around = around @ (np.linalg.inv(rest[p]) @ rest[j])[:3, :3]
            own = np.linalg.inv(above) @ bone
            own[:, :3, :3] = np.linalg.inv(around) @ bone[:, :3, :3]
            size, turn, place = apart(own)
            out[j], out[j, :, 3, 3] = 0, 1
            out[j, :, :3, :3], out[j, :, :3, 3] = turn * size[:, None, :], place
            # what Blender shows. That isn't always the same, because it can't squash something in every direction
            pose[j], pose[j, :, :3, 3] = above @ out[j], bone[:, :3, 3]
            pose[j, :, :3, :3] = around @ out[j, :, :3, :3]
        return out, pose

    def shears(self):
        """If a joint of this model can bend the ones after it out of shape: one that takes over the size of the joint before it,
        and has others behind it that don't."""
        free, kids = [p >= 0 and not a for p, a in zip(self.parent, self.model.alone)], self.parent
        return any(free[p] for j, p in enumerate(kids) if p >= 0 and self.model.alone[j])

    def exact(self):
        """How exact the turns have to be. On a giant the smallest turn moves the far end a lot."""
        big = max(np.linalg.norm(q[:3, 3]) for q in self.joint)
        return min(max(.0005 * 150 / max(big, 1), .0001), .0005)

    def numbers(self, pose, rest, old=None):
        """The matrices of all bones [frame, bone, 4, 4] as sizes, turns and places [frame, bone, 3]"""
        back = np.array([np.linalg.inv(x) for x in self.lean(rest)])
        j = np.einsum('fbij,bjk->fbik', pose, back)
        size, turn, place = [np.empty(j.shape[:2] + (3,)) for _ in range(3)]
        for b in self.order():
            p = self.parent[b]
            own = j[:, b] if p < 0 else np.linalg.inv(j[:, p]) @ j[:, b]
            if p >= 0 and self.model.alone[b]:
                own[:, :3, :3] *= np.where(np.abs(size[:, p]) < TINY, TINY, size[:, p])[:, :, None]
            s, a, place[:, b] = apart(own)
            if old is not None:
                # two sizes below zero look the same as half a turn. Some animations are made like that
                flip = np.where(old[:, 0, b] < 0, -1., 1.) * np.where(s < 0, -1., 1.)
                flip[flip.prod(1) < 0] = 1
                s, a = s * flip, a * flip[:, None, :]
            size[:, b] = np.where(np.abs(s) < 2 * TINY, 0, s)
            turn[:, b] = angles(a, self.model.rest[1][b] if old is None else old[0, 1, b])
        return size, turn, place

    def from_bones(self, pose, rest, base=None, own=None):
        """The same, but joints that still move like in the movement it was made from (base) keep their old keys.
        Those are given too: {(joint, kind): keys}. own: how every bone moves by itself, if that is known: [frame, bone, 4, 4]"""
        n, count = pose.shape[:2]
        if not base or base.length != n - 1 or base.count != count:
            return self.numbers(pose, rest) + ({},)
        old = np.array([np.stack(base.at(f)) for f in range(n)])           # [frame, kind, joint, 3]
        now, same, limit = self.numbers(pose, rest, old), {}, 2.5 * self.exact()
        # what comes back from Blender if nobody changes anything
        first, shown = self.to_bones(base, range(n), rest)
        shown = self.numbers(shown.swapaxes(0, 1), rest, old)
        # bones that nobody touched. The ones behind a bone with another size can still need other numbers
        calm = np.zeros(count, bool)
        for b in self.order() if own is not None else ():
            off = np.abs(own[:, b] - first[b])
            calm[b] = (self.parent[b] < 0 or calm[self.parent[b]]) and off[:, :3, :3].max() < limit and off[:, :3, 3].max() < .03
        none = np.zeros((n, 3))
        out = [x.copy() for x in now]
        for b in range(count):
            if calm[b]:
                for k in range(3):
                    if all(base.tracks[b][3 * k:3 * k + 3]):
                        same[b, k], out[k][:, b] = base.tracks[b][3 * k:3 * k + 3], old[:, k, b]
                if all((b, k) in same for k in range(3)):
                    continue

            def near(a, b_, limit, kinds):
                keys = [base.tracks[b][3 * k:3 * k + 3] for k in kinds]
                if np.abs(a - b_).max() > limit or not all(x for k in keys for x in k):
                    return False
                for k, x in zip(kinds, keys):
                    same[b, k] = x
                    out[k][:, b] = old[:, k, b]
                return True
            p = self.parent[b]
            (s, r, t), (s0, r0, t0) = [[x[:, b] for x in v] for v in (now, shown)]
            # next to nothing of a joint with a size near 0 can be seen, so its place isn't known exactly either
            seen = np.clip(np.abs(shown[0][:, p]).min(axis=1), 1e-5, 1)[:, None] if p >= 0 else 1
            near(t * seen, t0 * seen, .03, [2])
            for s0, r0 in ((s0, r0), (old[:, 0, b], old[:, 1, b])):
                if near(matrices(s, r, none), matrices(s0, r0, none), limit, [0, 1]):
                    break
                if (s * s0 > 0).all():
                    near(s, s0, .0025, [0])
                    near(matrices(none + 1, r, none), matrices(none + 1, r0, none), limit, [1])
        return tuple(out) + (same,)

    def pack(self, size, turn, place, same={}, loop=2, sound=None):
        """The .bck."""
        return pack_bck(size, turn, place, loop, self.exact(), sound, same)


# the first joints of separate arms and wings. The game lays them exactly on armL and armR of the body
FIRST = re.compile(r'^(?:arm|wing)([LR])_?loc$', re.I)


class Together:
    """A body with everything that hangs on it: arms, wings, a head, a bow. In the game they are other models, with their own
    .bck files. Here they are one skeleton: first the joints of the body, then the ones of the others."""
    own = Model.own

    def __init__(self, body, limbs):
        """limbs: [(kind, model, place)]. The place is None for arms and wings, they know it by their names. For the others it
        is (joint, turn, move, fixed, how big): the name of the joint, or '' for the middle of the character, and how the thing
        lies there. If it is fixed, the game doesn't use the movement of its first joint."""
        q, self.count, self.limbs, self.new = list(Skeleton(body).joint), len(body.parent), OrderedDict(), {}
        self.joint_names, self.parent, alone = list(body.joint_names), list(body.parent), list(body.alone)
        rest = [[x for x in v] for v in body.rest]

        def find(name):
            low = [(n or '').lower() for n in self.joint_names]
            return low.index(name) if name in low else next(i for i, n in enumerate(low) if name in n)

        def add(m, name, parent, own, free):
            q.append(m)
            self.joint_names.append(name)
            self.parent.append(parent)
            alone.append(free)
            for a, b in zip(rest, own):
                a.append(np.array(b, float))
            return len(q) - 1
        for kind, m, place in limbs:
            # at: which joint that is in here, into: from the place of its own model to the place on the body
            alike, at, into, start = Skeleton(m), {}, {}, len(q)
            if place:
                joint, turn, move, fixed = place[:4]
                big = place[4] if len(place) > 4 else 1.
                on = find(joint) if joint else -1
                base = q[on] if on >= 0 else np.eye(4)
                if any(turn) or any(move) or big != 1:
                    own = [big] * 3, turn, move
                    base = base @ matrices(*[np.array([x], float) for x in own])[0]
                    on = add(base, 'place of the ' + kind, on, own, False)
                at[-1], into[-1] = on, base
            for j in alike.order():
                p, first = m.parent[j], FIRST.match(m.joint_names[j] or '')
                if first and not place:
                    at[j] = find('arm' + first.group(1).lower())
                    into[j] = q[at[j]] @ np.linalg.inv(alike.joint[j])
                elif place and p < 0 and fixed:
                    at[j], into[j] = at[-1], into[-1] @ np.linalg.inv(alike.joint[j])
                elif p in into:
                    into[j] = into[p]
                    at[j] = add(into[p] @ alike.joint[j], m.joint_names[j], at[p], [x[j] for x in m.rest], m.alone[j] and p >= 0)
                elif p >= 0:
                    raise ValueError('these don\'t fit this body')
            self.limbs[kind], self.new[kind] = (m, at, into), range(start, len(q))
        self.rest, self.alone = tuple(np.array(x, float) for x in rest), np.array(alone, bool)
        # the skeleton lies where these say
        self.mix, self.back = [[(j, 1.) for j in range(len(q))]], np.array([np.linalg.inv(x) for x in q])

    def mine(self, kind):
        """[(joint in the file of the arms, joint in here)], without the ones the game lays on the body"""
        return [(j, k) for j, k in sorted(self.limbs[kind][1].items(), key=lambda x: x[1]) if j >= 0 and k in self.new[kind]]

    def size(self, kind):
        return len(self.limbs[kind][0].parent)

    def skin(self, kind, joint):
        """Like Skeleton.skin, for the arms or wings."""
        m, at, into = self.limbs[kind]
        points, weights = [], []
        for d, v in zip(m.which, m.local):
            mixed, x = m.draw[d]
            mix = [(j, k) for j, k in (m.mix[x] if mixed else [(x, 1.)])]
            points.append(((into[mix[0][0]] if mixed else joint[at[x]]) @ v)[:3])
            weights.append([(at[j], k) for j, k in mix])
        return np.array(points), weights

    def movement(self, body, others):
        """others: [(arm, wing or head, its movement, if the keys belong to it alone)]"""
        return Both(self, body, others)

    def split(self, kind, numbers, same, base, last):
        """The numbers of the arms or wings, the way their own .bck has them: (size, turn, place, same)"""
        m, frames = self.limbs[kind][0], range(last + 1)
        old = np.array([np.stack(base.at(f) if base else m.rest) for f in frames])
        out, kept = [old[:, k].copy() for k in range(3)], {}
        fits = base is not None and base.length == last
        for j in range(len(m.parent)):
            for k in range(3) if fits else ():
                if all(base.tracks[j][3 * k:3 * k + 3]):
                    kept[j, k] = base.tracks[j][3 * k:3 * k + 3]
        for j, i in self.mine(kind):
            for k in range(3):
                out[k][:, j] = numbers[k][:last + 1, i]
                kept.pop((j, k), None)
                if fits and (i, k) in same:
                    kept[j, k] = same[i, k]
        return tuple(out) + (kept,)


class Both:
    """A movement of the body and the ones of everything that hangs on it, used like one."""

    def __init__(self, joined, body, others):
        self.joined, self.body = joined, body
        self.others = [(m, [(j, i) for j, i in joined.mine(kind) if j < m.count], own) for kind, m, own in others]
        self.count, self.length = len(joined.parent), max([body.length] + [m.length for m, _, own in self.others if own])
        self.tracks = [[[(0, x, 0, 0)] for v in joined.rest for x in v[i]] for i in range(self.count)]
        n = min(body.count, joined.count)
        self.tracks[:n] = body.tracks[:n]
        for m, pairs, own in self.others:
            for j, i in pairs if own else ():
                self.tracks[i] = m.tracks[j]

    def at(self, f):
        out, n = [x.copy() for x in self.joined.rest], min(self.body.count, self.joined.count)
        for a, b in zip(out, self.body.at(f)):
            a[:n] = b[:n]
        for m, pairs, own in self.others:
            # one that many movements share goes on in its own time, or it was already done before and stays at its end
            for a, b in zip(out, m.at(f if own else f % (m.length + 1) if m.loop == 2 else m.length)):
                for j, i in pairs:
                    a[i] = b[j]
        return out


class Pose:
    """A movement that stays where it starts, or the resting pose of a model."""

    def __init__(self, joined, m, length):
        n = joined.count
        self.count, self.length, self.v = n, length, [x[:n].copy() for x in joined.rest]
        for a, b in zip(self.v, m.at(0) if m else ()):
            a[:m.count] = b[:n]
        self.tracks = [[[(0, x, 0, 0)] for v in self.v for x in v[i]] for i in range(n)]

    def at(self, f):
        return self.v


def with_joints(b, model, old=None):
    """A few animations have a joint more or less than their model. The game doesn't mind. This is the same animation with as many
    joints as the model. old: the way it was, to get back the ones the model doesn't have."""
    move, n = Movement(b), len(model.parent)
    tracks = [[t or [(0, v, 0, 0)] for t, v in zip(a, still)] for a, still in zip(move.tracks, move.still.tolist())]
    first = Movement(old).count if old else n
    if first < n:
        # nobody moved the ones it didn't have, so it still doesn't need them
        off = [abs(k[1] - x[j][i]) for j in range(first, n) for t, x in enumerate(model.rest) for i in range(3) for k in tracks[j][3 * t + i]]
        n = first if max(off) < .002 else n
    elif old:
        tracks += [[t or [(0, v, 0, 0)] for t, v in zip(a, still)] for a, still in zip(Movement(old).tracks[n:], Movement(old).still[n:].tolist())]
        n = len(tracks)
    tracks = tracks[:n] + [[[(0, float(x[j][i]), 0, 0)] for x in model.rest for i in range(3)] for j in range(len(tracks), n)]
    nothing = np.zeros((move.length + 1, n, 3))
    return pack_bck(nothing, nothing, nothing, move.loop, sound=move.sound, same={(j, k): tracks[j][3 * k:3 * k + 3] for j in range(n) for k in range(3)})


def round_off(k, v, unit, limit):
    """The file only has whole numbers for turns and how fast they change. Over many frames that adds up, so long pieces get
    another key in the middle, on the same way."""
    def at(p, q, t):
        size = q[0] - p[0]
        x = (t - p[0]) / size
        now = (1 - (3 - 2 * x) * x * x) * p[1] + (3 - 2 * x) * x * x * q[1] + (x - 1) ** 2 * x * size * p[3] + (x - 1) * x * x * size * q[2]
        fast = (6 * x * x - 6 * x) / size * (p[1] - q[1]) + (3 * x * x - 4 * x + 1) * p[3] + (3 * x * x - 2 * x) * q[2]
        return now, fast
    out, todo = [k[0]], list(k[1:])
    while todo:
        p, q = out[-1], todo[0]
        t = np.arange(p[0], q[0] + 1)
        rough = [[x[0]] + [round(y * unit) / unit for y in x[1:]] for x in (p, q)]
        if q[0] - p[0] < 4 or np.abs(at(rough[0], rough[1], t)[0] - v[p[0]:q[0] + 1]).max() <= limit + .75 / unit:
            out.append(todo.pop(0))
            continue
        m = (p[0] + q[0]) // 2
        x, fast = at(p, q, m)
        todo.insert(0, (m, float(x), float(fast), float(fast)))
    return out


def pack_bck(size, turn, place, loop=2, exact=.0005, sound=None, same={}):
    """A .bck out of the numbers for every frame: [frame, joint, 3], turns in radians."""
    frames, joints = size.shape[:2]
    keys, turns = [], {}
    for j in range(joints):
        for axis in range(3):
            for kind, (a, limit) in enumerate(((size, .001), (turn, exact), (place, .01))):
                if (j, kind) in same:
                    keys.append(same[j, kind][axis])
                    continue
                v = a[:, j, axis]
                if kind == 1:       # whole turns more or less are the same, and small numbers are kept more exactly
                    v = v - 2 * math.pi * round((v.max() + v.min()) / 4 / math.pi)
                if v.max() - v.min() < limit:
                    x = float(v[0])
                    keys.append([(0, 1. if a is size and abs(x - 1) < limit else x, 0, 0)])
                else:
                    if kind == 1:
                        turns[len(keys)] = v
                    keys.append([(t, x[0], b[0], c[0]) for t, x, b, c in fit(v[:, None], limit)])
    top = max([abs(x) for i, k in enumerate(keys) if i % 3 == 1 for q in k for x in q[1:]] or [0]) * 32768 / math.pi
    shift = 0
    while top / (1 << shift) > 32767.4:
        shift += 1
    unit = 32768 / math.pi / (1 << shift)
    for i, v in turns.items():
        keys[i] = round_off(keys[i], v, unit, exact)
    pools, seen, table = ([], [], []), ({}, {}, {}), []
    for i, k in enumerate(keys):
        kind = i % 3

        def number(x):
            return int(round(x * unit)) if kind == 1 else float(np.float32(x))
        if len(k) == 1:
            v, two = (number(k[0][1]),), 0
        else:
            two = int(any(number(b) != number(c) for _, _, b, c in k))
            when = int if kind == 1 else float
            v = tuple(y for t, x, b, c in k for y in ((when(t), number(x), number(b), number(c)) if two else (when(t), number(x), number(b))))
        at = seen[kind].get(v)
        if at is None:
            at = seen[kind][v] = len(pools[kind])
            pools[kind].extend(v)
        table.append((len(k), at, two))
    if max(len(p) for p in pools) > 65535:
        raise ValueError('too long')
    # in the file the order is: axis by axis, and for each one size, turn, place
    a = b''.join(struct.pack('>3H', *x) for x in table)
    b = struct.pack('>%df' % len(pools[0]), *pools[0])
    c = struct.pack('>%dh' % len(pools[1]), *pools[1])
    d = struct.pack('>%df' % len(pools[2]), *pools[2])
    body, spots = bytearray(b'\0' * 64), []
    for x in (a, b, c, d):
        spots.append(len(body))
        body += x + b'\0' * (-len(x) % 32)
    struct.pack_into('>4sIBbHHHHH4I', body, 0, b'ANK1', len(body), loop, shift, frames - 1, joints, *([len(p) for p in pools] + spots))
    tail = pack_sound(sound) if sound else b''
    return struct.pack('>8sII12sI', b'J3D1bck1', 32 + len(body) + len(tail), 1, b'SVR1' + b'\xff' * 8,
                       32 + len(body) if sound else 0xffffffff) + bytes(body) + tail
