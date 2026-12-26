# zones/marble-garden/objects/gates.py
# the gates & triggers family: breakable walls, collapsing bridges, head & dash triggers, trigger platforms

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, add, and_, broadcast, call, floor, list_, math, mul, repeat, scalar, until, when
from engine.player.characters import P2, characters_live
from engine.core.js_compat import ordered_unique
from engine.objects.kinds import zone_kinds
from engine.objects.rows import abs_, all_, damage, get, item, near, put
from engine.objects.runtime import over_top
from engine.player.physics import boss_rebound
from zones.marble_garden.objects.platforms import PieceFlight, spawn_piece


# Level_trigger_array: 16 one-byte triggers, item k+1 holding trigger k
# * a stage list: begin_stage (through objects_reset's resetTail) and the act switch clear it, a respawn keeps it, so
# broken walls & opened gates stay as the rows they moved
def set_trigger(item, value):
    return L.mgz_triggers.replace(item, value)


def clear_triggers():
    return [set_trigger(k + 1, 0) for k in range(16)]


# a trigger row's range holds its list item, (subtype & $F) + 1
def _trigger(row=None):
    return item('mgz_triggers', get('range', row))


# loc_345E0's load check for the pillars a trigger setter's item (a number or a runtime value) opens: each waiting pillar
# of the live act outside the row tick's near(800, 560) has not loaded yet, so it waits as state 4 for the check on its
# first tick in reach, as a pillar that went home w/ its trigger set does (homeResets)
# * the reach is player 1's, the scalars `at` names: a caller the sidekick's pass can reach names the pair
# player_1_position fills
def pillars_away(c, range_, at=('player_x', 'player_y')):
    def mark(n):
        out_of_reach = ~(abs_(get('x', n) - V[at[0]]) < 800) | ~(abs_(c['wdy'](get('y', n) - V[at[1]])) < 560)
        return when(all_(get('state', n).eq(0), out_of_reach), [put('state', 4, n)])

    def of_act(act):
        pillars = [p for p in c['z']['pillarRows'] if p['act'] == act]
        if isinstance(range_, (int, float)):
            return [mark(p['row']) for p in pillars if p['range'] == range_]
        return [when(range_.eq(k), [mark(p['row']) for p in pillars if p['range'] == k])
                for k in ordered_unique(p['range'] for p in pillars)]

    return for_act(c['acts'], 1, of_act(1), of_act(2))


def _s88(n):
    return n / 256


# word_1FC72: the 20 wall pieces (5 rows of 4, left to right) flying right from a player left of the wall; word_1FCC2
# (player right) is the same row mirrored, piece c taking piece 3 - c's speeds w/ x negated
WALL_RIGHT = read_table('zones/marble-garden/assets/tables/objects-gates.json', 'WALL_RIGHT', list, 20)
WALL_LEFT = [[-WALL_RIGHT[(k & ~3) + 3 - (k & 3)][0], WALL_RIGHT[(k & ~3) + 3 - (k & 3)][1]] for k in range(len(WALL_RIGHT))]
# byte_1E58F/byte_1E5AF (32 fragments, 4 rows of 8) & byte_1E5CF/byte_1E5E7 (24, 4 rows of 6): each fragment's wait in
# spawn order; the flipped table follows the mirrored mapping frame, whose fragment j is group piece mirrorOrder[j]
BRIDGE_WAIT = read_table('zones/marble-garden/assets/tables/objects-gates.json', 'BRIDGE_WAIT', dict, 2)
BRIDGE_WAIT_FLIP = read_table('zones/marble-garden/assets/tables/objects-gates.json', 'BRIDGE_WAIT_FLIP', dict, 2)


# the waits by group piece: fragment j's wait lands at piece order[j]
def _by_piece(waits, order):
    out = [None] * len(waits)
    for j, wait in enumerate(waits):
        out[order[j]] = wait
    return out


# word_1E268: the top-rider floor's 32 pieces (4 rows of 8): each row's x speeds & its rise in px/tick
FLOOR_RISE = read_table('zones/marble-garden/assets/tables/objects-gates.json', 'FLOOR_RISE', list, 4)
FLOOR_X = read_table('zones/marble-garden/assets/tables/objects-gates.json', 'FLOOR_X', list, 4)


