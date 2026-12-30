# tools/media/prepare-assets.py
# prepare one zone's media from preserved original game data through the zone's intake/intake.py
import argparse
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
ZONES = json.loads((ROOT / 'engine/maps.json').read_bytes())['zones']
parser = argparse.ArgumentParser(description="run zones/<zone>/intake/intake.py over the shared intake library")
parser.add_argument('--zone', required=True, choices=[zone['id'] for zone in ZONES])
parser.add_argument('--source', type=Path, default=ROOT / 'reference/s3k/skdisasm', help='pinned disassembly checkout')
parser.add_argument('--refresh-records', action='store_true', help='re-verify and re-describe the catalog without regenerating media')
args = parser.parse_args()
if not (ROOT / 'zones' / args.zone / 'intake/intake.py').is_file():
    parser.error(f'unknown zone {args.zone}: zones/{args.zone}/intake/intake.py is missing')

# keep help and map selection available before restoring the private preparation tables
import s3k_assets as lib

lib.SOURCE = args.source.absolute()
lib.ZONE = lib.PROJECT / 'zones' / args.zone
if lib.revision(lib.SOURCE) != lib.COMMIT:
    raise SystemExit(f'asset intake requires the skdisasm checkout at {lib.COMMIT}')
if not args.refresh_records and subprocess.check_output(['git', '--no-optional-locks', '-C', lib.SOURCE, 'status', '--porcelain']):
    raise SystemExit('full intake requires a clean skdisasm checkout')
# the intake imports s3k_assets itself, which resolves to this module object, so it sees ZONE and the shared catalog
intake = lib.load_module(lib.ZONE / 'intake/intake.py')
if args.refresh_records:
    intake.refresh()
else:
    intake.main()
