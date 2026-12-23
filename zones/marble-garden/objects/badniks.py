# zones/marble-garden/objects/badniks.py
# the badniks family: bubbles, spiker & its shooters, mantis & its claw, and the scripted tunnelbot

from engine.core.tables import read_frames, read_table
from engine.player import assist
from engine.core.acts import for_act
from engine.core.animate import flicker, signed_swing
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, when
from engine.player.characters import characters_live
from engine.objects.rows import abs_, all_, damage, get, hit_request, put, touch
from engine.player.physics import boss_rebound
from zones.marble_garden.bosses.miniboss import swing_setup, swing_tick
from zones.marble_garden.bosses.drill import drill_ceiling, drill_frame, drill_touch, shake_step, spin
from zones.marble_garden.objects.gates import pillars_away, set_trigger
from zones.marble_garden.objects.platforms import unblended


def _defeat():
    return [call('s3k_object_defeat')]


# js's [items].flat(): a list's entries join, anything else is one entry
def _flat(items):
    flat = []
    for entry in items:
        if isinstance(entry, (list, tuple)):
            flat.extend(entry)
        else:
            flat.append(entry)
    return flat


# Animate_RawMultiDelay scripts: byte_56239 (patrol) & byte_5622A (dip)
BUBBLES_PATROL = [*read_frames('zones/marble-garden/assets/tables/objects-badniks.json', 'BUBBLES_PATROL_FRAMES', 12), 0xfc]
BUBBLES_DIP = [*read_frames('zones/marble-garden/assets/tables/objects-badniks.json', 'BUBBLES_DIP_FRAMES', 14), 0xf4]


# the spiker cap's & shooter's steps (tick, frame), and the mantis's rise & landing (tick, frame, y step up)
CAP_BOUNCE = read_table('zones/marble-garden/assets/tables/objects-badniks.json', 'CAP_BOUNCE', list, 3)
SHOOTER_STEPS = read_table('zones/marble-garden/assets/tables/objects-badniks.json', 'SHOOTER_STEPS', list, 3)
MANTIS_RISE = read_table('zones/marble-garden/assets/tables/objects-badniks.json', 'MANTIS_RISE', list, 2)
MANTIS_LAND = read_table('zones/marble-garden/assets/tables/objects-badniks.json', 'MANTIS_LAND', list, 3)


# one bubbles badnik's native walk, a tick at a time; speeds are 8.8 integers, so it is exact
class _BubblesWalk:
    def __init__(self):
        self.dipping, self.script, self.af, self.timer, self.frame = False, BUBBLES_PATROL, 0, 0, 0
        self.yv, self.down, self.xv, self.x, self.y, self.flip = 0x100, 0, -0x80, 0, 0, 1

    # Animate_RawMultiDelay: $FC restarts the script, $F4 ends the dip back in the patrol
    def animate(self):
        self.timer -= 1
        if self.timer >= 0:
            return
        self.af += 2
        d = self.script[self.af]
        if d == 0xfc:
            self.frame, self.timer, self.af = self.script[0], self.script[1], 0
        elif d == 0xf4:
            self.timer, self.dipping, self.script, self.af = 0, False, BUBBLES_PATROL, 0
        else:
            self.frame, self.timer = d, self.script[self.af + 1]

    # Swing_UpAndDown; true on the tick it reverses
    def swing(self):
        self.yv, self.down, turned = signed_swing(self.yv, self.down, 0x100, 2)
        return turned

    # one tick: the patrol hands over to the dip where the bob's speed reaches 0 going down; the dip turns x & the flip
    # at each swing reversal
    def step(self):
        patrolling = not self.dipping
        self.animate()
        if patrolling:
            before = self.yv
            self.swing()
            if self.yv == 0 and before >= 0:
                self.dipping, self.script, self.af, self.timer = True, BUBBLES_DIP, 0, 0
        elif self.swing():
            self.xv, self.flip = -self.xv, -self.flip
        self.x += self.xv
        self.y += self.yv
        return {'frame': self.frame, 'flip': self.flip, 'x': self.x / 256, 'y': self.y / 256}


