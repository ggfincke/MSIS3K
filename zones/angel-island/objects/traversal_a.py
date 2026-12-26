# zones/angel-island/objects/traversal_a.py
# angel island's traversal family a: hollow tree, platforms, vines, ramps & floors

from engine.core.tables import read_table
from engine.core.animate import cx
from engine.core.blocks import L, V, add, broadcast, call, floor, held, list_, repeat, scalar, set_, when
from engine.player.assist import CARRY
from engine.player.characters import CHAR, P2, characters_live
from engine.core.js_compat import js_string
from engine.objects.kinds import oscillator, zone_kinds
from engine.objects.rows import abs_, all_, any_, get, near, on_screen, put
from engine.objects.runtime import hold_pose
from engine.player.physics import reset_air_moves
from zones.angel_island.objects.common import PIECE_STATE, SINE_LIST, level_frame, spawn_piece

owns = [0x03, 0x04, 0x06, 0x09, 0x0a, 0x0c, 0x0e, 0x26, 0x29, 0x2a, 0x51]

# ---- source tables (sonic3k.asm at the skdisasm pin) ----

# byte_20CB6: the collapse fragments' waits in mapping order; piece 0 is the parent, which waits its own $30 from the
# tick after the smash, so it starts moving one tick later than its byte says (49)
COLLAPSE_WAIT = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'COLLAPSE_WAIT', list, 24)
COLLAPSE_HOLD = [wait if k else wait + 1 for k, wait in enumerate(COLLAPSE_WAIT)]
# byte_20E9E: SolidObjectTopSloped2's surface height above y every 2 px across the 120 px top (entries 60-63 unused)
COLLAPSE_SLOPE = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'COLLAPSE_SLOPE', list, 60)
# word_2A8B0: the cork floor's 12 pieces, (x_vel, y_vel) in 8.8, source y down
CORK_SPEED = zone_kinds['cork-floor']['pieces']['aiz']
# AIZTree_PlayerFrames: sonic's mapping frame by (w >> 1) / 11 up the hollow tree
TREE_FRAMES = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'TREE_FRAMES', list, 54)
# byte_22248: the angled hang's frame by ((link angle ^ facing) + 8) >> 4
HANG_FRAMES = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'HANG_FRAMES', list, 16)
# byte_222D4 (every other byte) & byte_222E4: the end spin's frame & its (dx, dy) off the handle, by ((angle + $10) >> 5)
SPIN_FRAMES = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'SPIN_FRAMES', list, 8)
SPIN_OFFSET = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'SPIN_OFFSET', list, 8)


# Ani_AIZDisappearingFloor anims 1 & 2 run together from the period start: the parent frame by tick in its 256 period
FLOOR_FRAMES = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'FLOOR_FRAMES', list, 256)


def _s88(n):
    return n / 256


# Oscillating_table $0A & $1E (OscillateNumDo from OscillateNumInit), read on the stage clock
OSC = {0x0a: oscillator(2, 0x20), 0x1e: oscillator(4, 0x40)}
# the farthest placed ride vine travel ((subtype & $7F) * 16, act 1 row 74), which widens every ride vine's window reach
RIDE_TRAVEL = 0x3b * 16
# the polish catalog's ticks per pose of a held pose, unless it says otherwise
POSE_TICKS = 6

# ---- block helpers ----


# a word angle's high byte (the byte GetSineCosine reads), and that byte signed
def _hi_byte(w):
    return floor(w % 65536 / 256)


def _signed_hi(w):
    return _hi_byte(w) - 256 * ~(_hi_byte(w) < 128)


def _sin_b(b):
    return L[SINE_LIST][b % 256 + 1]


def _cos_b(b):
    return L[SINE_LIST][b % 256 + 65]


# a link's mapping frame, (angle_hi + 4) >> 3
def _link_frame(a):
    return floor((_hi_byte(a) + 4) % 256 / 8)


# sub_22040: the next child sits 16 px along its predecessor's angle a (angle 0 hangs down), from (obj_ax, obj_ay)
def _step_along(a):
    return [
        V.aiz_ta_b.set(_link_frame(a) * 8),
        V.obj_ax.set(V.obj_ax + floor((8 - _sin_b(V.aiz_ta_b)) / 16)),
        V.obj_ay.set(V.obj_ay - floor((_cos_b(V.aiz_ta_b) + 8) / 16)),
    ]


# a row that goes inactive drops its stander (and the sidekick in objects_motion/contacts, outside physics_tick)
def _leave(row, *, partner=None):
    blocks = [put('active', 0, row), when(V.obj_standing.eq(row), [V.obj_standing.set(0)])]
    if partner is not None:
        blocks.append(when(partner.eq(row), [partner.set(0)]))
    return blocks


# a row that is done until the window reloads it moves out of every contact & draw test; home undoes it
def _gone(row):
    return put('x', get('home_x', row) + 100000, row)


# every release frees sonic's z: the press that let go is not read again as a jump
def _free_z():
    return [V.edge_z.set(0), V.z_prev.set(held('jump'))]


def _alive():
    return all_(~V.hurt_active, V.deaths.eq(V.deaths_before))


# ---- per-kind behavior ----


# ObjPlatformCollapse_CreateFragments: the frame advances by 2 and each of its 24 pieces leaves the parent's origin,
# piece 0 standing in for the parent, which hides & stays solid for its own wait
def _smash(c):
    return [
        put('state', 2), put('timer', COLLAPSE_WAIT[0]), put('visible', 0), V.aiz_ta_k.set(1),
        repeat(24, [
            *spawn_piece(c, state=PIECE_STATE['collapse-fragment'], frame=(get('frame') + 2) * 100 + (V.aiz_ta_k - 1),
                         x=get('x'), y=get('y'), gravity=_s88(0x38), hold=L.aiz_ta_collapse_hold[V.aiz_ta_k],
                         flip=get('flip')),
            V.aiz_ta_k.change(1),
        ]),
        broadcast('sfx_collapse'),
    ]


# BreakObjectToPieces: the cork floor's 12 pieces (frame 1) fly at once; the parent is piece 0 (cork-parent, its own
# $80 priority) and is gone for good (Delete_Current_Sprite keeps the respawn bit, so active 0)
def _cork_break(c, row, *, sidekick=False):
    parent_step = PIECE_STATE['cork-parent'] - PIECE_STATE['cork-fragment']
    state = PIECE_STATE['cork-fragment'] + parent_step * V.aiz_ta_k.eq(1)
    partner = (V.s3k_p1_obj_standing if sidekick else P2.obj_standing) if characters_live(c['view']) else None
    return [
        V.aiz_ta_k.set(1),
        repeat(12, [
            *spawn_piece(c, state=state, frame=99 + V.aiz_ta_k, x=get('x', row), y=get('y', row),
                         vx=L.aiz_ta_cork_vx[V.aiz_ta_k], vy=L.aiz_ta_cork_vy[V.aiz_ta_k], gravity=_s88(0x18),
                         flip=get('flip', row), step=True),
            V.aiz_ta_k.change(1),
        ]),
        *_leave(row, partner=partner), broadcast('sfx_collapse'),
    ]


# the disappearing floor's period tick, (Level_frame_counter + $34) & $32
def _floor_tick():
    return (level_frame() + get('range')) % 256


# the hollow tree's camera bounds, as native left edges mapped to the view's centre (engine/core/animate.py cx)
TREE_CAMERA_RESTORE = [V.s3k_cam_min_x.set(cx(0x1300)), V.s3k_cam_max_x.set(cx(0x4000))]


