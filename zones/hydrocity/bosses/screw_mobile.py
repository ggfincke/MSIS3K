# zones/hydrocity/bosses/screw_mobile.py
# screw mobile: the act 2 end boss's phases, whirlpool column, depth charges, defeat and egg capsule over the shared object table

from engine.core.tables import read_frames, read_table
from engine.core.acts import for_act
from engine.core.animate import (animate_faster, animate_multi_delay, animate_raw, animate_slower, cx, cy, flicker, jitter, row,
                            swing, swing_setup)
from engine.core.blocks import L, V, add, broadcast, call, floor, list_, procedure, repeat, scalar, when
from engine.objects.end_sign import song_fade
from engine.game import act_bounds, bound_left, bound_right
from engine.objects.rows import abs_, all_, any_, damage, get, near, put
from engine.objects.runtime import settle_on_floor
from engine.objects.terrain import FLOOR, object_tile_point
from engine.player.physics import boss_hit, carried_tick


# byte_49C87..byte_49D33: each explosion piece runs its own count of extra flicker pairs before it fades
def _piece_script(pairs):
    return [
        *read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'PIECE_HEAD_FRAMES', 10),
        *read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'PIECE_FLICKER_FRAMES', 4) * pairs,
        *read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'PIECE_TAIL_FRAMES', 8),
        0xf4,
    ]


