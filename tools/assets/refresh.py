# tools/assets/refresh.py
# bring the catalog entries of edited pictures & sounds in line w/ the files on disk, so a local build takes them

import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import struct
import subprocess
import sys
import tempfile
import wave
import zlib

import catalog
import library
import release

ROOT = library.ROOT
SHOWN = 5


def catalogs(released, receipt):
    """List the catalogs builds check files against, leaving out those of zones this checkout never restored."""
    names = [release.HUD, *catalog.read(ROOT / 'engine/constants.json')['ENGINE_CATALOGS']]
    for zone in catalog.ZONES:
        listed = catalog.read(ROOT / f'zones/{zone}/manifest.json')['catalogs']
        names += [os.path.normpath(f'zones/{zone}/{name}') for name in listed]
    return [name for name in dict.fromkeys(names) if name in receipt or name not in released or (ROOT / name).exists()]


def records(value, released):
    # a frame or sound as collectMediaPins in tools/build/build-inputs.mjs takes it, or any record of a released file
    if isinstance(value, dict):
        path = value.get('path')
        if isinstance(path, str) and isinstance(value.get('sha256'), str) and (
                path in released or value.get('pivot') or 'sampleCount' in value):
            yield value
        value = value.values()
    elif not isinstance(value, list):
        return
    for item in value:
        yield from records(item, released)


def picture(data):
    # this module reads a private table, so it only loads once there is a restored picture to look at
    from engine.presentation.raster import read_png
    # the build's decoder checks each chunk's checksum & read_png doesn't
    at = 8
    while at < len(data):
        (length,) = struct.unpack_from('>I', data, at)
        if struct.unpack_from('>I', data, at + 8 + length)[0] != zlib.crc32(data[at + 4:at + 8 + length]):
            raise ValueError('Damaged PNG chunk')
        at += length + 12
    image = read_png(data)
    return {'width': image['width'], 'height': image['height'], 'rgbaSha256': hashlib.sha256(image['data']).hexdigest()}


def sound(data):
    with wave.open(io.BytesIO(data)) as audio:
        rate, count, channels, width = audio.getframerate(), audio.getnframes(), audio.getnchannels(), audio.getsampwidth()
        if width != 2 or channels > 2:
            raise ValueError('Only 16-bit mono or stereo WAV files are supported')
        if not count or len(audio.readframes(count)) != count * channels * width:
            raise ValueError('Empty or cut short')
    return {'sampleRate': rate, 'sampleCount': count, 'channels': channels, 'durationSeconds': count / rate}


class Inputs:
    """The private files as they are now, each decoded at most once."""

    def __init__(self, released, receipt):
        self.released, self.receipt = released, receipt
        self.known = {}

    def unchanged(self, name):
        try:
            return name in self.receipt and library.fingerprint(ROOT / name) == self.receipt[name]
        except FileNotFoundError:
            return False

    def facts(self, name):
        """Read what a catalog records about a file, refusing one a build could not take."""
        if name not in self.known:
            self.known[name] = self._read(name)
        return self.known[name]

    def _read(self, name):
        path = catalog.safe(ROOT, name)
        if not path.is_file():
            raise ValueError('It is gone. Put it back or take its entries out of the catalog')
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if name in self.released and name not in self.receipt and digest != self.released[name][1]:
            raise ValueError('It never matched the pinned release here. Restore that first')
        catalog.check_content(path)
        decode = {'.png': picture, '.wav': sound}.get(path.suffix, lambda data: {})
        return {'sha256': digest, 'bytes': len(data), **decode(data)}


def refresh(record, facts):
    """Update the fields a record has. Return whether any was out of date."""
    size, drawn = [facts.get('width'), facts.get('height')], record.get('physicalArt')
    # * angel island draws one picture for all of those with the same pixels, so an edit to another would never show
    if drawn and drawn['name'] != record['name'] and record['sha256'] != facts['sha256']:
        raise ValueError(f"The game draws {drawn['name']} in its place, as both had the same pixels. Put this one back and "
                         'edit that one, which changes every place that shows it')
    if 'width' in record and [record['width'], record['height']] != size:
        pivot = 'physicalArt.pivot' if drawn else 'pivot'
        raise ValueError(f"It is {size[0]}x{size[1]} and its entry says {record['width']}x{record['height']}. Only you know "
                         f'where its pivot goes now, so set width, height and {pivot} in the entry, then run this again')
    new = {key: value for key, value in facts.items() if key in record}
    # a loop over the whole sound still covers all of it
    if 'sampleCount' in new and record.get('loopEndSample') == record['sampleCount']:
        new['loopEndSample'] = new['sampleCount']
    stale = any(record[key] != value for key, value in new.items())
    record.update(new)
    return stale


