# zones/launch-base/world/rider_render.py
# draw each rider from its own lift phase, drum cell or grapple grip

from engine.core.blocks import L, V, block, clipping, costume, floor, join, list_, stamp, when
from engine.player.characters import P1, P2
from engine.objects.rows import all_, get
from engine.presentation.stage import FOOT_DROP, point_in_direction

SONIC_ROLES = ['liftTurn', 'hang', 'twirl']


def _lift_phase(rec, draw):
    row = rec.lbz_elevator_rider
    angle = L.lbz_elevator_angle[get('range', row)]
    return when(get('kind', row).eq('cup-elevator'), draw(floor((angle + 11) % 256 / 22)),
                else_=draw(floor(angle / 256) % 12))


def _grip_phase(rec, animation, draw):
    row = rec.lbz_grapple_row
    angle = floor(L.lbz_grapple_angle[get('range', row)] % 65536 / 256)
    sector = floor((angle * rec.facing + 8) % 256 / 16)
    # the three source lean angles span the first, middle and last grip cels
    lean = L.lbz_grapple_hang_cells[sector + 1]
    count = len(animation['right'])
    leans = len(set(animation['right']))
    ticks = rec.obj_player_pose_ticks
    sway = floor((ticks - (ticks > 0)) / animation['ticksPerFrame']) % count
    return when(get('kind', row).eq('ride-grapple'), draw(floor(lean * (leans - 1) / 2)), else_=draw(sway))


def _drum_held(rec):
    row = L.lbz_drum_rider[2 if rec.prefix else 1]
    return (row > 0) & rec.obj_standing.eq(row)


def _upright(rec):
    return all_(rec.s3k_dead.eq(0), ~rec.hurt_active, ~rec.player_pose.eq('death'), ~rec.player_pose.eq('hurt'))


def sidekick_on_drum():
    # match the visible drum pose: grips and lifts take precedence over a lingering contact
    return all_(V.s3k_sidekick.eq(1), _drum_held(P2), _upright(P2),
                P2.lbz_grapple_row.eq(0), P2.lbz_elevator_rider.eq(0))


def sonic_poses(polish, h):
    place = h['place']
    y = V.player_y - V.camera_y
    x = V.player_x - V.camera_x
    animations = polish['animations']

    def frame(role, cell):
        name = 'sonic_anim_pose_' + role
        right = costume(L[name + '_right'][cell + 1])
        if 'left' not in animations[role]:
            return [right]
        return [when(V.facing < 0, [costume(L[name + '_left'][cell + 1])], else_=[right])]

    def pose(role, held, select, foot_y):
        lift = h['familyLift'](h['poses'](animations[role]))
        return when(held, [V.sonic_render_angle.set(0), point_in_direction(90), place(x, foot_y),
                           V.sonic_body_x.set(V.player_x), V.sonic_body_y.set(V.camera_y + foot_y + FOOT_DROP + lift),
                           select])

    grip_y = y + 21 - 31 * h['sonicScale']
    return {'branches': [when(_upright(P1), [
        pose('twirl', _drum_held(P1), frame('twirl', L.lbz_drum_cell[1]), y - FOOT_DROP),
        pose('liftTurn', P1.lbz_elevator_rider > 0, _lift_phase(P1, lambda cell: frame('liftTurn', cell)), y - FOOT_DROP),
        pose('hang', P1.lbz_grapple_row > 0,
             _grip_phase(P1, animations['hang'], lambda cell: frame('hang', cell)), grip_y),
    ])]}


def _water_stamp(view):
    half_w, half_h = view['halfWidth'], view['height'] / 2
    line = V.s3k_water_visual_y - V.camera_y
    wet = costume(join('lbz-wet-', block('looks_costumenumbername', {}, {'NUMBER_NAME': 'name'})))
    return when(line < -half_h, [stamp()], else_=[
        when(line > half_h, [wet, stamp()], else_=[
            clipping.box(-half_w, line, half_w, half_h), stamp(), clipping.clear(),
            wet, clipping.box(-half_w, -half_h, half_w, line), stamp(), clipping.clear(),
        ]),
    ])


def character_riders(polish, place, view):
    animations = polish['riderAnimations']
    entries = polish['riderCostumes']
    names = {r['name'] for r in entries}
    for actor in ('tails', 'knuckles'):
        names.update(entry['name'] for entry in polish['characters'][actor]['costumes'])
    lists = []
    for role, animation in animations.items():
        for side in ('left', 'right'):
            if side in animation:
                frames = animation[side]
                missing = {n for n in frames if n not in names or 'lbz-wet-' + n not in names}
                if missing:
                    raise ValueError(f'missing dry or wet {role} frames {sorted(missing)}')
                lists.append(list_('lbz_' + role + '_' + side, frames))

    def draw(rec, actor, ordinary):
        def frame(role, cell):
            name = 'lbz_' + actor + '_' + role
            right = L[name + '_right'][cell + 1]
            if 'left' not in animations[actor + '_' + role]:
                return [costume(right)]
            return [when(rec.facing < 0, [costume(L[name + '_left'][cell + 1])], else_=[costume(right)])]

        y = rec.player_y - V.s3k_sidekick_fold_y if rec.prefix else rec.player_y
        x = rec.player_x - V.camera_x
        grip = rec.lbz_grapple_row > 0
        lift = rec.lbz_elevator_rider > 0
        held = _upright(rec) & (grip | lift | _drum_held(rec))
        if rec.prefix:
            held = held & V.s3k_sidekick.eq(1)
        hang = _grip_phase(rec, animations[actor + '_hang'], lambda cell: frame('hang', cell))
        foot = when(lift, [_lift_phase(rec, lambda cell: frame('liftTurn', cell))],
                    else_=frame('twirl', L.lbz_drum_cell[2 if rec.prefix else 1]))
        return [when(held, [
            point_in_direction(90),
            when(grip, [hang, place(x, y + 21 - V.camera_y)], else_=[foot, place(x, y - FOOT_DROP - V.camera_y)]),
            _water_stamp(view),
        ], else_=ordinary)]

    return {'declarations': lists, 'entries': entries, 'draw': draw}
