# zones/marble-garden/bosses/end_boss.py
# the act 2 drill (the three quake robotniks & Obj_MGZEndBoss), its floor collapse, tails' carry & the flying capsule

from engine.core.tables import read_table
from engine.player import assist
from engine.core.acts import act_names, for_act
from engine.core.animate import cx, cy, flicker, jitter, row, swing, swing_setup
from engine.core.blocks import V, add, broadcast, call, floor, held, list_, procedure, repeat, replace, scalar, when
from engine.player.characters import CHAR, MODE, characters_live
from engine.game import act_bounds, bound_left, bound_right, level_bound
from engine.objects.rows import abs_, all_, any_, damage, get, item, near, put
from engine.objects.runtime import hold_pose
from engine.objects.terrain import FLOOR, SIDE, object_tile_point
from engine.player.physics import boss_hit, carried_tick
from engine.player.tails_carry import grab_box, hang, jump_off, touching
from zones.marble_garden.bosses.miniboss import routine_table
from zones.marble_garden.objects.platforms import PieceFlight, spawn_piece


# a list's item at a 0-based index block
def _at(id, k):
    return item(id, add(k, 1))


# a point the source places at native screen x or y n, as an offset from this view's camera centre (y up)
def _scr_x(n):
    return n - 0xa0


def _scr_y(n):
    return 0x70 - n


# the drill's parts by angle index (angle/2: left, down-left, down, down-right, right, up-right, up, left): the arm's
# frame & offset from the body (byte_4AEBC, byte_4AEF6), the drill's offset from the arm & still frame (byte_4AF06,
# byte_4AECC), and its three spin frames (off_4AF86); offsets are native (+y down) & mirror w/ the body
ARM_FRAME = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ARM_FRAME', list, 8)
ARM_DX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ARM_DX', list, 8)
ARM_DY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ARM_DY', list, 8)
TIP_DX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'TIP_DX', list, 8)
TIP_DY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'TIP_DY', list, 8)
TIP_FRAME = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'TIP_FRAME', list, 8)
SPIN_FRAMES = [frame for frames in read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'SPIN_FRAMES', list, 8) for frame in frames]


# Animate_RawMultiDelay's spin-up shows the three frames ever shorter, then loops; the spin-down
# (off_4B034) runs the other way and ends on the still frame
def _ramp(delays):
    return [frame for delay in delays for frame in (0, 1, 2) for _ in range(delay)]


SPIN_UP = _ramp(read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'SPIN_UP_DELAYS', list, 5))
SPIN_DOWN = _ramp(read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'SPIN_DOWN_DELAYS', list, 5))
# the rockets by pose ($3A/2, byte_4AF44; the second sits $14 further back) and their flames (byte_4AF58)
ROCKET_DX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ROCKET_DX', list, 5)
ROCKET_DY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ROCKET_DY', list, 5)
ROCKET_FRAME = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ROCKET_FRAME', list, 5)
FLAME_DX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'FLAME_DX', list, 5)
FLAME_DY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'FLAME_DY', list, 5)
FLAME_FRAME = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'FLAME_FRAME', list, 5)
# loc_4AC36's ten rocks (word_4B078, RawAni_4B06E) as the mgz-piece debris group's frames 108-111, native velocities
# (+y down)
DEBRIS_VX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'DEBRIS_VX', list, 10)
DEBRIS_VY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'DEBRIS_VY', list, 10)
DEBRIS_FRAME = [108 + f for f in read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'DEBRIS_FRAME', list, 10)]
# the quake sites (MGZ2_QuakeEvent's robotnik spawns): native x & y, and the facing
SITES = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'SITES', dict, 3)
# ChildObjDat_4B436: the beaten body's three pieces, their native offsets, Obj_VelocityIndex speeds
# & frames
PIECES = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'PIECES', list, 3)
# the zoom pass (sub_4B2C6): byte_4B302 picks one of three patterns per pass (its offsets / 4 here), word_4B2F2 gives its
# native y speed & pull, and the x speed eases from -4 toward -1 at the pattern's own rate; loc_4B324 brings the body
# back per pattern (word_4B368's speed, word_4B378's angle, byte_4B380's pose); the offsets divide by 4 exactly
ZOOM_ORDER = [p // 4 for p in read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ZOOM_ORDER', list, 8)]
ZOOM_W = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ZOOM_W', list, 3)
ZOOM_WA = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ZOOM_WA', list, 3)
ZOOM_AX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ZOOM_AX', list, 3)
ENTRY_MARGIN = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ENTRY_MARGIN', list, 3)
ENTRY_VX = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ENTRY_VX', list, 3)
ENTRY_VY = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ENTRY_VY', list, 3)
ENTRY_ANGLE = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ENTRY_ANGLE', list, 3)
ENTRY_POSE = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'ENTRY_POSE', list, 3)
SPAWN_AT = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'SPAWN_AT', tuple, 2)
RETURN_AT = read_table('zones/marble-garden/assets/tables/bosses-end_boss.json', 'RETURN_AT', tuple, 2)
# Tails_CPU $1A-$1E's double_jump_property, (8*60)/2: Tails_Move_FlySwim counts it down every other frame
FLIGHT_TIMER = (8 * 60) // 2


# player 1 is tails (a turbowarp build's tails alone)
def _tails_p1():
    return V.s3k_char.eq(CHAR['tails'])


# the act 2 drill family (objects.py concatenates the families per field) on objects.py's act 2 tail rows: one drill
# group serves every drill appearance, as the quake robotniks & the end boss never coexist. the falling columns, the
# button & the turned-over capsule draw on the boss fx story sprite, since the object pass can't (768 px, upside down)
boss2 = {
    'solidKinds': ['collapse-solid', 'egg-capsule'],
    'resetTail': lambda c: call('mgz_boss2_reset') if c['has'](2) else [],
    'respawnTail': lambda c: for_act(c['acts'], 2, [call('mgz_boss2_respawn')]),
    # the drill, the collapse & the capsule move once a tick by row number, before the standing carry reads their deltas
    'afterWindow': lambda c: for_act(c['acts'], 2, [
        call('mgz_boss2_motion'), call('mgz_drill_motion'), call('mgz_collapse_tick'),
    ]),
    'afterContactsP2': lambda c: for_act(c['acts'], 2, [call('mgz_boss2_touch_body')]),
    'afterContacts': lambda c: for_act(c['acts'], 2, [call('mgz_boss2_contacts')]),
    # tails carries sonic as a boss hold; the zone polish catalog's carried pose hangs him from tails' row, while the
    # anchor hold under the view keeps his own pose
    'poses': lambda c: for_act(c['acts'], 2, [when(
        V.obj_boss_controlled & V.mgz_tails_carry,
        hold_pose('carried', c['z']['tailsRow'], get('flip', c['z']['tailsRow']), V.player_x, V.player_y),
    )]),
}

# the drill group's scalars
BOSS2_SCALARS = [
    # the drill group: which drill is out (0 none, 1 a quake robotnik, 2 the end boss), its routine & timer, the body's
    # pose, the drill's animation, the bob, zoom passes, the ship's escape & the arena's spawn request
    # detail: zones/marble-garden/docs/NOTES.md#mgz_boss2_kind
    'mgz_boss2_kind', 'mgz_boss2_routine', 'mgz_boss2_step', 'mgz_boss2_timer', 'mgz_boss2_angle', 'mgz_boss2_pose',
    'mgz_boss2_spin',
    'mgz_boss2_tip_mode', 'mgz_boss2_tip_t',
    'mgz_boss2_swings', 'mgz_boss2_invuln', 'mgz_boss2_rocks', 'mgz_boss2_attacks', 'mgz_boss2_entry', 'mgz_boss2_ship',
    'mgz_boss2_ship_t', 'mgz_boss2_spawn',
    # MGZ2_Resize's arena (0 open, 1 y & right edge locked, 2 boss loaded) and the kill line the collapse lifted
    'mgz_boss2_arena', 'mgz_boss2_kill_y', 'mgz_boss2_kill_lifted',
    # the collapse (0 idle, 1 timed shake, 2 falling, 3 fallen w/ the background flying), its tick counter, the columns
    # already down, and MGZ2SE_MoveBG's speed
    'mgz_collapse', 'mgz_collapse_ticks', 'mgz_collapse_settled', 'mgz2_bg_fly_v',
    # tails (0 absent, 1 waiting, 2 rising w/ sonic, 3 carrying, 4 released) & his arrival timer, whether sonic hangs
    # from him, his flap ticks (0 gliding), the auto-flap counter, this tick's flap request & the regrab cooldown, and
    # the dive back to an off-screen sonic (_unkFAAC) w/ its x & y pulls (Camera_stored_max_X_pos & _min_X_pos)
    'mgz_tails', 'mgz_tails_timer', 'mgz_tails_carry', 'mgz_tails_flap', 'mgz_tails_flap_timer', 'mgz_tails_want',
    'mgz_tails_cooldown', 'mgz_tails_dive', 'mgz_tails_dive_ax', 'mgz_tails_dive_ay',
    # the flying capsule (0 none, 1 flying, 2 opened, 3 drifting off): its centre, frame, timer & sweep, and its button's y
    'mgz_capsule', 'mgz_capsule_x', 'mgz_capsule_y', 'mgz_capsule_frame', 'mgz_capsule_timer', 'mgz_capsule_dir',
    'mgz_button_y',
    # the zoom pass's scaled copy: on, its centre, x speed & ease, native y speed & pull, and its scale index
    'mgz_zoom', 'mgz_zoom_x', 'mgz_zoom_y', 'mgz_zoom_vx', 'mgz_zoom_ax', 'mgz_zoom_w', 'mgz_zoom_wa', 'mgz_zoom_scale',
    # the closing fade, armed by the capsule; the boss fx sprite steps it by clear_ticks once the clear panel shows
    'mgz_fade',
]
# the capsule's centre & button y and the zoom copy's centre, which the boss fx sprite draws from & a display-rate
# build blends; a reset zeroes them, so their next start is a snap for the blend, as a finished pass's far end is
BLEND_SCALARS = ['mgz_capsule_x', 'mgz_capsule_y', 'mgz_button_y', 'mgz_zoom_x', 'mgz_zoom_y']
# the scalars mgz_boss2_reset zeroes beside the drill & the collapse
RESET_SCALARS = [
    'mgz_drill_request', 'mgz_drill_done', 'mgz_boss2_arena', 'mgz_boss2_spawn', 'mgz_boss2_attacks', 'mgz_boss2_entry',
    'mgz_boss2_invuln', 'mgz_boss2_ship',
    'mgz_tails', 'mgz_tails_timer', 'mgz_tails_carry', 'mgz_tails_flap', 'mgz_tails_flap_timer', 'mgz_tails_want',
    'mgz_tails_cooldown', 'mgz_tails_dive',
    'mgz_capsule', 'mgz_capsule_timer', 'mgz_zoom', 'mgz_fade', *BLEND_SCALARS,
]