ANIMS = {
    # byte_49C3C & byte_49C49: the propeller spins up from frame 2 and winds down again
    'spinUp': animate_faster(
        [*read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'SPIN_UP_FRAMES', 6), 0xfc], 2),
    'spinDown': animate_slower(
        [*read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'SPIN_DOWN_FRAMES', 5), 0xfc], 2),
    # byte_49C54: the water mound forms at the surface before it rises
    'form': animate_raw(
        [*read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'FORM_FRAMES', 8), 0xf4], 0x17),
    # byte_49C4F: a depth charge on the floor blinks faster until it blows
    'blink': animate_faster(
        [*read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'BLINK_FRAMES', 4), 0xfc], 6),
    # byte_49C7E: the splash a charge throws up entering the water
    'splash': animate_multi_delay(
        [*read_frames('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'SPLASH_FRAMES', 8), 0xf4], 0x18),
    **{'piece' + str(k): animate_multi_delay(_piece_script(pairs), 8)
       for k, pairs in enumerate(read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'PIECE_PAIR_COUNTS', list, 5))},
}
# one flat frame list; anim n's tick t is item offsets[n]+t+1
OFFSETS, FRAME_TABLE = {}, []
for _name, _anim in ANIMS.items():
    OFFSETS[_name] = len(FRAME_TABLE)
    FRAME_TABLE.extend(_anim['frames'])
PIECES = ['piece' + str(k) for k in range(5)]
# a piece that never reaches anim_frame $30 has no launch cutoff before it deactivates
PIECE_LAUNCH_UNTIL = [next((t for t, step in enumerate(ANIMS[piece]['steps']) if step >= 0x30), -1) for piece in PIECES]


def _frame_at(name, t):
    return L.hcz_boss2_frames[OFFSETS[name] + 1 + t]


def _first(rows):
    return rows[0] if rows else None


def _deactivate(n):
    return [put('active', 0, n), put('visible', 0, n)]


# objects.py builds the rows; attacking is its shared enemy-hit test, the same one big shaker's contact uses
# acts lists the acts the build holds; it always includes act 2
def create_hydro_boss2(*, rows, view=None, attacking=None, acts=None):
    def find(kind):
        return [i + 1 for i, r in enumerate(rows) if r['kind'] == kind]

    body, ship, head, flame = (_first(find(kind)) for kind in ('screw-mobile', 'boss2-ship', 'boss2-head', 'boss2-flame'))
    part, propeller, whirl = (_first(find(kind)) for kind in ('boss2-part', 'boss2-propeller', 'boss2-whirl'))
    platform, splash, anchor = (_first(find(kind)) for kind in ('boss2-platform', 'boss2-splash', 'boss2-anchor'))
    charges, pieces, ripples = find('boss2-charge'), find('boss2-column'), find('boss2-ripple')
    capsule, button, shards = _first(find('egg-capsule')), _first(find('capsule-button')), find('capsule-piece')
    geyser, debris = _first(find('end-geyser')), find('end-debris')
    # * the boss's rows run contiguously from the ship to the anchor, the body in between, so resets can loop over them
    first, last = ship, anchor
    in_order = None not in (first, body, last) and first < body < last
    if (not body or not capsule or not geyser or len(debris) != 8 or len(charges) != 5 or len(pieces) != 5 or charges[4] - charges[0] != 4
            or pieces[4] - pieces[0] != 4 or not in_order
            or not all(r['kind'] == 'screw-mobile' or r['kind'].startswith('boss2-') for r in rows[first - 1:last])):
        raise ValueError('Hydrocity screw mobile rows are missing or out of order')
    B, S, H, F, P, A = row(body), row(ship), row(head), row(flame), row(propeller), row(part)
    W, PL, SP, CAP, BTN = row(whirl), row(platform), row(splash), row(capsule), row(button)
    # the charge or column piece hcz_boss2_row names, as the loops below walk them
    C = row(V.hcz_boss2_row)
    water = V.s3k_water_y

    declarations = [
        list_('hcz_boss2_frames', FRAME_TABLE),
        # byte_49784: the whirl column's centre above the water per stage (y up); word_498FE: its grab box top & height
        # (native)
        list_('hcz_boss2_whirl_y', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'WHIRL_Y', list, 6)),
        list_('hcz_boss2_grab_top', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'GRAB_TOP', list, 6)),
        list_('hcz_boss2_grab_height', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'GRAB_HEIGHT', list, 6)),
        # off_49790: three column frames per stage, four ticks each
        list_('hcz_boss2_whirl_frames', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'WHIRL_FRAMES', list, 18)),
        list_('hcz_boss2_piece_start', [OFFSETS[piece] for piece in PIECES]),
        list_('hcz_boss2_piece_end', [ANIMS[piece]['end'] for piece in PIECES]),
        list_('hcz_boss2_piece_launch', PIECE_LAUNCH_UNTIL),
        *exit_declarations(),
    ]
    # whirl & drop mirror the source's $38 bits 3 & 1; drops is $39, turn $30, sweep the saved x speed $44;
    # music counts loc_541C8's fade-to-music wait, xlock its camera x bit, ease Obj_IncLevEndXGradual's speed; end is
    # the exit's step (_exit_motion) & end_ticks its count
    own = ['phase', 'whirl', 'drop', 'drops', 'turn', 'sweep', 'music', 'xlock', 'ease', 'row', 'spawn', 'end',
           'end_ticks']
    declarations.extend(scalar('hcz_boss2_' + name) for name in own)
    procedures = []

    def proc(id, body):
        procedures.append(procedure(id, body))

    def phase(n):
        return V.hcz_boss2_phase.eq(n)

    def goto(state, timer=0):
        return [B.p('state', state), B.p('timer', timer)]

    # Swing_Setup1 & Swing_UpAndDown (engine/core/animate.py swing): the body bobs by $10 a tick between +/-$C0, holding each
    # extreme one extra tick
    bob_setup, bob = swing_setup(B), swing(B)
    move = [B.p('x', B.g('x') + B.g('vx')), B.p('y', B.g('y') + B.g('vy'))]
    # loc_48E10: the whirlpool sets bit 3 (propeller & column) and sinks $80 a tick for $9F+1 ticks
    whirl_start = [V.hcz_boss2_whirl.set(1), B.p('vy', -0.5), *goto(5, 160)]
    # loc_48E80: bombing clears bit 3, sweeps at the saved speed and drops a charge after $BF+1 ticks, then every $5F+1
    bomb_start = [V.hcz_boss2_whirl.set(0), B.p('vx', V.hcz_boss2_sweep), *goto(8, 192), V.hcz_boss2_drops.set(8),
                  *bob_setup]

    # Obj_RobotnikShip2 frame 5 rides (0,+$C) & its head (0,-$1C) above it; ChildObjDat_49BCC: three charges, the part
    # at (0,+$1C) and the propeller at (0,+$24); child x offsets mirror with the body (Refresh_ChildPositionAdjusted)
    ride = [
        when(B.g('state') < 9, [S.p('x', B.g('x')), S.p('y', B.g('y') - 12), S.p('flip', B.g('flip'))]),
        when(B.g('state') < 10, [[child.p('x', B.g('x')), child.p('y', B.g('y') - dy), child.p('flip', B.g('flip'))]
                                 for child, dy in ((A, 28), (P, 36))]),
        H.p('x', S.g('x')), H.p('y', S.g('y') + 28), H.p('flip', S.g('flip')),
        # AniRaw_RobotnikHead's idle loop, frame 2 while the boss flashes and 3 once it is beaten
        H.p('frame', floor(V.presentation_ticks / 6) % 2), when(B.g('cooldown') > 0, [H.p('frame', 2)]),
        when(V.obj_boss_defeated, [H.p('frame', 3)]),
    ]
    # loc_48D62: the body appears at its placement with every attached child and starts down
    appear = [
        *goto(3, 240), B.p('visible', 1), [put('visible', 1, n) for n in [ship, head, part, propeller, *charges[:3]]],
        [put('state', 1, n) for n in charges[:3]],
    ]
    # loc_49078 via loc_4901C: the propeller makes the platform at its x, Water_level-8, with two surface ripples
    # (ChildObjDat_49C0C) and the bubble batch (ChildObjDat_49C28) swaying about it under the water
    # adaptation: the shared thirty-bubble pool stands in for the source's twenty, eased about an anchor 16 px down
    platform_spawn = [
        PL.p('active', 1), PL.p('visible', 1), PL.p('state', 1), PL.p('timer', 0), PL.p('range', 0), PL.p('vx', 0),
        PL.p('width', 23), PL.p('frame', 0x17),
        PL.p('x', P.g('x')), PL.p('y', water + 8), PL.p('origin_y', water + 8),
        [[put('active', 1, n), put('visible', 1, n), put('parent', platform, n), put('x', P.g('x') + (4 if j else -4), n),
          put('y', water + 4, n)] for j, n in enumerate(ripples)],
        put('x', P.g('x'), anchor), put('y', water - 16, anchor), call('hcz_boss_bubble_spawn'),
    ]
    platform_done = [*_deactivate(platform), *_deactivate(whirl), put('state', 0, platform), put('state', 0, whirl),
                     when(V.obj_standing.eq(platform), [V.obj_standing.set(0)])]
    # sub_49ACC: the platform's stage is (start - y) / 16 in native terms, its height in 16 px steps above the water
    stage = PL.p('range', floor((PL.g('y') - PL.g('origin_y')) / 16))

    # sub_497A8: piece k waits k*2+1 ticks at Water_level-8-$10k, then animates & lifts sonic (loc_4930C)
    def pieces_at(x):
        return [[put('active', 1, n), put('visible', 0, n), put('x', x, n), put('y', water + (8 + 16 * k), n),
                 put('timer', -(2 * k + 1), n)] for k, n in enumerate(pieces)]

    proc('hcz_boss2_release', [
        # sub_4993E: let go curled at y_vel -$200, keeping the sway speed
        when(V.obj_boss_controlled, [
            V.obj_boss_controlled.set(0), V.grounded.set(0), V.vx.set(V.hcz_boss_player_vx), V.vy.set(2),
            V.ground_speed.set(0), V.rolling.set(1), V.player_pose.set('jump'), V.jump_cut_possible.set(0),
        ]),
    ])
    proc('hcz_boss2_reset', [for_act(acts, 2, [
        V.obj_boss_hp.set(8), V.obj_boss_hit.set(0), V.hcz_boss_bubble_anchor.set(anchor),
        *(V['hcz_boss2_' + name].set(0) for name in own if name != 'row'),
        V.hcz_boss2_row.set(first), repeat(last - first + 1, [
            *(put(name, get('home_' + name, V.hcz_boss2_row), V.hcz_boss2_row) for name in ('x', 'y', 'flip', 'frame')),
            *(put(name, 0, V.hcz_boss2_row) for name in ('state', 'timer', 'vx', 'vy', 'cooldown', 'visible', 'range')),
            put('active', 1, V.hcz_boss2_row), V.hcz_boss2_row.change(1),
        ]),
        # the body's descendants after it, the two spare charges and the capsule's pieces start unused
        V.hcz_boss2_row.set(body + 1), repeat(last - body, [*_deactivate(V.hcz_boss2_row), V.hcz_boss2_row.change(1)]),
        [_deactivate(n) for n in charges[3:]], [_deactivate(n) for n in [*shards, geyser, *debris]], PL.p('width', 23),
        # ChildObjDat_49BCC's three charge slots as subtypes 0, 2, 4
        [[put('subtype', j * 2, n),
          put('origin_x', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CHARGE_SLOT_X', list, 3)[j], n),
          put('origin_y', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CHARGE_SLOT_Y', list, 3)[j], n)]
         for j, n in enumerate(charges[:3])],
        [[put('state', 0, n), put('frame', get('home_frame', n), n), put('y', get('home_y', n), n)]
         for n in (capsule, button)],
    ])])
    # the source restarts the level on a death; a respawn after the boss loaded gives back the act's camera bounds,
    # recentres the camera the respawn clamped to the old lock, and starts the boss over
    proc('hcz_boss2_respawn', [
        when(B.g('state') > 0, [*act_bounds(view['halfWidth']).values(), call('camera_reset')]),
        call('hcz_boss2_reset'),
    ])

    # the camera & player bounds tick every act 2 play tick, near or not
    proc('hcz_boss2_arena_tick', _arena_tick(B, appear))
    # * every state block below runs last to first or reads a snapshot, so a state entered this tick starts next tick
    proc('hcz_boss2_motion', [
        when(B.g('state') > 2, [
            V.hcz_boss2_phase.set(B.g('state')), B.p('timer', B.g('timer') - 1),
            # loc_48DBC: descend $80 a tick for $EF+1 ticks; loc_48DC8 then bobs $3F+1 ticks before the first whirlpool
            when(phase(3), [B.p('y', B.g('y') - 0.5), when(B.g('timer') < 1, [
                B.p('origin_y', B.g('y')), V.hcz_boss2_sweep.set(-1), V.hcz_boss2_turn.set(0x9f), *bob_setup,
                *goto(4, 64),
            ])]),
            when(phase(4), [bob, *move, when(B.g('timer') < 1, whirl_start)]),
            # loc_6B008 rises $100 a tick for $4F+1; loc_6B01E snaps back to the saved y & bobs $FF+1 more
            when(phase(5), [*move, when(B.g('timer') < 1, [B.p('vy', 1), *goto(6, 80)])]),
            when(phase(6), [*move, when(B.g('timer') < 1, [B.p('y', B.g('origin_y')), *goto(7, 256)])]),
            when(phase(7), [bob, *move, when(B.g('timer') < 1, bomb_start)]),
            # loc_48EAA & loc_48ED4: the sweep turns after $9F+1 ticks, then every $13F+1; the ninth drop call returns to
            # the whirlpool
            when(phase(8), [
                bob, *move,
                when(B.g('timer') < 1, [
                    B.p('timer', 96), V.hcz_boss2_drops.change(-1),
                    when(V.hcz_boss2_drops < 0, [V.hcz_boss2_sweep.set(B.g('vx')), B.p('vx', 0), *whirl_start],
                         else_=[V.hcz_boss2_drop.set(1)]),
                ]),
                V.hcz_boss2_turn.change(-1), when(V.hcz_boss2_turn < 0, [
                    B.p('vx', 0 - B.g('vx')), B.p('flip', 0 - B.g('flip')), V.hcz_boss2_turn.set(0x13f),
                ]),
            ]),
            # loc_48EF6 after Wait_Draw's $3F+1: the music fades, eggman leaves and the body flies off at
            # Obj_VelocityIndex entry 3 (+$200 mirrored, -$200) under MoveSprite's $38 gravity for $7F+1 ticks, drawn
            # every other frame
            when(phase(9), [when(B.g('timer') < 1, [
                *goto(10, 128), broadcast('boss_music_fade'), B.p('vx', 2 * B.g('flip')), B.p('vy', 2), S.p('state', 1),
                # Child_DrawTouch_Sprite2_FlickerMove: the part (entry 3) & propeller (entry 4, -$300) fly off with it
                A.p('state', 1), A.p('vx', 2 * B.g('flip')), A.p('vy', 2), P.p('state', 5), P.p('vx', -3 * B.g('flip')),
                P.p('vy', 2),
            ])]),
            when(phase(10), [
                *move, B.p('vy', B.g('vy') - 0x38 / 256), B.p('visible', flicker(view, V.presentation_ticks)),
                # loc_48F3C: Restore_LevelMusic and the right bound starts opening
                when(B.g('timer') < 1, [*goto(11), B.p('visible', 0), broadcast('music_start'), V.hcz_boss2_ease.set(0)]),
            ]),
            ride,
            *_escape_motion(view, S, F, A, P, (ship, head, flame)),
            *_propeller_motion(P, platform_spawn),
            _platform_motion(B, PL, W, platform, platform_done, stage),
            _whirl_motion(PL, W, water),
            # loc_49284: the ripples sit 4 px under the surface +/-4 px beside their parent, two frames of 2 ticks
            [when(get('active', n) > 0, [
                when(get('active', get('parent', n)).eq(0), _deactivate(n)),
                put('x', get('x', get('parent', n)) + (4 if j else -4), n),
                put('frame', 0x1a + 9 * (floor(V.presentation_ticks / 2) % 2), n),
            ]) for j, n in enumerate(ripples)],
            when(SP.g('active') > 0, [
                SP.p('timer', SP.g('timer') + 1), SP.p('frame', _frame_at('splash', SP.g('timer'))),
                when(~(SP.g('timer') < ANIMS['splash']['end']), _deactivate(splash)),
            ]),
            *_charge_motion(B, C, SP, charges, pieces, ripples, pieces_at),
            *_piece_motion(C, pieces),
        ]),
        *_capsule_motion(view, CAP, BTN, capsule, button, shards),
        _exit_motion(row(geyser), debris),
    ])

    # sub_49842's lift: the grabbed sonic rises 2 px a tick swaying $80 toward the column, and leaves curled (sub_4993E)
    # above the box or +/-$12 off centre, when the platform starts down or the boss is beaten; a hit or death just lets
    # go (loc_498EE)
    let_go = any_(V.obj_boss_defeated, ~W.g('state').eq(1), V.player_y > V.obj_ay, ~(abs_(V.obj_ax) < 0x12))
    proc('hcz_boss2_player_tick', [
        # the grab dropped his moves, so nothing is cleared
        when(any_(V.hurt_active, V.invulnerable_ticks > 0), [V.obj_boss_controlled.set(0)], else_=carried_tick([
            V.previous_x.set(V.player_x), V.previous_y.set(V.player_y),
            V.obj_ay.set(W.g('y') - L.hcz_boss2_grab_top[PL.g('range') + 1]), V.obj_ax.set(V.player_x - W.g('x')),
            when(let_go, [call('hcz_boss2_release')], else_=[
                V.hcz_boss_player_vx.change((V.obj_ax < 0) * 1 - 0.5), V.player_x.change(V.hcz_boss_player_vx),
                V.player_y.change(2),
                V.vx.set(V.hcz_boss_player_vx), V.vy.set(0), V.grounded.set(0), V.ground_speed.set(0),
                V.player_pose.set('fall'),
                when(~V.vx.eq(0), [V.facing.set(1 - 2 * (V.vx < 0))]),
            ]),
        ], clear=False)),
    ])

    fighting = all_(B.g('state') > 2, B.g('state') < 9, B.g('cooldown').eq(0), near(24, 32) | V.hit_request.eq(body))
    proc('hcz_boss2_contacts', [when(V.obj_boss_started & ~V.obj_boss_defeated, [
        # the body's Touch_Sizes 6 box ($10 square) while it fights; sub_49A06 drops its touch for $20 ticks after each
        # hit and the beaten boss skips sfx_BossHit for loc_49A5E (BossDefeated: 1000 points, the clock stops)
        V.obj_i.set(body), call('s3k_object_delta'),
        # Touch_Process takes one touch a frame & the body sits ahead of its children, so a body touch while it fights
        # is the frame's touch and the propeller & charges wait for the next
        when(fighting, [
            when(attacking(), boss_hit(
                hit=[V.obj_boss_hp.change(-1), B.p('cooldown', 32), V.obj_boss_hit.set(1)],
                defeat=[V.obj_boss_defeated.set(1), V.score.change(1000), V.target_valid.set(0),
                        call('hcz_boss_bubble_reset'), call('hcz_boss2_release'), *goto(9, 64)],
            ), else_=damage(B.g('x'))),
        ], else_=[
            # collision $A6: the turning propeller's $10 by 4 box
            V.obj_i.set(propeller), call('s3k_object_delta'),
            when(all_(P.g('state') > 0, P.g('state') < 4, near(24, 20)), damage(P.g('x'))),
            # a charge's explosion ($8B, 8 px square)
            V.hcz_boss2_row.set(charges[0]), repeat(5, [when(C.g('state').eq(8) & (C.g('active') > 0), [
                V.obj_i.set(V.hcz_boss2_row), call('s3k_object_delta'), when(near(16, 24), damage(C.g('x'))),
            ]), V.hcz_boss2_row.change(1)]),
        ]),
    ])])
    return {
        'declarations': declarations, 'procedures': procedures,
        'metadata': {
            'hitPoints': 8, 'hitCooldownTicks': 32,
            'rows': {'body': body, 'charges': len(charges), 'pieces': len(pieces)},
            'animTicks': {name: anim['end'] for name, anim in ANIMS.items()},
        },
    }


# byte_2EC7A: each debris piece's x offset from the geyser & its speed (native 8.8 px a tick, y down), $80 above it
EXIT_DEBRIS = read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'EXIT_DEBRIS', list, 8)


# the exit's debris table as lists, item k for the kth piece: x offset, & speed in px a tick w/ y up
def exit_declarations():
    return [list_('hcz_exit_dx', [dx for dx, _, _ in EXIT_DEBRIS]),
            list_('hcz_exit_vx', [vx / 256 for _, vx, _ in EXIT_DEBRIS]),
            list_('hcz_exit_vy', [-vy / 256 for _, _, vy in EXIT_DEBRIS])]


# the exit after the act 2 results (s3.asm loc_48F68 to loc_496E4), hcz_boss2_end 1 from game.py's results end: the
# geyser's wait (loc_495C6 on), its rise to sonic (loc_4961C), both rising (loc_496B8) & the debris (loc_2E9AA)
# detail: zones/hydrocity/docs/NOTES.md#_exit_motion
# * a step entered this tick starts next tick, but the spawn's tick already rises (loc_4961C falls into loc_49674);
# the debris rows are contiguous, so one loop walks them w/ hcz_boss2_row
def _exit_motion(G, debris):
    end, ticks, n = V.hcz_boss2_end, V.hcz_boss2_end_ticks, V.hcz_boss2_row
    k = n - (debris[0] - 1)
    # the borrowed hurt pose plays its tumble from the catch, facing as he stood (the hit's own state is not his here)
    carry = when(end.eq(3), [
        G.p('y', G.g('y') + 6), V.player_y.change(6), V.player_pose.set('hurt'), V.s3k_hurt_ticks.change(1),
        G.p('timer', G.g('timer') - 1),
        when(G.g('timer') < 0, [end.set(4), call('s3k_start_new_level')]),
    ])
    spawn = when(end.eq(1) & ticks.eq(98), [
        end.set(2), G.p('active', 1), G.p('visible', 1), G.p('x', V.player_x), G.p('y', V.camera_y - 0xc0),
        broadcast('sfx_geyser'),
        n.set(debris[0]), repeat(len(debris), [
            put('active', 1, n), put('visible', 1, n), put('state', 1, n), put('timer', 0, n), put('frame', 8 - k, n),
            put('x', G.g('x') + L.hcz_exit_dx[k], n), put('y', G.g('y') + 0x80, n), put('vx', L.hcz_exit_vx[k], n),
            put('vy', L.hcz_exit_vy[k], n), n.change(1),
        ]),
    ])
    rise = when(end.eq(2), [
        G.p('y', G.g('y') + 6),
        when(G.g('y') + 0x60 > V.player_y, [
            end.set(3), G.p('timer', 0x5f), V.player_pose.set('hurt'), V.s3k_hurt_ticks.set(0),
            V.s3k_hurt_facing.set(V.facing), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0),
            V.rolling.set(0),
        ]),
    ])
    # a flying piece (state 1) turns on its first tick & every 3rd, a sunk one (state 2) every $A
    state = get('state', n)
    pieces = [n.set(debris[0]), repeat(len(debris), [when(state > 0, [
        put('timer', get('timer', n) - 1, n),
        when(get('timer', n) < 0, [put('timer', 7 * state - 5, n), put('frame', (get('frame', n) + 1) % 8, n)]),
        put('x', get('x', n) + get('vx', n), n), put('y', get('y', n) + get('vy', n), n),
        when(state.eq(1), [
            put('vy', get('vy', n) - 0x38 / 256, n),
            when(get('y', n) < V.s3k_water_y, [put('state', 2, n), put('vy', 0, n), put('vx', get('vx', n) / 4, n)]),
        ], else_=[
            put('vy', get('vy', n) - 8 / 256, n),
            when(get('y', n) < V.camera_y - 196, [*_deactivate(n), put('state', 0, n)]),
        ]),
    ]), n.change(1)])]
    return when(end > 0, [
        ticks.change(1),
        when(end.eq(1) & (ticks > 2) & (V.stage_ticks % 8).eq(0), [broadcast('sfx_rumble_2')]),
        carry, spawn, rise, *pieces,
    ])


def _arena_tick(B, appear):
    lock_y, lock_left, lock_right = read_table(
        'zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'LOCK_BOX', tuple, 3)
    target_y = cy(lock_y)
    left, right, top, bottom = read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'ARM_BOX', tuple, 4)
    return [
        # Obj_HCZEndBoss caps Camera_max_X_pos from the frame it loads (camera left $280 short of its x)
        when(B.g('state').eq(0) & ~(V.camera_native_x < cx(0x40c8 - 0x280)), [B.p('state', 1), V.s3k_cam_ease.set(0)]),
        # word_48D26: the boss arms once the camera is in the record's box; the music fades & the wait starts
        when(B.g('state').eq(1), [
            V.s3k_cam_max_x.set(cx(lock_right)),
            when(all_(~(V.camera_native_x < cx(left)), ~(V.camera_native_x > cx(right)),
                      ~(V.camera_native_y > cy(top)), ~(V.camera_native_y < cy(bottom))), [
                B.p('state', 2), V.obj_boss_started.set(1), V.hcz_boss2_xlock.set(0),
                song_fade(lambda t: V.hcz_boss2_music.set(t), 2 * 60),
            ]),
        ]),
        # loc_541C8: mus_EndBoss after 2 s; Camera_max_Y_pos eases 2 a tick to the lock (a camera below pulls it there
        # first), then Camera_min_Y_pos takes it; Camera_min_X_pos follows the camera up to the lock, all off the native
        # camera. adaptation: a camera above the target takes it at once, where the source slides it up from the level's
        when(B.g('state').eq(2), [
            when(V.hcz_boss2_music > 0, [
                V.hcz_boss2_music.change(-1), when(V.hcz_boss2_music.eq(0), [broadcast('boss_music_start')]),
            ]),
            when(V.s3k_cam_min_y < target_y, [
                when(V.camera_native_y < target_y, [
                    when(V.s3k_cam_min_y < floor(V.camera_native_y), [V.s3k_cam_min_y.set(floor(V.camera_native_y))]),
                ], else_=[V.s3k_cam_min_y.set(target_y)]),
                V.s3k_cam_min_y.change(2), when(V.s3k_cam_min_y > target_y, [V.s3k_cam_min_y.set(target_y)]),
            ], else_=[V.s3k_cam_max_y.set(target_y)]),
            when(~V.hcz_boss2_xlock, [
                V.s3k_cam_min_x.set(V.camera_native_x),
                when(~(V.camera_native_x < cx(lock_left)), [V.hcz_boss2_xlock.set(1)]),
            ]),
            when(all_(V.hcz_boss2_music.eq(0), V.s3k_cam_max_y.eq(target_y), V.hcz_boss2_xlock), appear),
        ]),
        # Player_LevelBound keeps sonic within camera bounds + $10 .. + $128 once the boss has loaded; here the speed
        # zeroes whichever way he moves (engine/game.py level_bound zeroes it only outward)
        when(B.g('state') > 0, [
            when(V.player_x < bound_left(), [V.player_x.set(bound_left()), V.vx.set(0), V.ground_speed.set(0)]),
            when(V.player_x > bound_right(), [V.player_x.set(bound_right()), V.vx.set(0), V.ground_speed.set(0)]),
        ]),
        # loc_48F68 holds Camera_min_X_pos at the camera; Obj_IncLevEndXGradual opens the right bound to $4230
        when(B.g('state').eq(11), [
            V.s3k_cam_min_x.set(V.camera_native_x),
            when(V.s3k_cam_max_x < cx(0x4230), [
                V.hcz_boss2_ease.change(0.25), V.s3k_cam_max_x.change(floor(V.hcz_boss2_ease)),
                when(V.s3k_cam_max_x > cx(0x4230), [V.s3k_cam_max_x.set(cx(0x4230))]),
            ]),
        ]),
    ]


# Obj_RobotnikShipReady rises 1 a tick to camera top + $40, then Obj_RobotnikShipEscape flies right at $300 for $100+1
# ticks with its flame ($1E behind) on alternate frames; the boss explosions (subtype 4) follow it every 3 ticks
# ship_rows: the ship's, its head's & its flame's row numbers
def _escape_motion(view, S, F, A, P, ship_rows):
    ship = ship_rows[0]
    flying_flame = S.g('state').eq(2) & flicker(view, V.presentation_ticks).eq(0)
    return [
        when(S.g('state').eq(2), [
            S.p('x', S.g('x') + 3), S.p('timer', S.g('timer') - 1),
            when(S.g('timer') < 0, [S.p('state', 3), [_deactivate(n) for n in ship_rows]]),
        ]),
        when(S.g('state').eq(1), [
            when(S.g('y') < V.camera_y + 0x30, [S.p('y', S.g('y') + 1)],
                 else_=[S.p('state', 2), S.p('timer', 256), S.p('flip', -1), F.p('active', 1)]),
        ]),
        F.p('x', S.g('x') - 0x1e), F.p('y', S.g('y')), F.p('flip', -1), F.p('frame', 6),
        F.p('visible', add(0, flying_flame)),
        when(all_(V.obj_boss_defeated, S.g('state') < 3, (V.presentation_ticks % 3).eq(0)), [
            V.obj_i.set(ship), V.obj_effect_type.set(5), call('s3k_spawn_effect'),
            when(V.obj_projectile_slot > 0, [jitter(S, V.presentation_ticks)]), broadcast('sfx_boss_explosion'),
        ]),
        # Obj_FlickerMove: the flung part & propeller fall at $38 and flicker until they leave the screen
        [when(child.g('state').eq(flying), [
            child.p('x', child.g('x') + child.g('vx')), child.p('y', child.g('y') + child.g('vy')),
            child.p('vy', child.g('vy') - 0x38 / 256), child.p('visible', flicker(view, V.presentation_ticks)),
            when(child.g('y') < V.camera_y - 250, [child.p('active', 0), child.p('state', 0)]),
        ]) for child, flying in ((A, 1), (P, 5))],
    ]


# loc_48FB2: the propeller spins up (Animate_RawGetFaster) while bit 3 is set, turns at full speed w/ sfx_FanBig, then
# winds down; it stays harmful ($A6) until it stops, and its spin-up spawns the platform
# adaptation: sfx_FanBig restarts every 64 ticks for Play_SFX_Continuous
# * a beaten boss's propeller flies off for good (Obj_FlickerMove), so the idle state it lands in starts no spin-up,
# and a spin-up that ends after the last hit makes no platform (the source's would sink at once, sub_49A84)
def _propeller_motion(P, platform_spawn):
    def tick():
        return P.p('timer', P.g('timer') + 1)

    return [
        when(P.g('state').eq(3), [
            tick(), P.p('frame', _frame_at('spinDown', P.g('timer'))),
            when(~(P.g('timer') < ANIMS['spinDown']['end']), [P.p('state', 0), P.p('frame', 2)]),
        ]),
        when(P.g('state').eq(2), [
            tick(), P.p('frame', 2 + P.g('timer') % 4),
            when(~V.hcz_boss2_whirl, [P.p('state', 3), P.p('timer', 0)]),
        ]),
        when(P.g('state').eq(1), [
            tick(), P.p('frame', _frame_at('spinUp', P.g('timer'))),
            when(~(P.g('timer') < ANIMS['spinUp']['end']), [
                P.p('state', 2), P.p('timer', 0), when(~V.obj_boss_defeated, platform_spawn),
            ]),
        ]),
        when(all_(P.g('state').eq(0), V.hcz_boss2_whirl, ~V.obj_boss_defeated), [P.p('state', 1), P.p('timer', 0)]),
        when(all_(any_(P.g('state').eq(1), P.g('state').eq(2)), (P.g('timer') % 64).eq(1)), [broadcast('sfx_fan_big')]),
    ]


# loc_49078: the platform stands at the water as a mound (byte_49C54), rises $100 a tick until stage 5, waits out the
# whirlpool, then sinks $80 a tick drifting $80 with the sweep until it is back at the water; a beaten boss sinks it at
# $100
def _platform_motion(B, PL, W, platform, platform_done, stage):
    def state_is(n):
        return PL.g('state').eq(n)

    return when(PL.g('state') > 0, [
        V.obj_ax.set(PL.g('x')), V.obj_ay.set(PL.g('y')), PL.p('timer', PL.g('timer') + 1),
        PL.p('frame', 0x15 + 11 * (floor(PL.g('timer') / 4) % 2)),
        # loc_491D2: the beaten platform's sink keeps its stage (sub_49ACC), which steps the column down w/ it
        when(state_is(6), [PL.p('y', PL.g('y') - 1), when(PL.g('y') < PL.g('origin_y'), platform_done, else_=[stage])]),
        when(state_is(5), [when(PL.g('timer') > 16, platform_done)]),
        when(state_is(4), [
            PL.p('y', PL.g('y') - 0.5), PL.p('x', PL.g('x') + PL.g('vx')), stage,
            when(PL.g('y') < PL.g('origin_y'), [PL.p('state', 5), PL.p('timer', 0), PL.p('vx', 0), PL.p('range', 0)]),
        ]),
        when(state_is(3) & ~V.hcz_boss2_whirl, [
            PL.p('state', 4), PL.p('vx', 0.5 - (B.g('vx') < 0)), W.p('state', 2), call('hcz_boss2_release'),
            call('hcz_boss_bubble_fade'),
        ]),
        when(state_is(2), [PL.p('y', PL.g('y') + 1), stage, when(~(PL.g('range') < 5), [PL.p('state', 3)])]),
        # loc_49102: the column (loc_491E8) starts with the rise, on the script's $F4 tick, which keeps its last frame
        when(state_is(1), [
            when(PL.g('timer') < ANIMS['form']['end'], [PL.p('frame', _frame_at('form', PL.g('timer')))], else_=[
                PL.p('frame', _frame_at('form', ANIMS['form']['end'] - 1)),
                PL.p('state', 2), W.p('active', 1), W.p('visible', 1), W.p('state', 1), W.p('x', PL.g('x')),
            ]),
        ]),
        when(V.obj_boss_defeated & (PL.g('state') < 6), [
            PL.p('state', 6), PL.p('width', -99), W.p('state', 2),
            when(V.obj_standing.eq(platform), [V.obj_standing.set(0)]),
        ]),
        PL.p('dx', PL.g('x') - V.obj_ax), PL.p('dy', PL.g('y') - V.obj_ay),
    ])


# loc_491E8: the column's height & frames follow the platform's stage (sub_49752); while the platform is up it pulls an
# underwater sonic 2 px a tick toward it (sub_497E8) and grabs him inside word_498FE's box, +/-$10 across (sub_49916)
def _whirl_motion(PL, W, water):
    def stage_item(table):
        return L[table][PL.g('range') + 1]

    grab_ready = all_(W.g('state').eq(1), V.obj_boss_controlled.eq(0), V.obj_controlled.eq(0), ~V.hurt_active,
                      V.invulnerable_ticks.eq(0), V.s3k_dead.eq(0))
    pulled = all_(W.g('state').eq(1), V.obj_boss_controlled.eq(0), V.obj_controlled.eq(0), V.s3k_dead.eq(0),
                  V.player_y < water - 8)
    in_box = all_(~(V.player_y > V.obj_ay), V.player_y > V.obj_ay - stage_item('hcz_boss2_grab_height'),
                  V.player_x > W.g('x') - 16, ~(V.player_x > W.g('x') + 16))
    return when(W.g('state') > 0, [
        W.p('x', PL.g('x')), W.p('y', water + stage_item('hcz_boss2_whirl_y')),
        W.p('frame', L.hcz_boss2_whirl_frames[PL.g('range') * 3 + floor(V.presentation_ticks / 4) % 3 + 1]),
        when(grab_ready, [
            V.obj_ay.set(W.g('y') - stage_item('hcz_boss2_grab_top')),
            when(in_box, [
                call('s3k_cancel_air_moves'), V.obj_boss_controlled.set(1), V.hcz_boss_player_vx.set(0), V.vx.set(0),
                V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0), V.spin_charge.set(0),
                V.skid_active.set(0), V.s3k_water_running.set(0), V.obj_standing.set(0), V.player_pose.set('fall'),
            ]),
        ]),
        when(pulled, [V.player_x.change(4 * ~(W.g('x') < V.player_x) - 2)]),
    ])