# the piece tables over the intake's piece groups (c['catalog']['pieces']: each group's first mgz-piece frame & the
# mirrored collapse's order)
def _piece_tables(pieces):
    # * the burst table (walls & the top-rider floor, every piece at once): frame & speed (scratch y up) per piece, by
    # variant [offset, count, gravity in px/tick^2 down]; a wall row's vx (0 or 20) picks its side's variant
    burst, bursts = [], {}

    def add_burst(name, group, speeds, gravity):
        bursts[name] = [len(burst), len(speeds), gravity]
        burst.extend({'frame': pieces[group]['first'] + k, 'vx': vx, 'vy': vy} for k, (vx, vy) in enumerate(speeds))

    # MoveSprite2 plus $70 gravity
    add_burst('wallRight', 'wall-0', [[_s88(x), -_s88(y)] for x, y in WALL_RIGHT], _s88(0x70))
    add_burst('wallLeft', 'wall-0', [[_s88(x), -_s88(y)] for x, y in WALL_LEFT], _s88(0x70))
    # MoveSprite2 plus $18 gravity
    add_burst('floor', 'bridge-6', [[_s88(x), rise] for rise, row in zip(FLOOR_RISE, FLOOR_X, strict=True) for x in row], _s88(0x18))
    # * fragment table: each variant's pieces sorted by (distinct) wait, so a bridge's cursor (vx) walks them in falling
    # order; offset = 64 * (frame 3) + count * flip (vy), its release table's top-row waits at 8 * (frame 3) + cols * flip
    fragments, release = [], []
    for frame, group in [[0, 'bridge-0'], [3, 'bridge-3']]:
        for waits in [BRIDGE_WAIT[frame], _by_piece(BRIDGE_WAIT_FLIP[frame], pieces[group]['mirrorOrder'])]:
            variant = [{'frame': pieces[group]['first'] + k, 'wait': wait} for k, wait in enumerate(waits)]
            fragments += sorted(variant, key=lambda entry: entry['wait'])
            release += waits[:len(waits) // 4]
    if bursts['wallLeft'][0] != bursts['wallRight'][0] + 20 or len(fragments) != 112 or len(release) != 28:
        raise ValueError('Marble Garden piece tables are out of their expected shape')
    return {'burst': burst, 'bursts': bursts, 'fragments': fragments, 'release': release}


# MoveSprite's $38 once a fragment's wait runs out
FRAGMENT_GRAVITY = _s88(0x38)


# BreakObjectToPieces: a variant's pieces leave the row's origin at once (spawn_piece, kinds/platforms.py), w/ sfx_Collapse
# a break after the pieces' afterWindow flight (stepped) spawns them w/ the step they would have flown this tick already
# taken, one move & one gravity from the origin & a tick off their lifetime, so they fly on the break tick either way
def _break_up(c, row, offset, count, gravity, stepped=False):
    vx, vy = L.mgz_gate_burst_vx[V.mgz_gate_k], L.mgz_gate_burst_vy[V.mgz_gate_k]
    frame = L.mgz_gate_burst_frame[V.mgz_gate_k]
    if stepped:
        piece = spawn_piece(c, x=get('x', row) + vx, y=get('y', row) + vy, frame=frame,
                            flight=PieceFlight(vx=vx, vy=vy - gravity, gravity=gravity, lifetime=599))
    else:
        piece = spawn_piece(c, x=get('x', row), y=get('y', row), frame=frame,
                            flight=PieceFlight(vx=vx, vy=vy, gravity=gravity))
    return [
        V.mgz_gate_k.set(add(offset, 1)),
        repeat(count, [*piece, V.mgz_gate_k.change(1)]),
        broadcast('sfx_collapse'),
    ]


# a row that goes inactive drops its stander, since the standing carry would keep applying its last dx & dy
def _leave(row):
    return [put('active', 0, row), when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]


# a wall breaks for good: the row goes inactive (the window never reloads an inactive row) & its pieces fly away from
# the player (vx 20 picks word_1FCC2 for a player right of the wall); machinery.py's rider solids break a frame 2 wall
# (stepped, after the pieces' flight) on a top rider's side contact, which never stops the top
def break_wall(c, row, stepped=False):
    bursts = _piece_tables(c['catalog']['pieces'])['bursts']
    wall_offset, _, wall_gravity = bursts['wallRight']
    return [put('vx', mul(20, get('x', row) < V.player_x), row), *_leave(row),
            *_break_up(c, row, add(wall_offset, get('vx', row)), 20, wall_gravity, stepped)]


# a bridge leaves until the window reloads it: its row moves out of every contact & draw test, which home undoes
def _bridge_gone(row):
    return [put('x', get('home_x', row) + 100000, row), put('state', 3, row)]


# the top-rider floor bursts at once: on a top rider's landing in machinery.py's rider solids (stepped, after the pieces'
# flight), or on a stomp in platform contact
def break_floor(c, row, stepped=False):
    offset, count, gravity = _piece_tables(c['catalog']['pieces'])['bursts']['floor']
    return [*_break_up(c, row, offset, count, gravity, stepped), *_bridge_gone(row)]


# a collapsing bridge takes no lander: its surface drops out of reach (home restores top) & a stander is let go
# * the js builds these once & every collapse branch shares them
BRIDGE_SHUT = [put('top', -100000), when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0)])]