# the drill's routine & its Obj_Wait timer; the routines run as a table on the routine the tick began in (boss.py
# routine_table, mgz_boss2_step), so a timer of N lasts N+1 ticks, as in the source
def _routine(n):
    return V.mgz_boss2_step.eq(n)


def _routines(cases):
    return routine_table(V.mgz_boss2_step, V.mgz_boss2_routine, cases)


def _go(n, timer=None):
    return [V.mgz_boss2_routine.set(n), *([] if timer is None else [V.mgz_boss2_timer.set(timer)])]


def _tick():
    return V.mgz_boss2_timer.change(-1)


def _expired():
    return V.mgz_boss2_timer < 0


# MoveSprite2 on row accessor r (the bob is engine/core/animate.py swing)
def _move(r):
    return [r.p('x', r.g('x') + r.g('vx')), r.p('y', r.g('y') + r.g('vy'))]


def _show(rows, on=1):
    return [[put('active', on, n), put('visible', on, n)] for n in rows]


# the pool's boss explosion (effect state 5) at row n plus a pseudo-random offset within +-32, as hydrocity's
def _explode(n, seed):
    return [
        V.obj_i.set(n), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
        when(V.obj_projectile_slot > 0, jitter(row(n), seed)),
        broadcast('sfx_boss_explosion'),
    ]


# the drill group's lists: the parts' offsets & frames, the quake sites, the zoom pass & entry patterns, the collapse
def _declarations():
    return [
        *map(scalar, ['mgz_drill_request', 'mgz_drill_done', *BOSS2_SCALARS]),
        list_('mgz_drill_arm_frame', ARM_FRAME), list_('mgz_drill_arm_dx', ARM_DX), list_('mgz_drill_arm_dy', ARM_DY),
        list_('mgz_drill_tip_dx', TIP_DX), list_('mgz_drill_tip_dy', TIP_DY), list_('mgz_drill_tip_frame', TIP_FRAME),
        list_('mgz_drill_spin_frames', SPIN_FRAMES), list_('mgz_drill_spin_up', SPIN_UP),
        list_('mgz_drill_spin_down', SPIN_DOWN),
        list_('mgz_drill_rocket_dx', ROCKET_DX), list_('mgz_drill_rocket_dy', ROCKET_DY),
        list_('mgz_drill_rocket_frame', ROCKET_FRAME),
        list_('mgz_drill_flame_dx', FLAME_DX), list_('mgz_drill_flame_dy', FLAME_DY),
        list_('mgz_drill_flame_frame', FLAME_FRAME),
        list_('mgz_drill_site_x', SITES['x']), list_('mgz_drill_site_y', [-n for n in SITES['y']]),
        list_('mgz_drill_site_flip', SITES['flip']),
        list_('mgz_zoom_order', ZOOM_ORDER), list_('mgz_zoom_w0', ZOOM_W), list_('mgz_zoom_wa0', ZOOM_WA),
        list_('mgz_zoom_ax0', ZOOM_AX),
        list_('mgz_entry_vx', ENTRY_VX), list_('mgz_entry_vy', ENTRY_VY), list_('mgz_entry_angle', ENTRY_ANGLE),
        list_('mgz_entry_pose', ENTRY_POSE),
        list_('mgz_collapse_offset', [0] * 10), list_('mgz_collapse_speed', [0] * 10),
    ]


# loc_4A3EA: sfx_BossZoom, the drill stops & the scaled copy (loc_4ACFC) starts at camera + ($140, $50), one of three
# vertical patterns per pass; the body waits $9F+1 ticks off screen
def _attack():
    return [
        broadcast('sfx_boss_zoom'), V.mgz_boss2_spin.set(0), *_go(15, 0x9f),
        V.mgz_boss2_entry.set(_at('mgz_zoom_order', V.mgz_boss2_attacks % 8)), V.mgz_boss2_attacks.change(1),
        V.mgz_zoom.set(1), V.mgz_zoom_x.set(V.camera_x + _scr_x(0x140)), V.mgz_zoom_y.set(V.camera_y + _scr_y(0x50)),
        V.mgz_zoom_scale.set(4), V.mgz_zoom_vx.set(-4),
        V.mgz_zoom_ax.set(_at('mgz_zoom_ax0', V.mgz_boss2_entry)), V.mgz_zoom_w.set(_at('mgz_zoom_w0', V.mgz_boss2_entry)),
        V.mgz_zoom_wa.set(_at('mgz_zoom_wa0', V.mgz_boss2_entry)),
    ]


# loc_4A294: the floor hit sets off Obj_MGZ2_BossTransition & the collapse (Events_fg_4) and lifts the death plane
def _floor_hit():
    return [
        *_go(7, 0x3f), broadcast('sfx_boss_hit_floor'),
        V.mgz_collapse.set(1), V.mgz_collapse_ticks.set(20), V.s3k_shake_mute.set(1), V.s3k_shake_timed.set(20),
        when(~V.mgz_boss2_kill_lifted, [
            V.mgz_boss2_kill_y.set(V.kill_y), V.mgz_boss2_kill_lifted.set(1), V.kill_y.set(-1e9),
        ]),
        V.mgz_tails.set(1), V.mgz_tails_timer.set(360),
    ]


# the zoom pass: its x speed eases toward -1, its native y speed takes the pattern's pull within +-4, and the scale
# index steps every 4 ticks up to $1C; the boss fx sprite draws it
def _zoom():
    return when(V.mgz_zoom, [
        when(~(V.mgz_zoom_vx + V.mgz_zoom_ax > -1), [V.mgz_zoom_vx.change(V.mgz_zoom_ax)]),
        when(V.mgz_zoom_wa < 0, [
            when(~(V.mgz_zoom_w + V.mgz_zoom_wa < -4), [V.mgz_zoom_w.change(V.mgz_zoom_wa)]),
        ], else_=[
            when(~(V.mgz_zoom_w + V.mgz_zoom_wa > 4), [V.mgz_zoom_w.change(V.mgz_zoom_wa)]),
        ]),
        V.mgz_zoom_x.change(V.mgz_zoom_vx), V.mgz_zoom_y.change(0 - V.mgz_zoom_w),
        when((V.stage_ticks % 4).eq(0) & (V.mgz_zoom_scale < 0x1c), [V.mgz_zoom_scale.change(1)]),
    ])


def _flap_every(n):
    return ~(V.mgz_tails_flap_timer < n)


def _want_flap(condition):
    return when(condition, [V.mgz_tails_want.set(1)])


# a collapse column's offset & speed list items
def _offset(k):
    return item('mgz_collapse_offset', k + 1)


def _speed(k):
    return item('mgz_collapse_speed', k + 1)


def _place_solid(n, sd):
    return [
        put('active', 1, n), put('visible', 0, n), put('x', sd['x'], n), put('y', -sd['baseY'], n),
        put('width', sd['halfWidth'], n), put('top', sd['d2'], n), put('dx', 0, n), put('dy', 0, n),
    ]


def _let_go(cooldown, vy=None):
    return [
        V.obj_boss_controlled.set(0), V.mgz_tails_carry.set(0), V.mgz_tails_cooldown.set(cooldown), V.mgz_tails.set(4),
        *([] if vy is None else [V.vy.set(vy), V.vx.set(0)]),
    ]


