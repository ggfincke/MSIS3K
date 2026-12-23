# zones/marble-garden/objects/platforms.py
# the platforms & hazards family: floating, swinging & spike platforms, pillars, spike balls, mud, signs & the piece pool

from dataclasses import dataclass

from engine.core.blocks import L, V, add, broadcast, call, floor, list_, math, repeat, scalar, sub, when
from engine.core.js_compat import js_truthy
from engine.objects.kinds import oscillator, zone_kinds
from engine.objects.rows import abs_, all_, any_, get, put


# a byte angle (256 a turn) in the degrees scratch's trig takes
def _degrees(n):
    return n * (360 / 256)


# bit 6 of a byte angle
def _bit6(n):
    return (floor(n / 64) % 2).eq(1)


OSCILLATORS = {'mgz_osc_0a': oscillator(2, 0x20), 'mgz_osc_1e': oscillator(4, 0x40), 'mgz_osc_12': oscillator(4, 0x20)}


# the O(n) table on the stage clock: it runs from the level start, so every platform shares one phase
def _osc(id):
    return L[id][V.stage_ticks % len(OSCILLATORS[id]) + 1]


# the kinds that move in machineryMotion; one lookup there skips every other near row
MOVING_KINDS = ['platform', 'swinging-platform', 'smashing-pillar', 'spike-platform', 'spike-ball', 'mud']


# a row of this family is on screen when its art can meet the view (render_flags bit 7), w/ the art's margin
def _on_screen(c, margin):
    return all_(abs_(get('x') - V.camera_x) < c['view']['halfWidth'] + margin,
                abs_(c['wdy'](get('y') - V.camera_y)) < 180 + margin)


# how a thrown piece flies & draws; values are scratch inputs (numbers or reporters), vx & vy in px/tick
@dataclass(frozen=True)
class PieceFlight:
    vx: object = 0
    vy: object = 0
    # px/tick^2 off vy each tick
    gravity: object = 0
    # ticks the piece lives
    lifetime: object = 600
    # -1 mirrors the costume
    flip: object = 1
    # -1 draws it turned 180 degrees
    flip_y: object = 1


# spawn_piece -> blocks another family splices into its fragment to throw one piece from the 32-row mgz-piece pool (a
# ring: a burst past 32 recycles the oldest); values are scratch inputs in scratch's y-up frame, in px & ticks
# detail: zones/marble-garden/docs/NOTES.md#spawn_piece
def spawn_piece(c, *, x, y, frame, flight=PieceFlight()):
    z = c['z']

    def at(name, value):
        return put(name, value, V.mgz_piece_slot)

    return [
        V.mgz_piece_slot.set(z['firstPiece'] + V.mgz_piece_next),
        V.mgz_piece_next.set((V.mgz_piece_next + 1) % z['pieceCount']),
        at('x', x), at('y', y), at('vx', flight.vx), at('vy', flight.vy), at('frame', frame), at('range', flight.gravity),
        at('timer', flight.lifetime), at('flip', flight.flip), at('flip_y', flight.flip_y), at('state', 0), at('active', 1),
        when(V.mgz_piece_live < flight.lifetime, [V.mgz_piece_live.set(flight.lifetime)]),
    ]


# a row's top is SolidObjectTop's d3 (the surface sits d3 above y) or SolidObjectFull's d2
def _init_row(row, o, act=None, **_):
    kind = row['kind']
    # the engine's Obj_FloatingPlatform w/ this mapping's d3, $21
    if kind == 'platform':
        zone_kinds['platform']['init'](row, o, {'top': 33})
    # the swinging platform's row is the platform itself (frame 2, 48 px wide, d3 $D), placed at the pivot
    if kind == 'swinging-platform':
        row.update(width=24, top=13, frame=2)
    if kind == 'smashing-pillar':
        row.update(width=32, top=40)
    if kind == 'spike-platform':
        row.update(width=24, top=48)
    if kind == 'spike-ball':
        row.update(width=16, top=16, frame=3)
    # half-width subtype * 8; the surface starts $30 above y and the row sinks w/ it (y = home - timer)
    if kind == 'mud':
        row.update(width=o['subtype'] * 8, top=48)


