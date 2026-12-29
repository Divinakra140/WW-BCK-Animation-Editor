# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
"""Turns the numbers of every frame into as few keys as possible. Knows nothing about Blender."""
import numpy as np


def find_cuts(a, limit):
    """The steps where something jumps instead of moving."""
    if len(a) < 3:
        return []
    d = np.abs(np.diff(a, axis=0))
    pad = np.zeros((1, a.shape[1]))
    near = np.maximum(np.concatenate([pad, d[:-1]]), np.concatenate([d[1:], pad]))
    jump = d > 4 * near + 10 * limit
    # a jump from one resting place to another, or in the middle of a move
    return [int(i) + 1 for i in np.nonzero(jump.any(axis=1))[0]]


def slopes(a, limit):
    """How fast every number changes at every step, looking back and looking ahead."""
    n = len(a)
    if n < 2:
        z = np.zeros_like(a)
        return z, z
    back, ahead = np.empty_like(a), np.empty_like(a)
    d = np.diff(a, axis=0)
    back[1:], ahead[:-1] = d, d
    back[0], ahead[-1] = d[0], d[-1]
    if n > 2:
        back[2:] = (3 * a[2:] - 4 * a[1:-1] + a[:-2]) / 2
        ahead[:-2] = (-3 * a[:-2] + 4 * a[1:-1] - a[2:]) / 2
        middle = (a[2:] - a[:-2]) / 2
        soft = np.abs(d[1:] - d[:-1]) < limit
        back[1:-1] = np.where(soft, middle, back[1:-1])
        ahead[1:-1] = np.where(soft, middle, ahead[1:-1])
        back[0], ahead[-1] = ahead[0], back[-1]
    return back, ahead


def fit(a, limit):
    """As few points as possible for a smooth way that is never further off than the limit.
    Gives [(step, values, slopes before, slopes after)]."""
    n = len(a)
    a = np.asarray(a, float)
    if n == 1 or np.all(np.abs(a - a[0]) < limit / 5):
        z = np.zeros(a.shape[1])
        return [(0, a[0], z, z)]
    back, ahead = slopes(a, limit)

    def good(i, j):
        size = j - i
        if size < 2:
            return True
        b = np.arange(size + 1)[:, None] / size
        w = (3 - 2 * b) * b * b
        s = b * size
        v = (1 - w) * a[i] + w * a[j] + (b - 1) ** 2 * s * ahead[i] + (b - 1) * s * b * back[j]
        return np.abs(v - a[i:j + 1]).max() <= limit

    keys, i = [0], 0
    while i < n - 1:
        size, best = 1, 1
        while i + size <= n - 1 and good(i, i + size):
            best, size = size, size * 2
        low, high = best, min(size, n - i)
        if i + size > n - 1 and good(i, n - 1):
            low = high = n - 1 - i
        while high - low > 1:
            m = (low + high) // 2
            low, high = (m, high) if good(i, i + m) else (low, m)
        i += low
        keys.append(i)
    # a piece of one step has no room for a bend: it goes straight
    b, f = back.copy(), ahead.copy()
    for p, q in zip(keys, keys[1:]):
        if q - p == 1:
            f[p] = b[q] = a[q] - a[p]
    b[0], f[-1] = f[0], b[-1]
    return [(k, a[k], b[k], f[k]) for k in keys]
