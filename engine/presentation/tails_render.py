# engine/presentation/tails_render.py
# tails' animation to costume & stamp on the characters sprite: the body, & his separate tail behind it

from engine.core.blocks import V, costume, costume_frame, floor, math, when
from engine.core.fence import placer
from engine.player import super_forms
from engine.player.tails import ANIM

# Obj_Tails_Tail_AniSelection by tails' animation, the catalog's tails_tail_<name> (none: the body draws its own):
# the look up's flick plays once into the swish, the roll's is directional & the flight's rise ascends (Fly2)
# detail: engine/NOTES.md#tails
TAIL = {'idle': 'swish', 'duck': 'swish', 'look_up': 'flick', 'roll': 'directional', 'spindash': 'spindash',
        'skid': 'skid', 'push': 'push', 'fly': 'fly', 'fly_tired': 'fly'}
# the walk & run (Animate_Tails' $FF), roll ($FE) frame by the speed phase; these hold their last frame
PHASED = {'walk', 'run', 'roll'}
ONE_SHOT = {'duck', 'look_up', 'hurt'}


# the characters sprite's costumes for tails; catalog is the polish catalog, whose characters entry is
# assets/characters-catalog.json (engine/zone_entry.py)
def media(catalog):
    return catalog['characters']['tails']['costumes']


class _GravityDraw:
    # a half turn reverses the costume's facing. travel and hand placement still use world x
    def __init__(self, rec):
        self.record = rec
        self.vy = rec.vy * V.s3k_gravity
        self.costume_facing = rec.facing * V.s3k_gravity
        self.obj_player_pose_facing = rec.obj_player_pose_facing * V.s3k_gravity

    def __getattr__(self, name):
        return getattr(self.record, name)


# an animation's frame index by facing (rec's own unless given); an animation w/o left frames shows its right ones
def _frame(rec, animation, index, facing=None):
    if facing is None:
        facing = rec.costume_facing if isinstance(rec, _GravityDraw) else rec.facing
    if 'firstFrame' in animation:
        from engine.presentation.stage import character_frame
        return character_frame(animation, index, facing)
    right = animation['right']
    left = animation.get('left') or right
    if len(right) == 1 and len(left) == 1:
        return when(facing < 0, [costume(left[0])], else_=[costume(right[0])])
    return when(facing < 0, costume_frame(left, index), else_=costume_frame(right, index))


# an animation looped on ticks at ticks_per_frame (the catalog's by default), or once, holding its last frame
def _timed(rec, animation, ticks, *, once=False, ticks_per_frame=None, facing=None):
    count, per = len(animation['right']), ticks_per_frame or animation['ticksPerFrame']
    if count == 1:
        return _frame(rec, animation, 0, facing)
    if once:
        return when(ticks < (count - 1) * per, [_frame(rec, animation, floor(ticks / per), facing)],
                    else_=[_frame(rec, animation, count - 1, facing)])
    return _frame(rec, animation, floor(ticks / per) % count, facing)


# rec's feet at char_render_angle, FOOT_DROP below its centre along that normal (engine/presentation/stage.py foot_position),
# turned to it; the feet pivot makes any turn one about the centre. the sidekick's y folds onto the camera's copy of
# a wrapping act (engine/player/sidekick.py _fold)
def _place(rec, c):
    # presentation imports this module, so its names are read once both have loaded
    from engine.presentation.stage import FOOT_DROP, point_in_direction
    angle = V.char_render_angle
    if isinstance(rec, _GravityDraw):
        angle = super_forms.render_angle(angle)
    y = rec.player_y - V.camera_y - V.s3k_sidekick_fold_y if rec.prefix else rec.player_y - V.camera_y
    return [
        placer(c['view'])(rec.player_x - V.camera_x + math('sin', angle) * FOOT_DROP,
                          y - math('cos', angle) * FOOT_DROP),
        point_in_direction(90 - angle),
    ]


# the body's turn: the surface's on the ground, upright in the air
def _surface_angle(rec):
    return [V.char_render_angle.set(0), when(rec.grounded.eq(1), [V.char_render_angle.set(rec.surface_angle)])]