# frozen: the pivot child (subtype 0) then four chain links (subtype k, radius 16k), all at the pivot until the
# parent moves them; a Y-flipped swinging platform draws the empty pivot frame, so its anchor stays hidden. the spike
# ball's mount is frame 1 edge-on & frame 2 for the circling ball
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)
    if row['kind'] == 'swinging-platform':
        flipped = js_truthy(o.get('flipY'))
        rows.append({**row, 'kind': 'swing-anchor', 'parent': parent, 'subtype': 0, 'frame': 0 if flipped else 1,
                     'visible': 0 if flipped else row['visible']})
        rows += [{**row, 'kind': 'swing-link', 'parent': parent, 'subtype': k, 'frame': 0} for k in range(1, 5)]
    if row['kind'] == 'spike-ball':
        rows.append({**row, 'kind': 'spike-anchor', 'parent': parent, 'subtype': 0,
                     'frame': 2 if js_truthy(o.get('subtype')) else 1})
        rows += [{**row, 'kind': 'spike-link', 'parent': parent, 'subtype': k, 'frame': 0} for k in range(1, 5)]


# the moving kinds, the oscillator tables, and the piece pool's ring cursor, last filled row & the ticks a piece may
# still fly
def _declarations_after_springs(c):
    return [
        c['kindList']('mgz_platform_kinds', MOVING_KINDS),
        *(list_(id, items) for id, items in OSCILLATORS.items()),
        *(scalar(id) for id in ['mgz_piece_slot', 'mgz_piece_next', 'mgz_piece_live']),
    ]


# a row whose frame & position change in one tick (a role swap, a pose w/ its own origin) draws where it stands on
# that tick's frames: the display-rate blend takes only a row recorded before the tick, so its record is dropped
# detail: zones/marble-garden/docs/NOTES.md#unblended
def unblended(c, row=None):
    if not c['view']['interpolated']:
        return []
    return [L.hfr_prev_tick.replace(V.obj_i if row is None else row, -1)]


