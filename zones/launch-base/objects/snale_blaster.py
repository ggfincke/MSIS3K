# zones/launch-base/objects/snale_blaster.py
# move snale blaster along the wall, open its lid and fire the two muzzles

from engine.core.tables import read_frames, read_table
from engine.player import assist, knuckles as knux
from engine.core.animate import animate_multi_delay, animate_raw, arctan_declarations, arctan_procedure
from engine.core.blocks import L, V, broadcast, call, declare, floor, list_, procedure, when
from engine.player.characters import CHAR, characters_live
from engine.objects.rows import abs_, all_, by_act, damage, get, hit_request, put
from engine.objects.runtime import free_slot_search
from zones.launch_base.world.sine import read_sine

KIND = 'snale-blaster'
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {}
SHOT = 2
SHOT_ART = {SHOT: KIND}
WAIT_VIEW, RESTORE, INITIALIZE, REST, EXTEND, CRAWL, RETRACT, HIDDEN, EMERGE = range(9)
UPPER, LOWER, LID = 0, 2, 4

# the raw interpreter advances past the first frame or pair before reading the next
EXTENSION = animate_raw([*read_frames('zones/launch-base/assets/tables/objects-snale_blaster.json', 'EXTENSION_FRAMES', 9), 0xF4], 0)
LID_CYCLE = animate_multi_delay([*read_frames('zones/launch-base/assets/tables/objects-snale_blaster.json', 'LID_CYCLE_FRAMES', 10), 0xF4], 5)
MUZZLE_CYCLES = [
    animate_multi_delay(
        [*read_frames('zones/launch-base/assets/tables/objects-snale_blaster.json', 'MUZZLE_PREFIX_FRAMES', 3),
         delay,
         *read_frames('zones/launch-base/assets/tables/objects-snale_blaster.json', 'MUZZLE_SUFFIX_FRAMES', 4),
         0xF4],
        7,
    )
    for delay in read_table('zones/launch-base/assets/tables/objects-snale_blaster.json', 'MUZZLE_DELAYS', tuple, 2)
]

# just the placed bodies need independent memory across their waits and interruptions
BODY_LISTS = ('snale_lid_open', 'snale_shell_protected', 'snale_crawl_tick', 'snale_steps_left')


def _init_row(row, placement, act, *, rows, **_):
    if row['kind'] == KIND:
        body_number = 1 + sum(r['kind'] == KIND and not r.get('parent') for r in rows)
        row.update(subtype=body_number, visible=0, width=16, top=0)


def _children(row, placement, act, *, rows, **_):
    if row['kind'] == KIND:
        parent = len(rows)
        for role, frame in ((UPPER, 7), (LOWER, 7), (LID, 5)):
            rows.append({**row, 'parent': parent, 'subtype': role, 'enemy': 0, 'active': 0, 'frame': frame})


def _declarations(c):
    count = sum(r['kind'] == KIND and not r.get('parent') for r in c['rows'])
    sine = read_sine(exact=True)
    return [declare('snale_phase'), declare('snale_roll_nearby'), declare('snale_player_radius'),
            *[{**list_(name, [0] * count), 'name': name.replace('_', ' ')} for name in BODY_LISTS],
            list_('snale_shield_tick', [-1, -1]), list_('snale_reflect_speed', [s / 32 for s in sine[:256]]),
            *arctan_declarations()]


def _home(c):
    return [when(c['rowIs'](KIND), [
        put('visible', 0), put('is_target', 0), put('top', 0), put('range', 0),
        when(get('parent').eq(0), [
            *[L[name].replace(get('subtype'), 0) for name in BODY_LISTS], *_children_active(0),
        ], else_=[put('active', 0)]),
    ])]


def _children_active(active):
    writes = []
    for offset in (1, 2, 3):
        child = V.obj_i + offset
        writes.append(put('active', active, child))
        if active:
            writes.extend([put('state', 0, child), put('timer', 0, child), put('range', 0, child),
                           put('frame', get('home_frame', child), child)])
    return writes


def _outside_x(row=None):
    back = floor((V.camera_native_x - 160 - 128) / 128)
    chunk = floor(get('x', row) / 128) - back
    return (chunk < 0) | (chunk > 5)


def _on_screen(margin):
    dx = floor(get('x')) - floor(V.camera_native_x)
    dy = floor(0 - get('y')) - floor(0 - V.camera_native_y)
    return all_(~(dx < -160 - margin), dx < 160 + margin, ~(dy < -112 - margin), dy < 112 + margin)


def _native_y(player_y, radius):
    # keep the same feet with the engine's 11 px radius and the original character's current radius
    return floor(0 - player_y + V.collision_radius - radius)