# the hollow tree's ride, run by s3k_controlled_tick while aiz_tree holds the tree's row (machinery.py). s3 keeps
# Sonic_MdNormal running (object_control bits 6 & 1), so physics_tick's ground subset runs w/o movement substeps, then
# loc_1F85C's tests & AIZTree_SetPlayerPos override his position & speed; aiz_tree_w is the 16.16 climb $30
def tree_ride(*, chars=False):
    def tree(name):
        return get(name, V.aiz_tree)

    # AIZTree_FallOff: airborne, unrolled, off the tree; x_vel & y_vel halve (it can run twice in one tick)
    fall_off = tree_fall_off()
    last_frame = len(TREE_FRAMES) - 1
    restore_camera = [when(~V.s3k_p2_pass, TREE_CAMERA_RESTORE)] if chars else TREE_CAMERA_RESTORE
    # AIZTree_SetPlayerPos (only while the tree holds him, Status_OnObj): w climbs by the ground speed; x circles the
    # trunk at radius 112 over two turns per $400, y rises 256 px per $400, and the speeds are the step
    set_pos = when(V.aiz_tree > 0, [
        V.aiz_tree_w.change(V.ground_speed),
        when(V.aiz_tree_w < 0, fall_off, else_=[
            when(~(floor(V.aiz_tree_w) < 0x400), restore_camera),
            V.aiz_ta_b.set(floor(floor(V.aiz_tree_w) / 2)),
            V.aiz_ta_w0.set(V.player_x), V.player_x.set(tree('x') + floor(_sin_b(V.aiz_ta_b) * 0x7000 / 65536)),
            V.vx.set(V.player_x - V.aiz_ta_w0),
            V.aiz_ta_w0.set(V.player_y), V.player_y.set(tree('y') - 0x90 + floor(floor(V.aiz_tree_w) / 4)),
            V.vy.set(V.player_y - V.aiz_ta_w0),
            V.aiz_ta_b.set(floor(V.aiz_ta_b / 11)), when(V.aiz_ta_b > last_frame, [V.aiz_ta_b.set(last_frame)]),
            V.aiz_tree_frame.set(L.aiz_ta_tree_frames[V.aiz_ta_b + 1]),
        ]),
    ])
    return [
        # physics_tick's head for the ground move: no boost carried over, the jump buffer counted & armed
        V.boost_active.set(0), when(V.jump_buffer > 0, [V.jump_buffer.change(-1)]), when(V.edge_z, [V.jump_buffer.set(6)]),
        when(V.grounded, [call('physics_ground_input')]),
        when(~(abs_(V.ground_speed) < 6), [
            when(V.grounded, [
                # grounded: py - ty + $90 within 0..$130, so the upper exit comes once w passes $480
                V.aiz_ta_w0.set(tree('y') - V.player_y + 0x90),
                when(all_(~(V.aiz_ta_w0 < 0), ~(V.aiz_ta_w0 > 0x130)), [set_pos], else_=fall_off),
            ], else_=[
                # he jumped (Sonic_Jump keeps ground_vel): clamped inside the trunk, then off
                when(V.player_x < 0x2c99, [V.player_x.set(0x2c99), V.vx.set(4)]),
                when(~(V.player_x < 0x2d66), [V.player_x.set(0x2d66), V.vx.set(-4)]),
                fall_off,
            ]),
        ], else_=[
            # under 6: off once w reaches $400, else one last step first
            when(~(floor(V.aiz_tree_w) < 0x400), fall_off, else_=[set_pos, fall_off]),
        ]),
    ]


def tree_fall_off():
    return [
        V.grounded.set(0), V.rolling.set(0), V.obj_standing.set(0), V.aiz_tree.set(0), V.vx.set(V.vx * 0.5),
        V.vy.set(V.vy * 0.5), *_free_z(),
    ]


# a vine handle's hold, run by s3k_controlled_tick while aiz_vine holds a handle row (machinery.py): sub_220C2's held
# branch in order: forced release ($81), release off screen or hurt, a/b/c jump-off (the end spin's tangent launch, else
# half the last step), else the hang or spin offset. state is p1's grab byte (vx p2's), timer the vine's $30, row - 1 the angle
def vine_hold(*, view, chars=False):
    def handle(name):
        return get(name, V.aiz_ta_h)

    def link(name):
        return get(name, V.aiz_ta_h - 1)

    release = vine_release(chars=chars)
    off_screen = ((abs_(V.player_x - V.camera_x) > view['halfWidth'] + 24)
                  | (abs_(V.player_y - V.camera_y) > view['height'] / 2 + 24))
    # the end spin's link angle, negated when sonic faces left
    spin_index = [
        V.aiz_ta_b.set(_hi_byte(link('vx'))), when(V.facing < 0, [V.aiz_ta_b.set((256 - V.aiz_ta_b) % 256)]),
        V.aiz_ta_b.set(floor((V.aiz_ta_b + 0x10) % 256 / 32)),
    ]
    jump_off = [
        when(handle('timer').eq(1), [
            # loc_2215C: 8 px/tick along the last link's angle
            V.aiz_ta_b.set(_hi_byte(link('vx'))), V.vx.set(_cos_b(V.aiz_ta_b) * 8 / 256),
            V.vy.set(_sin_b(V.aiz_ta_b) * -8 / 256),
        ], else_=[
            # half the handle's last step, held left/right overriding x at 2, then 3.5 up
            V.vx.set((handle('x') - handle('origin_x')) / 2), V.vy.set((handle('y') - handle('origin_y')) / 2),
            when(held('left'), [V.vx.set(-2)]), when(held('right'), [V.vx.set(2)]), V.vy.change(3.5),
        ]),
        # loc_22136: airborne in the jump roll w/ jumping set
        V.ground_speed.set(V.vx), V.grounded.set(0), V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1),
        V.player_pose.set('jump'), *release,
    ]
    spin_frame = V.aiz_vine_spin_frame.set(L.aiz_ta_spin_frames[V.aiz_ta_b + 1])
    hang = [
        V.vx.set(0), V.vy.set(0),
        when(handle('timer').eq(0), [V.player_x.set(handle('x')), V.player_y.set(handle('y') - 0x14)], else_=[
            # loc_22258: the whole-body spin, offset from the handle by byte_222E4 (x mirrored facing left)
            *spin_index,
            V.player_x.set(handle('x') + L.aiz_ta_spin_dx[V.aiz_ta_b + 1] * V.facing),
            V.player_y.set(handle('y') - L.aiz_ta_spin_dy[V.aiz_ta_b + 1]),
            when(~V.s3k_p2_pass, [spin_frame]) if chars else spin_frame,
        ]),
    ]
    pulley_broke = ((V.s3k_p2_pass & handle('vx').eq(129)) | (~V.s3k_p2_pass & handle('state').eq(129))) \
        if chars else handle('state').eq(129)
    died = (~V.s3k_p2_pass & ~V.deaths.eq(V.deaths_before)) if chars else ~V.deaths.eq(V.deaths_before)
    return [
        V.aiz_ta_h.set(V.aiz_vine),
        when(pulley_broke, [
            # loc_2217E: the pulley broke away; he drops at (3, 2 down), not curled
            V.vx.set(3), V.vy.set(-2), V.ground_speed.set(3), V.grounded.set(0), *release,
        ], else_=[when(any_(off_screen, V.hurt_active, died), release, else_=[
            when(V.edge_z, jump_off, else_=hang),
        ])]),
    ]


# loc_22190: the handle lets go (state/cooldown for p1, vx/vy ready tick for p2) w/ the 60-tick regrab cooldown
def vine_release(*, chars=False):
    p1 = [put('state', 0, V.aiz_vine), put('cooldown', 60, V.aiz_vine)]
    handle_clear = [when(V.s3k_p2_pass, [put('vx', 0, V.aiz_vine), put('vy', V.stage_ticks + 60, V.aiz_vine)],
                         else_=p1)] if chars else p1
    return [*handle_clear, V.aiz_vine.set(0), *_free_z()]