# Obj_BubblesBadnik from creation: its patrol & dip scripts, Swing_UpAndDown at 1 px max w/ 2/256 acceleration, the dip
# starting where the bob's speed reaches 0 going down, and x_vel -$80 turning (w/ the flip) at each swing reversal
# * the motion repeats every 1,020 ticks from tick 128 on w/o drift, so one period read by stage_ticks replays it
def _bubbles_period():
    walk = _BubblesWalk()
    ticks = [walk.step() for _ in range(2040)]
    period = ticks[1020:]
    for i in range(128, 1020):
        for name in ['frame', 'flip', 'x', 'y']:
            if ticks[i][name] != ticks[i + 1020][name]:
                raise ValueError('Bubbles no longer repeats every 1,020 ticks')
    # a tick's frame plus 5 while the flip is turned, its x walk (unflipped placement) & its y-down bob
    return {
        'code': [tick['frame'] + (5 if tick['flip'] < 0 else 0) for tick in period],
        'dx': [tick['x'] for tick in period],
        'dy': [tick['y'] for tick in period],
    }


BUBBLES_LISTS = _bubbles_period()


def _bubbles_tick():
    return V.stage_ticks % 1020 + 1


def _bubbles_code(index):
    return L.mgz_bubbles_code[index]


# the non-enemy kinds w/ enemy motion; one lookup on them skips their tests for every other non-enemy near row
ACTOR_KINDS = ['spiker-launcher', 'mantis-claw', 'tunnelbot']


def _init_row(row, o=None, act=None, **_):
    kind = row['kind']
    if kind == 'tunnelbot':
        row.update(width=40, top=16)
    if kind == 'spiker':
        row.update(width=16, top=8)
    if kind == 'mantis':
        row.update(width=12, top=12)
    if kind == 'bubbles':
        row.update(width=8, top=16)


# frozen: the spiker's left & right shooters and the mantis claw, at their parent; neither child is an enemy, and
# the left shooter is the X-flipped one (loc_56A58) since the shooter art points right
def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)
    if row['kind'] == 'spiker':
        rows += [{**row, 'kind': 'spiker-launcher', 'parent': parent, 'subtype': side, 'frame': 3, 'flip': 1 if side else -1,
                  'enemy': 0} for side in range(2)]
    if row['kind'] == 'mantis':
        rows.append({**row, 'kind': 'mantis-claw', 'parent': parent, 'subtype': 0, 'frame': 5, 'enemy': 0})


def _retained(row, rows=None):
    return row['kind'] == 'tunnelbot'


def _declarations_after_springs(c):
    bubbles = [list_('mgz_bubbles_' + name, items) for name, items in BUBBLES_LISTS.items()] if c['live']('bubbles') else []
    return [*bubbles, c['kindList']('mgz_actor_kinds', ACTOR_KINDS)]


# Obj_Tunnelbot: bob (boss.py's swing pair, Swing_Setup1 & Swing_UpAndDown) until the player is within $60, spin up,
# drill up 1 px a tick to the ceiling, shake 192 ticks w/ rocks, then set trigger 8 & go; a hit's 32-tick cooldown
# blinks it (it has no flash art, so it draws the miniboss's)
def _tunnelbot_motion(c):
    nearby = abs_(V.obj_player_dx) < 96
    if characters_live(c['view']):
        sidekick = V.s3k_sidekick.eq(assist.CPU) | V.s3k_sidekick.eq(assist.CARRY)
        nearby = nearby | (sidekick & (abs_(V.s3k_p2_player_x - get('x')) < 96))
    return c['onKind']('tunnelbot', [
        put('visible', 1 - ((get('cooldown') > 0) & flicker(c['view'], get('cooldown')).eq(0))),
        when(get('state').eq(0), [
            when(get('timer').eq(0), [swing_setup(), put('timer', 1)]), swing_tick(),
            when(nearby, [put('state', 1), put('timer', 0)]),
        ]),
        when(get('state').eq(1), [
            swing_tick(), put('timer', get('timer') + 1), put('frame', L.mgz_drill_spin[get('timer') + 1]),
            when(~(get('timer') < spin['end']), [put('state', 2), put('timer', 0)]),
        ]),
        when(get('state').eq(2), [drill_frame(), put('y', get('y') + 1), drill_ceiling(), when(V.mgz_ceiling, [
            put('state', 3), put('timer', 192),
        ])]),
        when(get('state').eq(3), [
            drill_frame(), shake_step(c), put('timer', get('timer') - 1),
            when(get('timer') < 1, [set_trigger(9, 1), pillars_away(c, 9), put('state', 4), put('active', 0)]),
        ]),
    ])


