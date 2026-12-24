# tools/media/skdisasm_source.py
# identify disassembly inputs against the immutable git tree behind their provenance
import functools
import hashlib
import os
import subprocess

COMMIT = '044fa46725c71187399e13f5ddb70e11d32dc024'
REPOSITORY = 'https://github.com/sonicretro/skdisasm'


def revision(root):
    # a plain source copy can live inside a different project's checkout
    if not (root / '.git').exists():
        return None
    return subprocess.check_output(['git', '-C', root, 'rev-parse', '--verify', 'HEAD'], text=True).strip()


@functools.cache
def blobs(root, commit):
    tree = subprocess.check_output(['git', '--no-replace-objects', '-C', root, 'ls-tree', '-rz', commit])
    entries = {}
    for row in tree.split(b'\0'):
        if row:
            metadata, path = row.split(b'\t', 1)
            entries[os.fsdecode(path)] = metadata.split()[2].decode()
    return entries


def matches_blob(root, commit, relative, data):
    oid = blobs(root, commit).get(relative)
    if not oid:
        return False
    digest = hashlib.new('sha1' if len(oid) == 40 else 'sha256', f'blob {len(data)}\0'.encode())
    digest.update(data)
    return digest.hexdigest() == oid