# the vine handles of both vine kinds share sub_220C2
HANDLES = ['ride-vine-handle', 'giant-vine-handle']
# the kinds whose machineryMotion this family emits (objects.py gates the zone's machinery motion on them)
MOTION_KINDS = ['hollow-tree', 'collapsing-platform', 'ride-vine', 'giant-vine', 'disappearing-floor', 'cork-floor',
                'platform']
# the kinds object_contacts' machinery pass tests, behind one list lookup per nearby row
CONTACT_KINDS = [*HANDLES, 'hollow-tree', 'twisted-ramp', 'cork-floor']


# the kinds whose init only sets a row width
_PLAIN_WIDTH = read_table('zones/angel-island/assets/tables/objects-traversal_a.json', '_PLAIN_WIDTH', dict, 4)


def _init_row(row, o, act=None, **_):
    kind = row['kind']
    if kind in _PLAIN_WIDTH:
        row['width'] = _PLAIN_WIDTH[kind]
    # subtype is the mapping frame (0 & 1 are the intact frames); SolidObjectTopSloped2's half width $3C, its top the
    # slope's highest point (platformContactHead slopes it)
    if kind == 'collapsing-platform':
        if o['subtype'] > 1:
            raise ValueError('Angel Island collapsing platform subtype ' + js_string(o['subtype']) + ' has no mapping frame')
        row.update(width=60, top=0x1f, frame=o['subtype'])
    if kind == 'ride-vine':
        row.update(range=(o['subtype'] & 0x7f) * 16, frame=0x21, width=8, top=8)
        if row['range'] > RIDE_TRAVEL:
            raise ValueError('Angel Island ride vine travel ' + js_string(row['range']) + ' passes the family travel '
                             + js_string(RIDE_TRAVEL))
    if kind == 'giant-vine':
        row.update(frame=0x21, width=8, top=8)
    # word_1E854's half span by bits 0-1; bit 2 vertical; width_pixels $80 sizes its load reach
    if kind == 'auto-spin':
        if o['subtype'] & 0x40:
            raise ValueError('Angel Island auto-spin subtype bit 6 (wall grounding) is not modelled')
        row.update(range=read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'AUTO_SPIN_SPANS', list, 4)[o['subtype'] & 3], state=(o['subtype'] >> 2) & 1, timer=-1, width=0x80)
    # word_2A232's mask by subtype & $F (only n = 7, the 256-tick period, is placed); phase (subtype >> 4) << (n - 3)
    if kind == 'disappearing-floor':
        n = o['subtype'] & 15
        if n != 7:
            raise ValueError('Angel Island disappearing floor period ' + js_string(n) + ' is not modelled')
        row.update(range=(o['subtype'] >> 4) << (n - 3), timer=-1, width=0x20, top=0x18, visible=0)
    # SolidObjectFull d1 $10 + $B over the act's height_pixels
    if kind == 'cork-floor':
        zone_kinds['cork-floor']['init'](row, o, {'width': 0x10, 'top': 0x2c if act == 2 else 0x28})
    # Obj_FloatingPlatform's $2x size row: SolidObjectTop d3 $15
    if kind == 'platform':
        zone_kinds['platform']['init'](row, o, {'top': 0x15})


def _child_rows(row, o, act, *, rows, **_):
    parent = len(rows)
    # loc_21CD0: link 1 at the pulley & each later child 16 px lower at load; the handle last
    if row['kind'] == 'ride-vine':
        for k in range(1, 5):
            y = row['y'] - 16 * (k - 1)
            rows.append({**row, 'kind': 'ride-vine-link', 'parent': parent, 'subtype': k, 'frame': 0, 'y': y,
                         'origin_y': y, 'range': 0})
        rows.append({**row, 'kind': 'ride-vine-handle', 'parent': parent, 'subtype': 5, 'frame': 0x20, 'y': row['y'] - 64,
                     'origin_y': row['y'] - 64, 'range': 0})
        # subtype bit 7: the pulley that breaks off draws Map_AnimatedStillSprites, so it is its own row
        if o['subtype'] & 0x80:
            rows.append({**row, 'kind': 'ride-vine-pulley', 'parent': parent, 'subtype': 6, 'frame': 0, 'visible': 0,
                         'range': 0})
    if row['kind'] == 'giant-vine':
        links = o['subtype'] & 15
        for k in range(1, links + 1):
            y = row['y'] - 16 * (k - 1)
            rows.append({**row, 'kind': 'giant-vine-link', 'parent': parent, 'subtype': k, 'frame': 0, 'y': y,
                         'origin_y': y})
        rows.append({**row, 'kind': 'giant-vine-handle', 'parent': parent, 'subtype': links + 1, 'frame': 0x20,
                     'y': row['y'] - 16 * links, 'origin_y': row['y'] - 16 * links})
    # the splash is SolidObjectFull d1 $2B (half width $20), d2 $18
    if row['kind'] == 'disappearing-floor':
        rows.append({**row, 'kind': 'disappearing-floor-splash', 'parent': parent, 'subtype': 0, 'frame': 0, 'timer': 0,
                     'visible': 1, 'width': 0x20, 'top': 0x18, 'range': 0})


def _declarations_after_springs(c):
    live = c['live']

    def has(*kinds):
        return any(live(kind) for kind in kinds)

    return [
        *[scalar(id) for id in ['aiz_ta_b', 'aiz_ta_h', 'aiz_ta_k', 'aiz_ta_l', 'aiz_ta_step', 'aiz_ta_w0']],
        # the hollow tree: its climb, sonic's source frame, Events_fg_4, the reveal's done flag & driver ticks
        *([*[scalar(id) for id in ['aiz_tree_w', 'aiz_tree_frame', 'aiz_tree_fg4', 'aiz_tree_done', 'aiz_tree_driver']],
           list_('aiz_ta_tree_frames', TREE_FRAMES)] if has('hollow-tree') else []),
        # AIZ_vine_angle (never cleared by a level load) & the end spin's source frame (the trig is common.py SINE_LIST)
        *([scalar('aiz_vine_angle')] if has('giant-vine') else []),
        *([scalar('aiz_vine_spin_frame'), list_('aiz_ta_hang_cells', [f - 0x90 for f in HANG_FRAMES]),
           list_('aiz_ta_spin_frames', SPIN_FRAMES), list_('aiz_ta_spin_dx', [x for x, _ in SPIN_OFFSET]),
           list_('aiz_ta_spin_dy', [y for _, y in SPIN_OFFSET])] if has('ride-vine', 'giant-vine') else []),
        # spin_dash_flag (0, 1, $81) for the engine's forced roll, and the twisted ramp's flip_angle
        *([scalar('aiz_forced_roll')] if has('auto-spin', 'ride-vine', 'giant-vine') else []),
        *([scalar('aiz_tumble')] if has('twisted-ramp') else []),
        *([list_('aiz_ta_collapse_hold', COLLAPSE_HOLD), list_('aiz_ta_collapse_slope', COLLAPSE_SLOPE[:60])]
          if has('collapsing-platform') else []),
        *([list_('aiz_ta_cork_vx', [_s88(x) for x, _ in CORK_SPEED]),
           list_('aiz_ta_cork_vy', [-_s88(y) for _, y in CORK_SPEED])]
          if has('cork-floor') else []),
        *([list_('aiz_ta_floor_frames', FLOOR_FRAMES)] if has('disappearing-floor') else []),
        # Oscillating_table $0A & $1E on the stage clock, as marble garden's platforms read them
        *([list_('aiz_osc_0a', OSC[0x0a]), list_('aiz_osc_1e', OSC[0x1e])] if has('platform') else []),
    ]