# the act 2 drill family's blocks, from one frozen row layout, the catalog collapse & the decoded layout; the capitals
# are row accessors (B the drill's body, S the ship, A the arm, T the tip, TL tails, CAP the capsule)
class _Boss2:
    def __init__(self, c):
        z, view = c['z'], c['view']
        self.attacking = c['attacking']
        collapse = self.collapse = c['catalog']['act2']['collapse']
        decoded = c['decoded']
        layout, width_chunks = decoded['act2']['collision']['layout'], decoded['act2']['collision']['widthChunks']
        # * MGZ2_LevelCollapse clears chunk columns $79-$7B; this clears every non-empty cell of the catalog's wider cut to
        # chunk 0 (act 2's empty chunk), so a cleared cell drops out of the terrain draw & the collision together
        self.collapse_cells = [
            {'index': r * width_chunks + column + 1, 'chunk': layout[r * width_chunks + column]}
            for r, column in collapse['cells']
        ]
        body, drill_z = z['drillBossRow'], z['drill']
        ship, arm, tip = drill_z['ship'], drill_z['arm'], drill_z['tip']
        rockets, flames, debris = drill_z['parts'], drill_z['flames'], drill_z['debris']
        capsule_rows, tails, solids = z['capsule'], z['tailsRow'], z['collapseSolids']
        if (not body or len(rockets) != 2 or len(flames) != 2 or len(debris) != 3 or len(solids) != 20
                or len(capsule_rows['propellers']) != 2 or len(collapse['columns']) != 10):
            raise ValueError('Marble Garden drill, collapse or capsule rows are out of their frozen layout')
        self.z, self.body, self.ship, self.arm, self.tip, self.tails = z, body, ship, arm, tip, tails
        self.rockets, self.flames, self.debris = rockets, flames, debris
        self.capsule_rows, self.solids = capsule_rows, solids
        self.B, self.S, self.A, self.T, self.TL = row(body), row(ship), row(arm), row(tip), row(tails)
        self.CAP = row(capsule_rows['body'])
        self.drill_rows = [body, ship, arm, tip, *rockets, *flames]
        self.view, self.half = view, view['halfWidth']
        self.bounds = act_bounds(self.half)
        # a turbowarp build carries the characters (engine/player/characters.py); tails as player 1 flies himself
        self.chars = characters_live(view)
        self.tails_p1 = _tails_p1()
        # the arena locks the camera, so its bounds stand in for a camera the world shake moves
        self.cam_y = V.s3k_cam_max_y
        # Obj_MGZ2_BossTransition's anchor sits 32 px under the 224-line screen; here 32 px under our view's bottom; its
        # x (camera + $40) maps by the native camera's centre, as the arena's locked camera stands still
        self.anchor_y = V.s3k_cam_min_y - (180 + 32)
        self.anchor_x = V.s3k_cam_min_x + _scr_x(0x40)
        self.angle, self.pose = floor(V.mgz_boss2_angle / 2), floor(V.mgz_boss2_pose / 2)
        self.f = self.B.g('flip')
        self.lock = V.s3k_transition_lock > 0
        # the group leaves: every row hides & the body stops being a target
        self.drill_gone = [
            V.mgz_boss2_kind.set(0), V.mgz_boss2_routine.set(0), V.mgz_boss2_spin.set(0), V.mgz_boss2_tip_mode.set(0),
            _show([*self.drill_rows, *debris], 0), put('is_target', 0, body),
        ]

    # the objects descriptor's procedures, in the order the family declares them
    def build(self):
        ride = self._ride()
        procedures = [
            *self._reset_procedures(), self._motion_procedure(), self._drill_motion_procedure(ride),
            self._collapse_procedure(), self._player_tick_procedure(), self._touch_procedure(),
            self._contacts_procedure(),
        ]
        return {'declarations': _declarations(), 'procedures': procedures}

    def _spin_frame(self, k):
        return _at('mgz_drill_spin_frames', self.angle * 3 + k)

    # a rocket & its flame, k 0 the front one
    def _rocket(self, k, n):
        B, f, pose, flame = self.B, self.f, self.pose, self.flames[k]
        return [
            put('x', B.g('x') + (_at('mgz_drill_rocket_dx', pose) - k * 0x14) * f, n),
            put('y', B.g('y') - _at('mgz_drill_rocket_dy', pose), n), put('flip', f, n),
            put('frame', _at('mgz_drill_rocket_frame', pose), n),
            put('x', get('x', n) + _at('mgz_drill_flame_dx', pose) * f, flame),
            put('y', get('y', n) - _at('mgz_drill_flame_dy', pose), flame), put('flip', f, flame),
            put('frame', _at('mgz_drill_flame_frame', pose), flame),
            # a flame draws & burns every other frame
            put('visible', add(0, B.g('visible').eq(1) & flicker(self.view, V.stage_ticks).eq(0)), flame),
        ]

    # the parts ride the body: robotnik (Child1_MakeRoboShip3 at (-6,+4), head (0,-$1C)), the arm & drill by angle, the
    # rockets & flames by pose, mirrored w/ facing. adaptation: the ship row shows robotnik's head (AniRaw_RobotnikHead)
    # for the ship's rim (frame 9), as the body art shows the cockpit; the egg mobile ($A) takes it as he escapes
    def _ride(self):
        B, S, A, T, f, angle = self.B, self.S, self.A, self.T, self.f, self.angle
        spin_up_frame = self._spin_frame(_at('mgz_drill_spin_up', V.mgz_boss2_tip_t))
        spin_loop_frame = self._spin_frame(floor((V.mgz_boss2_tip_t - len(SPIN_UP)) / 3) % 3)
        return [
            when(V.mgz_boss2_ship.eq(0), [
                S.p('x', B.g('x') - 6 * f), S.p('y', B.g('y') + (0x1c - 4)), S.p('flip', f),
                S.p('frame', floor(V.stage_ticks / 6) % 2), when(B.g('cooldown') > 0, [S.p('frame', 2)]),
                when(V.obj_boss_defeated, [S.p('frame', 3)]),
            ]),
            A.p('x', B.g('x') + _at('mgz_drill_arm_dx', angle) * f), A.p('y', B.g('y') - _at('mgz_drill_arm_dy', angle)),
            A.p('flip', f), A.p('frame', _at('mgz_drill_arm_frame', angle)),
            T.p('x', A.g('x') + _at('mgz_drill_tip_dx', angle) * f), T.p('y', A.g('y') - _at('mgz_drill_tip_dy', angle)),
            T.p('flip', f),
            # loc_4A6E2 / loc_4AF6C / loc_4B01A: the spin starts at its ramp once bit 3 sets & winds down once it clears
            when(V.mgz_boss2_spin & ~V.mgz_boss2_tip_mode.eq(1), [V.mgz_boss2_tip_mode.set(1), V.mgz_boss2_tip_t.set(0)]),
            when(~V.mgz_boss2_spin & V.mgz_boss2_tip_mode.eq(1), [V.mgz_boss2_tip_mode.set(2), V.mgz_boss2_tip_t.set(0)]),
            T.p('frame', _at('mgz_drill_tip_frame', angle)),
            when(V.mgz_boss2_tip_mode.eq(1), [
                when(V.mgz_boss2_tip_t < len(SPIN_UP), [T.p('frame', spin_up_frame)], else_=[T.p('frame', spin_loop_frame)]),
            ]),
            when(V.mgz_boss2_tip_mode.eq(2), [
                when(V.mgz_boss2_tip_t < len(SPIN_DOWN), [
                    T.p('frame', self._spin_frame(_at('mgz_drill_spin_down', V.mgz_boss2_tip_t))),
                ], else_=[V.mgz_boss2_tip_mode.set(0)]),
            ]),
            V.mgz_boss2_tip_t.change(1),
            [self._rocket(k, n) for k, n in enumerate(self.rockets)],
        ]

    # a drill comes out: its parts show (the debris rows wait for a beaten boss), the body is a homing target, the level
    # music fades & the music watch leaves the boss track alone
    def _drill_out(self, kind, x, y, flip, shown):
        B = self.B
        return [
            V.mgz_boss2_kind.set(kind), *_go(1, 120),
            *(V['mgz_boss2_' + n].set(0) for n in ['pose', 'spin', 'tip_mode', 'tip_t', 'swings', 'rocks', 'ship', 'ship_t']),
            V.mgz_boss2_angle.set(0xc),
            B.p('x', x), B.p('y', y), B.p('flip', flip), B.p('vx', 0), B.p('vy', 0), B.p('range', 0), B.p('cooldown', 0),
            B.p('frame', 0),
            _show(self.drill_rows, shown), put('active', 1, self.body), put('is_target', shown, self.body),
            broadcast('boss_music_fade'), V.obj_boss_started.set(1),
        ]

    # ObjHitFloor (dir -1) & ObjCheckCeilingDist (dir 1) at the body's y radius
    def _probe(self, dir, radius, solidity):
        return [V.s3k_probe_x.set(self.B.g('x')), V.s3k_probe_y.set(self.B.g('y') + dir * radius),
                object_tile_point(solidity)]

    # ---- reset & respawn
    # the layout cells go back only once the collapse cleared them (mgz_collapse past 1), as numbers like the list's own
    # items (a literal item would write text), so a reset that finds them whole leaves the list untouched
    # * this reset owns the drill handshake & the collapse; story.py's mgz_events_reset (beside it in every reset &
    # respawn) owns the shake & the background scalars the collapse wrote
    def _collapse_home(self):
        return [
            when(V.mgz_collapse > 1, [
                replace(act_names(2)['layout'], cell['index'], add(0, cell['chunk'])) for cell in self.collapse_cells
            ]),
            when(V.mgz_boss2_kill_lifted, [V.kill_y.set(V.mgz_boss2_kill_y), V.mgz_boss2_kill_lifted.set(0)]),
            [V[id].set(0) for id in ['mgz_collapse', 'mgz_collapse_ticks', 'mgz_collapse_settled', 'mgz2_bg_fly_v']],
            [[replace('mgz_collapse_offset', k + 1, 0), replace('mgz_collapse_speed', k + 1, 0)] for k in range(10)],
            _show(self.solids, 0),
        ]

    def _reset_procedures(self):
        bounds = self.bounds
        reset = procedure('mgz_boss2_reset', [
            *self.drill_gone, *self._collapse_home(),
            [V[id].set(0) for id in RESET_SCALARS],
            _show([self.tails, self.capsule_rows['body'], *self.capsule_rows['propellers']], 0),
            self._characters_reset() if self.chars else [],
        ])
        # the source restarts the level on a death; a respawn gives back the act's camera bounds once the arena locked
        # them, recentres the camera the respawn clamped, brings back the level music a drill took, and starts the
        # drill over
        respawn = procedure('mgz_boss2_respawn', [
            when(V.mgz_boss2_arena > 0, [
                bounds['minX'], bounds['maxX'], bounds['minY'], bounds['maxY'], V.s3k_boss_camera_lock.set(0),
                call('camera_reset'),
            ]),
            when(V.obj_boss_started, [V.obj_boss_started.set(0), broadcast('music_start')]),
            V.obj_boss_defeated.set(0), V.obj_boss_controlled.set(0),
            call('mgz_boss2_reset'),
        ])
        return [reset, respawn]

    # ---- the end boss, its escape, the zoom pass, the capsule & tails

    # loc_4B324: the body re-enters per the pattern, from the left at the screen's middle height or from below or above
    # its middle; adaptation: the source's spots (word_4B358) lie just off the 320x224 screen, so they keep their
    # margins from our view's edges and the body still enters unseen
    def _reenter(self):
        B, half, entry = self.B, self.half, V.mgz_boss2_entry
        return [
            B.p('x', V.camera_x), B.p('y', V.camera_y),
            when(entry.eq(0), [B.p('x', V.camera_x - (half + ENTRY_MARGIN[0]))]),
            when(entry.eq(1), [B.p('y', V.camera_y - (180 + ENTRY_MARGIN[1]))]),
            when(entry.eq(2), [B.p('y', V.camera_y + (180 + ENTRY_MARGIN[2]))]),
            B.p('vx', _at('mgz_entry_vx', entry)), B.p('vy', _at('mgz_entry_vy', entry)),
            V.mgz_boss2_angle.set(_at('mgz_entry_angle', entry)), V.mgz_boss2_pose.set(_at('mgz_entry_pose', entry)),
        ]

    # loc_4A592's beaten body: its three pieces fly off the body w/ its facing
    def _beaten_pieces(self):
        B, f, debris = self.B, self.f, self.debris
        return [[
            _show([debris[k]]), put('x', B.g('x') + piece['dx'] * f, debris[k]), put('y', B.g('y') - piece['dy'], debris[k]),
            put('vx', piece['vx'] * f, debris[k]), put('vy', -piece['vy'], debris[k]),
            put('frame', piece['frame'], debris[k]), put('flip', f, debris[k]),
        ] for k, piece in enumerate(PIECES)]

    # routines 1-6: the wait above the screen, the descent, the bob, the drill's turn & spin, and the dive to the floor
    def _end_boss_descent(self):
        B, body, drill_rows = self.B, self.body, self.drill_rows
        return [
            # Obj_Wait 2 s above the screen, then mus_EndBoss & the descent at $80 for $BF+1 ticks; the taller view would
            # show the waiting body under its top edge, so the rows stay hidden until the descent
            (_routine(1), [_tick(), when(_expired(), [
                broadcast('boss_music_start'), _show(drill_rows), put('is_target', 1, body), B.p('vy', -.5), *_go(2, 0xbf),
            ])]),
            (_routine(2), [*_move(B), _tick(), when(_expired(), [*swing_setup(B), *_go(3, 0x3f)])]),
            (_routine(3), [swing(B), *_move(B), _tick(), when(_expired(), _go(4, 3))]),
            # the drill turns from up to down, 2 every 4 ticks while the body bobs, then spins $5F+1 ticks
            (_routine(4), [swing(B), *_move(B), _tick(), when(_expired(), [
                V.mgz_boss2_timer.set(3), V.mgz_boss2_angle.change(-2),
                when(~(V.mgz_boss2_angle > 4), [V.mgz_boss2_spin.set(1), *_go(5, 0x5f)]),
            ])]),
            (_routine(5), [_tick(), when(_expired(), [B.p('vy', -4), *_go(6)])]),
            # the dive at $400 until the body's y radius ($1C) is in the floor, which it sits on
            (_routine(6), [*_move(B), *self._probe(-1, 0x1c, FLOOR), when(V.s3k_probe_solid, [
                repeat(16, [*self._probe(-1, 0x1c, FLOOR), when(V.s3k_probe_solid, [B.p('y', floor(B.g('y')) + 1)])]),
                B.p('vy', 0), *_floor_hit(),
            ])]),
        ]

    # routines 7-14: the floor hit's wait, the rise, the drill's turn back, then phase 2's backing in & the rush right
    def _end_boss_rise(self, attack):
        B, half = self.B, self.half
        return [
            (_routine(7), [_tick(), when(_expired(), [B.p('vy', 4), *_go(8, 0x17)])]),
            (_routine(8), [*_move(B), _tick(), when(_expired(), [
                V.mgz_boss2_spin.set(0), *swing_setup(B), *_go(9, 0x7f),
            ])]),
            (_routine(9), [_tick(), when(_expired(), _go(10, 3))]),
            (_routine(10), [swing(B), *_move(B), _tick(), when(_expired(), [
                V.mgz_boss2_timer.set(3), V.mgz_boss2_angle.change(-2), when(V.mgz_boss2_angle.eq(0), _go(11, 0x3f)),
            ])]),
            (_routine(11), [_tick(), when(_expired(), [B.p('vy', 4), *_go(12, 0x1f)])]),
            # loc_4A36E: phase 2 clears $46, turns the body to face right & backs it in at -$80 w/ the bob
            (_routine(12), [*_move(B), _tick(), when(_expired(), [
                V.mgz_boss2_invuln.set(0), B.p('flip', -1), B.p('x', RETURN_AT[0]), B.p('y', RETURN_AT[1]), B.p('vx', -.5),
                V.mgz_boss2_pose.set(6), *swing_setup(B), *_go(13),
            ])]),
            # r$1A: a second bob & step while sonic is left of it & it is unhit (about 1 px a tick left), else it rushes right
            (_routine(13), [*_move(B), when(B.g('cooldown').eq(0) & (V.player_x < B.g('x')), [swing(B), *_move(B)],
                                                else_=[B.p('vx', 2), *_go(14)])]),
            # r$1C: right at 2 until past the view's right edge plus the source's $40 margin ($3E00 off a $3DC0 screen edge)
            (_routine(14), [swing(B), *_move(B), when(B.g('x') > V.camera_x + (half + 0x40), attack)]),
        ]

    # routines 15-17: the off-screen wait, the re-entry & the spin-up, and the pass across
    def _end_boss_passes(self, attack):
        B, half = self.B, self.half
        offscreen = (abs_(B.g('x') - V.camera_x) > half + 0x40) | (abs_(B.g('y') - V.camera_y) > 180 + 0x40)
        return [
            (_routine(15), [_tick(), when(_expired(), [*self._reenter(), *_go(16, 0x1f)])]),
            (_routine(16), [_tick(), when(_expired(), [V.mgz_boss2_spin.set(1), V.mgz_zoom.set(0), *_go(17, 0xff)])]),
            # Move_WaitNoFall for $FF+1 ticks, then the next pass; adaptation: our view is wider than the 512 px a pass
            # covers, so the body keeps going until it is off screen too
            (_routine(17), [*_move(B), _tick(), when(_expired() & offscreen, attack)]),
        ]

    # routines 20-21: the beaten body, then the level music & the flying capsule
    def _end_boss_defeat(self):
        B, S, CAP, f = self.B, self.S, self.CAP, self.f
        body, arm, tip, rockets, flames = self.body, self.arm, self.tip, self.rockets, self.flames
        return [
            # loc_4B264: Wait_Draw $3F+1 w/ explosions every 3 ticks; loc_4A592 then hides the body, fades the music,
            # throws the three pieces & sends robotnik off; $7F+1 later loc_47396 brings the level music & the capsule
            (_routine(20), [
                _tick(), when((V.mgz_boss2_timer % 3).eq(0), _explode(body, V.mgz_boss2_timer)),
                when(_expired(), [
                    _show([body, arm, tip, *rockets, *flames], 0), put('is_target', 0, body),
                    broadcast('boss_music_fade'),
                    *_go(21, 0x7f),
                    V.mgz_boss2_ship.set(1), S.p('frame', 10), S.p('x', B.g('x') - 6 * f), S.p('y', B.g('y') - 4),
                    self._beaten_pieces(),
                ]),
            ]),
            (_routine(21), [_tick(), when(_expired(), [
                *_go(22), V.obj_boss_started.set(0), broadcast('music_start'),
                # the y-flipped capsule starts $40 above the view at its middle, sweeping right
                V.mgz_capsule.set(1), V.mgz_capsule_frame.set(0), V.mgz_capsule_dir.set(1),
                CAP.p('x', V.camera_x), CAP.p('y', self.cam_y + (180 + 0x40)), CAP.p('vx', 0), *swing_setup(CAP),
                CAP.p('width', 32), CAP.p('top', 24), CAP.p('active', 1), CAP.p('visible', 0),
                _show(self.capsule_rows['propellers']),
            ])]),
        ]

    # Obj_MGZEndBoss's routine table, each part a list of its (routine, blocks) cases
    def _end_boss(self):
        attack = _attack()
        return _routines([
            *self._end_boss_descent(), *self._end_boss_rise(attack), *self._end_boss_passes(attack),
            *self._end_boss_defeat(),
        ])

    # Obj_RobotnikShipReady & Obj_RobotnikShipEscape: the egg mobile rises 1 a tick to the camera's top + $40, then flies
    # right at $300 for $100+1 ticks; Obj_FlickerMove: the three pieces fall at $38 & flicker until they leave the view
    def _ship_escape(self):
        S, ship, cam_y = self.S, self.ship, self.cam_y
        return [
            when(V.mgz_boss2_ship.eq(2), [
                S.p('x', S.g('x') + 3), V.mgz_boss2_ship_t.change(-1),
                when(V.mgz_boss2_ship_t < 0, [V.mgz_boss2_ship.set(3), _show([ship], 0)]),
            ]),
            when(V.mgz_boss2_ship.eq(1), [when(S.g('y') < cam_y + _scr_y(0x40), [S.p('y', S.g('y') + 1)], else_=[
                V.mgz_boss2_ship.set(2), V.mgz_boss2_ship_t.set(0x100), S.p('flip', -1),
            ])]),
            [when(get('active', n) > 0, [
                put('x', get('x', n) + get('vx', n), n), put('y', get('y', n) + get('vy', n), n),
                put('vy', get('vy', n) - 0x38 / 256, n), put('visible', flicker(self.view, V.stage_ticks), n),
                when(get('y', n) < V.camera_y - 250, [put('active', 0, n), put('visible', 0, n)]),
            ]) for n in self.debris],
        ]

    # Obj_EggCapsule's flying routine (loc_545C0): it sweeps 1 a tick between camera + $30 & + $110, eases 0.25 a tick
    # toward camera + $20 (MGZ's $40 - $20) & bobs; opened, it only bobs, and after its $40 ticks it drifts left at $100
    def _capsule(self):
        CAP, cam_y, capsule_rows = self.CAP, self.cam_y, self.capsule_rows
        sweep_right = (V.mgz_capsule_dir > 0) & (CAP.g('x') > V.camera_x + _scr_x(0x110))
        sweep_left = (V.mgz_capsule_dir < 0) & ~(CAP.g('x') > V.camera_x + _scr_x(0x30))
        return when(V.mgz_capsule > 0, [
            V.obj_ax.set(CAP.g('x')), V.obj_ay.set(CAP.g('y')),
            when(V.mgz_capsule.eq(1), [
                when(sweep_right, [V.mgz_capsule_dir.set(-1)], else_=[when(sweep_left, [V.mgz_capsule_dir.set(1)])]),
                CAP.p('x', CAP.g('x') + V.mgz_capsule_dir),
                when(CAP.g('y') > cam_y + _scr_y(0x20), [CAP.p('y', CAP.g('y') - .25)], else_=[CAP.p('y', CAP.g('y') + .25)]),
            ]),
            # the opened capsule's $40 ticks: eight explosions every 3 ticks (boss explosion subtype 8), then the results
            when(V.mgz_capsule.eq(2), [
                V.mgz_capsule_timer.change(-1),
                when((V.mgz_capsule_timer > 40) & (V.mgz_capsule_timer % 3).eq(0),
                     _explode(capsule_rows['body'], V.mgz_capsule_timer)),
                when(V.mgz_capsule_timer < 1, [
                    V.mgz_capsule.set(3), CAP.p('vx', -1), V.mgz_fade.set(1), call('s3k_act_clear'),
                ]),
            ]),
            swing(CAP), *_move(CAP),
            V.mgz_capsule_x.set(CAP.g('x')), V.mgz_capsule_y.set(CAP.g('y')),
            # the button hangs $28 below (8 px in once pressed); the propellers sit at (+-$14, -$24), spinning frames 6-9
            V.mgz_button_y.set(CAP.g('y') - 0x28 + 8 * (V.mgz_capsule > 1)),
            [[
                put('x', CAP.g('x') + (0x14 if k else -0x14), n), put('y', CAP.g('y') + 0x24, n),
                put('frame', 6 + V.stage_ticks % 4, n),
            ] for k, n in enumerate(capsule_rows['propellers'])],
            CAP.p('dx', CAP.g('x') - V.obj_ax), CAP.p('dy', CAP.g('y') - V.obj_ay),
        ])

    # ---- tails' flight. Obj_MGZ2_BossTransition: the anchor under the view holds a falling sonic; 360 ticks after the
    # floor hit tails rises w/ him hanging $1C below, then carries him (Tails CPU $18) on the arrows; released he
    # steers back & regrabs him inside x [-16,16), 32-48 px below, or dives back for him at the anchor

    # carrying: the results hold him still, flapping up to the arrival height; otherwise the arrows steer & flap him
    def _tails_carrying(self):
        TL, lock, cam_y = self.TL, self.lock, self.cam_y
        return [
            when(lock, [TL.p('vx', 0), _want_flap(_flap_every(8) & (TL.g('y') < cam_y + _scr_y(0x90)))], else_=[
                when(~V.input_axis.eq(0), [TL.p('vx', TL.g('vx') + V.input_axis * 0.09375), TL.p('flip', V.input_axis)]),
                when(held('up'), [_want_flap(_flap_every(0x20))], else_=[
                    when(held('down'), [_want_flap(_flap_every(0xc0))], else_=[_want_flap(_flap_every(0x58))]),
                ]),
            ]),
        ]

    # released: steer at the same acceleration toward sonic's x, easing in over 8 px, and flap while under 28 px above him
    def _tails_steering(self):
        TL = self.TL
        return [
            V.obj_ax.set(V.player_x - TL.g('x')), V.obj_ay.set(V.obj_ax / 8),
            when(V.obj_ay > 6, [V.obj_ay.set(6)]), when(V.obj_ay < -6, [V.obj_ay.set(-6)]),
            when(TL.g('vx') < V.obj_ay - 0.09375, [TL.p('vx', TL.g('vx') + 0.09375)], else_=[
                when(TL.g('vx') > V.obj_ay + 0.09375, [TL.p('vx', TL.g('vx') - 0.09375)], else_=[TL.p('vx', V.obj_ay)]),
            ]),
            when(abs_(V.obj_ax) > 4, [TL.p('flip', 2 * (V.obj_ax > 0) - 1)]),
            _want_flap(_flap_every(8) & (TL.g('y') < V.player_y + 0x1c)),
        ]

    # loc_142E2: once sonic is off screen (his render flag, w/ his $18 px half size past our view's edges)
    # loc_14330 sets the dive's pulls once from the distance, x |dx|/4 & y |dy|*3/8 in 1/256 px
    def _tails_dive_start(self):
        TL = self.TL
        return [
            V.mgz_tails_dive.set(1),
            V.mgz_tails_dive_ax.set(floor(abs_(V.player_x - TL.g('x')) / 4) / 256),
            V.obj_ay.set(floor(abs_(V.player_y - TL.g('y')) / 4)),
            V.mgz_tails_dive_ay.set((V.obj_ay + floor(V.obj_ay / 2)) / 256),
        ]

    # loc_14362: no flaps; each tick the x pull turns him toward sonic, and the y pull drops him until he is 16 px under
    # sonic
    def _tails_diving(self):
        TL = self.TL
        return [
            when(TL.g('x') < V.player_x, [TL.p('vx', TL.g('vx') + V.mgz_tails_dive_ax), TL.p('flip', 1)], else_=[
                TL.p('vx', TL.g('vx') - V.mgz_tails_dive_ax), TL.p('flip', -1),
            ]),
            when(TL.g('y') > V.player_y - 16, [TL.p('vy', TL.g('vy') - V.mgz_tails_dive_ay)]),
        ]

    # the lift from the anchor: tails at the anchor under sonic, w/ sonic hanging from him (sub_1459E), then rising (CPU
    # $16); it ends a dive, so a let go on the way up steers rather than diving on the old pulls
    def _tails_lift(self):
        TL = self.TL
        return [
            V.mgz_tails.set(2), V.mgz_tails_carry.set(1), V.mgz_tails_flap.set(0), V.mgz_tails_flap_timer.set(0),
            V.mgz_tails_dive.set(0),
            TL.p('x', V.player_x), TL.p('y', self.anchor_y), TL.p('vx', 0), TL.p('vy', 0), TL.p('flip', V.facing),
            TL.p('active', 1),
        ]

    # the state's pick of flap request & steering, per mode
    def _tails_intent(self):
        TL, half = self.TL, self.half
        off_screen = (abs_(V.player_x - V.camera_x) > half + 0x18) | (abs_(V.player_y - V.camera_y) > 180 + 0x18)
        return [
            V.mgz_tails_want.set(0), V.mgz_tails_flap_timer.change(1),
            when(V.mgz_tails.eq(2), [_want_flap(_flap_every(8))]),
            # loc_14164 ends a dive once he carries
            when(V.mgz_tails.eq(3), [V.mgz_tails_dive.set(0), self._tails_carrying()]),
            when(V.mgz_tails.eq(4), [
                when(~V.mgz_tails_dive & off_screen, self._tails_dive_start()),
                when(V.mgz_tails_dive, self._tails_diving(), else_=self._tails_steering()),
                when(V.mgz_tails_cooldown > 0, [V.mgz_tails_cooldown.change(-1)]),
            ]),
            when(V.mgz_tails_want, [V.mgz_tails_flap_timer.set(0)]),
            # Tails_Move_FlySwim: a flap pushes up $20/256 a tick while he rises no faster than 1, for 30 ticks; gliding
            # he falls 8/256 a tick
            when(V.mgz_tails_flap > 0, [
                when(TL.g('vy') > 1, [V.mgz_tails_flap.set(0)], else_=[
                    TL.p('vy', TL.g('vy') + .125), V.mgz_tails_flap.change(1),
                    when(V.mgz_tails_flap > 30, [V.mgz_tails_flap.set(0)]),
                ]),
            ], else_=[
                when(V.mgz_tails_want & ~(TL.g('vy') > 1), [V.mgz_tails_flap.set(1), broadcast('sfx_flying')]),
                TL.p('vy', TL.g('vy') - 8 / 256),
            ]),
        ]

    # the speed caps & the move, kept inside the arena's player bounds
    def _tails_move(self):
        TL = self.TL
        return [
            # Camera_min_Y + $10 stops the climb 16 px under the view's top
            when((TL.g('vy') > 0) & ~(TL.g('y') < self.cam_y + (180 - 16)), [TL.p('vy', 0)]),
            when(TL.g('vx') > 6, [TL.p('vx', 6)]), when(TL.g('vx') < -6, [TL.p('vx', -6)]),
            *_move(TL),
            # kept inside the arena's player bounds
            when(TL.g('x') < bound_left(), [TL.p('x', bound_left()), TL.p('vx', 0)]),
            when(TL.g('x') > bound_right(), [TL.p('x', bound_right()), TL.p('vx', 0)]),
        ]

    # the regrab (Tails_Carry_Sonic): cooldown over, sonic alive & free or on the anchor, not hurt, inside the box under him
    def _tails_regrab(self):
        TL = self.TL
        return all_(
            V.mgz_tails.eq(4), V.mgz_tails_cooldown.eq(0), ~V.hurt_active, V.s3k_dead.eq(0),
            *grab_box(V.player_x, V.player_y, TL.g('x'), TL.g('y')),
        )

    # the snaps back to sonic: a let go tails under the anchor lifts him again, a carry that sinks onto it rises, & the
    # regrab takes him
    def _tails_catch(self, lift):
        TL, anchor_y, cam_y = self.TL, self.anchor_y, self.cam_y
        return [
            # loc_16384: let go & under the anchor while sonic waits on it, he snaps to it & lifts sonic again (CPU $14)
            when(all_(V.mgz_tails.eq(4), V.obj_boss_controlled, ~V.mgz_tails_carry, V.s3k_dead.eq(0),
                      TL.g('y') < anchor_y), lift),
            # carrying, he stays over the anchor so sonic stays above the safety net (let go he may pass under it); a
            # carry that sinks onto it is loc_16384's snap too: speeds cleared (loc_140CE), he rises again (CPU $16)
            when(V.mgz_tails_carry & (TL.g('y') < anchor_y + 0x1c), [
                TL.p('y', anchor_y + 0x1c), when(TL.g('vy') < 0, [TL.p('vy', 0)]),
                when(V.mgz_tails.eq(3), [V.mgz_tails.set(2), TL.p('vx', 0), TL.p('vy', 0)]),
            ]),
            when(V.mgz_tails.eq(2) & ~(TL.g('y') < cam_y + _scr_y(0x90)), [V.mgz_tails.set(3)]),
            when(self._tails_regrab(), [
                V.mgz_tails.set(3), V.mgz_tails_carry.set(1), V.obj_boss_controlled.set(1), V.vx.set(0), V.vy.set(0),
                broadcast('sfx_grab'),
            ]),
        ]

    def _tails_motion(self):
        anchor_y = self.anchor_y
        lift = self._tails_lift()
        # sonic & tails: the cpu sidekick hands tails to the zone's carrier (s3k_sidekick 5, parked: no tick or draw)
        # once the safety net holds sonic, as loc_16384 takes Player_2 into CPU $12 under the anchor; mgz_boss2_reset
        # hands him back
        handoff = [when(V.s3k_character.eq(MODE['sonic_tails']), [V.s3k_sidekick.set(5)])] if self.chars else []
        carried = [
            # the zone's tails owns sonic from the floor hit on, so a tails assist call or carry ends first
            assist.drop() if self.chars else [],
            # a hurt, a launch or a respawn let go of sonic from outside the carry
            when(V.mgz_tails_carry & ~V.obj_boss_controlled, [V.mgz_tails_carry.set(0), V.mgz_tails_cooldown.set(60)]),
            # flying w/o sonic (let go while rising or carrying), he steers back for him
            when((V.mgz_tails > 1) & ~V.mgz_tails_carry, [V.mgz_tails.set(4)]),
            # the safety net: a living sonic below the anchor is held there, still, hurt or not
            when(all_(~V.obj_boss_controlled, V.s3k_dead.eq(0), V.player_y < anchor_y), [
                V.obj_boss_controlled.set(1), V.mgz_tails_carry.set(0), V.hurt_active.set(0), *handoff,
            ]),
            when(V.mgz_tails.eq(1), [V.mgz_tails_timer.change(-1), when(
                all_(V.mgz_tails_timer < 1, V.obj_boss_controlled, ~V.mgz_tails_carry), lift)]),
            when(V.mgz_tails > 1, [*self._tails_intent(), *self._tails_move(), *self._tails_catch(lift)]),
        ]
        if not self.chars:
            return when(V.mgz_tails > 0, carried)
        return when(V.mgz_tails > 0, [when(self.tails_p1, [*self._tails_cpu(), *self._tails_alone()], else_=carried)])

    # ---- tails alone (Player_mode 2): Obj_MGZ2_BossTransition's loc_163D0 takes no carrier & Tails_CPU $1A-$1E fly
    # player 1; every other mode keeps the carry (mgz_tails stays 1 here, so the carrier never draws)
    # detail: zones/marble-garden/docs/NOTES.md#tails_alone

    # loc_163F4 & loc_1640A: the countdown's end sets tails at the anchor's x; under the anchor he is held 8 px below it
    # until then, and set on it from then on (routine 2, object_control 0, spin dash off) w/ Tails_CPU_routine $1A
    def _tails_alone(self):
        below = all_(V.s3k_dead.eq(0), V.player_y < self.anchor_y)
        return [
            when(V.mgz_tails_timer > 0, [V.mgz_tails_timer.change(-1), when(V.mgz_tails_timer.eq(0), [
                V.player_x.set(self.anchor_x),
            ])]),
            when(below & ~V.obj_boss_controlled & (V.mgz_tails_timer > 0), [
                V.obj_boss_controlled.set(1), V.hurt_active.set(0),
            ]),
            when(V.mgz_tails_timer.eq(0) & (V.obj_boss_controlled | below), [
                V.obj_boss_controlled.set(0), V.player_y.set(self.anchor_y), V.hurt_active.set(0),
                V.spin_charge.set(0), V.s3k_cpu_routine.set(0x1a),
            ]),
        ]

    # Tails_CPU_Control on player 1 (Tails_Control runs it from $1A on), ahead of the transition as tails' slot is:
    # $1A (loc_141F2) flies him still w/ a full flight timer, $1C (loc_1421C) feeds his pad a flap every 8th frame &
    # nothing else until he is $90 under the camera's top, and $1E (loc_14254) gives the pad back, the timer kept full
    def _tails_cpu(self):
        flap = (V.stage_ticks % 8).eq(0)
        auto_pad = [
            V.input_axis.set(0), *(V[id].set(0) for id in ['edge_x', 'edge_down']),
            *(held(action).set(0) for action in ['left', 'right', 'up', 'down', 'boost']),
            held('jump').set(add(0, flap)), V.edge_z.set(add(0, flap)),
        ]
        return [
            when(V.s3k_cpu_routine.eq(0x1a), [
                V.s3k_char_state.set(1), V.s3k_char_timer.set(FLIGHT_TIMER), V.grounded.set(0), V.vx.set(0),
                V.vy.set(0), V.ground_speed.set(0), V.s3k_cpu_routine.set(0x1c),
            ]),
            when(V.s3k_cpu_routine.eq(0x1c), [
                V.s3k_char_timer.set(FLIGHT_TIMER), *auto_pad,
                when(~(V.player_y < self.cam_y + _scr_y(0x90)), [V.s3k_cpu_routine.set(0x1e)]),
            ]),
            when(V.s3k_cpu_routine.eq(0x1e), [V.s3k_char_timer.set(FLIGHT_TIMER)]),
        ]

    # a turbowarp build's reset: tails alone's cpu routines ($1A-$1E, set by nothing else) end, so no later run or
    # sidekick inherits them, and sonic & tails' sidekick comes back to the cpu
    def _characters_reset(self):
        return [
            when((V.s3k_cpu_routine > 0x19) & (V.s3k_cpu_routine < 0x1f), [V.s3k_cpu_routine.set(0)]),
            when(V.s3k_sidekick.eq(5) & V.s3k_character.eq(MODE['sonic_tails']), [V.s3k_sidekick.set(1)]),
        ]

    def _motion_procedure(self):
        return procedure('mgz_boss2_motion', [
            when(V.mgz_boss2_kind.eq(2), self._end_boss()),
            # MGZ2_Resize's spawn request (the arena tick runs on the game side, w/o the row numbers): Obj_MGZEndBoss's
            # init w/ HP 8 & the event flag $46, after the routines, so its wait counts from the next tick
            when(V.mgz_boss2_spawn.eq(1), [
                V.mgz_boss2_spawn.set(2), *self._drill_out(2, *SPAWN_AT, 1, 0), V.obj_boss_hp.set(8),
                V.obj_boss_defeated.set(0), V.mgz_boss2_invuln.set(1), V.mgz_boss2_attacks.set(0),
                V.mgz_boss2_entry.set(0),
            ]),
            when(V.mgz_boss2_ship > 0, self._ship_escape()),
            _zoom(), self._capsule(), self._tails_motion(),
        ])

    # ---- the quake robotniks (Obj_MGZ2DrillingRobotnik) & the part ride every drill shares
    # ChildObjDat_4B3FE / _4B406: ten rocks from the body at (+-$18, -$40), MoveSprite_LightGravity ($20) in the piece
    # pool; their collision is 0, so they never hurt
    def _rocks(self):
        B, f = self.B, self.f
        return [
            spawn_piece({'z': self.z}, x=B.g('x') + 0x18 * f, y=B.g('y') + 0x40, frame=DEBRIS_FRAME[k],
                        flight=PieceFlight(vx=vx, vy=-DEBRIS_VY[k], gravity=0x20 / 256))
            for k, vx in enumerate(DEBRIS_VX)
        ]

    def _drill(self):
        B, body = self.B, self.body
        rocks = self._rocks()
        rising_slower = ~(B.g('vy') - .25 > -.75)
        return _routines([
            # Obj_Wait 2 s unseen, then mus_EndBoss, sfx_Collapse & the burst from the floor at -$800 w/ the drill spinning up
            (_routine(1), [_tick(), when(_expired(), [
                broadcast('boss_music_start'), broadcast('sfx_collapse'), _show(self.drill_rows),
                put('is_target', 1, body), V.mgz_boss2_spin.set(1), B.p('vy', 8), *_go(2),
            ])]),
            # r4: the burst slows by $40 a tick until it would fall at $C0; the rocks fly once the body first rises over
            # the view's bottom + $40 (camera + $120 on the 224-line screen; adaptation: our view's bottom)
            (_routine(2), [when(rising_slower, [*swing_setup(B), V.mgz_boss2_swings.set(5), *_go(3)], else_=[
                B.p('vy', B.g('vy') - .25),
                when(~V.mgz_boss2_rocks & (B.g('y') > V.camera_y - (180 + 0x40)), [V.mgz_boss2_rocks.set(1), *rocks]),
                *_move(B),
            ])]),
            # r6: Swing_UpAndDown_Count for six turns, or until it is hit once (status bit 6, the flash), then up at $400
            (_routine(3), [
                when(B.g('cooldown') > 0, [V.mgz_boss2_swings.set(-1)], else_=[swing(B, [V.mgz_boss2_swings.change(-1)])]),
                when(V.mgz_boss2_swings < 0, [B.p('vy', 4), V.mgz_boss2_rocks.set(0), *_go(4, 0x7f)]),
                *_move(B),
            ]),
            # r$16: up through the ceiling for $7F+1 ticks; its first touch of it (y radius $24) throws ten more rocks
            (_routine(4), [
                when(~V.mgz_boss2_rocks, [
                    *self._probe(1, 0x24, SIDE), when(V.s3k_probe_solid, [V.mgz_boss2_rocks.set(1), *rocks]),
                ]),
                *_move(B), _tick(),
                # loc_6C200: gone; the level music returns and story.py's quake event gives the camera back; its min Y
                # (scratch max y) drops to $1DF and Events_fg_2 turns negative, so story.py eases it back once the art
                # queue drains
                when(_expired(), [
                    *self.drill_gone, V.obj_boss_started.set(0), broadcast('music_start'), V.mgz_drill_done.set(1),
                    V.mgz_drill_request.set(0),
                    V.s3k_cam_max_y.set(cy(0x1df)), V.mgz_quake_min_y.set(-1), V.mgz_bounds_moved.set(1),
                ]),
            ]),
        ])

    def _drill_motion_procedure(self, ride):
        drill = self._drill()

        def site(id):
            return _at(id, V.mgz_drill_request - 1)

        return procedure('mgz_drill_motion', [
            when(V.mgz_boss2_kind.eq(1), drill),
            # a requested robotnik comes out after the routines, so his wait counts from the next tick
            when((V.mgz_drill_request > 0) & V.mgz_boss2_kind.eq(0), [
                *self._drill_out(1, site('mgz_drill_site_x'), site('mgz_drill_site_y'), site('mgz_drill_site_flip'), 0),
                V.mgz_drill_done.set(0),
            ]),
            when(V.mgz_boss2_kind > 0, ride),
        ])

    # ---- MGZ2SE_Collapse, MGZ2_LevelCollapse & MGZ2SE_MoveBG
    def _solid_of(self, k, part):
        return next((sd for sd in self.collapse['solids'] if sd['column'] == k and sd['part'] == part), None)

    # collapseSolids holds the 10 upper solids, then the 10 lower ones, by column
    def _solid_rows(self, k):
        return [(self.solids[k], self._solid_of(k, 'upper')), (self.solids[10 + k], self._solid_of(k, 'lower'))]

    # column k starts once the counter reaches its delay, gains the acceleration a tick & stops at the max; its two solids
    # follow it
    def _fall_column(self, k, delay):
        scroll = self.collapse['scroll']
        return [
            when(~(V.mgz_collapse_ticks < delay), [when(_offset(k) < scroll['max'], [
                replace('mgz_collapse_speed', k + 1, _speed(k) + scroll['accelerationPerTick']),
                replace('mgz_collapse_offset', k + 1, _offset(k) + _speed(k)),
                when(_offset(k) > scroll['max'], [replace('mgz_collapse_offset', k + 1, scroll['max'])]),
            ], else_=[V.mgz_collapse_settled.change(1)])]),
            [[
                put('dy', 0 - (sd['baseY'] + _offset(k)) - get('y', n), n), put('y', 0 - (sd['baseY'] + _offset(k)), n),
            ] for n, sd in self._solid_rows(k)],
        ]

    def _collapse_procedure(self):
        solids = self.solids
        return procedure('mgz_collapse_tick', [
            # the 20-tick timed shake (Do_ShakeSound muted), then both 3x3 blocks leave the layout & the columns start
            # to fall
            when(V.mgz_collapse.eq(1), [V.mgz_collapse_ticks.change(-1), when(V.mgz_collapse_ticks < 1, [
                [replace(act_names(2)['layout'], cell['index'], 0) for cell in self.collapse_cells],
                V.mgz_collapse.set(2), V.mgz_collapse_ticks.set(0), V.mgz_collapse_settled.set(0),
                [[
                    replace('mgz_collapse_offset', k + 1, 0), replace('mgz_collapse_speed', k + 1, 0),
                    [_place_solid(n, sd) for n, sd in self._solid_rows(k)],
                ] for k in range(10)],
            ])]),
            # column k starts once the counter reaches MGZ2_CollapseScrollDelay[k], gains $500/65536 a tick & stops at
            # $2E0; its two solids follow it; sfx_BigRumble every 16 ticks under a continuous shake
            when(V.mgz_collapse.eq(2), [
                V.s3k_shake_hold.set(1), when((V.mgz_collapse_ticks % 16).eq(0), [broadcast('sfx_big_rumble')]),
                V.mgz_collapse_settled.set(0),
                [self._fall_column(k, delay) for k, delay in enumerate(self.collapse['scroll']['delays'])],
                V.mgz_collapse_ticks.change(1),
                # all ten down: the shake stops, the solids go, and the background flies from the camera's x
                when(V.mgz_collapse_settled.eq(10), [
                    V.mgz_collapse.set(3), V.s3k_shake_hold.set(0), _show(solids, 0), V.mgz2_bg_fly_x.set(V.camera_x),
                    V.mgz2_bg_fly_v.set(0), V.mgz2_bg_mode.set(16),
                ]),
            ]),
            # the flying scenery: its speed gains $800/65536 a tick up to 5, added to the background's x every tick
            when(V.mgz_collapse.eq(3), [
                when(V.mgz2_bg_fly_v < 5, [V.mgz2_bg_fly_v.change(0x800 / 65536)]),
                V.mgz2_bg_fly_x.change(V.mgz2_bg_fly_v),
            ]),
        ])

    # ---- tails' carry & the anchor hold in place of sonic's physics (engine/player/tails_carry.py). Tails_Carry_Sonic: sonic
    # hangs $1C under tails w/ his speed & facing; z lets go curled at +3.5 (+-2 w/ an arrow; regrab cooldown 18, 60 w/
    # an arrow) w/ his air actions back, so a second z homes in; touching the floor or a wall lets go ($3C ticks)
    # * the release is the edge_z test below; "z flaps, x releases" swaps it for edge_x & adds edge_z to the carry's flap
    # request in tails_motion
    def _player_tick_procedure(self):
        TL, lock = self.TL, self.lock
        any_arrow = any_(held('up'), held('down'), held('left'), held('right'))
        return procedure('mgz_boss2_player_tick', carried_tick([
            V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
            when(V.mgz_tails_carry, [
                *hang(TL.g('x'), TL.g('y'), TL.g('vx'), TL.g('vy'), TL.g('flip')),
                when(~lock, [
                    when(V.edge_z, [*jump_off(), *_let_go(18 + 42 * any_arrow)], else_=[
                        *touching(), when(V.obj_ay, _let_go(60, 1)),
                    ]),
                ]),
            ], else_=[
                # the anchor hold: sonic waits 32 px under the view, still (tails alone 8 px under it, loc_1640A)
                self._anchor_hold_y(), V.vx.set(0), V.vy.set(0),
            ]),
            # the results start once sonic stands; held or carried, he counts as standing
            when(V.obj_boss_controlled & V.s3k_transition_state.eq(2), [V.grounded.set(1)]),
        ]))

    # the anchor hold's height: tails alone hangs 8 px lower (loc_1640A's +8)
    def _anchor_hold_y(self):
        hold = V.player_y.set(self.anchor_y)
        if not self.chars:
            return hold
        return when(self.tails_p1, [V.player_y.set(self.anchor_y - 8)], else_=[hold])

    # ---- hits, the drill's hurt boxes & the capsule's button. MGZ2_SpecialCheckHit: a rolling, homing or boosting
    # sonic takes a hit point & the body flashes $20 ticks (the event flag holds it at 1, a quake robotnik's $FF never
    # runs out); the drill's tip ($8B, 8x8) & the flames ($9A, 12x12, on their drawn frames) hurt
    def _body_touch(self):
        B, T, body = self.B, self.T, self.body
        defeat = [
            V.obj_boss_defeated.set(1), V.score.change(1000), V.target_valid.set(0), put('is_target', 0, body),
            V.mgz_zoom.set(0), V.mgz_boss2_spin.set(0), *_go(20, 0x3f),
        ]
        struck = all_(B.g('cooldown').eq(0), V.mgz_boss2_routine < 20, near(0x18 + 8, 0x18 + 16) | V.hit_request.eq(body))
        return when(struck, [
            # Touch_Enemy's boss path turns sonic's speeds over (boss_hit); only the end boss (kind 2) loses hit
            # points, and the event instance ($46, mgz_boss2_invuln) keeps its last one & plays sfx_BossHit as a
            # surviving hit
            when(self.attacking(), boss_hit(
                hit=[B.p('cooldown', 32), when(V.mgz_boss2_kind.eq(2), [
                    V.obj_boss_hp.change(-1),
                    when((V.obj_boss_hp < 1) & V.mgz_boss2_invuln, [V.obj_boss_hp.set(1)]),
                ])],
                defeated=V.mgz_boss2_kind.eq(2) & (V.obj_boss_hp < 1), defeat=defeat,
            ), else_=damage(B.g('x'))),
        ], else_=[
            # Touch_Process takes one touch a frame & the body sits ahead of the tip & flames, so a body touch is
            # the frame's touch; the flames stop at BossDefeated's status bit 7, so the beaten boss's parts no
            # longer hurt
            when(V.mgz_boss2_routine < 20, [
                V.obj_i.set(self.tip), call('s3k_object_delta'), when(near(8 + 8, 8 + 16), damage(T.g('x'))),
                [[
                    V.obj_i.set(n), call('s3k_object_delta'),
                    when(get('visible', n).eq(1) & near(12 + 8, 12 + 16), damage(get('x', n))),
                ] for n in self.flames],
            ]),
        ])

    # the drill's touch alone: tails' pass runs it too, w/o the capsule button only player 1 presses
    def _touch_procedure(self):
        return procedure('mgz_boss2_touch_body', [
            when((V.mgz_boss2_kind > 0) & self.B.g('visible').eq(1), [
                V.obj_i.set(self.body), call('s3k_object_delta'), self._body_touch(),
            ]),
        ], label='touch the drill boss',
           comment='Sonic runs this after his other contacts. A computer-controlled Tails runs it in his own pass.')

    def _contacts_procedure(self):
        CAP = self.CAP
        # loc_546C2: sonic moving up through the hanging button's box (-$1A..$1A, -$1C..$1C) curled presses it in & opens
        # the capsule (frame 1, $40 ticks)
        # loc_86770 takes player 1 rolling or as tails (character_id 1)
        curled = V.rolling | V.homing_active
        if self.chars:
            curled = curled | self.tails_p1
        pressed = all_(
            V.mgz_capsule.eq(1), V.vy > 0, curled,
            abs_(V.player_x - V.mgz_capsule_x) < 0x1a, abs_(V.player_y - V.mgz_button_y) < 0x1c,
        )
        return procedure('mgz_boss2_contacts', [
            call('mgz_boss2_touch_body'),
            when(pressed, [
                V.mgz_capsule.set(2), V.mgz_capsule_frame.set(1), V.mgz_capsule_timer.set(0x40), CAP.p('vx', 0),
                broadcast('sfx_switch'),
            ]),
        ])