def _check_roll(c):
    x, y = floor(get('x')), floor(0 - get('y'))

    def near_roll(prefix):
        dx = abs_(x - floor(V[prefix + 'player_x']))
        # all three characters use a 14 px radius for animation 2
        dy = abs_(y - _native_y(V[prefix + 'player_y'], 14))
        return dx, all_(dx < 48, dy < 48, V[prefix + 'rolling'], V[prefix + 'spin_charge'].eq(0))

    lead_dx, lead_roll = near_roll('')
    select = [V.snale_roll_nearby.set(lead_roll)]
    if characters_live(c['view']):
        partner_dx, partner_roll = near_roll('s3k_p2_')
        playing = V.s3k_sidekick.eq(assist.CPU) | V.s3k_sidekick.eq(assist.CARRY)
        select.append(when(playing & (partner_dx < lead_dx), [V.snale_roll_nearby.set(partner_roll)]))
    return select


def _wait(next_phase, ticks=0):
    return [put('state', next_phase), put('timer', ticks)]


def _countdown(done):
    return [put('timer', get('timer') - 1), when(get('timer') < 0, done)]


def _animation_edges(animation, on_end, *, on_edge=None):
    # emit only mapping changes; an optional edge action runs on the corresponding new pose
    timer = get('timer')
    frames = animation['frames']
    body = [put('timer', timer + 1)]
    for tick, (old, new) in enumerate(zip(frames, frames[1:]), 1):
        if new != old:
            body.append(when(timer.eq(tick), [put('frame', new), (on_edge or {}).get(new, [])]))
    return [*body, when(timer.eq(animation['end']), on_end)]


def _body_rest():
    body = get('subtype')
    # the lid clears its command after the closing animation, before the long wait expires
    return [put('top', 12), L.snale_shell_protected.replace(body, 1 - L.snale_lid_open[body]),
            *_countdown([when(get('vy').eq(0), _wait(EXTEND), else_=[
                put('state', CRAWL), L.snale_steps_left.replace(body, 3), L.snale_lid_open.replace(body, 0),
            ])])]


def _crawl():
    body = get('subtype')
    tick = L.snale_crawl_tick[body]
    direction = get('vy')
    step = [put('y', get('y') + direction), L.snale_steps_left.replace(body, L.snale_steps_left[body] - 1),
            when(L.snale_steps_left[body].eq(0), [
                *_wait(REST, 0x90), L.snale_lid_open.replace(body, 1), put('vy', 0 - direction),
            ])]
    return [put('top', 12), L.snale_shell_protected.replace(body, 1), call('lbz_snale_check_roll'),
            when(V.snale_roll_nearby, [put('frame', 3), put('state', RETRACT)], else_=[
                when((tick % 16).eq(0), [
                    put('frame', 3 + (tick > 0)),
                    when((tick.eq(0) & (direction > 0)) | (tick.eq(16) & (direction < 0)), step),
                ]),
                L.snale_crawl_tick.replace(body, (tick + 1) % 32),
            ])]


def _body():
    phase, body = V.snale_phase, get('subtype')
    return [phase.set(get('state')),
            when(phase.eq(WAIT_VIEW) & _on_screen(32), [put('state', RESTORE)]),
            when(phase.eq(RESTORE), [put('state', INITIALIZE)]),
            when(phase.eq(INITIALIZE), [put('visible', 1), put('is_target', 1), put('top', 8),
                                        *_children_active(1), *_wait(REST, 32)]),
            when(phase.eq(REST), _body_rest()),
            when(phase.eq(EXTEND), [put('top', 12), *_animation_edges(EXTENSION, [
                put('vy', 2), put('state', CRAWL), L.snale_steps_left.replace(body, 3),
            ])]),
            when(phase.eq(CRAWL), [call('lbz_snale_crawl')]),
            when(phase.eq(RETRACT), [put('frame', get('frame') - 1), when(get('frame').eq(0), _wait(HIDDEN, 59))]),
            when(phase.eq(HIDDEN), _countdown(_wait(EMERGE, 15))),
            when(phase.eq(EMERGE), _countdown([
                put('top', 12), put('timer', 2), put('frame', get('frame') + 1),
                when(get('frame').eq(3), [put('state', CRAWL)]),
            ])),
            when(~phase.eq(WAIT_VIEW) & _outside_x(), [call('s3k_object_home')])]


def _shot_outside(row=None):
    dy = floor(0 - get('y', row)) - floor(0 - V.camera_native_y) + 112 + 128
    return _outside_x(row) | (dy < 0) | (dy > 512)


