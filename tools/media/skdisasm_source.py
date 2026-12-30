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


def nemesis(data):
    header = int.from_bytes(data[:2], 'big')
    expected = (header & 0x7FFF) * 64
    pos = 2
    table = {}
    nibble = 0
    while data[pos] != 255:
        value = data[pos]
        pos += 1
        if value & 128:
            nibble = value & 15
            value = data[pos]
            pos += 1
        length = value & 15
        count = ((value >> 4) & 7) + 1
        code = data[pos]
        pos += 1
        table[(length, code)] = (nibble, count)
    pos += 1
    bitpos = pos * 8

    def bits(count):
        nonlocal bitpos
        result = 0
        for _ in range(count):
            result = result * 2 + ((data[bitpos // 8] >> (7 - bitpos % 8)) & 1)
            bitpos += 1
        return result

    nibbles = []
    while len(nibbles) < expected:
        code = 0
        for length in range(1, 9):
            code = code * 2 + bits(1)
            if length == 6 and code == 63:
                count, nibble = bits(3) + 1, bits(4)
                break
            if (length, code) in table:
                nibble, count = table[(length, code)]
                break
        else:
            raise ValueError('invalid nemesis code')
        nibbles.extend([nibble] * count)
    assert len(nibbles) == expected
    output = bytearray(nibbles[i] * 16 + nibbles[i + 1] for i in range(0, expected, 2))
    if header & 0x8000:
        for i in range(4, len(output)):
            output[i] ^= output[i - 4]
    return bytes(output)