# the objects descriptor's `boss2` slot: the drill interface (story.py's quake lock sets mgz_drill_request 1-3 &
# clears mgz_drill_done; mgz_drill_motion clears the request & sets done once the robotnik left), then the reset,
# respawn, motions, tails' carry & contacts, from act 2's catalog collapse & decoded layout
def create_mgz_boss2(c):
    if not c['has'](2):
        return {'declarations': [], 'procedures': []}
    return _Boss2(c).build()


# the end boss's game fragments (game.py merges them): the arena & tails' carry. MGZ2_Resize: a camera $600-$700 high
# & past $3A00 locks y $6A0 & right $3C80 (reopening under $3A00), at $3C80 the left too & the boss spawns;
# Player_LevelBound keeps sonic in; the tests read the native camera, so braking can't reopen the arena
def _arena_procedures(c):
    if not c['has'](2):
        return []
    bounds = act_bounds(c['view']['halfWidth'])
    in_arena = all_(~(V.camera_native_x < cx(0x3a00)), V.camera_native_y > cy(0x700),
                    ~(V.camera_native_y > cy(0x600)))
    return [procedure('mgz_boss2_arena_tick', [
        when(V.mgz_boss2_arena.eq(0), [when(in_arena, [
            V.mgz_boss2_arena.set(1), V.s3k_cam_min_y.set(cy(0x6a0)), V.s3k_cam_max_y.set(cy(0x6a0)),
            V.s3k_cam_max_x.set(cx(0x3c80)), V.s3k_boss_camera_lock.set(1),
        ])]),
        when(V.mgz_boss2_arena.eq(1), [when(V.camera_native_x < cx(0x3a00), [
            V.mgz_boss2_arena.set(0), bounds['minY'], bounds['maxY'], bounds['maxX'], V.s3k_boss_camera_lock.set(0),
        ], else_=[when(~(V.camera_native_x < cx(0x3c80)), [
            V.mgz_boss2_arena.set(2), V.s3k_cam_min_x.set(cx(0x3c80)), V.mgz_boss2_spawn.set(1),
        ])])]),
        when(V.mgz_boss2_arena.eq(2), level_bound(bound_left(), bound_right())),
        _tails_results(c),
    ])]