# loc_493CE: the charges ride their slots; on bit 1 the front one (subtype 0) slides out 4 ticks and falls at x_vel $100
# (mirrored) under MoveSprite_LightGravity's $20; the others wait for bit 1 to clear, then shift one slot in 8 ticks
# (loc_49740) and the new front one adds a charge at the back (ChildObjDat_49BEC); a beaten boss deletes them
def _charge_motion(B, C, SP, charges, pieces, ripples, pieces_at):
    water = V.s3k_water_y

    def state_is(n):
        return C.g('state').eq(n)

    def falling():
        return [C.p('x', C.g('x') + C.g('vx')), C.p('y', C.g('y') + C.g('vy')), C.p('vy', C.g('vy') - 0.125)]

    charge = [
        when(V.obj_boss_defeated, _deactivate(V.hcz_boss2_row)),
        # the explosion ($8B, frames 0-2) stays harmful for 24 ticks; hcz_boss2_contacts reads it
        when(state_is(8), [C.p('timer', C.g('timer') - 1), when(C.g('timer') < 1, _deactivate(V.hcz_boss2_row))]),
        # loc_49544: the blink's end blows it up: five column pieces, sfx_MissileExplode and an explosion (loc_49586)
        when(state_is(7), [
            C.p('timer', C.g('timer') + 1), C.p('frame', _frame_at('blink', C.g('timer'))),
            when(~(C.g('timer') < ANIMS['blink']['end']), [
                pieces_at(C.g('x')),
                [[put('active', 1, n), put('visible', 1, n), put('parent', pieces[0], n), put('y', water + 4, n)]
                 for n in ripples],
                V.obj_i.set(V.hcz_boss2_row), V.obj_effect_type.set(4), call('s3k_spawn_effect'),
                broadcast('sfx_missile_explode'), C.p('state', 8), C.p('timer', 24), C.p('visible', 0),
            ]),
        ]),
        # loc_49518: the floor (y radius 8) ends the sink; loc_49526 starts the blink
        when(state_is(6), [
            *falling(),
            V.s3k_probe_x.set(C.g('x')), V.s3k_probe_y.set(C.g('y') - 8), object_tile_point(FLOOR),
            when(V.s3k_probe_solid, [
                settle_on_floor(lambda: C.g('y'), lambda y: C.p('y', y), 8), C.p('state', 7), C.p('timer', 0),
                C.p('vx', 0), C.p('vy', 0),
            ]),
        ]),
        # loc_494F0: reaching Water_level makes the splash (loc_492AC) & the sink starts next tick
        # adaptation: the arena floor is under water, so only the sink checks for it
        when(state_is(5), [when(~(C.g('y') > water), [
            C.p('state', 6), SP.p('active', 1), SP.p('visible', 1), SP.p('timer', 0), SP.p('frame', 0x18),
            SP.p('x', C.g('x')), SP.p('y', water + 4),
        ], else_=falling())]),
        when(state_is(4), [
            C.p('origin_x', C.g('origin_x') + C.g('vx')), C.p('origin_y', C.g('origin_y') + C.g('vy')),
            C.p('timer', C.g('timer') - 1),
            when(C.g('timer') < 1, [C.p('state', 1), when(C.g('subtype').eq(0), [V.hcz_boss2_spawn.set(1)])]),
        ]),
        when(state_is(3), [
            C.p('origin_x', C.g('origin_x') + 1), C.p('timer', C.g('timer') - 1),
            when(C.g('timer') < 1, [C.p('state', 5), C.p('vx', B.g('flip')), C.p('vy', 0), V.hcz_boss2_drop.set(0)]),
        ]),
        when(state_is(2) & ~V.hcz_boss2_drop, [
            C.p('state', 4), C.p('timer', 8), C.p('subtype', C.g('subtype') - 2), C.p('vx', 1),
            C.p('vy', add(0, C.g('subtype').eq(0))),
        ]),
        when(state_is(1) & V.hcz_boss2_drop, [
            when(C.g('subtype').eq(0), [C.p('state', 3), C.p('timer', 4)], else_=[C.p('state', 2)]),
        ]),
        when((C.g('state') > 0) & (C.g('state') < 5), [
            C.p('x', B.g('x') + C.g('origin_x') * B.g('flip')), C.p('y', B.g('y') - C.g('origin_y')),
            C.p('flip', B.g('flip')),
        ]),
    ]
    back_charge = when(C.g('active').eq(0) & V.hcz_boss2_spawn.eq(0), [
        V.hcz_boss2_spawn.set(1), C.p('active', 1), C.p('visible', 1), C.p('state', 1), C.p('subtype', 4),
        C.p('origin_x', 0x13), C.p('origin_y', 0xa), C.p('frame', 6),
        C.p('x', B.g('x') + 0x13 * B.g('flip')), C.p('y', B.g('y') - 0xa), C.p('flip', B.g('flip')),
    ])
    return [
        V.hcz_boss2_spawn.set(0), V.hcz_boss2_row.set(charges[0]),
        repeat(5, [when(C.g('active') > 0, charge), V.hcz_boss2_row.change(1)]),
        when(V.hcz_boss2_spawn, [
            V.hcz_boss2_spawn.set(0), V.hcz_boss2_row.set(charges[0]),
            repeat(5, [back_charge, V.hcz_boss2_row.change(1)]), V.hcz_boss2_spawn.set(0),
        ]),
    ]