def _init_row(row, o, act=None, **_):
    kind = row['kind']
    # Map_MGZBreakableWall: frame subtype & $F, $20 by $28; range is how it breaks: 1 by the wall breaker (subtype 0),
    # 2 by a top rider's side hit (frame 2), 0 never ($10, knuckles only)
    if kind == 'breakable-wall':
        zone_kinds['breakable-wall']['init'](row, o, {'width': lambda frame: 32, 'top': 40})
        row['range'] = 0 if o['subtype'] & 0x10 else 2 if row['frame'] == 2 else 1
    # byte_1E0CC: the half width & frame by the high nibble; SolidObjectTop's surface 16 px up
    if kind == 'bridge':
        nibble = min(o['subtype'] >> 4, 2)
        row.update(frame=nibble * 3, width=read_table('zones/marble-garden/assets/tables/objects-gates.json', 'bridge_widths', list, 3)[nibble], top=16)
    # the head draws its face (frame 6, a child sprite in the original); the eye frames ride an effect slot
    if kind == 'head-trigger':
        row.update(frame=6, width=16, top=56, range=(o['subtype'] & 15) + 1)
    if kind == 'dash-trigger':
        row.update(width=16, top=16, range=(o['subtype'] & 15) + 1)
    # byte_33868: a slab is 128 x 60 on frame 0, a pillar 64 x 128 on frame 1
    if kind == 'trigger-platform':
        row.update({'frame': 1, 'width': 32, 'top': 64} if o['subtype'] >> 4 else {'frame': 0, 'width': 64, 'top': 30})
        row['range'] = (o['subtype'] & 15) + 1


# slabs keep their row once they leave (they never reload); pillars reload at home (at their end once triggered)
def _retained(row, rows=None):
    return row['kind'] == 'trigger-platform' and not row['subtype'] >> 4


def _declarations_after_springs(c):
    tables = _piece_tables(c['catalog']['pieces'])
    burst, fragments = tables['burst'], tables['fragments']
    return [
        list_('mgz_triggers', [0] * 16),
        # the burst table (frame, speed), the fragment table (frame, wait) & the release waits, & the pieces' cursor
        *(list_('mgz_gate_burst_' + name, [entry[name] for entry in burst]) for name in ['frame', 'vx', 'vy']),
        *(list_('mgz_gate_fragment_' + name, [entry[name] for entry in fragments]) for name in ['frame', 'wait']),
        list_('mgz_gate_release', tables['release']),
        # Ani_MGZHeadTrigger anim 1 by 8-tick step, the last three after the arrow
        list_('mgz_gate_eyes', read_table('zones/marble-garden/assets/tables/objects-gates.json', 'head_trigger_eyes', list, 11)),
        scalar('mgz_gate_k'),
    ]


def _reset_tail(c=None):
    return clear_triggers()


# a collapsed bridge reappears whole; a pillar going home w/ its trigger set waits for its load's check (state 4)
def _home_resets(c):
    live, kind_is = c['live'], c['rowIs']
    return [
        when(kind_is('bridge'), [put('visible', 1), put('top', 16)]) if live('bridge') else [],
        when(all_(kind_is('trigger-platform'), ~(get('subtype') < 16), _trigger().eq(1)), [put('state', 4)])
        if live('trigger-platform') else [],
    ]


