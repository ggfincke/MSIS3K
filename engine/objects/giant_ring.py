# engine/objects/giant_ring.py
# award giant rings and keep collected placements retired across checkpoint and map loads

from engine.core.tables import read_table
from engine.core.acts import dispatch_act, for_act
from engine.core.blocks import (L, V, add, block, broadcast, call, floor, list_, procedure, receive, repeat, scalar, until,
                           when)
from engine.core.fence import stamper
from engine.core.maps import BY_ID
from engine.objects.rows import abs_, all_, by_act, get, item, near, put
from engine.player import assist, super_forms
from engine.player.physics import carried_tick

# AniRaw_SSEntryRing: its first entry is the restart frame, which the first call steps past, so the ring is formed at
# FORM_TICKS; the $F8 jump then loops SPIN, each frame SPIN_HOLD ticks
FORM_TICKS = 40
SPIN = read_table('assets/tables/engine-objects-giant_ring.json', 'SPIN', tuple, 4)
SPIN_HOLD = 7
LAST_TICK = FORM_TICKS + len(SPIN) * SPIN_HOLD
# AniRaw_SSEntryFlash at delay 0, one frame a tick; the $40 entry toggles the x flip
FLASH = read_table('assets/tables/engine-objects-giant_ring.json', 'FLASH', tuple, 9)
# the hold from the touch: the flash's 9 ticks, Obj_Wait's $20 & the emerald jingle's 180 (3 s); the flash's step 3
# (anim_frame 3) deletes the ring & its step 5 is the $40 entry
HOLD = 221
FLASH_LAST = HOLD - len(FLASH) + 1
RING_GONE = HOLD - 3
TOGGLE = HOLD - 4
JINGLE = 180
# Obj_WaitOffscreen keeps the ring unformed until Render_Sprites marks it on screen by its $20 px width & height
MARGIN = 0x20


# each act's ring row numbers, which the draw walks through one list
def _ring_rows(rows, act_range):
    if act_range is None:
        return []
    start = act_range['start']
    act_rows = rows[start - 1:start - 1 + act_range['count']]
    return [start + i for i, row in enumerate(act_rows) if row.get('kind') == 'special-ring']


# a frame's costume number on the giant ring sprite, which holds giant_art in order
def _costume_of(giant_art, kind, frame):
    for n, art in enumerate(giant_art):
        if art.get('kind') == kind and art.get('frame') == frame:
            return n + 1
    raise ValueError(f'The giant ring art has no {kind} frame {frame}')


# keep the ordinary draw index for palettes that leave these frames alone
def _palette_frames(art, labels, frames, index):
    if not labels:
        return frames, index
    numbers = {record['name']: n for n, record in enumerate(art, 1)}
    base = [art[n - 1] for n in frames]
    banks = [[numbers[record.get('paletteVariants', {}).get(label, record['name'])] for record in base]
             for label in labels]
    if all(bank == frames for bank in banks):
        return frames, index
    return frames + [n for bank in banks for n in bank], index + V.obj_palette_set * len(frames)