def _machinery_motion(c, kinds=None):
    on_kind, wdy = c['onKind'], c['wdy']

    # a child's row is its parent's plus k
    def child(k):
        return V.obj_i + k

    # the spike ball's row & its links along the swing axis at 16k px, the ball's row & the last link trading the ball
    # (frame 3) by obj_ay, the in-front flag; place is add or sub, by the axis. the trade's tick moves both rows 16 px
    # w/ their frames, so neither blends across it
    def spike_chain(axis, place):
        chain = [[0, 80 - 16 * V.obj_ay, 3 * ~V.obj_ay], [1, 16], [2, 32], [3, 48], [4, 64 + 16 * V.obj_ay, 3 * V.obj_ay]]
        traded = unblended(c) + unblended(c, child(5))
        links = [when(~get('frame').eq(3 * ~V.obj_ay), traded)] if traded else []
        for k, radius, *frame in chain:
            row = child(k + 1) if k else V.obj_i
            links.append([put(axis, place(get('origin_' + axis), floor(radius * V.obj_ax)), row),
                          put('frame', frame[0], row) if frame else []])
        return links

    # row n's offset from sonic (obj_ax across, obj_ay up, folded across the wrap) & a hit from that row's x
    def offset(n):
        return [V.obj_ax.set(get('x', n) - V.player_x), V.obj_ay.set(wdy(get('y', n) - V.player_y))]

    def hurt(n):
        return [V.damage_source_x.set(get('x', n)), call('physics_damage')]

    # Obj_MGZSwingingPlatform: the angle starts at the subtype & turns 1 a tick (-1 X-flipped); angle 0 points right &
    # $40 down (native y), the links sit at 16-64 px & the platform at 80, each offset floored as the 16.16 sums are
    swinging = on_kind('swinging-platform', [
        V.obj_phase.set(_degrees((get('subtype') + V.stage_ticks * get('flip')) % 256)),
        V.obj_ax.set(math('cos', V.obj_phase)), V.obj_ay.set(math('sin', V.obj_phase)),
        put('x', get('origin_x') + floor(80 * V.obj_ax)), put('y', get('origin_y') - floor(80 * V.obj_ay)),
        [[put('x', get('origin_x') + floor(16 * k * V.obj_ax), child(k + 1)),
          put('y', get('origin_y') - floor(16 * k * V.obj_ay), child(k + 1))] for k in [1, 2, 3, 4]],
    ])

    # Obj_MGZLBZSmashingPillar's 100-tick cycle: fall at 0.5/tick^2 (n(n+1)/4 px after n ticks) to the 80 px clamp &
    # its crash, rise 1 px a tick back to 0, then fall again
    # * the crush: SolidObject's grounded bottom case (loc_1BEA2) kills a sonic 16+ px inside the span (|dx| <= width +
    # $B - $10) whatever his invulnerability; this runs in the motion at 8 px in, the engine's _solid_box in physics
    crushed = all_(V.obj_phase < 19, V.grounded, V.deaths.eq(V.deaths_before), V.obj_ay > 0,
                   ~(V.obj_ay > get('top') + V.collision_radius - 8), ~(abs_(V.obj_ax) > get('width') - 5))
    # the bottom face hurts (contact bits 2 & 3): sonic below its centre & inside its box, not just against a side
    under_bottom = all_(V.obj_ay > 0, V.obj_ay < get('top') + (V.collision_radius + 1),
                        abs_(V.obj_ax) < get('width') + V.collision_radius - 1)
    pillar = on_kind('smashing-pillar', [
        V.obj_phase.set(V.stage_ticks % 100),
        when(V.obj_phase < 18, [V.obj_ay.set(floor(V.obj_phase * (V.obj_phase + 1) / 4))], else_=[
            V.obj_ay.set(98 - V.obj_phase), when(V.obj_ay < 0, [V.obj_ay.set(0)]),
        ]),
        put('y', get('origin_y') - V.obj_ay),
        when(all_(V.obj_phase.eq(18), _on_screen(c, 48)), [broadcast('sfx_crash')]),
        offset(V.obj_i),
        when(crushed, [V.damage_source_x.set(get('x')), call('physics_respawn'), offset(V.obj_i)]),
        when(under_bottom, hurt(V.obj_i)),
    ])

    # Obj_MGZMovingSpikePlatform: 1 px a tick to +80, -80 & home (320 ticks; X-flip starts left), y down by O($12),
    # frames 0-3 every 8 ticks; the sides hurt (contact bits 0 & 1) below the top band, his centre between 40 px above
    # its centre & its bottom edge
    beside = all_(abs_(V.obj_ax) < get('width') + V.collision_radius + 1, ~(V.obj_ay < -40), ~(V.obj_ay > get('top')))
    spike_platform = on_kind('spike-platform', [
        V.obj_phase.set(V.stage_ticks % 320), V.obj_ax.set(V.obj_phase),
        when(V.obj_phase > 80, [V.obj_ax.set(160 - V.obj_phase)]), when(V.obj_phase > 240, [V.obj_ax.set(V.obj_phase - 320)]),
        put('x', get('origin_x') + V.obj_ax * get('flip')), put('y', get('origin_y') - _osc('mgz_osc_12')),
        put('frame', floor(V.stage_ticks / 8) % 4),
        offset(V.obj_i),
        when(beside, hurt(V.obj_i)),
    ])

    # Obj_MGZSwingingSpikeBall: subtype 0 turns edge-on at 2 a tick (-2 Y-flipped) along x; others circle in depth
    # along y from angle $8000 at velocity $100, +$10 toward angle 0 a tick (timer & vx hold angle - $8000 & velocity -
    # $100, so home's zeros start it); sfx_SpikeBalls on screen when angle bit 6 turns on
    edge_on = [
        V.obj_phase.set(2 * V.stage_ticks * get('flip_y') % 256),
        when(all_(_bit6(V.obj_phase), ~_bit6((V.obj_phase - 2 * get('flip_y')) % 256), _on_screen(c, 48)), [
            broadcast('sfx_spike_balls'),
        ]),
    ]
    circling = [
        V.obj_phase.set(floor((get('timer') + 32768) % 65536 / 256)),
        put('vx', get('vx') + 16 * (2 * ~(V.obj_phase < 128) - 1)),
        put('timer', (get('timer') + (get('vx') + 256)) % 65536),
        V.obj_ay.set(floor((get('timer') + 32768) % 65536 / 256)),
        when(all_(_bit6(V.obj_ay), ~_bit6(V.obj_phase), _on_screen(c, 48)), [broadcast('sfx_spike_balls')]),
    ]
    spike_ball = on_kind('spike-ball', [
        when(get('subtype').eq(0), edge_on, else_=circling),
        # the ball is in front (priority $200) while the angle byte is below $80, behind its chain ($300) otherwise; rows
        # draw in row order, so in front the last link draws the ball at 80 and the ball's row a link at 64
        V.obj_ax.set(math('cos', _degrees(V.obj_phase))), V.obj_ay.set(V.obj_phase < 128),
        when(get('subtype').eq(0), spike_chain('x', add), else_=spike_chain('y', sub)),
        # the ball hurts (collision_flags $8F, touch size ($18, $18)) where sonic's touch box (8 px half-width, an 11 px
        # body) meets it, on whichever row draws it
        V.obj_phase.set(V.obj_i + 5 * V.obj_ay), offset(V.obj_phase),
        when(all_(abs_(V.obj_ax) < 32, abs_(V.obj_ay) < 35), hurt(V.obj_phase)),
    ])

    # Obj_SinkingMud: the surface sinks 1 a tick under sonic and kills him (Kill_Character) once it reaches the bottom
    # ($30 ticks), and rises 2 a tick back otherwise; a mud beside the one he stands on copies its depth. a top whose
    # rider's raised foot (the top's base) meets the surface is dropped: mgz_top 0, the carrier lets the top fall
    top_in_mud = all_(abs_(get('x', V.mgz_top) - get('x')) < get('width'), ~(V.obj_ax > 4), ~(V.obj_ax < -12))
    mud = on_kind('mud', [
        when(V.obj_standing.eq(V.obj_i), [
            when(get('timer') < 48, [put('timer', get('timer') + 1)], else_=[
                when(V.deaths.eq(V.deaths_before), [
                    put('timer', 0), V.obj_standing.set(0), V.damage_source_x.set(get('x')), call('physics_respawn'),
                ]),
            ]),
        ], else_=[
            when(get('timer') > 0, [put('timer', get('timer') - 2)]),
            when(V.obj_standing > 0, [
                when(c['rowIs']('mud', index=V.obj_standing), [put('timer', get('timer', V.obj_standing))]),
            ]),
        ]),
        put('y', get('origin_y') - get('timer')),
        when(V.mgz_top > 0, [
            V.obj_ax.set(wdy(get('y', V.mgz_top) - get('top', V.mgz_top) - (get('y') + get('top')))),
            when(top_in_mud, [V.mgz_top.set(0)]),
        ]),
    ])

    return when(c['inKinds']('mgz_platform_kinds'), [
        zone_kinds['platform']['motion'](c, lambda n: _osc(f'mgz_osc_{n:02x}')),
        swinging, pillar, spike_platform, spike_ball, mud,
    ])