# the spiker cap's spring (byte_56C08's launch frame): physics_spring_launch at y_vel $600
def _cap_launch():
    return [V.launch_spring_horizontal.set(0), V.launch_preserve_vx.set(1), V.launch_vx.set(0), V.launch_vy.set(6),
            call('physics_spring_launch')]


def _enemy_motion(c):
    on_kind, live = c['onKind'], c['live']
    chars = characters_live(c['view'])

    def parent(name):
        return get(name, get('parent'))

    # the bob, walk, flip & frame from the period by stage_ticks; sfx_ChainTick once a dip, as it opens (loc_561D2's
    # anim_frame 4: frame 0 -> 1, not the 2 -> 1 on the way back)
    bubbles = on_kind('bubbles', [
        V.obj_phase.set(_bubbles_code(_bubbles_tick())),
        put('x', get('home_x') + get('home_flip') * L.mgz_bubbles_dx[_bubbles_tick()]),
        put('y', get('home_y') - L.mgz_bubbles_dy[_bubbles_tick()]),
        put('frame', V.obj_phase % 5), put('flip', get('home_flip') * (1 - 2 * (V.obj_phase > 4))),
        # no homing target w/ its spikes out
        put('is_target', add(0, ~get('frame').eq(4))),
        when(get('frame').eq(1) & (_bubbles_code((V.stage_ticks + 1019) % 1020 + 1) % 5).eq(0), [broadcast('sfx_chain_tick')]),
    ]) if live('bubbles') else []
    # Obj_Spiker: rise 8 px while the player is within $40, sink when he leaves; the cap's bounce (vx counts
    # byte_56C08's ticks) pauses that; vy counts the cap's 17 disabled ticks
    spiker = on_kind('spiker', [
        when(get('vy') > 0, [put('vy', get('vy') - 1)]),
        when(get('vx') > 0, [
            when(get('vx').eq(CAP_BOUNCE[0][0]), [put('frame', CAP_BOUNCE[0][1])]),
            # a characters build's sidekick took his launch at the touch (cooldown 4, which the row walk counts down
            # past this tick), so sonic's pass skips it
            when(get('vx').eq(CAP_BOUNCE[1][0]), [
                put('frame', CAP_BOUNCE[1][1]), when(get('cooldown').eq(0), _cap_launch()) if chars else _cap_launch(),
            ]),
            when(get('vx').eq(CAP_BOUNCE[2][0]), [put('frame', CAP_BOUNCE[2][1])]),
            put('vx', get('vx') + 1), when(get('vx') > 9, [put('vx', 0)]),
        ], else_=[
            when(get('state').eq(0), [when(abs_(V.obj_player_dx) < 64, [put('state', 1), put('timer', 8)])]),
            when(get('state').eq(2), [when(~(abs_(V.obj_player_dx) < 64), [put('state', 3), put('timer', 8)])]),
            when((get('state') % 2).eq(1), [
                put('y', get('y') + (2 - get('state'))), put('timer', get('timer') - 1),
                when(get('timer') < 1, [put('state', (get('state') + 1) % 4)]),
            ]),
        ]),
    ]) if live('spiker') else []
    # loc_56A3A: a shooter rides at (-+$10, +$C) & fires while its spiker is raised and the player is within $40 on its
    # side, on byte_56C11's steps (the tick each starts & its frame)
    on_its_side = (get('subtype').eq(0) & ~(V.player_x > get('x'))) | (get('subtype').eq(1) & (V.player_x > get('x')))
    launcher = on_kind('spiker-launcher', [
        when(parent('active').eq(1), [
            put('x', parent('x') + 16 * (2 * get('subtype') - 1)), put('y', parent('y') - 12),
            when(get('state').eq(0), [
                when(all_(parent('state').eq(2), abs_(get('x') - V.player_x) < 64, on_its_side), [
                    put('state', 1), put('timer', 0),
                ]),
            ], else_=[
                put('timer', get('timer') + 1),
                when(get('timer').eq(SHOOTER_STEPS[0][0]), [put('frame', SHOOTER_STEPS[0][1]), call('s3k_spawn_projectile')]),
                when(get('timer').eq(SHOOTER_STEPS[1][0]), [put('frame', SHOOTER_STEPS[1][1])]),
                when(~(get('timer') < SHOOTER_STEPS[2][0]), [put('state', 0)]),
            ]),
        ], else_=[put('active', 0)]),
    ]) if live('spiker-launcher') else []
    # a mantis pose's frame comes w/ its own y step (the frames' origins differ), so the row draws unblended that tick,
    # & so does its claw (the next row), which takes the same step
    def pose(frame, dy):
        return [put('frame', frame), put('y', get('y') + dy), *unblended(c), *unblended(c, V.obj_i + 1)]

    # Obj_Mantis: face the player; within $40 pop up (byte_56D62 w/ word_56CA0's y steps), jump at 6 under $38 gravity,
    # land on the floor $29 below its centre (byte_56D69 w/ word_56CFE's), hold & watch again
    # adaptation: the floor is the hop's own start (the mantis jumps straight up), so the landing needs no probe
    mantis = on_kind('mantis', [
        when(get('state').eq(0), [
            put('flip', 1 - 2 * (V.obj_player_dx < 0)), put('frame', 0),
            when(abs_(V.obj_player_dx) < 64, [put('state', 1), put('timer', 0)]),
        ]),
        when(get('state').eq(1), [
            put('timer', get('timer') + 1),
            *(when(get('timer').eq(tick), pose(frame, dy)) for tick, frame, dy in MANTIS_RISE),
            when(get('timer').eq(5), [put('state', 2), put('vy', 6)]),
        ]),
        when(get('state').eq(2), [
            put('y', get('y') + get('vy')), put('vy', get('vy') - 0x38 / 256),
            when(~(get('vy') > 0) & ~(get('y') > get('home_y') + 24), [
                put('y', get('home_y') + 24), put('vy', 0), put('state', 3), put('timer', 0),
            ]),
        ]),
        when(get('state').eq(3), [
            put('timer', get('timer') + 1),
            *(when(get('timer').eq(tick), pose(frame, dy)) for tick, frame, dy in MANTIS_LAND),
            when(~(get('timer') < 39), [put('state', 0)]),
        ]),
    ]) if live('mantis') else []
    # loc_56D0E: the claw at (-9, -$B) on the mantis's facing side, frame 5 while it rises, else 4
    claw = on_kind('mantis-claw', [
        when(parent('active').eq(1), [
            put('x', parent('x') - 9 * parent('flip')), put('y', parent('y') + 11), put('flip', parent('flip')),
            put('frame', 4 + (parent('vy') > 0)),
        ], else_=[put('active', 0)]),
    ]) if live('mantis-claw') else []
    tunnelbot = _tunnelbot_motion(c) if live('tunnelbot') else []
    # * the enemy column splits the kinds' tests, so a ring or platform row pays half of them
    actors = _flat([launcher, claw, tunnelbot])
    actor_motion = [when(c['inKinds']('mgz_actor_kinds'), actors)] if actors else []
    return when(get('enemy').eq(1), _flat([bubbles, spiker, mantis]), else_=actor_motion)