# the directional tail's turn: its travel (x_vel, y_vel's GetArcTan in AniTails_Tail03) from his facing, mirrored for
# a left-facing tail; still, it points straight back
def _travel_angle(rec):
    angle, forward = V.char_render_angle, rec.vx * rec.facing
    return [
        angle.set(0),
        when(forward > 0.01, [angle.set(math('atan', rec.vy / forward))], else_=[
            when(forward < -0.01, [
                angle.set(math('atan', rec.vy / forward) + 180), when(rec.vy < 0, [angle.change(-360)]),
            ], else_=[when(rec.vy > 0.01, [angle.set(90)]), when(rec.vy < -0.01, [angle.set(-90)])]),
        ]),
        angle.set(angle * rec.facing),
    ]


# a case per value of a numeric block, as a binary search over the sorted cases
def _switch(value, cases):
    if len(cases) == 1:
        return cases[0][1]
    mid = len(cases) // 2
    return [when(value < cases[mid][0], _switch(value, cases[:mid]), else_=_switch(value, cases[mid:]))]


# the body's frame for animation name: phased walks & rolls, the swim's rise at twice its rate (AniTails26 against
# 25), the victory after the act clear's thumbs-up, held on its last frame past the results (engine/presentation/stage.py
# _idle_pose)
def _body(rec, c, name):
    animations, ticks = c['animations'], rec.tails_anim_ticks
    animation = animations['tails_' + name]
    if name in PHASED:
        return [_frame(rec, animation, floor(rec.tails_anim_phase) % len(animation['right']))]
    if name in ('swim', 'swim_tired'):
        rising = max(1, animation['ticksPerFrame'] // 2)
        return [when(rec.vy > 0, [_timed(rec, animation, ticks, ticks_per_frame=rising)],
                     else_=[_timed(rec, animation, ticks)])]
    if name == 'idle':
        victory = animations['tails_victory']
        thumbs_up = V.s3k_transition_lock.eq(1) & (
            (V.s3k_transition_state > 2) | (V.s3k_transition_state.eq(2) & (V.s3k_transition_ticks > 70)))
        last = _frame(rec, victory, len(victory['right']) - 1)
        cheer = when(V.s3k_transition_state.eq(2), [_timed(rec, victory, V.s3k_transition_ticks - 71, once=True)],
                     else_=[last])
        return [when(thumbs_up, [cheer], else_=[_timed(rec, animation, ticks)])]
    return [_timed(rec, animation, ticks, once=name in ONE_SHOT)]


# the tail for animation name, stamped first so the body covers it
def _tail(rec, c, name):
    animations, ticks = c['animations'], rec.tails_anim_ticks
    tail = TAIL.get(name)
    if tail is None:
        return []
    angle = _travel_angle(rec) if tail == 'directional' else _surface_angle(rec)
    animation = animations['tails_tail_' + tail]
    if tail == 'flick':
        # AniTails_Tail02 plays once, then $FD hands over to the swish
        swish, length = animations['tails_tail_swish'], len(animation['right']) * animation['ticksPerFrame']
        frame = when(ticks < length, [_timed(rec, animation, ticks)], else_=[_timed(rec, swish, ticks - length)])
    elif name == 'fly':
        frame = when(rec.vy > 0, [_timed(rec, animations['tails_tail_ascend'], ticks)],
                     else_=[_timed(rec, animation, ticks)])
    else:
        frame = _timed(rec, animation, ticks)
    return [*angle, *_place(rec, c), frame, c['stamp']()]


# the grip starts at capture at the handle; the other carrier poses loop at his feet on the stage clock
def _carried(rec, c, name):
    animations, facing = c['animations'], rec.obj_player_pose_facing
    if name == 'hang':
        grip = _timed(rec, animations['tails_hang'], rec.obj_player_pose_ticks - 1, facing=facing)
        hand = c['gripPosition'](rec)
        if isinstance(rec, _GravityDraw):
            from engine.presentation.stage import point_in_direction
            hand = [*hand, point_in_direction(90 * V.s3k_gravity)]
        return [grip, *hand, c['stamp'](), V.char_carried.set(1)]
    upright = [V.char_render_angle.set(0), *_place(rec, c)]
    tail = _timed(rec, animations['tails_tail_directional'], V.stage_ticks, facing=facing)
    return [
        *([*upright, tail, c['stamp']()] if name == 'roll' else []),
        *upright, _timed(rec, animations['tails_' + name], V.stage_ticks, facing=facing), c['stamp'](),
        V.char_carried.set(1),
    ]


# either rider under a carrier's pose: each named pose's stand-in drawn & char_carried set, which keeps his own draw out;
# a pose the table leaves out keeps his own, as do the hurt & death poses over a pose a hit or the kill left
def _carried_draw(rec, c):
    stand_ins = [when(test, _carried(rec, c, name)) for name, test in c['objectPoseTests'](rec, 0)]
    own = rec.obj_player_pose.eq('') | rec.player_pose.eq('death') | rec.tails_anim.eq(ANIM['hurt'])
    if super_forms.enabled(c['view'].get('zoneId')):
        own = own | rec.hurt_active | rec.player_pose.eq('hurt')
    return [V.char_carried.set(0), when(~own, stand_ins)]


# rec's tails (engine/player/characters.py PlayerRec) stamped from his animation (engine/player/tails.py pose): the tail, then the
# body at its feet; the death pose loops on the stage clock (the kill holds no physics tick). the stand-in's test
# stays flat, a flag & no nest, under the toolkit's json depth; c is engine/presentation/stage.py's characters context
def draw(rec, c):
    zone_id = c['view'].get('zoneId')
    sk = super_forms.enabled(zone_id)
    effects = super_forms.appearance(rec, zone_id) if sk else []
    if super_forms.inverted_zone(zone_id):
        rec = _GravityDraw(rec)
    death = _timed(rec, c['animations']['tails_death'], V.stage_ticks)
    # the supplied art bakes the tail into every pose except the rolling ball
    if c['view'].get('mhzCharacters'):
        tail = [when(rec.tails_anim.eq(ANIM['roll']), _tail(rec, c, 'roll'))]
    else:
        tail = _switch(rec.tails_anim, [(ANIM[name], _tail(rec, c, name)) for name in ANIM])
    body = _switch(rec.tails_anim, [(ANIM[name], _body(rec, c, name)) for name in ANIM])
    dead = rec.player_pose.eq('death')
    hurt = (rec.hurt_active | rec.player_pose.eq('hurt')) if sk else None
    hurt_pose = _body(rec, c, 'hurt') if sk else []
    if rec.prefix:
        from engine.player.assist import CARRY
        from engine.presentation.stage import carry_grip_position

        # the scripted intro moves tails outside his usual animation tick, so use the stage clock while he carries
        scripted = V.s3k_sidekick.eq(3)
        tired = rec.tails_anim.eq(ANIM['fly_tired']) | rec.tails_anim.eq(ANIM['swim_tired'])
        flight = rec.tails_anim.eq(ANIM['fly']) | rec.tails_anim.eq(ANIM['swim']) | tired
        carrying = (scripted | (V.s3k_sidekick.eq(CARRY) & flight)) & V.obj_boss_controlled & V.obj_player_pose.eq('carried')
        normal_place = placer(c['view'])

        def place(x, y):
            if isinstance(rec, _GravityDraw):
                origin = V.player_y - V.camera_y
                y = origin + (y - origin) * V.s3k_gravity
            return normal_place(x, y)

        # the tired cels lower both arms and put the near glove two pixels ahead of the foot pivot
        grip = when(tired & ~scripted, [carry_grip_position(place, rec.facing, hand_x=2, hand_y=3.5)],
                    else_=[carry_grip_position(place, rec.facing)])
        skip_tail = (dead | carrying | hurt) if sk else (dead | carrying)
        living = [
            when(scripted & carrying, [_timed(rec, c['animations']['tails_fly'], V.stage_ticks)], else_=body),
            when(carrying, [grip]),
        ]
        if sk:
            living = [when(hurt, hurt_pose, else_=living)]
        return [
            *effects, *_carried_draw(rec, c),
            when(V.char_carried.eq(0), [
                when(skip_tail, [], else_=tail), *_surface_angle(rec), *_place(rec, c),
                when(dead, [death], else_=living), c['stamp'](),
            ]),
        ]
    carried = V.char_carried.eq(1)
    skip_tail = (dead | carried | hurt) if sk else (dead | carried)
    p1_body = [when(hurt, hurt_pose, else_=body), c['stamp']()] if sk else [*body, c['stamp']()]
    return [
        *effects, *_carried_draw(rec, c), when(skip_tail, [], else_=tail), *_surface_angle(rec), *_place(rec, c),
        when(dead | carried, [when(~carried, [death, c['stamp']()])], else_=p1_body),
    ]
