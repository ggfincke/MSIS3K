# zones/launch-base/world/sine.py
# read the decoded act 1 sine table and the cosine window 64 samples into it

import struct

from engine.constants import ROOT
from zones.launch_base.manifest import manifest


def read_sine(count=320, *, start=0, exact=False):
    data = (ROOT / manifest['decoded'] / 'act1/Levels/Misc/sine.bin').read_bytes()
    # whole-table consumers also reject trailing bytes
    return struct.unpack(f'>{count}h', data if exact else data[2 * start:2 * (start + count)])
