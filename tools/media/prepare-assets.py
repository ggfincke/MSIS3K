# tools/media/prepare-assets.py
# prepare one zone's media from preserved original game data through the zone's intake/intake.py
import argparse
import subprocess

import s3k_assets as lib

parser = argparse.ArgumentParser(description="run zones/<zone>/intake/intake.py over the shared intake library")
parser.add_argument('--zone', required=True)
parser.add_argument('--refresh-records', action='store_true', help='re-verify and re-describe the catalog without regenerating media')
args = parser.parse_args()
lib.ZONE = lib.PROJECT / 'zones' / args.zone
if not (lib.ZONE / 'intake/intake.py').is_file():
    raise SystemExit(f'unknown zone {args.zone}: zones/{args.zone}/intake/intake.py is missing')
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
