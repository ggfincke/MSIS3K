# engine/presentation/knuckles_render.py
# knuckles' pose to costume & stamp on the characters sprite: his move states, ground set & animation frames

from engine.core.tables import read_table
from engine.core.blocks import V, costume_frame, floor, math, when
from engine.core.fence import placer
from engine.player import super_forms
from engine.player.knuckles import CLIMB, FALL, GLIDE, LEDGE, LEDGE_TICKS, SLIDE, abs_

# Knuckles_ClimbLedge_Frames' running offsets for the three drawn frames, (x by facing, y up) px from the climb's place
LEDGE_OFFSETS = read_table('assets/tables/engine-presentation-knuckles_render.json', 'LEDGE_OFFSETS', list, 3)
# the climb's art sits a pixel nearer the wall: the source's x_radius 10 against the port's 11 px radius
CLIMB_DX = 1
# the walk turns into the run at $600 (6.0) of inertia, as Animate_Knuckles' walk script picks
RUN_SPEED = 6


# the characters sprite's costumes for knuckles; catalog is the polish catalog, whose characters entry is
# assets/characters-catalog.json (engine/zone_entry.py)
def media(catalog):
    return catalog['characters']['knuckles']['costumes']


class _Draw:
    """Knuckles' draw for one record: each pose's costume by facing & frame, then the place it stamps at.

    rec is engine/player/characters.py's PlayerRec and c the characters context (engine/presentation/stage.py), whose animations
    hold every knuckles_<pose> entry's frames by facing & ticksPerFrame.
    """

    def __init__(self, rec, c):
        self.rec, self.c, self.animations = rec, c, c['animations']
        zone_id = c['view'].get('zoneId')
        self.sk = super_forms.enabled(zone_id)
        self.inverted = super_forms.inverted_zone(zone_id)

    def frames(self, pose):
        return self.animations['knuckles_' + pose]

    # pose's frame at index by rec's facing, or the one given
    def at(self, pose, index, facing=None):
        animation = self.frames(pose)
        facing = self.rec.facing if facing is None else facing
        if self.inverted:
            facing = facing * V.s3k_gravity
        if 'firstFrame' in animation:
            from engine.presentation.stage import character_frame
            return [character_frame(animation, index, facing)]
        return [when(facing < 0, costume_frame(animation['left'], index), else_=costume_frame(animation['right'], index))]

    # pose by ticks (knux_anim by default), looping or held on its last frame
    def timed(self, pose, ticks=None, hold=False, *, facing=None):
        animation = self.frames(pose)
        if self.sk and len(animation['right']) == 1:
            return self.at(pose, 0, facing)
        ticks = self.rec.knux_anim if ticks is None else ticks
        index = floor(ticks / animation['ticksPerFrame'])
        if hold and 'firstFrame' in animation:
            last = len(animation['right']) - 1
            return [when(index < last, self.at(pose, index, facing), else_=self.at(pose, last, facing))]
        return self.at(pose, index if hold else index % len(animation['right']), facing)

    # a speed-timed pose, whose frames knux_anim counts (engine/player/knuckles.py _anim_count)
    def stepped(self, pose):
        return self.at(pose, floor(self.rec.knux_anim) % len(self.frames(pose)['right']))

    # Knuckles_Set_Gliding_Animation: the turn's byte angle picks the frame by eighths; facing left is the right-facing
    # frame mirrored, & the turn between stays unflipped either way: its poses (the catalog's, right to left) share the
    # turn's span evenly by how far the heading is from right
    def glide(self):
        rec = self.rec
        eighth = floor((rec.knux_turn + 16) / 32) % 8
        turn = self.frames('glide_turn')['right']
        # the heading's distance from right (0..$80); the turn frames cover $10..$70 of it
        off = 128 - abs_(128 - rec.knux_turn)
        glide = self.frames('glide')
        cycle = floor(rec.knux_anim / glide['ticksPerFrame'])
        if 'firstFrame' in glide or self.inverted:
            frame = cycle % len(glide['right'])
            # at heading $90 the turn reaches its upper endpoint, just before the next pose in the flat table
            turn_frame = floor((off - 16) * len(turn) / 96) - off.eq(112)
            return [when(eighth.eq(0), self.at('glide', frame, 1), else_=[
                when(eighth.eq(4), self.at('glide', frame, -1),
                     else_=self.at('glide_turn', turn_frame, 1)),
            ])]
        return [when(eighth.eq(0), costume_frame(glide['right'], cycle % len(glide['right'])), else_=[
            when(eighth.eq(4), costume_frame(glide['left'], cycle % len(glide['left'])),
                 else_=costume_frame(turn, floor((off - 16) * len(turn) / 96))),
        ])]

    # the climb: its frame (knux_frame) while it moves, else the still pose (the source's reset to the first)
    def climb(self):
        rec = self.rec
        return [when(rec.knux_delta.eq(0), self.timed('climb_idle'),
                     else_=self.at('climb', rec.knux_frame % len(self.frames('climb')['right'])))]

    # the ground & air set below the move states, as player_pose names it, lowest first so a later test's costume wins;
    # only player 1 has the look & the act clear
    def ground(self):
        rec = self.rec
        pose = rec.player_pose
        thumbs_up = V.s3k_transition_lock.eq(1) & (
            (V.s3k_transition_state > 2) | (V.s3k_transition_state.eq(2) & (V.s3k_transition_ticks > 70)))
        victory = when(V.s3k_transition_state.eq(2), self.timed('victory', V.s3k_transition_ticks - 71, hold=True),
                       else_=self.at('victory', len(self.frames('victory')['right']) - 1))
        if self.sk:
            idle = [self.timed('idle')] if rec.prefix else [
                when(thumbs_up, [victory], else_=[
                    when(V.s3k_look_state.eq(2), self.timed('duck', V.s3k_look_ticks, hold=True), else_=[
                        when(V.s3k_look_state.eq(1), self.timed('look_up', V.s3k_look_ticks, hold=True),
                             else_=self.timed('idle')),
                    ]),
                ]),
            ]
            # priority order matches the non-sk last-wins list without double-looking up walk/run on idle or roll
            branches = [
                (rec.spin_charge > 0, self.timed('spindash', V.stage_ticks)),
                (rec.rolling | pose.eq('roll') | pose.eq('jump'), self.stepped('roll')),
                (rec.skid_active, self.timed('skid', rec.skid_ticks, hold=True)),
                (pose.eq('push'), self.timed('push', rec.s3k_push_ticks)),
                (pose.eq('getup'), self.timed('getup', hold=True)),
                (pose.eq('glide_land'), self.timed('duck', hold=True)),
                (pose.eq('idle'), idle),
            ]
            body = [when(abs_(rec.ground_speed) < RUN_SPEED, self.stepped('walk'), else_=self.stepped('run'))]
            for cond, action in reversed(branches):
                body = [when(cond, action, else_=body)]
            return body
        idle = [self.timed('idle')]
        if not rec.prefix:
            idle += [
                when(V.s3k_look_state.eq(1), self.timed('look_up', V.s3k_look_ticks, hold=True)),
                when(V.s3k_look_state.eq(2), self.timed('duck', V.s3k_look_ticks, hold=True)),
                # past the results (a zone's own transition states restart the count) the last frame holds
                when(thumbs_up, [victory]),
            ]
        return [
            when(abs_(rec.ground_speed) < RUN_SPEED, self.stepped('walk'), else_=self.stepped('run')),
            when(pose.eq('idle'), idle),
            when(pose.eq('glide_land'), self.timed('duck', hold=True)),
            when(pose.eq('getup'), self.timed('getup', hold=True)),
            when(pose.eq('push'), self.timed('push', rec.s3k_push_ticks)),
            when(rec.skid_active, self.timed('skid', rec.skid_ticks, hold=True)),
            when(rec.rolling | pose.eq('roll') | pose.eq('jump'), self.stepped('roll')),
            when(rec.spin_charge > 0, self.timed('spindash', V.stage_ticks)),
        ]

    # only player 1 rides a carrier; his grip starts at capture, other poses follow the stage clock
    def carried(self):
        rec = self.rec
        if rec.prefix:
            return []
        tests = []
        for name, held in self.c['objectPoseTests'](rec, 1):
            per, count = self.frames(name)['ticksPerFrame'], len(self.frames(name)['right'])
            ticks = rec.obj_player_pose_ticks - 1 if name == 'hang' else V.stage_ticks
            draw = self.at(name, floor(ticks / per) % count, rec.obj_player_pose_facing)
            if name == 'hang':
                held = held & ~rec.player_pose.eq('hurt') & ~rec.player_pose.eq('death')
                draw += self.c['gripPosition'](rec)
                if self.inverted:
                    from engine.presentation.stage import point_in_direction
                    draw.append(point_in_direction(90 * V.s3k_gravity))
            tests.append(when(held, draw))
        if grip := self.c['knucklesCarryGrip']:
            # a story actor owns a row, while tails assist uses row zero
            held = rec.obj_player_pose.eq('carried') & (rec.obj_player_pose_object > 0)
            held = held & ~rec.player_pose.eq('hurt') & ~rec.player_pose.eq('death')
            hang = self.timed('hang', rec.obj_player_pose_ticks - 1, facing=rec.obj_player_pose_facing)
            tests.append(when(held, [*hang, *grip]))
        return [when(~rec.obj_player_pose.eq(''), tests)]

    # the costume, each test over the ones before it: the ground & air set, the move state's, a carrier's pose, then
    # hurt & death (the kill leaves obj_player_pose until the respawn)
    def costume(self):
        rec = self.rec
        state = rec.s3k_char_state
        moves = [
            (GLIDE, self.glide()), (FALL, self.timed('fall', hold=True)), (SLIDE, self.timed('slide')),
            (CLIMB, self.climb()), (LEDGE, self.at('ledge', floor(rec.s3k_char_timer / LEDGE_TICKS))),
        ]
        if self.sk:
            sk_moves = [
                (GLIDE, self.glide()), (CLIMB, self.climb()), (FALL, self.timed('fall', hold=True)),
                (SLIDE, self.timed('slide')), (LEDGE, self.at('ledge', floor(rec.s3k_char_timer / LEDGE_TICKS))),
            ]
            move_chain = []
            for move, body in reversed(sk_moves):
                move_chain = [when(state.eq(move), body, else_=move_chain)]
            # skip move poses on a carrier capture tick before carried_pose clears s3k_char_state
            moving = (state > 0) & ~rec.obj_controlled & ~rec.obj_boss_controlled
            alive = [when(moving, move_chain, else_=self.ground()), *self.carried()]
            return [when(rec.player_pose.eq('death'), self.timed('death', hold=True), else_=[
                when(rec.player_pose.eq('hurt'), self.timed('hurt'), else_=alive),
            ])]
        return [
            *self.ground(), *(when(state.eq(move), body) for move, body in moves), *self.carried(),
            when(rec.player_pose.eq('hurt'), self.timed('hurt')),
            when(rec.player_pose.eq('death'), self.timed('death', hold=True)),
        ]

    # rec's feet FOOT_DROP under his centre along the surface (upright off the ground) plus (dx, dy), turned w/ it
    def place(self, dx=0, dy=0):
        # * engine/presentation/stage.py imports this module, so its helpers load at draw time
        from engine.presentation.stage import FOOT_DROP, point_in_direction

        rec, angle = self.rec, V.char_render_angle
        if self.inverted:
            angle = super_forms.render_angle(angle)
            dy = dy * V.s3k_gravity if dy else 0
        go = placer(self.c['view'])
        return [
            go(rec.player_x + dx - V.camera_x + math('sin', angle) * FOOT_DROP,
               rec.player_y + dy - V.camera_y - math('cos', angle) * FOOT_DROP),
            point_in_direction(90 - angle),
        ]

    # the place: the ledge's frames at their offsets from the climb's place, the climb against its wall, else his own
    def position(self):
        rec = self.rec
        frame = floor(rec.s3k_char_timer / LEDGE_TICKS)
        ledge = [self.place(rec.facing * dx, dy) for dx, dy in LEDGE_OFFSETS]
        offsets = when(frame.eq(0), ledge[0], else_=[when(frame.eq(1), ledge[1], else_=ledge[2])])
        if self.sk:
            on_wall = (rec.s3k_char_state > SLIDE) & ~rec.obj_controlled & ~rec.obj_boss_controlled
            placed = [when(on_wall, [
                when(rec.s3k_char_state.eq(LEDGE), [offsets], else_=self.place(rec.facing * CLIMB_DX)),
            ], else_=self.place())]
        else:
            placed = [when(rec.s3k_char_state.eq(LEDGE), [offsets], else_=[
                when(rec.s3k_char_state.eq(CLIMB), self.place(rec.facing * CLIMB_DX), else_=self.place()),
            ])]
        return [
            V.char_render_angle.set(0), when(rec.grounded.eq(1), [V.char_render_angle.set(rec.surface_angle)]),
            # a carrier's pose stands upright, as sonic's object poses do
            [] if rec.prefix else when(~rec.obj_player_pose.eq(''), [V.char_render_angle.set(0)]),
            *placed,
        ]


# rec's knuckles (engine/player/characters.py PlayerRec) placed, dressed & stamped; c is engine/presentation/stage.py's characters
# context
def draw(rec, c):
    drawing = _Draw(rec, c)
    body = [*drawing.position(), *drawing.costume()]
    zone_id = c['view'].get('zoneId')
    effects = super_forms.appearance(rec, zone_id) if super_forms.enabled(zone_id) else []
    return [*effects, *body, c['stamp']()]