# loc_4930C & sub_49982: each piece animates its script and, until anim_frame $30, sets y_vel -$800 on an airborne,
# uncontrolled sonic inside x [-$C,+$C), y [-$38,+8) of it
def _piece_motion(C, pieces):
    def piece_item(table):
        return L[table][C.g('subtype') + 1]

    launch_until = piece_item('hcz_boss2_piece_launch')
    lifted = all_(
        (launch_until < 0) | (C.g('timer') < launch_until), ~V.grounded, V.obj_controlled.eq(0),
        V.obj_boss_controlled.eq(0), ~(V.player_x < C.g('x') - 0xc), V.player_x < C.g('x') + 0xc,
        V.player_y > C.g('y') - 8, ~(V.player_y > C.g('y') + 0x38),
    )
    return [
        V.hcz_boss2_row.set(pieces[0]), repeat(5, [when(C.g('active') > 0, [
            C.p('timer', C.g('timer') + 1),
            when(C.g('timer') > 0, [
                C.p('visible', 1),
                C.p('frame', L.hcz_boss2_frames[piece_item('hcz_boss2_piece_start') + C.g('timer') + 1]),
                when(lifted, [V.vy.set(8)]),
                when(~(C.g('timer') < piece_item('hcz_boss2_piece_end')), _deactivate(V.hcz_boss2_row)),
            ]),
        ]), V.hcz_boss2_row.change(1)]),
    ]