# a formed ring's frame at timer tick + 1 (tick 0..LAST_TICK-1): the forming frames, then the spin
def _ring_frame(tick):
    if tick < FORM_TICKS:
        return tick // 5
    return SPIN[(tick - FORM_TICKS) // SPIN_HOLD]


def _point(direction):
    return block('motion_pointindirection', {'DIRECTION': direction})


# the source uses mhz's high bit and soz's zero. keep each byte intact for both contact and reload
def _placement_key(zone_id, act, subtype):
    if not super_forms.enabled(zone_id):
        return subtype
    return (BY_ID[zone_id]['issuer'] * 256 + act) * 256 + subtype


# view is the build profile, rows & row_ranges engine/objects/runtime.py's row table & act spans, wdy its wrap fold; giant_art
# holds the intake's giant-ring & giant-ring-flash frames, which createObjects partitions off the objects sprite onto
# this one
# * motion(c) splices into s3k_object_row's near block, contact(c) into object_contacts & reset() into objects_reset
def create_giant_ring(*, view, acts, rows, row_ranges, giant_art, wdy, palette_sets=(), zone_id=None):  # noqa: PLR0913
    expansion = super_forms.enabled(zone_id)
    held = acts if expansion else (1, 2)
    ring_rows = {act: _ring_rows(rows, row_ranges.get(f'act{act}')) for act in held}
    all_ring_rows = [n for group in ring_rows.values() for n in group]

    some = len(all_ring_rows) > 0
    # a formed ring's costume by its timer & the flash's by its step (1..9)
    frames = [_costume_of(giant_art, 'giant-ring', _ring_frame(tick)) for tick in range(LAST_TICK)] if some else []
    flash = [_costume_of(giant_art, 'giant-ring-flash', frame) for frame in FLASH] if some else []
    frames, frame_slot = _palette_frames(giant_art, palette_sets, frames, get('timer', V.s3k_giant_row))
    flash, flash_slot = _palette_frames(giant_art, palette_sets, flash, HOLD + 1 - V.s3k_ring_hold)
    declarations = [
        *(scalar(id) for id in ('s3k_ring_hold', 's3k_ring_row', 's3k_ring_flip', 's3k_giant_bit')),
        # collected placements stay retired when a checkpoint rebuilds the row table
        list_('s3k_special_got', []),
        list_('s3k_giant_rows', all_ring_rows),
        list_('s3k_giant_frames', frames),
        list_('s3k_giant_flash', flash),
    ]

    # the lowest emerald bit not yet held (giant_bit runs 1, 2, 4 .. and passes 64 when all seven are held)
    giant_bit = V.s3k_giant_bit
    bit_free = (floor(V.s3k_emeralds / giant_bit) % 2).eq(0)

    # release holds the blocks that free sonic from the zone's carrier at the award ([] for none), which
    # engine/objects/runtime.py knows only once the zone's machinery is built
    def procedures(release):
        return [
            # the flash's run (Obj_SSEntryFlash): sonic stays frozen & out of play (object_control $53) while the flash
            # deletes the ring, then the emerald jingle stands in for the special stage once the flash & Obj_Wait's
            # $20 ticks end
            # * the carried tick records the keys each tick, so a jump or boost held through the hold does not read
            # as a fresh press once physics takes over
            procedure('s3k_ring_hold_tick', carried_tick([
                V.vx.set(0), V.vy.set(0), V.s3k_ring_hold.change(-1),
                when(V.s3k_ring_hold.eq(RING_GONE), [put('active', 0, V.s3k_ring_row)]),
                when(V.s3k_ring_hold.eq(JINGLE), [V.s3k_music_once_name.set('emerald'), broadcast('music_once')]),
            ])),
            # loc_6173A: the zone's emerald (the lowest one not yet held), then the hold; SSEntryFlash_Init's player x
            # test flips the parent ring (bset #0 on its render_flags when sonic is at or right of it), not the flash
            procedure('s3k_ring_award', [
                V.s3k_zone_emerald.set(1),
                giant_bit.set(1),
                until((giant_bit > 64) | bit_free, [giant_bit.set(giant_bit * 2)]),
                when(~(giant_bit > 64), [V.s3k_emeralds.change(giant_bit), V.s3k_emerald_count.change(1)]),
                V.s3k_ring_hold.set(HOLD), V.s3k_ring_row.set(V.obj_i),
                # add(0, ...) turns the boolean into the number 0 or 1, as the js writes it
                V.s3k_ring_flip.set(add(0, ~(V.player_x < get('x')))),
                V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
                # the hold freezes sonic at the ring, so a carrier that kept moving (marble garden's top) would snap
                # him & the camera onto it when the hold ends
                release,
                [assist.drop(), V.obj_controlled.set(0), V.obj_boss_controlled.set(0), V.obj_standing.set(0),
                 V.obj_tunnel.set(0), V.obj_player_pose.set(''), V.move_lock.set(0), V.grounded.set(0),
                 V.hurt_active.set(0), V.s3k_hurt_ticks.set(0), V.s3k_jumping.set(0),
                 V.s3k_super_chord.set(0), call('s3k_cancel_air_moves'), call('s3k_char_clear')] if expansion else [],
            ]),
        ]

    # a taken ring stays gone through a restart or an act reload: its row is set inactive, which the window never reloads
    def take(row, n):
        if row.get('kind') != 'special-ring':
            return []
        return [when(L.s3k_special_got.index_of(row['subtype']) > 0, [put('active', 0, n)])]

    def retire(act):
        placements = [(n, _placement_key(zone_id, act, rows[n - 1]['subtype'])) for n in ring_rows[act]]
        return [when(L.s3k_special_got.index_of(key) > 0, [put('active', 0, n)]) for n, key in placements]

    taken = dispatch_act(acts, retire) if expansion else by_act(rows, row_ranges, take)
    place = stamper(view)

    def row(name):
        return get(name, V.s3k_giant_row)

    # the giant row's place on screen & its stamp of costume index
    def stamp_row(index):
        return place(row('x') - V.camera_x, wdy(row('y') - V.camera_y), index)

    # SSEntryRing_Display: a formed ring within the view (the bounds motion forms it by) stamps its frame, flipped once
    # the flash has flipped it; the x test comes first since most rings fail it. the flash stamps over it for the hold's
    # first 9 ticks at the ring's place, unflipped until its $40 entry toggles the flip (Animate_RawAdjustFlipX)
    def walk(first, count):
        if not count:
            return []
        flipped = V.s3k_giant_row.eq(V.s3k_ring_row) & V.s3k_ring_flip.eq(1)
        return [V.s3k_giant_i.set(first), repeat(count, [
            V.s3k_giant_row.set(L.s3k_giant_rows[V.s3k_giant_i]),
            when(abs_(row('x') - V.camera_x) < view['halfWidth'] + MARGIN, [when(all_(
                row('active') > 0,
                row('timer') > 0,
                abs_(wdy(row('y') - V.camera_y)) < view['height'] / 2 + MARGIN,
            ), [
                _point(90 * (1 - 2 * flipped)),
                stamp_row(item('s3k_giant_frames', frame_slot)),
            ])]),
            V.s3k_giant_i.change(1),
        ])]

    def draw_act(act):
        start = 1 + sum(len(ring_rows[prior]) for prior in held[:held.index(act)])
        return walk(start, len(ring_rows[act]))

    draw = when(V.mode_active.eq(1), [
        dispatch_act(acts, draw_act) if expansion else for_act(acts, 1, draw_act(1), draw_act(2)),
        when(V.s3k_ring_hold > FLASH_LAST - 1, [
            V.s3k_giant_row.set(V.s3k_ring_row),
            _point(90 * (1 - 2 * (V.s3k_ring_hold < TOGGLE + 1))),
            stamp_row(item('s3k_giant_flash', flash_slot)),
        ]),
    ])
    # a hidden stamper drawing after the objects sprite; its art ships at bitmap resolution 2, so it draws at 200%
    target = {
        'id': 's3k_giant_ring',
        'name': 'S3K Giant Ring',
        'declarations': [scalar(id) for id in ('s3k_giant_i', 's3k_giant_row')],
        'properties': {'visible': False, 'size': 200, 'rotationStyle': 'left-right'},
        'scripts': [receive('s3k_giant_ring_render', 'giant_ring_render', [call('s3k_giant_draw')])],
        'procedures': [procedure('s3k_giant_draw', [draw] if some else [V.s3k_giant_i.set(0)])],
    }

    # Obj_WaitOffscreen, then SSEntryRing_Main's Animate_Raw: the ring starts forming once on screen and keeps its timer
    # until the window unloads it (s3k_object_home), so it forms again on return as Load_Sprites recreates it; the
    # timer loops back through the spin after its last tick
    def motion(c):
        on_screen = ((abs_(get('x') - V.camera_x) < view['halfWidth'] + MARGIN)
                     & (abs_(wdy(get('y') - V.camera_y)) < view['height'] / 2 + MARGIN))
        return c['onKind']('special-ring', [
            when((get('timer') > 0) | on_screen, [
                put('timer', get('timer') + 1),
                when(get('timer') > LAST_TICK, [put('timer', get('timer') - len(SPIN) * SPIN_HOLD)]),
            ]),
        ])

    # s3 pays one emerald per zone. in &k each untouched placement pays until the set is full
    def contact(c):
        placement = _placement_key(zone_id, V.s3k_act, get('subtype'))
        award = V.s3k_emeralds < 127 if expansion else ~V.s3k_zone_emerald & (V.s3k_emerald_count < 7)
        # check_playerinrange includes the left and top edges. row deltas point from the player to the ring
        dx, dy = V.obj_player_dx, V.obj_player_dy
        inside = all_(dx > -24, ~(dx > 24), ~(dy < -40), dy < 40) if expansion else near(24, 40)
        return c['onKind']('special-ring', [when(all_(inside, get('timer') > FORM_TICKS, V.s3k_ring_hold.eq(0)), [
            when(L.s3k_special_got.index_of(placement) > 0, [put('active', 0)], else_=[
                L.s3k_special_got.append(placement), broadcast('sfx_big_ring'),
                when(award, [call('s3k_ring_award')],
                     else_=[put('active', 0), V.rings.change(50)]),
            ]),
        ])])

    def reset():
        return [V.s3k_ring_hold.set(0), V.s3k_ring_row.set(0), V.s3k_ring_flip.set(0), taken if some else []]

    return {
        'declarations': declarations,
        'procedures': procedures,
        'target': target,
        'media': {'targetName': target['name'], 'entries': giant_art, 'bitmapResolution': 2},
        'motion': motion,
        'contact': contact,
        'reset': reset,
    }