# sub_86984 starts the flying capsule's results for a player 1 tails w/o his standing; adaptation: the engine's results
# start once he stands, so tails flying himself (Tails_CPU $1C-$1E) counts as standing, as a held or carried sonic does,
# his flight dropped (s3k_char_clear) for the results' hold
def _tails_results(c):
    if not characters_live(c['view']):
        return []
    flying = all_(_tails_p1(), V.s3k_cpu_routine > 0x19, V.s3k_transition_state.eq(2), V.s3k_transition_lock.eq(0))
    return when(flying, [call('s3k_char_clear'), V.grounded.set(1)])


boss2_game = {
    'gameProcedures': _arena_procedures,
    # s3k_load_act just set this stage's kill line, so a lift left over from an earlier run (the clear panel, a game
    # over or the pause's QUIT end w/o a reset) is dropped & mgz_boss2_reset can't put act 2's line into act 1
    'stageStart': lambda c: [V.mgz_boss2_kill_lifted.set(0)] if c['has'](2) else [],
    'playTail': lambda c: for_act(c['acts'], 2, [call('mgz_boss2_arena_tick')]),
    'bossPlayerTick': lambda c: for_act(c['acts'], 2, [call('mgz_boss2_player_tick')]),
    # what the story sprites & the background draw beside the blended camera, sonic & listed rows blends w/ them
    # detail: zones/marble-garden/docs/NOTES.md#boss2_game
    'blend': lambda c: {
        'scalars': ['mgz2_bg_fly_x', *BLEND_SCALARS],
        'rows': [c['tailsRow']], 'lists': {'mgz_collapse_offset': list(range(1, 11))},
    } if c['has'](2) else {},
}
