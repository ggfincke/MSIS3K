# engine/presentation/endings.py
# stamp the tornado rescue, island lift, staff cards and character eyecatches over the inactive world

from engine.core.blocks import L, V, block, call, costume, declare, floor, join, list_, procedure, receive, sin, sub, when
from engine.core.fence import stamper
from engine.core.tables import read_table
from engine.session.endings import CREDIT_PAGES, CREDIT_TICKS, CREDITS_AT, ISLAND_AT, LAND_AT, POSE_AT
from engine.world.terrain import sprite

TICKS = V.s3k_ending_ticks
HERO = V.s3k_ending_character
COMPLETE = V.s3k_ending_complete
SIZE = 200
PROPELLER = read_table('assets/tables/engine-presentation-endings.json', 'PROPELLER', list, 6)


def _ghost(value):
    return block('looks_seteffectto', {'VALUE': value}, {'EFFECT': 'GHOST'})


def _flight(place, half, resize):
    x, y = V.ending_plane_x, V.ending_plane_y
    # the first leg brings the wing under the rider. then fly level before leaving the right edge
    plane_y = -48 + sin(TICKS * 3) * 6
    lift = (TICKS - 168) * ((TICKS - 168) / 84)
    return [
        x.set(-56), y.set(plane_y),
        when(TICKS < LAND_AT, [x.change((TICKS - LAND_AT) * ((half + 68) / LAND_AT))]),
        when(TICKS > 168, [x.change((TICKS - 168) * ((half + 180) / 72)), y.change(lift)]),
        resize(2 * SIZE),
        place(x, y, 'ending-plane'),
        when(HERO < 2, place(x, y + 32, 'ending-pilot-tails'),
             else_=place(x, y + 32, 'ending-pilot-sonic')),
        # sub_60038 advances the propeller before reading byte_60072 on every tick
        V.ending_prop.set(2),
        when(~V.opt_flash & ~V.opt_detail, [V.ending_prop.set(L.ending_prop_frames[(TICKS + 1) % len(PROPELLER) + 1])]),
        place(x + 104, y - 8, join('ending-prop-', V.ending_prop)),
        V.ending_rider_x.set(x + 64), V.ending_rider_y.set(y + 86),
        when(TICKS < LAND_AT, [
            V.ending_rider_x.set(8), V.ending_rider_y.change(sub(LAND_AT, TICKS) * sub(LAND_AT, TICKS) / 48),
        ]),
        when(HERO < 2, place(V.ending_rider_x, V.ending_rider_y, 'ending-sonic')),
        when(HERO.eq(2), place(V.ending_rider_x, V.ending_rider_y - 8, 'ending-tails')),
        # loc_5E70E / loc_5EABA keep Knuckles at the $2B wing anchor. complete draws Obj_5EBC6 (+4, -$10) behind frame 4
        when(HERO.eq(3), [
            when(COMPLETE, [
                *place(V.ending_rider_x + 8, V.ending_rider_y + 32, 'ending-emerald'),
                *place(V.ending_rider_x, V.ending_rider_y, 'ending-knuckles-complete'),
            ], else_=place(V.ending_rider_x, V.ending_rider_y, 'ending-knuckles')),
        ]),
        when(COMPLETE & (HERO < 3), place(x - 54, y - 72, 'ending-emerald')),
    ]


def _island(place, backdrop, resize):
    elapsed = TICKS - ISLAND_AT
    altitude = V.ending_island_y
    return [
        altitude.set(-72),
        when(COMPLETE, [
            when(elapsed > 89, [altitude.change((elapsed - 90) * 0.65)]),
            when(elapsed > 249, [altitude.set(32)]),
        ]),
        place(0, altitude, 'ending-island'),
        backdrop('sea', -128),
        when(COMPLETE & (elapsed < 90), [
            resize(sub(320, elapsed * 2)), place(0, sub(212, elapsed * 2.5), 'ending-emerald'), resize(SIZE),
        ]),
        when(~V.opt_detail, [
            place(sub(300, elapsed * 2), 96 + sin(elapsed * 4) * 8, join('ending-pelican-', floor(elapsed / 10) % 2 + 2)),
            place(sub(336, elapsed * 2), 74 + sin(elapsed * 4) * 8, join('ending-pelican-', floor(elapsed / 10) % 2 + 2)),
        ]),
    ]


