# tools/media/catalog-diff.py
# compare two json catalogs (or gzipped ones, by their .gz suffix) after normalising path strings, for regeneration gates
import argparse
import gzip
import json
import sys

parser = argparse.ArgumentParser(description='compare two JSON catalogs; exits 1 when they differ')
parser.add_argument('a')
parser.add_argument('b')
parser.add_argument('--strip-prefix', action='append', default=[], help='remove this prefix from any string (repeatable)')
parser.add_argument('--map', action='append', default=[], metavar='OLD=NEW', help='replace a leading OLD with NEW in any string, after stripping (repeatable)')
parser.add_argument('--ignore', default='', help='comma-separated dotted keys to skip; list indices are not part of the key')
parser.add_argument('--limit', type=int, default=20, help='differences to print')
args = parser.parse_args()
maps = [entry.split('=', 1) for entry in args.map]
ignored = {key for key in args.ignore.split(',') if key}


def normal(text):
    for prefix in args.strip_prefix:
        if text.startswith(prefix):
            text = text[len(prefix):]
    for old, new in maps:
        if text.startswith(old):
            text = new + text[len(old):]
    return text


# yields (path, a, b) for each difference; keys is the dotted dict-key path used for --ignore
def compare(a, b, path='', keys=''):
    if keys in ignored:
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for key in list(a) + [key for key in b if key not in a]:
            child, dotted = f'{path}.{key}' if path else key, f'{keys}.{key}' if keys else key
            if dotted in ignored:
                continue
            if key not in a or key not in b:
                yield child, a.get(key, '<missing>'), b.get(key, '<missing>')
            else:
                yield from compare(a[key], b[key], child, dotted)
    elif isinstance(a, list) and isinstance(b, list):
        for index in range(max(len(a), len(b))):
            if index >= len(a) or index >= len(b):
                yield f'{path}[{index}]', a[index] if index < len(a) else '<missing>', b[index] if index < len(b) else '<missing>'
            else:
                yield from compare(a[index], b[index], f'{path}[{index}]', keys)
    elif isinstance(a, str) and isinstance(b, str):
        if normal(a) != normal(b):
            yield path, normal(a), normal(b)
    elif a != b or type(a) is not type(b):
        yield path, a, b


def short(value):
    text = json.dumps(value)
    return text if len(text) <= 160 else text[:157] + '...'


def load(path):
    with (gzip.open if path.endswith('.gz') else open)(path, 'rt') as file:
        return json.load(file)


count = 0
for path, a, b in compare(load(args.a), load(args.b)):
    if count < args.limit:
        print(f'{path}: {short(a)} != {short(b)}')
    count += 1
if count:
    print(f'{count} difference(s)')
    sys.exit(1)
print('identical')