# the scalars a fresh layout (a new run, or the respawn's reveal) clears: the tree's chunks unswap
TREE_RESETS = ['aiz_tree_fg4', 'aiz_tree_done', 'aiz_tree_driver', 'aiz_world_tree_event']


# release cpu tails's vine or hollow-tree carrier state outside the player-2 swap
def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    live = c['live']
    vines = live('ride-vine-handle') or live('giant-vine-handle')
    tree = live('hollow-tree')
    clear_pose = [
        P2.obj_controlled.set(0), P2.obj_player_pose.set(''),
        P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
    ]
    return [
        when(P2.aiz_vine > 0, [
            put('vx', 0, P2.aiz_vine), P2.aiz_vine.set(0), *clear_pose,
        ]) if vines else [],
        when(P2.aiz_tree > 0, [
            P2.aiz_tree.set(0), P2.aiz_tree_w.set(0), P2.aiz_tree_frame.set(0), *clear_pose,
        ]) if tree else [],
    ]


def _partner_left(c):
    if not characters_live(c['view']):
        return []
    return [when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c))]


# a new run (objects_reset) reloads the layout: the tree's chunks unswap & the pool empties
def _reset_tail(c):
    # * the one nested list stays nested: js returns [blocks or []] as is
    return [[set_(id, 0) for id in TREE_RESETS] if c['live']('hollow-tree') else [], *_reset_partner(c)]


# ? s3's death reloads the level, so the tree's chunk swap undoes; the port's respawn keeps rows, and this follows
# the source for the reveal only
def _respawn_tail(c):
    return [[set_(id, 0) for id in TREE_RESETS] if c['live']('hollow-tree') else [], *_reset_partner(c)]


def _home_resets(c):
    live, kind_is = c['live'], c['rowIs']
    chars = characters_live(c['view'])
    handles = [kind for kind in HANDLES if live(kind)]
    return [
        when(kind_is('collapsing-platform'), [put('visible', 1)]) if live('collapsing-platform') else [],
        [
            when(kind_is('ride-vine', 'ride-vine-handle'), [put('visible', 1)]),
            when(kind_is('ride-vine-pulley'), [put('visible', 0)]),
        ] if live('ride-vine') else [],
        # the load checks wait for the row's first tick in the window
        when(kind_is('auto-spin', 'disappearing-floor'), [put('timer', -1)])
        if live('auto-spin') or live('disappearing-floor') else [],
        when(kind_is('auto-spin'), [put('vx', -1)]) if chars and live('auto-spin') else [],
        when(kind_is(*handles) & P2.aiz_vine.eq(V.obj_i), [
            P2.aiz_vine.set(0), P2.obj_controlled.set(0), P2.obj_player_pose.set(''),
            P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
        ]) if chars and handles else [],
    ]


def _row_each(c):
    on_kind, live = c['onKind'], c['live']
    # sub_1E8C6 / sub_1EA14 per tick on every live row in the window, so the latch tracks sonic at any distance; the
    # line's own axis decides the side, the other axis the +-span range (vertical's x range is [x - span, x + span)).
    # add(0, test) turns each test into the 0 or 1 the latch compares
    past = when(get('state').eq(0), [V.aiz_ta_b.set(add(0, ~(V.player_x < get('x'))))],
                else_=[V.aiz_ta_b.set(add(0, ~(V.player_y > get('y'))))])
    in_range = when(get('state').eq(0), [
        V.aiz_ta_k.set(add(0, all_(~(V.obj_player_dy < -1 * get('range')), V.obj_player_dy < get('range')))),
    ], else_=[
        V.aiz_ta_k.set(add(0, all_(V.obj_player_dx > -1 * get('range'), ~(V.obj_player_dx > get('range'))))),
    ])

    def bit(n):
        return (floor(get('subtype') / n) % 2).eq(1)

    # loc_1E9B6: the roll starts unless he already rolls (the +5 y is the 19 -> 14 radius change the port's fixed
    # radius has no use for)
    roll_start = when(~V.rolling, [V.rolling.set(1), broadcast('sfx_roll')])

    # the forced roll on & the roll; horizontal triggers also set ground_vel +-$580
    def spin_on(speed):
        return [
            when(~bit(16), [
                when(get('state').eq(0), [V.ground_speed.set(speed)]), V.aiz_forced_roll.set(1),
                when(bit(128), [V.aiz_forced_roll.set(129)]),
            ]),
            roll_start,
        ]

    spin_off = when(~bit(16), [V.aiz_forced_roll.set(0)])

    def crossing(forward):
        return when(all_(V.aiz_ta_k.eq(1), ~bit(32) | V.grounded), [
            when(get('flip').eq(1 if forward else -1), spin_on(5.5 if forward else -5.5), else_=[spin_off]),
        ])

    return [
        on_kind('auto-spin', [
            past,
            # creation: the latch is 1 when he is strictly past the line
            when(get('timer').eq(-1), [
                when(get('state').eq(0), [put('timer', add(0, V.player_x > get('x')))],
                     else_=[put('timer', add(0, V.player_y < get('y')))]),
            ]),
            when(get('timer').eq(0), [when(V.aiz_ta_b.eq(1), [put('timer', 1), in_range, crossing(True)])],
                 else_=[when(V.aiz_ta_b.eq(0), [put('timer', 0), in_range, crossing(False)])]),
        ]) if live('auto-spin') else [],
        # the tree's $38 only counts beside sonic (machineryMotion), so a count still pending once he is out of that
        # reach ends at once w/ the bounds back, as the source's always-running timer would have by then
        on_kind('hollow-tree', [when(all_(~V.aiz_tree.eq(V.obj_i), get('timer') > 0, ~near(800, 560)),
                                     [put('timer', 0), *TREE_CAMERA_RESTORE])]) if live('hollow-tree') else [],
        # Obj_AIZDisappearingFloor's init: a row loading mid-cycle (p in 1..199) starts on frame 5 & spawns its splash
        # at once, which differs from the table only before tick 8; one loading in 200..211 shows nothing until the wrap
        when(get('timer').eq(-1), [on_kind('disappearing-floor', [
            put('timer', 0), V.aiz_ta_k.set(_floor_tick()), put('state', 0),
            when(all_(V.aiz_ta_k > 0, V.aiz_ta_k < 8), [put('state', 2)]),
            when(all_(~(V.aiz_ta_k < 200), V.aiz_ta_k < 212), [put('state', 1)]),
        ])]) if live('disappearing-floor') else [],
    ]