def _enemy_contact(c):
    on_kind, live, attacking = c['onKind'], c['live'], c['attacking']
    # the sidekick's pass (s3k_p2_pass) springs him at once & marks the row, as the bounce's launch runs in sonic's
    # motion pass (adaptation: tails leaves the cap 2 ticks early); detail: zones/marble-garden/docs/NOTES.md#spiker
    sidekick_cap = [when(V.s3k_p2_pass.eq(1), [put('cooldown', 4), *_cap_launch()])] if characters_live(c['view']) else []
    # $86 hurts while the spikes are out (frame 4, (16, 16)); otherwise $12, an enemy (8, $10)
    bubbles = on_kind('bubbles', [
        when(get('frame').eq(4), [when(touch(16, 16) | hit_request(), [damage(), V.hit_request.set(0)])], else_=[
            when(touch(8, 16) | hit_request(), [when(attacking(), _defeat(), else_=damage())]),
        ]),
    ]) if live('bubbles') else []
    # the body ($A, (16, 8)) precedes its cap in the touch list, so a roll from the side breaks it; the cap ($CA at
    # (0, -$C)) springs anyone else: y_vel 0, y +6, airborne, sfx_Spring, the bounce & 17 ticks off; nothing touches
    # the body during the bounce
    on_cap = get('vy').eq(0) & all_(abs_(V.obj_player_dx) < 16 + 8, abs_(V.obj_player_dy + 12) < 8 + 11)
    spiker = on_kind('spiker', [when(get('vx').eq(0), [
        when((touch(16, 8) | hit_request()) & attacking(), _defeat(), else_=[
            when(on_cap, [
                V.vy.set(0), V.player_y.set(V.player_y - 6), V.grounded.set(0), V.obj_standing.set(0),
                V.homing_active.set(0), V.target_valid.set(0), broadcast('sfx_spring'),
                put('vx', 1), put('vy', 17), put('frame', 1), *sidekick_cap,
            ], else_=[when(touch(16, 8), damage())]),
        ]),
    ])]) if live('spiker') else []
    mantis = on_kind('mantis', [
        when(touch(12, 12) | hit_request(), [when(attacking(), _defeat(), else_=damage())]),
    ]) if live('mantis') else []
    # collision_property $FE: an attacking touch is a boss hit (sub_5682E: 32-tick cooldown, sfx_BossHit, the player's
    # speeds negated) that never runs out; any other body touch hurts, and so do the drills
    tunnelbot = on_kind('tunnelbot', [
        when(get('cooldown').eq(0) & touch(40, 16), [when(attacking(), [put('cooldown', 32), boss_rebound()], else_=damage())]),
        when(drill_touch(1) & ~get('cooldown').eq(32), damage()),
    ]) if live('tunnelbot') else []
    return when(get('enemy').eq(1), _flat([bubbles, spiker, mantis]), else_=_flat([tunnelbot]))