def _credits(place):
    elapsed = TICKS - CREDITS_AT
    phase = elapsed % CREDIT_TICKS
    return [
        when(phase < 20, [_ghost(sub(100, phase * 5))]),
        when(phase > CREDIT_TICKS - 20, [_ghost((phase - (CREDIT_TICKS - 20)) * 5)]),
        place(0, floor((phase - CREDIT_TICKS / 2) / 5), join('ending-credit-', floor(elapsed / CREDIT_TICKS))),
        _ghost(0),
    ]


def _poses(place, resize):
    elapsed = TICKS - POSE_AT
    # the solo Tails and Knuckles clears keep their own poses. the duo shares the stage on both paths
    x = V.ending_pose_x
    blink = floor(elapsed / 48) % 2
    return [
        x.set(0), when(HERO.eq(0), [x.set(-96)]),
        resize(320),
        when(HERO < 2, [
            when(COMPLETE, place(x, 16, 'ending-pose-super-sonic'), else_=place(x, 16, 'ending-pose-sonic')),
        ]),
        when(HERO.eq(0), place(100, 0, 'ending-pose-tails')),
        when(HERO.eq(2), place(0, 14, 'ending-pose-tails')),
        when(HERO.eq(3), place(0, 14, 'ending-pose-knuckles')),
        resize(SIZE),
        when(COMPLETE, place(0, -130, 'ending-end'), else_=[
            place(0, -130, 'ending-retry'),
            when(HERO.eq(3), place(112, -130, join('ending-egg-robo-', blink)),
                 else_=place(112, -130, join('ending-eggman-', blink))),
        ]),
    ]


def ending_story(c):
    """Use as the presentation descriptor's story hook, alongside any existing story targets."""
    view = c['view']
    entries = [entry for entry in c['catalog']['objects'] if entry.get('kind') == 'ending']
    names = {entry['name'] for entry in entries}
    draw = stamper(view)
    sizes = []

    def resize(percent):
        # scratch clamps against the current skin. change size on a small hidden frame before stamping the next image
        change = block('looks_setsizeto', {'SIZE': percent})
        sizes.append(change)
        return [costume('ending-prop-2'), change]

    def place(x, y, name):
        if isinstance(name, str) and name not in names:
            raise ValueError(f'Missing ending art: {name}')
        return draw(x, y, name)

    def backdrop(name, y=0):
        # a full tile on scratch, a pair on wide profiles. adjacent edges meet on whole pixels
        centres = [0] if view['width'] <= 512 else [-256, 256]
        return [place(x, y, 'ending-' + name) for x in centres]

    for group, frames in [('credit', range(CREDIT_PAGES)), ('prop', range(2, 6)), ('pelican', (2, 3)),
                          ('eggman', (0, 1)), ('egg-robo', (0, 1))]:
        if missing := {f'ending-{group}-{frame}' for frame in frames} - names:
            raise ValueError(f'Missing ending frames: {sorted(missing)}')
    locals_ = ['plane_x', 'plane_y', 'prop', 'rider_x', 'rider_y', 'island_y', 'pose_x']
    declarations = [declare('ending_' + key) for key in locals_]
    declarations.append(list_('ending_prop_frames', PROPELLER))
    target = sprite('s3k_ending', 'S3K Ending', declarations, [
        receive('draw_ending', 'overlay_front_render', [when(V.mode.eq('ending'), [
            resize(SIZE), _ghost(0),
            when(TICKS < CREDITS_AT, [
                backdrop('coast'),
                when(TICKS < ISLAND_AT, [call('fly_home')], else_=[call('show_island')]),
            ], else_=[
                backdrop('stars'),
                when(TICKS < POSE_AT, [call('show_staff')], else_=[call('show_heroes')]),
            ]),
        ])]),
    ], properties={'size': SIZE})
    target['procedures'].extend([
        procedure('fly_home', _flight(place, view['halfWidth'], resize),
                  comment='The rescue lands on tick 96. All motion follows the 60 Hz clock, even between display frames. '
                          'On complete Knuckles clears, stamp the Master Emerald behind Knuckles before his standing pose so his hand sits in front of it.'),
        procedure('show_island', _island(place, backdrop, resize),
                  comment='The sea hides the lower cliffs until the Master Emerald raises the island.'),
        procedure('show_staff', _credits(place)),
        procedure('show_heroes', _poses(place, resize)),
    ])
    media = {'targetName': target['name'], 'entries': entries, 'bitmapResolution': 2, 'sizeBlocks': sizes}
    return {'story': [target], 'media': [media]}