def _machinery_motion(c, kinds=None):
    on_kind = c['onKind']

    def at(name):
        return L['mgz_gate_fragment_' + name][V.obj_ay + get('vx') + 1]

    # loc_34600 & loc_3466E: a finished slab or pillar writes Screen_shake_flag 0, which ends a continuous shake only
    # outside a quake: while Events_fg_0 is set MGZ2_ScreenEvent sets the flag again before ShakeScreen_Setup reads it
    # (story.py holds the quake's shake after the objects move)
    # * the js builds this once & both finished branches share it
    end_shake = [V.s3k_shake_hold.set(0)]

    # Obj_CollapsingBridge (nibbles 0 & 1): standing arms it, (subtype & $F) * 16 + 8 ticks later it breaks into its
    # waiting fragments, w/ the flipped table when the stander is left of centre; a stander drops once the fragment of
    # his 16 px column falls (Check_CollapsePlayerRelease), and nobody lands on it after the break
    # * spawn_piece has no delayed start: each fragment waits as a still piece living wait + 1 ticks, and the row (timer
    # ticks since the break, vx fragments fallen) throws its falling twin as it ends, into its slot if none spawned since
    def variant_offset():
        return V.obj_ay.set(64 * get('frame').eq(3) + get('width') / 2 * get('vy'))

    chars = characters_live(c['view'])
    # the stander's column, 0 .. width/8 - 1, and its top fragment's wait
    stander_release = L.mgz_gate_release[16 * get('frame').eq(3) + get('width') / 8 * get('vy') + V.obj_ax + 1]
    p2_bridge = when(P2.obj_standing.eq(V.obj_i), [
        V.obj_ax.set(floor((P2.player_x - get('x') + get('width')) / 16)),
        when(V.obj_ax < 0, [V.obj_ax.set(0)]),
        when(V.obj_ax > get('width') / 8 - 1, [V.obj_ax.set(get('width') / 8 - 1)]),
        when(~(get('timer') < stander_release), [P2.obj_standing.set(0), P2.grounded.set(0)]),
    ]) if chars else []
    standing = V.obj_standing.eq(V.obj_i)
    left = standing & (V.player_x < get('x'))
    if chars:
        partner = V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i)
        left = left | (~standing & partner & (P2.player_x < get('x')))
        standing = standing | partner
    collapse = on_kind('bridge', [when(~get('frame').eq(6), [
        when(get('state').eq(0) & standing, [put('state', 1), put('timer', get('subtype') % 16 * 16 + 8)]),
        when(get('state') > 0, [variant_offset()]),
        when(get('state').eq(1), [
            put('timer', get('timer') - 1),
            when(get('timer') < 1, [
                put('state', 2), put('timer', 0), put('vx', 0), put('visible', 0),
                put('vy', add(0, left)), variant_offset(),
                repeat(get('width') / 2, [
                    *spawn_piece(c, x=get('x'), y=get('y'), frame=at('frame'),
                                 flight=PieceFlight(lifetime=at('wait') + 1)),
                    put('vx', get('vx') + 1),
                ]),
                put('vx', 0), broadcast('sfx_collapse'),
            ]),
        ]),
        when(get('state').eq(2), [
            put('timer', get('timer') + 1),
            until(~(get('vx') < get('width') / 2) | (at('wait') > get('timer')), [
                *spawn_piece(c, x=get('x'), y=get('y'), frame=at('frame'), flight=PieceFlight(gravity=FRAGMENT_GRAVITY)),
                put('vx', get('vx') + 1),
            ]),
            p2_bridge,
            when(V.obj_standing.eq(V.obj_i), [
                V.obj_ax.set(floor((V.player_x - get('x') + get('width')) / 16)),
                when(V.obj_ax < 0, [V.obj_ax.set(0)]),
                when(V.obj_ax > get('width') / 8 - 1, [V.obj_ax.set(get('width') / 8 - 1)]),
                when(~(get('timer') < stander_release), BRIDGE_SHUT),
            ], else_=BRIDGE_SHUT),
            when(~(get('vx') < get('width') / 2), [
                when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)]) if chars else [],
                *_bridge_gone(V.obj_i),
            ]),
        ]),
    ])])

    # Obj_MGZHeadTrigger: once the player is in the arrow window ($C0 before the face, y in [-$80, $40)) the eyes take
    # aim (anim 1), the arrow leaves 56 ticks in, and 24 ticks later the head is ready again; a set trigger is a
    # destroyed head, whose held cooldown keeps it out of the contacts & homing's targets
    in_window = all_(get('state').eq(0), V.obj_player_dx * get('flip') > 0, V.obj_player_dx * get('flip') < 192,
                     ~(V.obj_player_dy < -128), V.obj_player_dy < 64)
    head = on_kind('head-trigger', [when(_trigger().eq(1), [put('cooldown', 2)], else_=[
        when(in_window, [put('state', 1)]),
        when(get('state') > 0, [
            when(get('state').eq(1), [
                V.obj_effect_type.set(6), call('s3k_spawn_effect'),
                when(V.obj_projectile_slot > 0, [
                    put('timer', 80, V.obj_projectile_slot), put('subtype', 1, V.obj_projectile_slot),
                    put('frame', 3, V.obj_projectile_slot),
                ]),
            ]),
            when(get('state').eq(57), [V.obj_effect_type.set(2), call('s3k_spawn_effect'), broadcast('sfx_level_projectile')]),
            put('state', get('state') + 1), when(get('state') > 81, [put('state', 0)]),
        ]),
    ])])

    # Obj_MGZDashTrigger: a touching player spin-charging or boosting (the modern stand-ins for anim 9, the spin dash)
    # starts the wheel for 60 ticks; while it spins the trigger holds and a stander is flung at 7 px/tick away from
    # (x -+ $10, y + $10); it clears when the wheel stops
    fling = [
        V.obj_ax.set(mul(-1, V.obj_player_dx) + 16 * get('flip')), V.obj_ay.set(mul(-1, V.obj_player_dy) + 16),
        V.obj_distance.set(math('sqrt', V.obj_ax * V.obj_ax + V.obj_ay * V.obj_ay)),
        when(V.obj_distance < 1, [V.obj_distance.set(1)]),
        V.launch_preserve_vx.set(0), V.launch_vx.set(7 * (V.obj_ax / V.obj_distance)),
        V.launch_vy.set(7 * (V.obj_ay / V.obj_distance)), call('physics_launch'),
        when(~V.vx.eq(0), [V.facing.set(1 - 2 * (V.vx < 0))]), V.obj_standing.set(0), broadcast('sfx_small_bumpers'),
    ]
    dash = on_kind('dash-trigger', [
        when(near(30, 38) & ((V.spin_charge > 0) | V.boost_active), [
            # $32: the wheel turns +1, or -1 when sonic's facing & the trigger's flip agree
            put('timer', 60), put('vx', 1 - 2 * (V.facing < 0).eq(get('flip') < 0)),
        ]),
        when(get('timer') > 0, [
            put('timer', get('timer') - 1),
            when(get('timer').eq(0), [set_trigger(get('range'), 0), put('frame', 0)], else_=[
                set_trigger(get('range'), 1), pillars_away(c, get('range')),
                when(V.obj_standing.eq(V.obj_i), fling),
                # the wheel's sub-frame steps every 2 ticks (adaptation: one row draws the body & wheel frames 0-3, not the
                # alternating blur frame 4)
                when((V.stage_ticks % 2).eq(0), [put('frame', (get('frame') + get('vx')) % 4)]),
            ]),
        ]),
    ])

    # Obj_MGZTriggerPlatform: a slab moves 2 px a tick (-2 X-flipped) for each tick its trigger is set and leaves for good
    # after 64; a pillar latches on the set trigger and moves 1 or 2 px a tick down (up X-flipped) for 64 ticks; both
    # hold the shake while moving & end it when done, and the row tick's dx & dy carry their riders
    slab = [
        when(_trigger().eq(1), [
            put('x', get('x') + 2 * get('flip')), V.s3k_shake_hold.set(1), put('timer', get('timer') + 1),
            when(~(get('timer') < 64), [
                *_leave(V.obj_i),
                when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)]) if chars else [],
                *end_shake,
            ]),
        ]),
    ]
    pillar = [
        # loc_345E0: a pillar loading w/ its trigger still set starts at the end of its move, done ($32 = -1); one that
        # went home or stayed out of reach while the trigger was set waits for this check as state 4
        when(get('state').eq(4), [when(_trigger().eq(1), [
            put('y', get('y') - 64 * floor(get('subtype') / 16) * get('flip')), put('state', 2),
        ], else_=[put('state', 0)])]),
        when(get('state').eq(0) & _trigger().eq(1), [put('state', 1)]),
        when(get('state').eq(1), [
            put('y', get('y') - floor(get('subtype') / 16) * get('flip')), V.s3k_shake_hold.set(1),
            put('timer', get('timer') + 1),
            when(~(get('timer') < 64), [put('state', 2), *end_shake]),
        ]),
    ]
    trigger_platform = on_kind('trigger-platform', [when(get('subtype') < 16, slab, else_=pillar)])
    return [collapse, head, dash, trigger_platform]