def _machinery_motion(c, K=None):
    on_kind, live = c['onKind'], c['live']
    chars = characters_live(c['view'])

    def child(k):
        return V.obj_i + k

    # rows obj_i+1 .. +n are the links (link k at L + (k-1)S, link 1 at the parent), obj_i+n+1 the handle 16 px past
    # link n; the handle keeps its last differing x & y and hides while held in a spin
    def place_chain(n):
        held_handle = (get('state', V.obj_j) > 0) | (get('vx', V.obj_j) > 0) if chars else (get('state', V.obj_j) > 0)
        return [
            V.obj_ax.set(floor(get('x'))), V.obj_ay.set(floor(get('y'))), V.obj_phase.set(V.aiz_ta_l), V.obj_j.set(child(1)),
            repeat(n, [
                put('x', V.obj_ax, V.obj_j), put('y', V.obj_ay, V.obj_j), put('vx', V.obj_phase, V.obj_j),
                put('frame', _link_frame(V.obj_phase), V.obj_j),
                *_step_along(V.obj_phase), V.obj_phase.set(V.obj_phase + V.aiz_ta_step), V.obj_j.change(1),
            ]),
            when(~get('x', V.obj_j).eq(V.obj_ax), [put('origin_x', get('x', V.obj_j), V.obj_j)]),
            when(~get('y', V.obj_j).eq(V.obj_ay), [put('origin_y', get('y', V.obj_j), V.obj_j)]),
            put('x', V.obj_ax, V.obj_j), put('y', V.obj_ay, V.obj_j),
            put('visible', 1 - (held_handle & (get('timer', V.obj_j) > 0)), V.obj_j),
        ]

    # link 1's own sway: $38 (its timer) steps by `rate` and $3A = sin($38 hi) * `scale`, capped at $3FF when scale is 4
    def sway(row, rate, scale):
        return [
            V.aiz_ta_b.set(_hi_byte(get('timer', row))), put('timer', (get('timer', row) + rate) % 65536, row),
            V.aiz_ta_l.set(_sin_b(V.aiz_ta_b) * scale),
            when(V.aiz_ta_l.eq(0x400), [V.aiz_ta_l.set(0x3ff)]) if scale == 4 else [],
        ]

    # the parent's own column, and child k's
    def own(name):
        return get(name)

    def link(k, name):
        return get(name, child(k))

    handle, pulley = child(5), child(6)
    # a settle half-swing (loc_21E6C): the velocity loses 1/16 & $38 steps $40 down to $C00, which ends in the sway
    half_swing = [
        put('timer', link(3, 'timer') - floor(V.aiz_ta_b / 16), child(3)), put('timer', 1 - link(4, 'timer'), child(4)),
        when(own('timer').eq(0xc00), [put('state', 5), put('timer', 0), put('timer', 0, handle)],
             else_=[put('timer', own('timer') - 0x40)]),
    ]

    # the stage clock's read of Oscillating_table entry n
    def osc(n):
        return L[f'aiz_osc_{n:02x}'][V.stage_ticks % len(OSC[n]) + 1]

    # Obj_AIZRideVine, built only for a build that places one (as the js ternary does)
    def ride_vine():
        # loc_21DF2: the broken pulley falls (MoveSprite from (8, 2 down)) & animates; the
        # chain follows it, and once it is off screen the whole vine leaves until the window reloads it
        pulley_falls = when(own('state').eq(2), [
            put('x', get('x', pulley) + get('vx', pulley), pulley), put('y', get('y', pulley) + get('vy', pulley), pulley),
            put('vy', get('vy', pulley) - _s88(0x38), pulley),
            put('frame', 5 + floor(get('timer', pulley) / 4) % 4, pulley), put('timer', get('timer', pulley) + 1, pulley),
            put('x', get('x', pulley)), put('y', get('y', pulley)),
            when(~on_screen(c, 8, 12, pulley), [put('state', 6), *[_gone(child(k)) for k in range(7)]]),
        ])
        # loc_21E6C: the damped pendulum on $42 (link 2's timer) w/ velocity $44 (link 3's) and acceleration $38 hi;
        # $2E (link 4's) is the half-swing's direction
        settles = when(own('state').eq(4), [
            V.aiz_ta_k.set(floor(own('timer') / 256)),
            when(link(4, 'timer').eq(0), [
                V.aiz_ta_b.set(link(3, 'timer') + V.aiz_ta_k), put('timer', V.aiz_ta_b, child(3)),
                put('timer', link(2, 'timer') + V.aiz_ta_b, child(2)),
                when(~(_signed_hi(link(2, 'timer')) < 0), half_swing),
            ], else_=[
                V.aiz_ta_b.set(link(3, 'timer') - V.aiz_ta_k), put('timer', V.aiz_ta_b, child(3)),
                put('timer', link(2, 'timer') + V.aiz_ta_b, child(2)),
                when(_signed_hi(link(2, 'timer')) < 0, half_swing),
            ]),
            put('vx', link(2, 'timer')), put('vy', floor(link(2, 'timer') / 8)),
        ])
        # loc_21E14: the end spin turns the angle by $400 - 2|angle hi| a tick; once nobody holds & the handle hangs
        # within 8 of straight down, it settles
        handle_free = get('state', handle).eq(0) & get('vx', handle).eq(0) if chars else get('state', handle).eq(0)
        spins = when(own('state').eq(3), [
            put('vx', (own('vx') - (own('vy') - 2 * abs_(_signed_hi(own('vx'))))) % 65536),
            when(all_(handle_free, (_hi_byte(own('vx')) + 8) % 256 < 16), [
                put('state', 4), put('timer', 0, child(2)), put('timer', -0x300, child(3)), put('timer', 0x1000),
                put('timer', 0, child(4)), put('timer', 2, handle),
            ]),
        ])
        # loc_21D4C: 8 right & 2 down a tick to its end x; bit 7 breaks the pulley (a holder is forced off, $81), else
        # the end spin starts w/ a rigid chain
        slides = when(own('state').eq(1), [
            put('x', own('x') + 8), put('y', own('y') - 2),
            when(~(own('x') < own('home_x') + own('range')), [
                when(~(own('subtype') < 128), [
                    put('state', 2), put('visible', 0), put('x', own('x'), pulley), put('y', own('y'), pulley),
                    put('vx', 8, pulley), put('vy', -2, pulley), put('timer', 0, pulley), put('frame', 0, pulley),
                    put('visible', 1, pulley),
                    when(get('state', handle) > 0, [put('state', 129, handle)]),
                    when(get('vx', handle) > 0, [put('vx', 129, handle)]) if chars else [],
                ], else_=[put('state', 3), put('vx', 0), put('vy', 0x400), put('timer', 1, handle)]),
            ]),
        ])
        grabbed = (get('state', handle) > 0) | (get('vx', handle) > 0) if chars else (get('state', handle) > 0)
        return [
            pulley_falls,
            # loc_21F0A: the idle sway at the end, angle = $3A = sin($38 hi) * 4
            when(own('state').eq(5), [*sway(V.obj_i, 0x200, 4), put('vx', V.aiz_ta_l), put('vy', V.aiz_ta_l)]),
            settles,
            spins,
            slides,
            # loc_21D28: a grab starts the slide, link 1's sway restarting from 0
            when(all_(own('state').eq(0), grabbed), [put('state', 1), put('timer', 0, child(1))]),
            # link 1's angle L & the chain's step S: its own sway before the end (idle +-4, sliding +-8), the parent's
            # angle after it (rigid in the spin, $42 >> 3 settling, the sway's angle swaying)
            when(own('state') < 3, [
                when(own('state').eq(0), sway(child(1), 0x200, 4), else_=sway(child(1), 0x100, 8)),
                put('vy', V.aiz_ta_l, child(1)), V.aiz_ta_step.set(V.aiz_ta_l),
            ], else_=[
                V.aiz_ta_l.set(own('vx')), V.aiz_ta_step.set(own('vy')), when(own('state').eq(3), [V.aiz_ta_step.set(0)]),
            ]),
            when(~own('state').eq(6), place_chain(4)),
        ]
    standing = V.obj_standing.eq(V.obj_i)
    if chars:
        standing = standing | (V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i))
    return [
        # Obj_FloatingPlatform's movement indexes 1-4 on the stage clock, as marble garden's
        zone_kinds['platform']['motion'](c, osc) if live('platform') else [],
        # Obj_CollapsingPlatform: a stand (seen the tick after the contact) latches it; $38 counts 7 down & the 8th tick
        # smashes it; the parent stays solid for its $30, then drops its rider and falls w/ its piece
        on_kind('collapsing-platform', [
            when(own('state').eq(2), [put('timer', own('timer') - 1), when(own('timer') < 1, [
                put('state', 3), when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)]),
                when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)]) if chars else [],
                _gone(V.obj_i),
            ])]),
            when(own('state').eq(1), [when(own('timer').eq(0), _smash(c), else_=[put('timer', own('timer') - 1)])]),
            when(all_(own('state').eq(0), standing), [put('state', 1), put('timer', 7)]),
        ]) if live('collapsing-platform') else [],
        # Obj_AIZRideVine: each state's step runs in this order so a state entered this tick steps from the next
        on_kind('ride-vine', ride_vine()) if live('ride-vine') else [],
        # Obj_AIZGiantRideVine: link 1's angle is sin(AIZ_vine_angle hi + the subtype's phase) * $2C, its $3A that >> 3;
        # the anchor never moves
        on_kind('giant-vine', [
            V.aiz_ta_l.set(_sin_b(_hi_byte(V.aiz_vine_angle) + floor(own('subtype') / 16) * 16) * 0x2c),
            V.aiz_ta_step.set(floor(V.aiz_ta_l / 8)),
            V.aiz_ta_k.set(own('subtype') % 16), place_chain(V.aiz_ta_k),
        ]) if live('giant-vine') else [],
        # Obj_AIZHollowTree's loc_1F752: off the tree, $38 (timer) counts down; at 0 the bounds snap back, until then
        # each eases out 4 a tick (or snaps once sonic is on its side of x $2D00)
        on_kind('hollow-tree', [when(all_(~V.aiz_tree.eq(V.obj_i), own('timer') > 0), [
            put('timer', own('timer') - 1),
            when(own('timer').eq(0), TREE_CAMERA_RESTORE, else_=[
                when(~V.s3k_cam_min_x.eq(cx(0x1300)), [when(~(V.player_x < 0x2d00), [V.s3k_cam_min_x.set(cx(0x1300))],
                                                            else_=[V.s3k_cam_min_x.change(-4)])]),
                when(~V.s3k_cam_max_x.eq(cx(0x4000)), [when(V.player_x < 0x2d00, [V.s3k_cam_max_x.set(cx(0x4000))],
                                                            else_=[V.s3k_cam_max_x.change(4)])]),
            ]),
        ])]) if live('hollow-tree') else [],
        # loc_2A2D6: the period start restarts the open animation & sounds when the floor was on screen; the parent's
        # frame follows the period table (or its load state) and the splash is solid from tick 8 until the parent shows
        # frame 3, animating frames 0-3 every 4 ticks from 1
        on_kind('disappearing-floor', [
            V.aiz_ta_k.set(_floor_tick()),
            when(V.aiz_ta_k.eq(0), [put('state', 0), when(on_screen(c, 0x20, 0x18), [broadcast('sfx_waterfall_splash')])]),
            when(all_(own('state').eq(2), ~(V.aiz_ta_k < 8)), [put('state', 0)]),
            when(own('state').eq(0), [
                put('frame', L.aiz_ta_floor_frames[V.aiz_ta_k + 1]),
                V.aiz_ta_b.set(add(0, all_(~(V.aiz_ta_k < 8), V.aiz_ta_k < 204))),
            ], else_=[put('frame', 5 * own('state').eq(2)), V.aiz_ta_b.set(add(0, own('state').eq(2)))]),
            put('visible', add(0, own('frame') > 0)),
            when(V.aiz_ta_b.eq(1), [
                when(get('state', child(1)).eq(0), [put('state', 1, child(1)), put('timer', 0, child(1))],
                     else_=[put('timer', get('timer', child(1)) + 1, child(1))]),
                put('active', 1, child(1)), put('frame', (1 + floor(get('timer', child(1)) / 4)) % 4, child(1)),
            ], else_=[put('state', 0, child(1)), *_leave(child(1), partner=P2.obj_standing if chars else None)]),
        ]) if live('disappearing-floor') else [],
        # loc_2A502 / loc_2A618 snapshot before the solid call: the roll (anim 2) & Chain_bonus_counter for the top
        # break, and a fresh bottom-hit flag for the bottom break; p2's pre-solid roll rides in contact_face
        [
            zone_kinds['cork-floor']['snapshot'](c),
            on_kind('cork-floor', [when(get('subtype') > 0, [put('contact_face', add(0, P2.rolling))])]) if chars else [],
        ] if live('cork-floor') else [],
    ]