def _first_act_two_move(c):
    # act two walked the shared slots before the placements. give the new shot its first move and admission now
    slot = V.obj_projectile_slot
    x, y = get('x', slot), get('y', slot)
    near = (abs_(x - V.player_x) < 800) & (abs_(y - V.player_y) < 560)
    view = c['view']
    drawn = (abs_(x - V.camera_x) < view['halfWidth'] + 80) & (abs_(y - V.camera_y) < view['height'] / 2 + 70)
    return [put('x', x + get('vx', slot), slot), put('y', y + get('vy', slot), slot),
            when(_shot_outside(slot), [put('active', 0, slot)], else_=[
                when(near & L.obj_nearby.index_of(slot).eq(0), [L.obj_nearby.append(slot)]),
                when(drawn & L.obj_slots.index_of(slot).eq(0), [L.obj_slots.append(slot)]),
            ])]


def _fire(c):
    slot = V.obj_projectile_slot
    return [broadcast('sfx_projectile'), *free_slot_search(c['firstProjectile']),
            when(slot > 0, [put('state', SHOT, slot), put('parent', 0, slot), put('active', 1, slot),
                            put('x', get('x'), slot), put('y', get('y'), slot), put('flip', 1, slot),
                            put('vx', -2 * get('flip'), slot), put('vy', 1 - get('subtype'), slot),
                            put('frame', 9, slot), put('range', 1, slot), put('timer', 2, slot),
                            when(V.s3k_act.eq(2), _first_act_two_move(c)) if c['has'](2) else []])]


def _muzzle_cycle():
    # loc_8C1D8 tests the previous draw's onscreen flag only on the advance to cursor 4 (frame 8)
    fire = {8: when(get('range').eq(1), [call('lbz_snale_fire')])}
    high, low = [_animation_edges(cycle, _wait(2), on_edge=fire) for cycle in MUZZLE_CYCLES]
    return when(get('subtype').eq(UPPER), high, else_=low)


def _child():
    parent, role = get('parent'), get('subtype')
    opening = L.snale_lid_open[get('subtype', parent)]
    phase = V.snale_phase
    lid_done = [*_wait(0), L.snale_lid_open.replace(get('subtype', parent), 0)]
    return [when(get('active', parent).eq(0), [put('active', 0), put('visible', 0)], else_=[
        when(get('visible', parent).eq(0), [
            when(get('visible'), [call('s3k_object_home')]),
        ], else_=[
            put('visible', 1), put('flip', get('flip', parent)), put('x', get('x', parent) - 8 * get('flip')),
            put('y', get('y', parent) - (7 * role.eq(LOWER) + 4 * role.eq(LID)) * get('flip_y', parent)),
            phase.set(get('state')),
            when(phase.eq(0) & opening, _wait(1)),
            when(phase.eq(1), [when(role.eq(LID), _animation_edges(LID_CYCLE, lid_done),
                                    else_=[call('lbz_snale_muzzle')])]),
            when(all_(phase.eq(2), ~opening), [put('state', 0)]),
            when(~role.eq(LID), [put('range', _on_screen(4))]),
        ]),
    ])]


def _shot_motion():
    return when(get('state').eq(SHOT), [
        # the engine already integrated both velocities; keep the slot alive until a native XY range exit
        put('timer', 2), when(_shot_outside(), [put('timer', 0)]),
    ])


def _radius(c):
    radius = V.snale_player_radius
    blocks = [radius.set(19)]
    if characters_live(c['view']):
        compact = V.s3k_char_state.eq(knux.GLIDE) | (V.s3k_char_state > knux.FALL)
        blocks.extend([when(V.s3k_char.eq(CHAR['tails']), [radius.set(15)]),
                       when(V.s3k_char.eq(CHAR['knuckles']) & compact, [radius.set(10)])])
    return [*blocks, when(V.rolling | (V.spin_charge > 0), [radius.set(14)])]


def _touch_box(half_size, player_width, player_height):
    dx = floor(get('x')) - floor(V.player_x)
    dy = floor(0 - get('y')) - _native_y(V.player_y, V.snale_player_radius)
    return ~(abs_(dx) > player_width + half_size) & ~(abs_(dy) > player_height + half_size)


def _body_contact(c):
    size = get('top')
    bounce = [V.vx.set(0 - V.vx), V.vy.set(0 - V.vy), V.ground_speed.set(0 - V.ground_speed),
              put('top', 0), V.hit_request.set(0), V.homing_active.set(0)]
    if characters_live(c['view']):
        bounce.append(when(V.s3k_char.eq(CHAR['knuckles']) & V.s3k_char_state.eq(knux.GLIDE), [
            V.s3k_char_state.set(knux.FALL), V.s3k_char_attack.set(0), V.facing.set(1 - 2 * (V.vx < 0)),
            V.jump_cut_possible.set(0), V.coyote_ticks.set(0), V.jump_buffer.set(0),
        ]))
    defeat = [*_children_active(0), call('s3k_object_defeat')]
    return [*_radius(c), when((size > 0) & (_touch_box(size, 8, V.snale_player_radius - 3) | hit_request()), [
        when(c['attacking']() | (V.spin_charge > 0), [
            when(L.snale_shell_protected[get('subtype')], bounce, else_=defeat),
        ], else_=damage()),
    ])]