# Obj_EggCapsule (ground): the button (loc_54680, $1B wide, 8 tall) presses 8 px & opens it (frame 1); five pieces
# fly at Obj_VelocityIndex 1-5 under $38 gravity (loc_5472C), eight explosions run every 3 ticks (subtype 8) & the
# results start $40 ticks on (loc_545B4). adaptation: the button waits for the beaten boss; no animals (no admitted art)
def _capsule_motion(view, CAP, BTN, capsule, button, shards):
    return [
        when(all_(BTN.g('state').eq(0), V.obj_boss_defeated, V.obj_standing.eq(button), V.grounded), [
            BTN.p('state', 1), BTN.p('y', BTN.g('y') - 8), BTN.p('dy', -8), CAP.p('state', 1), CAP.p('frame', 1),
            CAP.p('timer', 64),
            [[put('active', 1, n), put('visible', 1, n),
              put('x', CAP.g('x') + read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CAPSULE_SHARD_DX', list, 5)[j], n),
              put('y', CAP.g('y') + 8, n),
              put('vx', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CAPSULE_SHARD_VX', list, 5)[j], n),
              put('vy', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CAPSULE_SHARD_VY', list, 5)[j], n),
              put('frame', read_table('zones/hydrocity/assets/tables/bosses-screw_mobile.json', 'CAPSULE_SHARD_FRAMES', list, 5)[j], n)] for j, n in enumerate(shards)],
        ]),
        when(CAP.g('state').eq(1), [
            CAP.p('timer', CAP.g('timer') - 1),
            when((CAP.g('timer') > 40) & (CAP.g('timer') % 3).eq(0), [
                V.obj_i.set(capsule), V.obj_effect_type.set(4), call('s3k_spawn_effect'),
                when(V.obj_projectile_slot > 0, jitter(CAP, CAP.g('timer'))),
            ]),
            when(CAP.g('timer') < 1, [CAP.p('state', 2), call('s3k_act_clear')]),
        ]),
        [when(get('active', n) > 0, [
            put('x', get('x', n) + get('vx', n), n), put('y', get('y', n) + get('vy', n), n),
            put('vy', get('vy', n) - 0x38 / 256, n), put('visible', flicker(view, V.presentation_ticks), n),
            when(get('y', n) < V.camera_y - 250, _deactivate(n)),
        ]) for n in shards],
    ]