# the pieces fly once a tick wherever they are
def _platform_contact_head(c):
    live = c['live']
    row = V.obj_platform_row

    def at(name):
        return get(name, row)

    return [
        # SolidObjectTopSloped2: the surface over byte_20E9E at (px - x + 60) >> 1, mirrored when flipped
        when(c['rowIs']('collapsing-platform', index=row), [
            V.aiz_ta_k.set(floor(V.player_x - at('x') + 60)), when(at('flip').eq(-1), [V.aiz_ta_k.set(119 - V.aiz_ta_k)]),
            V.aiz_ta_k.set(floor(V.aiz_ta_k / 2)), when(V.aiz_ta_k < 0, [V.aiz_ta_k.set(0)]),
            when(V.aiz_ta_k > 59, [V.aiz_ta_k.set(59)]),
            V.obj_platform_top.set(V.obj_platform_top - at('top') + L.aiz_ta_collapse_slope[V.aiz_ta_k + 1]),
        ]) if live('collapsing-platform') else [],
        # loc_2A618's bottom contact: the solid's ceiling crossing that follows this head, recorded w/ the speed it zeroes
        zone_kinds['cork-floor']['bottomHit'](c, row, V.aiz_ta_w0) if live('cork-floor') else [],
    ]


# sub_24D9A launches either grounded rider moving into the ramp at 4 px/tick or faster
def _ramp_contact(c, *, sidekick=False):
    if not c['live']('twisted-ramp'):
        return []
    ready = all_(V.grounded, V.obj_controlled.eq(0), ~V.hurt_active if sidekick else _alive(),
                 ~(16 - V.obj_player_dx < 0), 16 - V.obj_player_dx < 0x20, ~(V.obj_player_dy < -0x14),
                 ~(V.obj_player_dy > 0x20), ~(V.vx * get('flip') < 4))
    return c['onKind']('twisted-ramp', [when(ready, [
        V.vx.change(4 * get('flip')), V.launch_preserve_vx.set(1), V.launch_vy.set(7), call('physics_launch'),
        V.vy.set(7), V.rolling.set(0), V.player_pose.set('fall'), V.obj_standing.set(0),
        [] if sidekick else V.aiz_tumble.set(1),
    ])])