# a wall breaks on side contact before the solid push, so the breaker keeps his speed: subtype 0 for the wall breaker,
# frame 2 (loc_2172E, a top rider's ram, broken in machinery.py's rider solids) for modern abilities but not the roll;
# a stomp landing on a $2x floor breaks it before the landing
def _platform_contact_head(c):
    live = c['live']
    row = V.obj_platform_row

    def at(name):
        return get(name, row)

    breaker = zone_kinds['breakable-wall']['breaker']
    breaks = (at('range').eq(1) & breaker()) | (at('range').eq(2) & breaker(roll=False))
    wall_hit = all_(at('active') > 0, at('range') > 0,
                    abs_(V.player_x - at('x')) < at('width') + V.collision_radius + 1,
                    abs_(V.player_y - (V.obj_platform_top - at('top'))) < at('top') + V.collision_radius,
                    breaks)
    stomped = all_(at('frame').eq(6), at('state').eq(0), V.stomp_active, over_top(at('x'), at('width') + 8),
                   V.previous_y - V.collision_radius > V.obj_platform_top - 4,
                   V.player_y - V.collision_radius < V.obj_platform_top + 3)
    return [
        when(c['rowIs']('breakable-wall', index=row), [when(wall_hit, break_wall(c, row))])
        if live('breakable-wall') else [],
        when(c['rowIs']('bridge', index=row), [when(stomped, break_floor(c, row))]) if live('bridge') else [],
    ]


