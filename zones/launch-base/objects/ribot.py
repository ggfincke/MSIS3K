# zones/launch-base/objects/ribot.py
# animate ribot and its chained weights in launch base

from engine.core.tables import read_table
from engine.core.blocks import L, V, call, declare, floor, list_, procedure, repeat, when
from engine.objects.rows import all_, by_act, damage, get, hit_request, put, touch
from zones.launch_base.world.sine import read_sine

KIND = 'ribot'
BALL, LINK = 7, 6
DROP, SLIDE, ORBIT = 0, 2, 4
# native offsets from the body to each ball, then from that ball to its chain anchor
ANCHORS = {
    DROP: read_table('zones/launch-base/assets/tables/objects-ribot.json', 'DROP_ANCHORS', tuple, 2),
    SLIDE: read_table('zones/launch-base/assets/tables/objects-ribot.json', 'SLIDE_ANCHORS', tuple, 2),
    ORBIT: read_table('zones/launch-base/assets/tables/objects-ribot.json', 'ORBIT_ANCHORS', tuple, 1),
}
NOT_PORTED = {}
ACT_KINDS = {}
EFFECTS = {}


def _init_row(row, placement, act, **_):
    if row['kind'] == KIND:
        row.update(width=16, top=12, visible=0, range=4 * len(ANCHORS[row['subtype']]))


def _child_rows(row, placement, act, *, rows, **_):
    if row['kind'] != KIND:
        return
    body = len(rows)
    chains = []
    # native allocation places both balls first, followed by each ball's three links
    for side, (dx, dy, link_x, link_y) in enumerate(ANCHORS[row['subtype']]):
        x, y = row['x'] + dx, row['y'] - dy
        ball = {**row, 'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'parent': body, 'subtype': side * 2,
                'frame': BALL, 'width': 8, 'top': 8, 'enemy': 0, 'active': 0, 'flip': 1, 'flip_y': 1, 'range': 0}
        rows.append(ball)
        for link in (0, 2, 4):
            chains.append({**ball, 'x': x + link_x, 'y': y - link_y, 'origin_x': x + link_x, 'origin_y': y - link_y,
                           'parent': len(rows), 'frame': LINK, 'subtype': link, 'width': 4, 'top': 4})
    rows.extend(chains)


def _declare(_c):
    sine = read_sine(exact=True)
    return [
        {**list_('ribot_swing_offset', [word / 4 for word in sine[:256:2]]), 'name': 'Ribot swing offsets'},
        {**list_('ribot_body_frames', read_table('zones/launch-base/assets/tables/objects-ribot.json', 'BODY_FRAMES', list, 8)), 'name': 'Ribot body frames'},
        *(declare(name) for name in ('ribot_child_row', 'ribot_phase', 'ribot_saved_plane', 'ribot_floor_height',
                                     'ribot_floor_step', 'ribot_floor_distance', 'ribot_chain_dx', 'ribot_chain_dy')),
    ]


def _children_active(active):
    child = V.ribot_child_row
    reset = [put('x', get('home_x', child), child), put('y', get('home_y', child), child),
             *(put(name, 0, child) for name in ('state', 'timer', 'vx', 'vy'))] if active else []
    return [child.set(V.obj_i), repeat(get('range'), [
        child.change(1), *reset, put('visible', 0, child), put('active', active, child),
    ])]


def _home_resets(c):
    return [when(c['rowIs'](KIND), [
        when(get('parent').eq(0), [
            when(get('visible').eq(1), [call('ribot_put_away_chains')]), put('is_target', 0),
        ], else_=[put('active', 0)]), put('visible', 0),
    ])]


def _respawn(c):
    def home(row, index):
        if row['kind'] == KIND and not row.get('parent'):
            return [V.obj_i.set(index), call('s3k_object_home')]
        return []
    return by_act(c['rows'], c['rowRanges'], home)


