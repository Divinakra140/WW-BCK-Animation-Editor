# WW-BCK-Animation-Editor, copyright (C) 2026 Divinakra
# Free software under the GNU General Public License, version 3. See the file LICENSE.
"""Makes "Blender add-on.zip" (to install in Blender) and the zip for sharing."""
import os
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
NAME = 'WW-BCK-Animation-Editor'


def put(z, path, name):
    i = zipfile.ZipInfo(name, (2026, 12, 28, 12, 0, 0))
    i.compress_type, i.external_attr, i.create_system = zipfile.ZIP_DEFLATED, 0o100644 << 16, 3
    with open(path, 'rb') as f:
        b = f.read()
    if name.endswith('README.txt'):
        b = b.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')       # so every Windows shows the lines right
    z.writestr(i, b)


addon = os.path.join(HERE, 'Blender add-on.zip')
with zipfile.ZipFile(addon, 'w') as z:
    for f in ('__init__.py', 'bones.py', 'colors.py', 'curves.py', 'extras.py', 'files.py', 'folders.py', 'models.py', 'paint.py', 'sounds.txt'):
        put(z, os.path.join(HERE, 'wind_waker_animation', f), 'wind_waker_animation/' + f)
    put(z, os.path.join(HERE, 'LICENSE'), 'wind_waker_animation/LICENSE')
share = os.path.join(HERE, NAME + '.zip')
with zipfile.ZipFile(share, 'w') as z:
    for f in ('README.txt', 'LICENSE', 'Blender add-on.zip'):
        put(z, os.path.join(HERE, f), NAME + '/' + f)
for f in (addon, share):
    with zipfile.ZipFile(f) as z:
        assert z.testzip() is None
        print(os.path.basename(f), os.path.getsize(f), 'bytes:', ', '.join(z.namelist()))
