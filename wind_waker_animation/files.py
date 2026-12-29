# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
"""Reads and writes the .arc files of the game, and knows the names of its sounds. Knows nothing about Blender."""
import os
import re
import struct

get = struct.unpack_from


class Oops(Exception):
    """Something the person using the tool can fix."""


def write(path, data):
    with open(path + '.part', 'wb') as f:
        f.write(data)
    os.replace(path + '.part', path)


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def read_sounds():
    names = {}
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sounds.txt')) as f:
        for line in f:
            name, value = line.split()
            names.setdefault(int(value, 16), name)
    return names


def unpack_yaz0(b, only=None):
    """only: stop after this many bytes, when just the beginning is needed"""
    if b[:4] != b'Yaz0':
        return b
    size, out, i = min(get('>I', b, 4)[0], only or 1 << 32), bytearray(), 16
    while len(out) < size:
        code = b[i]
        i += 1
        if code == 255:
            out += b[i:i + 8]
            i += 8
            continue
        for k in range(8):
            if len(out) >= size:
                break
            if code & 128 >> k:
                out.append(b[i])
                i += 1
                continue
            back = ((b[i] & 15) << 8 | b[i + 1]) + 1
            n = b[i] >> 4
            i += 2
            if n:
                n += 2
            else:
                n = b[i] + 18
                i += 1
            at = len(out) - back
            if back >= n:
                out += out[at:at + n]
            else:
                out += (out[at:] * (n // back + 1))[:n]
    return bytes(out[:size])


class Arc:
    """A RARC file. Writing it without a change gives the same file again."""

    def __init__(self, b):
        b = unpack_yaz0(b)
        if b[:4] != b'RARC':
            raise Oops("this is not an .arc file of the game")
        self.head = list(get('>8I', b, 0))
        info = list(get('>6IHBB', b, 32))
        nodes, node_at, files, file_at, text_size, text_at, self.next_id, self.same, self.rest = info
        data = self.head[3] + 32
        if not text_size:       # some tools for maps don't write it
            text_size = data - 32 - text_at
        self.text = bytearray(b[32 + text_at:32 + text_at + text_size])
        self.nodes = [list(get('>4sIHHI', b, 32 + node_at + 16 * i)) for i in range(nodes)]
        self.files = []
        for i in range(files):
            fid, hsh, kind, at, size, zero = get('>HHIIII', b, 32 + file_at + 20 * i)
            f = dict(id=fid, hash=hsh, attr=kind >> 24, name_at=kind & 0xffffff, at=at, size=size, zero=zero)
            f['name'] = self.string(f['name_at'])
            f['data'] = None if f['attr'] & 2 else b[data + at:data + at + size]
            self.files.append(f)

    def string(self, at):
        return bytes(self.text[at:]).split(b'\0')[0].decode('latin1')      # some tools leave out the last zero

    def real(self):
        return [f for f in self.files if f['data'] is not None]

    def add_string(self, s):
        while self.text and self.text[-1:] == b'\0' and self.text[-2:-1] == b'\0':
            self.text.pop()
        at = len(self.text)
        self.text += s.encode('latin1') + b'\0'
        return at

    @staticmethod
    def hash(s):
        h = 0
        for c in s.encode('latin1'):
            h = h * 3 + c & 0xffff
        return h

    def entry(self, name, **more):
        f = dict(id=0xffff, hash=self.hash(name), attr=2, name_at=0, at=0, size=16, zero=0, name=name, data=None)
        f.update(more)
        return f

    def insert(self, node, f):
        """Puts a file into a folder, in front of the entries "." and ".."."""
        first, count = node[4], node[3]
        at = first + count
        while at > first and self.files[at - 1]['name'] in ('.', '..'):
            at -= 1
        self.files.insert(at, f)
        node[3] += 1
        for n in self.nodes:
            if n is not node and n[4] >= at:
                n[4] += 1

    def put(self, name, data, number=None):
        """Replaces a file, or adds it to the folder for its kind. Says what it did."""
        # two marks say if a file is packed, and they have to fit
        packed = 0x84 if data[:4] == b'Yaz0' else 0
        for f in self.real():
            if f['name'].lower() == name.lower():
                f['data'], f['attr'] = data, f['attr'] & ~0x84 | packed
                return 'replaced', f['id']
        kind = os.path.splitext(name)[1][1:].lower()
        last = max(self.nodes, key=lambda n: n[4])
        if not 1 <= len(kind) <= 4 or not re.match(r'^[a-zA-Z0-9_]+\.\w+$', name):
            raise Oops('"%s" can\'t go into an .arc: use a name like my_walk.bck, with letters, numbers and _' % name)
        node = next((n for n in self.nodes[1:] if any(f['data'] is not None and f['name'].lower().endswith('.' + kind)
                                                      for f in self.files[n[4]:n[4] + n[3]])), None)
        if node is None:
            # a new folder, called like the ones the game has for this kind
            kind = {'bck': 'bcks', 'bdl': 'bdlm', 'bmd': 'bmdm'}.get(kind, kind)
            at = self.add_string(kind)
            self.nodes.append([kind.upper().ljust(4).encode(), at, self.hash(kind), 2, len(self.files)])
            dots = [f for f in self.files if f['name'] in ('.', '..')]
            here = next((f['name_at'] for f in dots if f['name'] == '.'), None)
            up = next((f['name_at'] for f in dots if f['name'] == '..'), None)
            here = self.add_string('.') if here is None else here
            up = self.add_string('..') if up is None else up
            self.files += [self.entry('.', name_at=here, at=len(self.nodes) - 1), self.entry('..', name_at=up, at=0)]
            node = self.nodes[-1]
            self.insert(self.nodes[0], self.entry(kind, name_at=at, at=len(self.nodes) - 1))
        new_id = max([f['id'] for f in self.real()] + [self.next_id - 1]) + 1 if number is None else number
        if any(f['id'] == new_id for f in self.real()):
            raise Oops('the number %d of "%s" is already taken' % (new_id, name))
        like = next((f['attr'] for f in self.real()), 0x11) & ~0x84 | packed
        f = self.entry(name, id=new_id, attr=like, name_at=self.add_string(name), at=None, data=data)
        if node is last and node[4] + node[3] == len(self.files):
            self.files.append(f)            # behind everything else, so no other file gets a new place in the list
            node[3] += 1
        else:
            self.insert(node, f)
        self.next_id, self.same = max(self.next_id, new_id + 1), 0
        return 'added', new_id

    def moves_others(self, kind):
        """If a new file of this kind would push other files to a new place in the list. The code of the game finds
        most files by their place."""
        last = max(self.nodes, key=lambda n: n[4])
        node = next((n for n in self.nodes[1:] if any(f['data'] is not None and f['name'].lower().endswith('.' + kind)
                                                      for f in self.files[n[4]:n[4] + n[3]])), None)
        return node is not last

    def build(self):
        while len(self.text) % 32:
            self.text.append(0)
        node_at = 32
        file_at = node_at + (16 * len(self.nodes) + 31 & ~31)
        text_at = file_at + (20 * len(self.files) + 31 & ~31)
        data_at = text_at + len(self.text)
        data = bytearray()
        for f in sorted(self.real(), key=lambda f: 1 << 40 if f['at'] is None else f['at']):
            f['new_at'], f['size'] = len(data), len(f['data'])
            data += f['data'] + b'\0' * (-len(f['data']) % 32)
        out = bytearray(data_at)
        struct.pack_into('>6IHBB', out, 0, len(self.nodes), node_at, len(self.files), file_at, len(self.text), text_at,
                         self.next_id, self.same, self.rest)
        for i, n in enumerate(self.nodes):
            struct.pack_into('>4sIHHI', out, node_at + 16 * i, *n)
        for i, f in enumerate(self.files):
            struct.pack_into('>HHIIII', out, file_at + 20 * i, f['id'], f['hash'], f['attr'] << 24 | f['name_at'],
                             f['at'] if f['data'] is None else f['new_at'], f['size'], f['zero'])
        out[text_at:data_at] = self.text
        head = self.head[:]
        head[1], head[3] = 32 + data_at + len(data), data_at
        for i in (4, 5, 6):        # the size again, in the box for the kind of memory
            if head[i]:
                head[i] = len(data)
        return struct.pack('>8I', *head) + bytes(out) + bytes(data)