def update(name, inputs, problems):
    """Refresh one catalog in memory. Return the files whose entries changed and its new bytes, if any did."""
    data, changed = catalog.safe(ROOT, name).read_bytes(), set()
    try:
        doc = json.loads(gzip.decompress(data) if name.endswith('.gz') else data)
    except (OSError, EOFError, ValueError, zlib.error) as error:
        problems[name] = f'The catalog itself cannot be read: {error}'
        return [], data
    for record in records(doc, inputs.released):
        path = os.path.normpath(record['path'])
        if inputs.unchanged(path) and record['sha256'] == inputs.released[path][1]:
            continue
        try:
            if refresh(record, inputs.facts(path)):
                changed.add(path)
        except (OSError, ValueError, EOFError, IndexError, struct.error, wave.Error, zlib.error) as error:
            problems[path] = str(error)
    if not changed:
        return [], data
    # the same form tools/media/s3k_assets.py writes, so undoing every edit gives the released bytes back
    data = (json.dumps(doc, indent=2) + '\n').encode()
    return sorted(changed), gzip.compress(data, compresslevel=9, mtime=0) if name.endswith('.gz') else data


def edited_donor(inputs):
    # * a donor frame is named by its own hash in a manifest that is pinned itself, so no entry here can take an edit
    return [name for name in inputs.released if name.startswith(release.DONOR_FRAMES) and not inputs.unchanged(name) and (
        not (ROOT / name).is_file() or catalog.sha(ROOT / name) != inputs.released[name][1])]


def replace(name, data):
    path = ROOT / name
    with tempfile.TemporaryDirectory(dir=path.parent, prefix='.refresh-') as folder:
        pending = Path(folder) / path.name
        pending.write_bytes(data)
        os.replace(pending, path)


def pin_sounds():
    """Rewrite the FLAC pins from the catalogs, as a build refuses a sound without one."""
    path = ROOT / release.AUDIO_PINS
    before = json.loads(path.read_bytes())['pins']
    print('Pinning the FLAC form of every sound. This takes about half a minute, plus any wait in the job queue', flush=True)
    # the pin tool composes each zone, which checks the inputs like a build & would refuse the edit
    subprocess.run(['node', 'tools/media/flac-pins.mjs'], cwd=ROOT, env={**os.environ, library.LOCAL_EDITS: '1'}, check=True)
    text = path.read_text()
    # * two sounds w/ the same samples share a pin named after whichever encoded last, so a pin that still holds keeps
    # its name. an undone edit gives the released file back that way
    for key, pin in json.loads(text)['pins'].items():
        old = before.get(key)
        if old and old['flac'] == pin['flac']:
            text = text.replace(json.dumps(pin, separators=(',', ':')), json.dumps(old, separators=(',', ':')))
    replace(release.AUDIO_PINS, text.encode())


def write(updates):
    """Write every catalog, then the sound pins made from them. A failure puts all of them back."""
    before = {name: (ROOT / name).read_bytes() for name in (*updates, release.AUDIO_PINS)}
    try:
        for name, (_, data) in updates.items():
            replace(name, data)
        if any(path.endswith('.wav') for changed, _ in updates.values() for path in changed):
            pin_sounds()
    except BaseException:
        for name, data in before.items():
            replace(name, data)
        raise


def run():
    lock, indexes = catalog.descriptor(ROOT, catalog.RUNTIME)
    doc = library.manifest(lock, indexes)
    released = {name: row for key in catalog.RUNTIME for name, row in doc['entries'][key].items()}
    inputs = Inputs(released, library.settled(library.CACHE, lock['manifest'] + '.installed.json'))
    donor = 'Donor art is pinned by its own manifest and cannot be edited this way'
    problems, updates = dict.fromkeys(edited_donor(inputs), donor), {}
    for name in catalogs(released, inputs.receipt):
        if not (ROOT / name).is_file():
            problems[name] = 'The catalog itself is gone. Put it back'
            continue
        changed, data = update(name, inputs, problems)
        if changed:
            updates[name] = changed, data
    if problems:
        raise ValueError('\n  '.join(['', *(f'{name}: {why}' for name, why in sorted(problems.items()))]))
    write(updates)
    for name, (changed, data) in updates.items():
        same = name in released and hashlib.sha256(data).hexdigest() == released[name][1]
        print(f'{name}: {len(changed)} files refreshed' + (f", back to {lock['version']}" if same else ''))
        print(*('  ' + path for path in changed[:SHOWN]), *(['  ...'] if len(changed) > SHOWN else []), sep='\n')
    if not updates:
        print('Every catalog entry already matches its file')


def main():
    argparse.ArgumentParser(description='Refresh the catalog entries of the pictures and sounds you edited.').parse_args()
    # raster.py is the engine's, which a script in this folder doesn't see
    sys.path.append(str(ROOT))
    # a closed terminal or a stopped job ends python at once, which would leave new catalogs w/ the old sound pins
    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, lambda *_: sys.exit('Stopped. Nothing was refreshed'))
    try:
        run()
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print('Nothing was refreshed:', error, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
