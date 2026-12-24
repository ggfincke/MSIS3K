# zones/launch-base/intake/intake_act1_story.py
# decode robotnik's ship, head and exhaust for the act one miniboss delivery

import s3k_assets as lib

SHIP = 'General/Sprites/Robotnik'
SHIP_FRAMES = lib.read_original('zones/launch-base/intake/intake_act1_story.py', 'SHIP_FRAMES', tuple)
POLISH = {}
TRANSFORMATIONS = ['The Eggmobile, head and exhaust use the original Robotnik ship mapping on palette line 0.']


def prepare(pals):
    ship = f'{SHIP}/Ship.nem'
    ship_map = f'{SHIP}/Map - Robotnik Ship.asm'
    frames, _ = lib.mapping_frames(ship_map)
    art = lib.decompress(ship)
    for frame in SHIP_FRAMES:
        lib.emit_object('lbz1-robotnik', frame, art, frames[frame], pals, 0, variants=('dry',),
                        sourceArt=ship, sourceMapping=ship_map,
                        sourceRoutine='ObjDat_LBZ1Robotnik / Obj_RobotnikHead3 / Obj_RobotnikShipFlame')