# the spiker's shot (ChildObjDat_56BF0): effect state 1 at (4, 0) from its shooter, (+-2, 2 up)
def _spawn_projectile(c):
    if not c['live']('spiker-launcher'):
        return []

    # the slot's reporter is built fresh at each use, as the js writes it
    def at(name, value):
        return put(name, value, V.obj_projectile_slot)

    return c['onKind']('spiker-launcher', [
        at('state', 1), at('x', get('x') + 4 * get('flip')), at('y', get('y')),
        at('vx', 2 * get('flip')), at('vy', 2), at('frame', 5), at('flip', get('flip')),
    ])


# MoveSlowFall_AnimateRaw: light gravity & byte_56C1A's loop
def _projectile_head(c):
    if not c['live']('spiker-launcher'):
        return []
    return when(get('state').eq(1), [put('vy', get('vy') - .125), put('frame', 5 + floor(V.stage_ticks / 2) % 2)])


# a respawn sends a tunnelbot still at work back to its bob at home; one that finished stays gone
def _respawn_head(c):
    rows = c['z']['tunnelbotRows']
    if not (c['has'](1) and rows):
        return []

    def home(n):
        return when(get('active', n).eq(1), [
            put('x', get('home_x', n), n), put('y', get('home_y', n), n),
            *(put(name, 0, n) for name in ['state', 'timer', 'cooldown', 'frame', 'vy', 'range']), put('visible', 1, n),
        ])

    return for_act(c['acts'], 1, [home(n) for n in rows])


# the marble garden object descriptor's badniks family (the miniboss & drill body's shared steps are boss.py's); frozen
# rows, a spiker followed by its side shooters (subtype 0 left, 1 right) & a mantis by its claw. the unkillable
# tunnelbot is retained, not an enemy, & sets trigger 8 (mgz_triggers item 9); the spiker's shot is effect state 1
badniks = {
    'kinds': {155: 'bubbles', 156: 'spiker', 157: 'mantis', 158: 'tunnelbot'},
    'enemies': ['bubbles', 'spiker', 'mantis'],
    'initRow': _init_row,
    'childRows': _child_rows,
    'retained': _retained,
    'declarationsAfterSprings': _declarations_after_springs,
    'enemyMotion': _enemy_motion,
    'enemyContact': _enemy_contact,
    'spawnProjectile': _spawn_projectile,
    'projectileHead': _projectile_head,
    'respawnHead': _respawn_head,
}