def _machinery_contact(c):
    on_kind, is_, live = c['onKind'], c['is'], c['live']
    kinds = [kind for kind in CONTACT_KINDS if live(kind)]
    if not kinds:
        return []
    handles = [kind for kind in HANDLES if live(kind)]
    return [when(is_(*kinds), [
        # loc_222F4: a free handle takes sonic in its box (px - hx + 16 in 0..31, py - hy in 0..23, source y down) once
        # its cooldown is out, unless something else holds him; no airborne test. he hangs 20 px under it; the grab
        # drops any in-flight air move on the same tick & re-arms air moves for release
        when(is_(*handles), [when(all_(get('state').eq(0), get('cooldown').eq(0), V.obj_controlled.eq(0), V.aiz_vine.eq(0),
                                       V.aiz_tree.eq(0), _alive(),
                                       ~(16 - V.obj_player_dx < 0), 16 - V.obj_player_dx < 32,
                                       ~(V.obj_player_dy < 0), V.obj_player_dy < 0x18), [
            *reset_air_moves(),
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.player_x.set(get('x')), V.player_y.set(get('y') - 0x14),
            V.aiz_forced_roll.set(0), V.spin_charge.set(0), V.grounded.set(0), V.rolling.set(0), V.obj_standing.set(0),
            V.player_pose.set('fall'),
            put('state', 1), V.aiz_vine.set(V.obj_i), V.obj_controlled.set(1), *_free_z(), broadcast('sfx_grab'),
        ])]) if handles else [],
        # sub_1F7CE: grounded, px in [tx - 16, tx + 48), py - ty in -$5A..$A0, x_vel at least 6 (rightward), free; he
        # rides (RideObject_SetRide: angle 0, y_vel 0, ground_vel = x_vel), the reveal driver starts and the camera
        # locks on the trunk for $3C ticks after he leaves
        on_kind('hollow-tree', [when(all_(V.aiz_tree.eq(0), V.aiz_vine.eq(0), V.obj_controlled.eq(0), V.grounded, _alive(),
                                          ~(16 - V.obj_player_dx < 0), 16 - V.obj_player_dx < 0x40,
                                          ~(V.obj_player_dy < -0x5a), ~(V.obj_player_dy > 0xa0), ~(V.vx < 6)), [
            V.aiz_tree.set(V.obj_i), V.surface_angle.set(0), V.vy.set(0), V.ground_speed.set(V.vx), V.obj_standing.set(0),
            V.aiz_tree_w.set(0), V.aiz_tree_frame.set(0x69), V.obj_controlled.set(1),
            V.aiz_tree_driver.set(1), V.s3k_cam_min_x.set(cx(0x2c60)), V.s3k_cam_max_x.set(cx(0x2c60)), put('timer', 0x3c),
        ])]) if live('hollow-tree') else [],
        _ramp_contact(c),
        # Obj_CorkFloor's top & bottom breaks, each through this family's piece pool
        zone_kinds['cork-floor']['contact'](c, lambda row: _cork_break(c, row)) if live('cork-floor') else [],
    ])]


# cpu tails contact for angel island's vines, hollow tree, twisted ramp, auto-spin triggers & cork floors
def _machinery_contact_p2(c):
    on_kind, is_, live = c['onKind'], c['is'], c['live']
    handles = [kind for kind in HANDLES if live(kind)]

    def bit(n):
        return (floor(get('subtype') / n) % 2).eq(1)

    past = when(get('state').eq(0), [V.aiz_ta_b.set(add(0, ~(V.player_x < get('x'))))],
                else_=[V.aiz_ta_b.set(add(0, ~(V.player_y > get('y'))))])
    in_range = when(get('state').eq(0), [
        V.aiz_ta_k.set(add(0, all_(~(V.obj_player_dy < -1 * get('range')), V.obj_player_dy < get('range')))),
    ], else_=[
        V.aiz_ta_k.set(add(0, all_(V.obj_player_dx > -1 * get('range'), ~(V.obj_player_dx > get('range'))))),
    ])
    roll_start = when(~V.rolling, [V.rolling.set(1), broadcast('sfx_roll')])

    def spin_on(speed):
        return [
            when(~bit(16), [
                when(get('state').eq(0), [V.ground_speed.set(speed)]), V.aiz_forced_roll.set(1),
                when(bit(128), [V.aiz_forced_roll.set(129)]),
            ]),
            roll_start,
        ]

    def crossing(forward):
        return when(all_(V.aiz_ta_k.eq(1), ~bit(32) | V.grounded), [
            when(get('flip').eq(1 if forward else -1), spin_on(5.5 if forward else -5.5),
                 else_=[when(~bit(16), [V.aiz_forced_roll.set(0)])]),
        ])

    return [
        when(is_(*handles), [when(all_(
            V.s3k_sidekick.eq(1), get('vx').eq(0), ~(V.stage_ticks < get('vy')), V.obj_controlled.eq(0),
            V.aiz_vine.eq(0), V.aiz_tree.eq(0), ~V.hurt_active,
            ~(16 - V.obj_player_dx < 0), 16 - V.obj_player_dx < 32,
            ~(V.obj_player_dy < 0), V.obj_player_dy < 0x18,
        ), [
            *reset_air_moves(), call('s3k_char_clear'),
            V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.player_x.set(get('x')), V.player_y.set(get('y') - 0x14),
            V.aiz_forced_roll.set(0), V.spin_charge.set(0), V.grounded.set(0), V.rolling.set(0), V.obj_standing.set(0),
            V.player_pose.set('fall'),
            put('vx', 1), V.aiz_vine.set(V.obj_i), V.obj_controlled.set(1), *_free_z(), broadcast('sfx_grab'),
            call('s3k_player_pose_update'),
        ])]) if handles else [],
        on_kind('hollow-tree', [when(all_(
            V.s3k_sidekick.eq(1), V.aiz_tree.eq(0), V.aiz_vine.eq(0), V.obj_controlled.eq(0), V.grounded,
            ~V.hurt_active, ~(16 - V.obj_player_dx < 0), 16 - V.obj_player_dx < 0x40,
            ~(V.obj_player_dy < -0x5a), ~(V.obj_player_dy > 0xa0), ~(V.vx < 6),
        ), [
            call('s3k_char_clear'),
            V.aiz_tree.set(V.obj_i), V.surface_angle.set(0), V.vy.set(0), V.ground_speed.set(V.vx),
            V.obj_standing.set(0), V.aiz_tree_w.set(0), V.aiz_tree_frame.set(0x69), V.obj_controlled.set(1),
            call('s3k_player_pose_update'),
        ])]) if live('hollow-tree') else [],
        _ramp_contact(c, sidekick=True),
        on_kind('auto-spin', [
            past,
            when(get('vx').eq(-1), [
                when(get('state').eq(0), [put('vx', add(0, V.player_x > get('x')))],
                     else_=[put('vx', add(0, V.player_y < get('y')))]),
            ]),
            when(get('vx').eq(0), [when(V.aiz_ta_b.eq(1), [put('vx', 1), in_range, crossing(True)])],
                 else_=[when(V.aiz_ta_b.eq(0), [put('vx', 0), in_range, crossing(False)])]),
        ]) if live('auto-spin') else [],
        on_kind('cork-floor', [
            when(get('subtype') > 0, [when(all_(V.obj_standing.eq(V.obj_i), get('contact_face').eq(1)), [
                V.vy.set(3), V.rolling.set(1), V.player_pose.set('jump'), V.grounded.set(0), V.obj_standing.set(0),
                *_cork_break(c, V.obj_i, sidekick=True),
            ])], else_=[when(get('state').eq(1), [
                V.vy.set(get('vy')), when(V.obj_standing.eq(V.obj_i), [V.grounded.set(0), V.obj_standing.set(0)]),
                *_cork_break(c, V.obj_i, sidekick=True),
            ])]),
        ]) if live('cork-floor') else [],
    ]