def _body():
    dx = get('x') - floor(V.camera_native_x)
    dy = 0 - get('y') - floor(0 - V.camera_native_y)
    in_view = all_(~(dx < -192), dx < 192, ~(dy < -144), dy < 144)
    band = floor(get('x') / 128) - floor((V.camera_native_x - 288) / 128)
    phase = V.ribot_phase
    frame = floor(get('timer') / 8) + 4 * get('subtype').eq(ORBIT) + 1
    animate = [
        when(phase.eq('right next'), [put('state', 'right')]),
        when(phase.eq('left next'), [put('state', 'left')]),
        put('frame', L.ribot_body_frames[frame]), put('timer', (get('timer') + 1) % 32),
    ]
    return [phase.set(get('state')), when((band < 0) | (band > 5), [
        when(~phase.eq(0), [call('s3k_object_home')]),
    ], else_=[when(get('visible').eq(1), animate, else_=[
        when(phase.eq(0) & in_view, [put('state', 'seen')]),
        when(phase.eq('seen'), [put('state', 'admit')]),
        when(phase.eq('admit'), [
            put('visible', 1), put('is_target', 1), put('state', 'right next'), call('ribot_release_chains'),
        ]),
    ])])]


def _floor_sample():
    # ObjCheckFloorDist uses the primary path and top-solid bit even when the lead takes the other path
    return [call('s3k_tile_point'), V.ribot_floor_height.set(0),
            when((V.s3k_probe_solidity % 2).eq(1) & ~((V.s3k_tile_word % 1024).eq(0)),
                 [V.ribot_floor_height.set(V.s3k_probe_height)])]


def _floor_distance():
    height, step, distance = V.ribot_floor_height, V.ribot_floor_step, V.ribot_floor_distance
    local_y = floor(0 - V.s3k_probe_y) % 16
    empty = height.eq(0) | ((height < 0) & ~(height + local_y < 0))
    return [
        V.ribot_saved_plane.set(V.s3k_collision_plane), V.s3k_collision_plane.set(0),
        V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(0 - floor(0 - get('y')) - 8),
        call('ribot_read_floor'), step.set(0),
        when(empty, [step.set(16)], else_=[when(height.eq(16) | (height < 0), [step.set(-16)])]),
        when(~step.eq(0), [V.s3k_probe_y.change(0 - step), call('ribot_read_floor')]),
        distance.set(15 - local_y + step),
        when(height > 0, [distance.change(0 - height)], else_=[
            when((height < 0) & (height + local_y < 0), [distance.change(-16)]),
        ]),
        V.s3k_collision_plane.set(V.ribot_saved_plane),
    ]


def _wait_at_end():
    return [put('state', 'waiting'), put('timer', 17), put('vy', 0)]


def _drop():
    y, vy = get('y'), get('vy')
    travel = floor(0 - y) + get('home_y')
    return [when((travel < 0) | ~(travel < 128), _wait_at_end(), else_=[
        put('y', y + vy), put('vy', vy - 0x38 / 256),
        when(~(vy > 0), [call('ribot_measure_floor'), when(~(V.ribot_floor_distance > 0), [
            put('y', y - V.ribot_floor_distance),
            when(vy > -1, _wait_at_end(), else_=[put('vy', floor((0 - vy) * 64) / 256)]),
        ])]),
    ])]


def _finish():
    # loc_8C4DA restores only the integer position words, leaving the vertical subpixel for the next fall
    subpixel_y = get('y') + floor(0 - get('y'))
    return [put('x', get('home_x')), put('y', get('home_y') + subpixel_y),
            put('state', 0), when(get('subtype').eq(0), [put('state', 'right next', get('parent'))],
                                  else_=[put('state', 'left next', get('parent'))])]


def _slide(expiring):
    return [put('x', get('x') + get('vx')), put('timer', get('timer') - 1), when(get('timer').eq(0), expiring)]


def _swing():
    parent, timer = get('parent'), get('timer')
    return [put('timer', (timer + 1) % 128),
            put('x', get('x', parent) + L.ribot_swing_offset[timer + 1]),
            put('y', get('y', parent) + 16 - L.ribot_swing_offset[(timer + 32) % 128 + 1])]


