# zones/carnival-night/objects/common.py
# carnival night's shared object helpers: the source sine table, the object frame counter & source/port y conversions

import struct
from pathlib import Path

from engine.core.blocks import L, V, list_
from zones.carnival_night.manifest import manifest

# SineTable (Levels/Misc/sine.bin): GetSineCosine's 256 sines plus the 64-entry cosine tail, 8.8 (+-256); read from act
# 1's decoded copy, which the build's input closure hashes, not the skdisasm checkout
SINE_BIN = Path(__file__).resolve().parents[3] / manifest['decoded'] / 'act1' / 'Levels' / 'Misc' / 'sine.bin'
SINE = list(struct.unpack('>320h', SINE_BIN.read_bytes()[:640]))
# the one SINE list the families read (sin_b/cos_b index it from 1)
SINE_LIST = 'cnz_sine'


def sine_declaration():
    return list_(SINE_LIST, SINE)


# GetSineCosine for a byte angle reporter (any integer; the table wraps every 256)
def sin_b(b):
    return L[SINE_LIST][b % 256 + 1]


def cos_b(b):
    return L[SINE_LIST][b % 256 + 65]


# Level_frame_counter as an object reads it: LevelLoop adds 1 before Process_Sprites, while engine/game.py's play tick
# adds 1 to stage_ticks after objects_motion & object_contacts, so tick n's objects see stage_ticks n - 1 where the
# source's see n (zones/angel-island/objects/common.py level_frame)
def level_frame():
    return V.stage_ticks + 1


# sonic's source centre y (y down, y_radius $13) from the port's player_y & back: the source centre sits 8 px above the
# engine's for the same feet (collision radius 11), so a port y is -(source y + 8) (engine/README.md knockback)
def source_y(port_y=None):
    return 0 - (V.player_y if port_y is None else port_y) - 8


def port_y(source):
    return 0 - source - 8