# player 1's position in obj_ax & obj_ay, whichever pass runs: the sidekick's pass holds his in the swap's record
# (engine/player/characters.py s3k_p2_enter)
def player_1_position():
    return [
        V.obj_ax.set(V.player_x), V.obj_ay.set(V.player_y),
        when(V.s3k_p2_pass, [V.obj_ax.set(V.s3k_p1_player_x), V.obj_ay.set(V.s3k_p1_player_y)]),
    ]


# the head's hit: a boss touch (collision_property 3) for any attack, Touch_Enemy's boss path turning sonic's speeds
# over (boss_rebound, w/ sfx_boss_hit), then a 60-tick re-arm w/o collision; hits 1 & 2 spark, the third explodes &
# sets the trigger for good; touching it otherwise hurts (a destroyed head's cooldown never runs out)
def _enemy_contact(c):
    # the third hit may land in the sidekick's pass, where the pillars' reach is still sonic's
    away = [pillars_away(c, get('range'))]
    if characters_live(c['view']):
        away = [*player_1_position(), pillars_away(c, get('range'), at=('obj_ax', 'obj_ay'))]
    hit = [
        *boss_rebound(), put('cooldown', 60), put('timer', get('timer') + 1),
        when(get('timer') < 3, [V.obj_effect_type.set(6), call('s3k_spawn_effect')], else_=[
            V.obj_effect_type.set(4), call('s3k_spawn_effect'), set_trigger(get('range'), 1), *away, V.target_valid.set(0),
        ]),
    ]
    return c['onKind']('head-trigger', [
        when(get('cooldown').eq(0) & (near(16, 24) | V.hit_request.eq(V.obj_i)), [
            when(c['attacking'](), hit, else_=damage()),
        ]),
    ])