# the pieces fly every tick wherever they are: x & y by their velocity, then gravity (range) off vy; a piece retires
# after its lifetime (timer) or once its origin is 96 px past the view. mgz_piece_live counts down the ticks some
# piece may still fly, so an empty pool costs one test
def _after_window(c):
    z = c['z']
    return when(V.mgz_piece_live > 0, [
        V.mgz_piece_live.change(-1),
        V.obj_i.set(z['firstPiece']), repeat(z['pieceCount'], [
            when(get('active').eq(1), [
                put('x', get('x') + get('vx')), put('y', get('y') + get('vy')), put('vy', get('vy') - get('range')),
                put('timer', get('timer') - 1),
                when(any_(get('timer') < 1, ~_on_screen(c, 96)), [put('active', 0)]),
            ]), V.obj_i.change(1),
        ]),
    ])


# the marble garden object descriptor's platforms & hazards family: frozen rows, childRows pushing the swinging
# platform's & spike ball's anchor + four links (placed by the parent); objects.py owns the 32 mgz-piece rows
# detail: zones/marble-garden/docs/NOTES.md#platforms
platforms = {
    'kinds': {47: 'still-sprite', 79: 'mud', 81: 'platform', 82: 'smashing-pillar', 83: 'swinging-platform',
              86: 'spike-platform', 88: 'spike-ball'},
    # Obj_SinkingMud draws nothing; the mud is level art
    'invisible': ['mud'],
    # SolidObjectFull boxes; the floating & swinging platforms and the mud are SolidObjectTop
    'solidKinds': ['smashing-pillar', 'spike-platform'],
    'platformKinds': ['platform', 'swinging-platform', 'mud'],
    # the kinds machineryMotion moves (objects.py gates the zone's machinery motion on them)
    'motionKinds': MOVING_KINDS,
    # how far a row travels from its home x, which widens its window reach: the swinging platform & spike ball orbit
    # their pivot at radius 80, the horizontal floating platform runs 0-127 px and the spike platform +-80
    'travel': {'swinging-platform': 80, 'spike-ball': 80, 'platform': 128, 'spike-platform': 80},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'machineryMotion': _machinery_motion,
    'afterWindow': _after_window,
}