def _after_contacts(c):
    live = c['live']

    # Events_fg_4's climb step, (($480 - py) >> 3) + 3
    def climb():
        return floor((0x480 + floor(V.player_y)) % 65536 / 8) + 3

    return [
        # Obj_AIZ1TreeRevealControl, one per capture: Events_fg_4 climbs w/ (($480 - py) >> 3) + 3, else every other
        # tick, and the driver ends once it reads 0 after its first tick
        [
            when(V.aiz_tree_driver > 0, [when(all_(V.aiz_tree_driver > 1, V.aiz_tree_fg4.eq(0)), [
                V.aiz_tree_driver.set(0),
            ], else_=[
                when(any_(~(climb() < V.aiz_tree_fg4), (V.aiz_tree_driver % 2).eq(1)), [V.aiz_tree_fg4.change(1)]),
                V.aiz_tree_driver.change(1),
            ])]),
            # AIZ1_ScreenEvent: the native camera at $2D30 or the count at $39 finishes the swap (Events_fg_4 cleared);
            # the world shows the count's reveal state, then tree-reveal-57 until the layout reloads
            when(V.aiz_tree_fg4 > 0, [when(any_(~(V.camera_native_x - 0xa0 < 0x2d30), ~(V.aiz_tree_fg4 < 0x39)), [
                V.aiz_tree_done.set(1), V.aiz_tree_fg4.set(0),
            ])]),
            V.aiz_world_tree_event.set(V.aiz_tree_fg4), when(V.aiz_tree_done, [V.aiz_world_tree_event.set(57)]),
        ] if live('hollow-tree') else [],
        # ChangeRingFrame advances AIZ_vine_angle after the objects
        V.aiz_vine_angle.set((V.aiz_vine_angle + 0x180) % 65536) if live('giant-vine') else [],
        # Player_JumpFlip w/ flips_remaining 0: flip_angle climbs 4 a tick & stops on its wrap; a landing clears it
        when(V.aiz_tumble > 0, [when(V.grounded, [V.aiz_tumble.set(0)], else_=[
            V.aiz_tumble.change(4), when(V.aiz_tumble > 255, [V.aiz_tumble.set(0)]),
        ])]) if live('twisted-ramp') else [],
    ]


# the polish catalog's ticks per frame of a held pose (c['catalog']['polish']['animations'][name]), POSE_TICKS w/o one
def _pose_ticks(c, name):
    value = c.get('catalog')
    for key in ('polish', 'animations', name, 'ticksPerFrame'):
        if value is None:
            break
        value = value.get(key)
    return POSE_TICKS if value is None else value


# the ramp and traversal carriers select their costume by angle through the pose clock
def _poses(c):
    live = c['live']
    sonic_only = [V.s3k_char.eq(CHAR['sonic'])] if characters_live(c['view']) else []
    ramp_cell = floor((V.aiz_tumble + 0x0b) / 0x16)

    def cell_pose(name, row, cell, anchor=(V.player_x, V.player_y)):
        return [
            *hold_pose(name, row, V.facing, *anchor), V.obj_previous_pose.set(name),
            V.obj_previous_pose_object.set(row),
            V.obj_player_pose_ticks.set(cell * _pose_ticks(c, name) - 1),
        ]

    handle = (get('x', V.aiz_vine), get('y', V.aiz_vine))
    return [
        # keep flip type 5's rounded frame timing and hold the upright exit pose until the tumble ends
        when(all_(V.aiz_tumble > 0, V.player_pose.eq('fall'), V.obj_controlled.eq(0),
                  V.air_boost_ticks.eq(0), V.air_dash_ticks.eq(0), *sonic_only),
             cell_pose('rampTumble', 0, ramp_cell - (ramp_cell > 11))) if live('twisted-ramp') else [],
        # both the three lean cells and the eight end-spin cells follow the last link, mirrored facing left
        when(V.aiz_vine > 0, [
            V.aiz_ta_b.set(_hi_byte(get('vx', V.aiz_vine - 1))),
            when(V.facing < 0, [V.aiz_ta_b.set((256 - V.aiz_ta_b) % 256)]),
            when(all_(~get('timer', V.aiz_vine).eq(0), *sonic_only),
                 cell_pose('vineSpin', V.aiz_vine, floor((V.aiz_ta_b + 16) % 256 / 32), handle),
                 else_=cell_pose('vineGrip', V.aiz_vine, L.aiz_ta_hang_cells[floor((V.aiz_ta_b + 8) % 256 / 16) + 1], handle)),
        ]) if live('ride-vine-handle') or live('giant-vine-handle') else [],
        # AIZTree_PlayerFrames' turn frames -> cells 0-11; the entry frames hold cell 0
        when(V.aiz_tree > 0, [
            V.aiz_ta_b.set(V.aiz_tree_frame - 0x6c), when(V.aiz_ta_b < 0, [V.aiz_ta_b.set(0)]),
            *cell_pose('hollowTree', V.aiz_tree, V.aiz_ta_b),
        ]) if live('hollow-tree') else [],
    ]


# the traversal a family (objects.py joins the families per field): frozen rows, childRows following ride vines, giant
# vines & disappearing floors w/ their children; nothing is retained but a broken cork floor (active 0)
# detail: zones/angel-island/docs/NOTES.md#traversal_a.family
family = {
    'kinds': {
        0x03: 'hollow-tree', 0x04: 'collapsing-platform', 0x06: 'ride-vine', 0x09: 'foreground-tree', 0x0a: 'zipline-peg',
        0x0c: 'giant-vine', 0x0e: 'twisted-ramp', 0x26: 'auto-spin', 0x29: 'disappearing-floor', 0x2a: 'cork-floor',
        0x51: 'platform',
    },
    # the tree, the ramp & the trigger have no art; the pulley child & the floor draw only once their motion shows them
    'invisible': ['hollow-tree', 'twisted-ramp', 'auto-spin'],
    # SolidObjectFull boxes; SolidObjectTop(Sloped2) surfaces
    'solidKinds': ['cork-floor', 'disappearing-floor-splash'],
    'platformKinds': ['collapsing-platform', 'platform'],
    'motionKinds': MOTION_KINDS,
    # a ride vine slides up to RIDE_TRAVEL right of its home, a giant vine's handle swings up to 10 links out, a
    # floating platform moves 0-127
    'travel': {'ride-vine': RIDE_TRAVEL, 'giant-vine': 160, 'platform': 128},
    'initRow': _init_row,
    'childRows': _child_rows,
    'declarationsAfterSprings': _declarations_after_springs,
    'resetTail': _reset_tail,
    'respawnTail': _respawn_tail,
    'homeResets': _home_resets,
    'rowEach': _row_each,
    'machineryMotion': _machinery_motion,
    'platformContactHead': _platform_contact_head,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'afterWindow': _partner_left,
    'afterContacts': _after_contacts,
    'poses': _poses,
}

# the native draw policy: row kind -> library kind (the vines' parts all draw ride-vine; the broken pulley
# animated-still-sprite; the floating platform floating-platform); the aiz-piece states 0 & 1 are the foundation's
# pool map & the cork floor's own piece draws cork-fragment too, and no kind needs an extra flip rule
draw = {
    'drawAlias': {
        'ride-vine-link': 'ride-vine', 'ride-vine-handle': 'ride-vine', 'ride-vine-pulley': 'animated-still-sprite',
        'giant-vine': 'ride-vine', 'giant-vine-link': 'ride-vine', 'giant-vine-handle': 'ride-vine',
        'platform': 'floating-platform',
    },
    'stateKinds': {'aiz-piece': {PIECE_STATE['cork-parent']: 'cork-fragment'}},
    # each kind's priority(a0) word; none changes at runtime. the vines' sub_21D00 &
    # sub_2241A give the parent, links & handle $200 (the broken pulley is the parent w/ new mappings); the collapse
    # fragments copy the platform's whole word, BreakObjectToPieces' cork pieces only its high byte after it set $80
    'priority': {
        **read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'DRAW_PRIORITY', dict, 15),
        **{'aiz-piece:' + str(PIECE_STATE[state]): word
           for state, word in read_table('zones/angel-island/assets/tables/objects-traversal_a.json', 'POOL_PRIORITY', dict, 3).items()},
    },
}


# no routine of this family tests the character, so every placement keeps its row
def exclude(*_):
    return None


# the angle-selected animations imported by angel island's presentation
player_poses = {'names': ['vineGrip', 'hollowTree', 'vineSpin', 'rampTumble']}