# the arrow (loc_337C2): 16 px ahead of the face & 32 below it, -4 px/tick (+4 X-flipped) w/o gravity; the sparkle
# is anim 2; its head sets up an eye overlay (subtype 1) after the call
def _spawn_effect_tail(c=None):
    # the slot's reporter is built fresh at each use, as the js writes it
    def at(name, value):
        return put(name, value, V.obj_projectile_slot)

    return [
        when(V.obj_effect_type.eq(2), [
            at('timer', 600), at('frame', 0), at('subtype', 0), at('flip', get('flip')),
            at('x', get('x') + 16 * get('flip')), at('y', get('y') - 32), at('vx', -4 * get('flip')),
        ]),
        when(V.obj_effect_type.eq(6), [
            at('timer', 12), at('frame', 5), at('subtype', 0), at('flip', get('flip')), at('origin_x', get('x')),
        ]),
    ]


# the arrow leaves once off the view; the eyes step Ani_MGZHeadTrigger by 8 ticks; the sparkle blinks, drawn
# off the view on its empty frame
def _projectile_tail(c):
    return [
        when(get('state').eq(2), [when(abs_(get('x') - V.camera_x) > c['view']['halfWidth'] + 32, [put('timer', 0)])]),
        when(get('state').eq(6), [when(get('subtype').eq(1), [
            put('frame', L.mgz_gate_eyes[floor((80 - get('timer')) / 8) + 1]),
        ], else_=[
            put('x', get('origin_x') + 100000 * (floor(get('timer') / 2) % 2)),
        ])]),
    ]


# the arrow hurts through its (8, 4) box beside sonic's
def _damage_kinds(c):
    if not c['live']('head-trigger'):
        return []
    return [and_(c['is']('projectile'), get('state').eq(2) & near(16, 20))]


def _after_window(c):
    if not characters_live(c['view']):
        return []
    row = P2.obj_standing
    gone_wall = c['rowIs']('breakable-wall', index=row) & get('active', row).eq(0)
    gone_bridge = c['rowIs']('bridge', index=row) & get('state', row).eq(3)
    return [when((row > 0) & (gone_wall | gone_bridge), [P2.obj_standing.set(0), P2.grounded.set(0)])]


# the marble garden object descriptor's gates & triggers family: declares mgz_triggers (dash & head triggers write it,
# tunnelbot item 9, trigger platforms read it); walls, bridges & top-rider floors break into the mgz-piece pool via
# kinds/platforms.py's spawn_piece. rows are frozen w/o children; effect states 2 & 6 are in objects.py's draw policy
gates = {
    'kinds': {13: 'breakable-wall', 15: 'bridge', 85: 'head-trigger', 87: 'trigger-platform', 89: 'dash-trigger'},
    # SolidObjectFull walls & trigger platforms; SolidObjectTop bridges; sub_1DD0E's sloped box for the dash trigger,
    # byte_25F0E's top flat 16 px up on its wheel side & curving down to 10 px below its centre on the far side
    'solidKinds': ['breakable-wall', 'trigger-platform'], 'platformKinds': ['bridge'],
    'faceSlopes': {'dash-trigger': read_table('zones/marble-garden/assets/tables/objects-gates.json', 'dash_trigger_slope', list, 28)},
    # the head triggers are homing targets
    'targetKinds': ['head-trigger'],
    # the kinds machineryMotion moves (objects.py gates the zone's machinery motion on them)
    'motionKinds': ['bridge', 'head-trigger', 'dash-trigger', 'trigger-platform'],
    # a slab (high nibble 0) moves 128 px & leaves for good
    'travel': {'trigger-platform': 128},
    'initRow': _init_row,
    'retained': _retained,
    'declarationsAfterSprings': _declarations_after_springs,
    'resetTail': _reset_tail,
    'homeResets': _home_resets,
    'machineryMotion': _machinery_motion,
    'afterWindow': _after_window,
    'platformContactHead': _platform_contact_head,
    'enemyContact': _enemy_contact,
    'spawnEffectTail': _spawn_effect_tail,
    'projectileTail': _projectile_tail,
    'damageKinds': _damage_kinds,
}