def _ball():
    parent = get('parent')
    phase = V.ribot_phase
    slide = get('subtype', parent).eq(SLIDE)
    right = get('subtype').eq(2)
    turn = (right & get('state', parent).eq('right')) | (~right & get('state', parent).eq('left'))
    return [when(get('subtype', parent).eq(ORBIT), _swing(), else_=[
        phase.set(get('state')),
        when(phase.eq(0) & turn, [put('state', 'extending'), when(slide, [
            put('vx', 8 * right - 4), put('timer', 16),
        ])]),
        when(phase.eq('extending'), [when(slide, _slide(_wait_at_end()), else_=[call('ribot_drop_weight')])]),
        when(phase.eq('waiting'), [put('timer', get('timer') - 1), when(get('timer').eq(0), [
            put('state', 'returning'), put('vx', 0 - get('vx')), put('timer', 16),
        ])]),
        when(phase.eq('returning'), [when(slide, _slide(_finish()), else_=[
            when(floor(0 - get('y')) - 2 > 0 - get('home_y'), [put('y', get('y') + 2)], else_=_finish()),
        ])]),
    ])]


def _chain():
    ball = get('parent')
    dx, dy = V.ribot_chain_dx, V.ribot_chain_dy
    return [dx.set(floor(get('x', ball)) - get('home_x')), dy.set(floor(0 - get('y', ball)) + get('home_y')),
            when(get('subtype').eq(0), [dx.change(0 - floor(dx / 4)), dy.change(0 - floor(dy / 4))], else_=[
                when(get('subtype').eq(2), [dx.set(floor(dx / 2)), dy.set(floor(dy / 2))],
                     else_=[dx.set(floor(dx / 4)), dy.set(floor(dy / 4))]),
            ]),
            put('x', get('home_x') + dx), put('y', get('home_y') - dy)]


def _row_each(c):
    return [c['onKind'](KIND, [when(get('parent').eq(0), [call('ribot_move_body')], else_=[
        when(get('visible').eq(0), [put('visible', 1)], else_=[
            when(get('frame').eq(BALL), [call('ribot_move_weight')], else_=[call('ribot_place_link')]),
        ]),
    ])])]


def _contact(c):
    return [c['onKind'](KIND, [when(all_(get('active').eq(1), get('visible').eq(1)), [
        when(get('parent').eq(0), [when(touch(8, 8) | hit_request(), [
            when(c['attacking'](), [call('ribot_put_away_chains'), call('s3k_object_defeat')], else_=damage()),
        ])], else_=[when(get('frame').eq(BALL) & touch(8, 8), damage())]),
    ])])]


def _procedures(_c):
    return [
        procedure('ribot_move_body', _body(), label='wake and animate Ribot',
                  comment='The loader draws a blank marker first. One tick restores the body routine. The following tick shows frame zero and creates the chains.'),
        procedure('ribot_release_chains', _children_active(1), label='release the weights and links'),
        procedure('ribot_put_away_chains', _children_active(0), label='remove the weights and links'),
        procedure('ribot_move_weight', _ball(), label='move a Ribot weight',
                  comment='The right weight goes first. After a weight returns home, the body signals the other side on its next tick.'),
        procedure('ribot_drop_weight', _drop(), label='drop and rebound',
                  comment='Move at the old speed, then apply gravity. A floor hit rebounds at one quarter of the new speed until it drops below one pixel per tick.'),
        procedure('ribot_measure_floor', _floor_distance(), label='measure floor below the weight',
                  comment='Probe eight pixels below the centre. An empty tile looks one tile lower. A full tile checks above. Zero distance counts as contact.'),
        procedure('ribot_read_floor', _floor_sample(), label='read the primary floor profile'),
        procedure('ribot_place_link', _chain(), label='space a chain link',
                  comment='Use whole native pixels. The link nearest the weight measures one quarter back from the weight.'),
    ]


family = {
    'kinds': {191: KIND}, 'enemies': [KIND], 'initRow': _init_row, 'childRows': _child_rows,
    'declarationsAfterSprings': _declare, 'homeResets': _home_resets, 'respawnTail': _respawn,
    'proceduresAfterEffects': _procedures, 'rowEach': _row_each, 'enemyContact': _contact,
}