def _reflect():
    angle = V.s3k_arctan
    return [V.s3k_arctan_x.set(floor(V.player_x) - floor(get('x'))),
            V.s3k_arctan_y.set(_native_y(V.player_y, V.snale_player_radius) - floor(0 - get('y'))),
            call('s3k_arctan'), put('vx', 0 - L.snale_reflect_speed[(angle + 64) % 256 + 1]),
            put('vy', L.snale_reflect_speed[angle % 256 + 1]), put('range', 0)]


def _shot_contact(c):
    shield = V.obj_shield > 0
    player = V.s3k_p2_pass + 1 if characters_live(c['view']) else 1
    reflect_body = shield
    if characters_live(c['view']):
        flying = ~V.s3k_char.eq(CHAR['sonic']) & V.s3k_char_state.eq(1)
        reflect_body = shield | (V.obj_invincibility_ticks.eq(0) & flying)
    shield_touch = all_(shield, ~L.snale_shield_tick[player].eq(V.stage_ticks), _touch_box(4, 24, 24))
    return [*_radius(c), when(shield_touch, [
        L.snale_shield_tick.replace(player, V.stage_ticks), call('lbz_snale_reflect'),
    ], else_=[when(_touch_box(4, 8, V.snale_player_radius - 3), [
        when(reflect_body, [call('lbz_snale_reflect')], else_=damage()),
    ])])]


def _respawn(c):
    def reset(row, index):
        if row['kind'] == KIND:
            # keep a spent placement spent; home all three attached rows along with each surviving body
            body = row.get('parent') or index
            return when(get('active', body).eq(1), [V.obj_i.set(index), call('s3k_object_home')])
        if row['kind'] == 'projectile':
            return when(get('state', index).eq(SHOT), [put('active', 0, index)])
        return []

    return [by_act(c['rows'], c['rowRanges'], reset), *_reset_shields(c)]


def _reset_shields(_c):
    return [L.snale_shield_tick.replace(player, -1) for player in (1, 2)]


def shot_draw_pass():
    row = V.obj_row
    return 2 * (get('kind', row).eq('projectile') & get('state', row).eq(SHOT))


def _procedures(c):
    return [procedure('lbz_snale_body', _body(), label='move snale blaster',
                      comment='The body waits for its previous draw to enter view. The lid opens after three wall steps.'),
            procedure('lbz_snale_crawl', _crawl(), label='crawl along the wall',
                      comment='A nearby rolling player interrupts the crawl. The animation clock pauses inside the shell.'),
            procedure('lbz_snale_check_roll', _check_roll(c), label='look for a nearby roll'),
            procedure('lbz_snale_child', _child(), label='follow the shell and open'),
            procedure('lbz_snale_muzzle', [_muzzle_cycle()], label='animate snale muzzle'),
            procedure('lbz_snale_fire', _fire(c), label='fire snale shot',
                      comment='Each muzzle fires once while the lid is open. The shot travels independently of the shell.'),
            procedure('lbz_snale_body_touch', _body_contact(c), label='touch snale shell',
                      comment='A closed shell rebounds an attacker. The open body releases an animal when defeated.'),
            procedure('lbz_snale_shot_touch', _shot_contact(c), label='touch snale shot'),
            procedure('lbz_snale_reflect', _reflect(), label='deflect snale shot'), arctan_procedure()]


family = {
    'kinds': {190: KIND}, 'enemies': [KIND], 'initRow': _init_row, 'childRows': _children,
    'homeResets': _home, 'resetTail': _reset_shields, 'respawnTail': _respawn,
    'declarationsAfterSprings': _declarations, 'proceduresAfterEffects': _procedures,
    'rowEach': lambda c: [c['onKind'](KIND, [when(get('parent').eq(0), [call('lbz_snale_body')],
                                                  else_=[call('lbz_snale_child')])])],
    'projectileTail': lambda c: [_shot_motion()],
    'enemyContact': lambda c: [
        c['onKind'](KIND, [when(get('parent').eq(0) & get('visible').eq(1), [call('lbz_snale_body_touch')])]),
        c['onKind']('projectile', [when(get('state').eq(SHOT) & get('range').eq(1), [call('lbz_snale_shot_touch')])]),
    ],
}
