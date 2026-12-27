# engine/world/air.py
# underwater air (Obj_AirCountdown), the players' timers, warning bubbles & drowning

from engine.core.blocks import L, V, broadcast, call, costume, declare, floor, join, list_, named, procedure, receive, repeat, \
    stamp, when
from engine.core.tables import read_table
from engine.player import assist, sidekick
from engine.player.characters import P1, P2, characters_live
from engine.player.physics import abs_
from engine.world.terrain import active, sprite

# air_left's full count, in seconds of air (Player_ResetAirTimer)
AIR_FULL = 30
# the bubble & number pool: Obj_AirCountdown's children take free object slots (AllocateObject); a full pool spawns none
AIR_SLOTS = 16
# one number lasts less than the two seconds until the next one
SIDEKICK_NUMBER = AIR_SLOTS + 1
SIDEKICK_AIR = {'s3k_sidekick_air_left': AIR_FULL, 's3k_sidekick_air_second': 0}
ANIM_END, ANIM_POP, ANIM_FLASH = 0xFC, 0xD, 7
EMPTY_FRAME = 0x16
# Ani_AirCountdown's scripts in slot order, each its delay & frames; the end code goes on here
AIR_ANIMS = [[*script, ANIM_END] for script in read_table('assets/tables/engine-world-air.json', 'AIR_SCRIPTS', list, 15)]
AIR_WOBBLE = read_table('assets/tables/engine-world-air.json', 'AIR_WOBBLE', list, 128)
if any(type(value) is not int or not -128 <= value <= 127 for value in AIR_WOBBLE):
    raise ValueError('Invalid bubble displacement')
# the object routines a slot holds (routine(a0)), w/ 1 for a slot spawned this tick (routine 0, AirCountdown_Init) & 0
# for a free slot: 2 animate, 4 rise, 6 display (popped at the surface), 8 & $10 delete, $C the number fixed to the
# screen (AirCountdown_AirLeft) & $E its flash (AirCountdown_DisplayNumber)
FREE, INIT, ANIMATE, RISE, POPPED, GONE, NUMBER, FLASH, DONE = 0, 1, 2, 4, 6, 8, 0xC, 0xE, 0x10
SLOT_FIELDS = ['routine', 'x', 'y', 'base', 'angle', 'anim', 'prev', 'index', 'delay', 'frame', 'count']
# the stage scalars: air_left, the last tick's underwater status, shield & transition state, the countdown object's
# $3C second timer, $36 number gap, $3A bubble flag (bit 7 number due, bit 6 made), $38 bubbles left this second, $3E
# ticks to the next & $30 drown ticks, and the pool's live slots, cursor & reads
AIR_STATE = {
    's3k_air_left': AIR_FULL, 's3k_air_wet': 0, 's3k_air_shield': 0, 's3k_air_card': 0, 's3k_air_live': 0,
    's3k_air_second': 0, 's3k_air_gap': 0,
    's3k_air_make': 0, 's3k_air_due': 0, 's3k_air_made': 0, 's3k_air_extra': 0, 's3k_air_next': 0, 's3k_air_drown': 0,
    's3k_air_read': 0, 's3k_air_i': 0, 's3k_air_s': 0, 's3k_air_state': 0, 's3k_air_at': 0, 's3k_air_code': 0,
}
# the scalars each use sets first, which a stage reset leaves alone
AIR_SCRATCH = ['s3k_air_read', 's3k_air_i', 's3k_air_s', 's3k_air_state', 's3k_air_at', 's3k_air_code']
# the messages the air sends: its warning chime, the drowning track's start (Play_Music(mus_Drowning)) & the restore
# (Player_ResetAirTimer's Play_Music once the countdown started); engine/presentation/audio.py receives them in a zone w/ water
AIR_MESSAGES = ['sfx_air_ding', 'music_drowning', 'music_air_restore']
# the bubble shield's obj_shield (engine/objects/runtime.py monitor subtype 7)
BUBBLE_SHIELD = 7


# the acts of a zone manifest that hold water (its acts' water start), which the audio & presentation descriptors pass as
# wetActs so a dry build carries none of the air's art or sounds
def wet_acts(manifest):
    return sorted(int(act) for act, entry in manifest['acts'].items() if entry.get('water') is not None)


def _slot(field):
    return L['s3k_air_' + field][V.s3k_air_i]


def _put(field, value):
    return L['s3k_air_' + field].replace(V.s3k_air_i, value)


def _start_bubble(player, animation, count):
    return [
        _put('routine', INIT), _put('x', player.player_x + 6), _put('y', player.player_y), _put('angle', 0),
        _put('anim', animation), _put('prev', 0), _put('index', 0), _put('delay', 0), _put('frame', 0),
        _put('count', count),
        when(player.facing < 0, [_put('x', player.player_x - 6), _put('angle', 0x40)]),
    ]


def _sidekick_air():
    left, second = V.s3k_sidekick_air_left, V.s3k_sidekick_air_second
    number = procedure('s3k_sidekick_air_number', [
        V.s3k_air_i.set(SIDEKICK_NUMBER),
        when(_slot('routine').eq(FREE), [V.s3k_air_live.change(1)]),
        *_start_bubble(P2, floor(left / 2), 0x1C),
    ], label='show how much air Tails has left',
        comment='Tails has a separate slot for his numbers. This keeps all 16 slots and the random sequence for player 1.')
    drown = procedure('s3k_sidekick_drown', [
        call('s3k_p2_enter'), call('physics_respawn'),
        V.player_pose.set('death'), V.vy.set(0), V.s3k_dead_ticks.set(120), call('s3k_p2_leave'),
        assist.drop(), left.set(AIR_FULL), second.set(0),
    ], label='start sinking as Tails',
        comment='Respawning inside the swap costs no life. Tails sinks for two seconds before flying back.')
    tick = procedure('s3k_sidekick_air_tick', [
        when(sidekick.passing(), [
            when(P2.in_water & ~P2.obj_shield.eq(BUBBLE_SHIELD), [
                second.change(-1), when(second < 0, [
                    second.set(59), left.change(-1),
                    when(left < 0, [call('s3k_sidekick_drown')], else_=[
                        when((left < 12) & (left % 2).eq(1), [call('s3k_sidekick_air_number')]),
                    ]),
                ]),
            ], else_=[left.set(AIR_FULL)]),
        ], else_=[left.set(AIR_FULL), second.set(0)]),
        when((left > 12) & (L.s3k_air_routine[SIDEKICK_NUMBER] > FREE), [
            L.s3k_air_routine.replace(SIDEKICK_NUMBER, FREE), V.s3k_air_live.change(-1),
        ]),
    ], label='count down air for the partner',
        comment='Only following or carrying uses air. Surfacing restores 30 seconds and keeps the 60-tick clock.')
    return [tick, number, drown]


# the air's declarations & procedures for engine/game.py (a build holding a wet act): every scalar resets w/ the stage
# (s3k_air_stage_reset), as Level clears the object ram & Sonic_Init fills air_left; view is the build's profile, whose view
# a bubble rising out of is deleted
def create_air(view):
    # the bubbler uses this module's air & shield constants
    from engine.objects.bubbler import breathe_bubble

    chars = characters_live(view)
    slots = SIDEKICK_NUMBER if chars else AIR_SLOTS
    state = {**AIR_STATE, **SIDEKICK_AIR} if chars else AIR_STATE
    starts = [0]
    for script in AIR_ANIMS[:-1]:
        starts.append(starts[-1] + len(script))
    declarations = [
        *(named(id, value) for id, value in state.items()),
        *(list_('s3k_air_' + field, [0] * slots) for field in SLOT_FIELDS),
        list_('s3k_air_anim_start', [start + 1 for start in starts]),
        list_('s3k_air_anim_bytes', [byte for script in AIR_ANIMS for byte in script]),
        list_('s3k_air_wobble', AIR_WOBBLE),
        *({'id': id, 'kind': 'broadcast', 'name': id} for id in AIR_MESSAGES),
    ]
    procedures = []

    def proc(id, body, *, label=None, comment=None):
        procedures.append(procedure(id, body, label=label, comment=comment))

    # Player_ResetAirTimer: once the countdown has started (air 12 or less) the level's music comes back (engine/presentation/audio.py
    # picks invincibility's or the boss's as the source does), then the air is full
    proc('s3k_air_reset', [
        when(~(V.s3k_air_left > 12), [broadcast('music_air_restore')]), V.s3k_air_left.set(AIR_FULL),
    ])

    # a breathed bubble (sub_2FBA8, which a zone's bubbler calls w/ its own sfx_Bubble cue): the air resets & sonic stops,
    # out of his jump & any air move, his roll undone, w/ a 35-tick move lock
    # adaptation: his anim $15 (the gulp) has no advance pose in our catalogs, so his pose follows his state
    proc('s3k_air_bubble', breathe_bubble(chars), label='check who can breathe the bubble',
         comment='Both players can breathe the same bubble. Stopping its rise tells the object to pop it once.')
    proc('s3k_air_gulp', [
        call('s3k_cancel_air_moves'), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
        V.move_lock.set(35), V.s3k_jumping.set(0), V.jump_cut_possible.set(0), V.rolling.set(0),
    ], label='stop to take a breath')

    # Animate_Sprite over Ani_AirCountdown for slot s3k_air_i: a new anim restarts its script; the delay counts down past
    # zero, then the next byte is the frame, or $FC, which moves the slot to its next routine
    anim_at = L.s3k_air_anim_start[_slot('anim') + 1]
    proc('s3k_air_animate', [
        when(~_slot('anim').eq(_slot('prev')), [_put('prev', _slot('anim')), _put('index', 0), _put('delay', 0)]),
        _put('delay', _slot('delay') - 1),
        when(_slot('delay') < 0, [
            V.s3k_air_at.set(anim_at), _put('delay', L.s3k_air_anim_bytes[V.s3k_air_at]),
            V.s3k_air_code.set(L.s3k_air_anim_bytes[V.s3k_air_at + 1 + _slot('index')]),
            when(V.s3k_air_code.eq(ANIM_END), [_put('routine', _slot('routine') + 2), _put('delay', 0)],
                 else_=[_put('frame', V.s3k_air_code)]),
            _put('index', _slot('index') + 1),
        ]),
    ])

    # AirCountdown_ShowNumber: a number bubble ($3C set) still growing (anim below 7) stops 28 ticks after its spawn and
    # stays where it is on the screen (render_flags $80), counting $F more ticks before its flash
    proc('s3k_air_show_number', [when(_slot('count') > 0, [
        _put('count', _slot('count') - 1),
        when(_slot('count').eq(0) & (_slot('anim') < ANIM_FLASH), [
            _put('count', 0xF), _put('routine', NUMBER), _put('x', _slot('x') - V.camera_x),
            _put('y', _slot('y') - V.camera_y),
        ]),
    ])])

    # AirCountdown_MakeItem: a bubble 6 px ahead of sonic's mouth (angle $40 facing left), next 8-23 ticks on; drowning,
    # 0-7 ticks on, 12 px higher at a random sway w/ a big one ($E) every 4th frame; else once a number is due & under
    # 12 s are left, a quarter of the bubbles (or the second's last) carry air / 2. adaptation: a 16-slot pool scan
    d2 = floor(V.s3k_air_left / 2)
    as_number = [V.s3k_air_made.set(1), _put('anim', d2), _put('count', 0x1C)]
    proc('s3k_air_make_item', [
        call('s3k_random_number'), V.s3k_air_next.set(V.s3k_rng_word % 16 + 8),
        V.s3k_air_s.set(0), V.s3k_air_i.set(1),
        repeat(AIR_SLOTS, [when(V.s3k_air_s.eq(0) & _slot('routine').eq(FREE), [V.s3k_air_s.set(V.s3k_air_i)]),
                           V.s3k_air_i.change(1)]),
        when(V.s3k_air_s > 0, [
            V.s3k_air_i.set(V.s3k_air_s), V.s3k_air_live.change(1),
            *_start_bubble(P1, 6, 0),
            when(V.s3k_air_drown > 0, [
                V.s3k_air_next.set(V.s3k_air_next % 8), _put('y', V.player_y + 12),
                call('s3k_random_number'), _put('angle', V.s3k_rng_word % 256),
                when((V.stage_ticks % 4).eq(0), [_put('anim', 0xE)]),
            ], else_=[when(V.s3k_air_due & (V.s3k_air_left < 12), [
                call('s3k_random_number'),
                when(((V.s3k_rng_word % 4).eq(0) | V.s3k_air_extra.eq(0)) & V.s3k_air_made.eq(0), as_number),
            ])]),
            V.s3k_air_extra.change(-1),
            when(V.s3k_air_extra < 0, [V.s3k_air_make.set(0), V.s3k_air_due.set(0), V.s3k_air_made.set(0)]),
        ]),
    ])

    # the drown (AirCountdown_ReduceAir past zero): sfx_Drown (engine/presentation/audio.py's death watch reads the cause), ten more
    # bubbles, 120 ticks of sinking (Sonic routine $C, s3k_dead -1) & full air w/o a music change ($FF reads over 12);
    # sonic stops in the air, high priority & in his death pose, w/ what a kill drops
    drown = [
        V.s3k_air_left.set(AIR_FULL), V.s3k_air_extra.set(10), V.s3k_air_make.set(1), V.s3k_air_due.set(0),
        V.s3k_air_made.set(0), V.s3k_air_drown.set(120),
        V.s3k_death_x.set(V.player_x), V.s3k_death_y.set(V.player_y), V.s3k_death_plane.set(V.s3k_collision_plane),
        V.s3k_death_cause.set('drown'), V.s3k_death_object.set(''), V.deaths.change(1), call('s3k_kill_clear'),
        V.s3k_dead.set(-1), V.vx.set(0), V.vy.set(0), V.s3k_player_priority.set(1), V.player_pose.set('death'),
    ]
    # AirCountdown_Countdown, once a tick after sonic moves: each 60 ticks underwater w/o the bubble shield take a second
    # of air, w/ sfx_AirDing at 25, 20 & 15, mus_Drowning at 12 & from 12 on a number every other second; a second's
    # first bubble comes at once & a coin flip gives it a second one
    second = [
        V.s3k_air_second.set(59), V.s3k_air_make.set(1), V.s3k_air_due.set(0), V.s3k_air_made.set(0),
        call('s3k_random_number'), V.s3k_air_extra.set(V.s3k_rng_word % 2),
        V.s3k_air_read.set(V.s3k_air_left),
        when(V.s3k_air_read.eq(25) | V.s3k_air_read.eq(20) | V.s3k_air_read.eq(15), [broadcast('sfx_air_ding')]),
        when(~(V.s3k_air_read > 12), [
            when(V.s3k_air_read.eq(12), [broadcast('music_drowning')]),
            V.s3k_air_gap.change(-1), when(V.s3k_air_gap < 0, [V.s3k_air_gap.set(1), V.s3k_air_due.set(1)]),
        ]),
        V.s3k_air_left.change(-1),
        when(V.s3k_air_left < 0, drown, else_=[call('s3k_air_make_item')]),
    ]
    # the bubbles between seconds (loc_18594), & while sonic drowns, whose last tick puts him in the death fall (routine 6)
    proc('s3k_air_between', [when(V.s3k_air_make | V.s3k_air_due | V.s3k_air_made, [
        V.s3k_air_next.change(-1), when(V.s3k_air_next < 0, [call('s3k_air_make_item')]),
    ])])
    between = call('s3k_air_between')
    if chars:
        procedures.extend(_sidekick_air())
    proc('s3k_air_tick', [
        # Sonic_InWater & Sonic_OutWater: each crossing resets the air; Obj_BubbleShield's setup does too
        when(V.s3k_dead.eq(0), [
            when(~V.in_water.eq(V.s3k_air_wet), [V.s3k_air_wet.set(V.in_water), call('s3k_air_reset')]),
            when(V.obj_shield.eq(BUBBLE_SHIELD) & ~V.s3k_air_shield.eq(BUBBLE_SHIELD), [call('s3k_air_reset')]),
            V.s3k_air_shield.set(V.obj_shield),
        ]),
        # the in-level title card of an act switch (transition state 3; loc_2D810 & Obj_TitleCardWait) fills the air w/o
        # Player_ResetAirTimer, beside its Restore_LevelMusic
        when(V.s3k_transition_state.eq(3) & ~V.s3k_air_card.eq(3), [
            V.s3k_air_left.set(AIR_FULL), V.s3k_sidekick_air_left.set(AIR_FULL) if chars else [],
        ]),
        V.s3k_air_card.set(V.s3k_transition_state),
        when(V.s3k_air_drown > 0, [
            V.s3k_air_drown.change(-1), when(V.s3k_air_drown.eq(0), [V.s3k_dead.set(1)], else_=[between]),
        ], else_=[when(V.s3k_dead.eq(0) & ~V.obj_shield.eq(BUBBLE_SHIELD) & V.in_water, [
            V.s3k_air_second.change(-1), when(V.s3k_air_second < 0, second, else_=[between]),
        ])]),
        call('s3k_sidekick_air_tick') if chars else [],
    ])

    # sonic's routine $C: MoveSprite_TestGravity2 then $10 gravity, through the floor; the splash still plays out
    proc('s3k_air_sink', [
        V.player_pose.set('death'), when(V.water_splash_ticks > 0, [V.water_splash_ticks.change(-1)]),
        V.player_x.change(V.vx), V.player_y.change(V.vy), V.vy.change(-16 / 256), call('physics_record_input'),
    ])

    # the pool, after the countdown each tick (the bubbles' slots come after Breathing_bubbles), dead or alive: each slot
    # runs its routine once, as Obj_AirCountdown's index does, a delete's routine freeing it a tick after it was drawn
    # the view's edges plus Obj_AirCountdown's $10 width_pixels
    view_x, view_y = view['halfWidth'] + 16, 180 + 16
    routine = V.s3k_air_state
    free = [_put('routine', FREE), V.s3k_air_live.change(-1)]
    in_tunnel = V.obj_tunnel > 0
    restored = V.s3k_air_left > 12
    if chars:
        partner = V.s3k_air_i.eq(SIDEKICK_NUMBER)
        in_tunnel = (~partner & in_tunnel) | (partner & (P2.obj_tunnel > 0))
        restored = ~partner & restored
    rise = [
        when(in_tunnel, [_put('base', _slot('base') + 4)]),
        _put('x', _slot('base') + L.s3k_air_wobble[_slot('angle') % 128 + 1]), _put('angle', (_slot('angle') + 1) % 256),
        call('s3k_air_show_number'),
        when(_slot('routine') < NUMBER, [
            _put('y', _slot('y') + 1),
            # off the view, it is deleted (render_flags bit 7 clear)
            when((abs_(_slot('x') - V.camera_x) > view_x) | (abs_(_slot('y') - V.camera_y) > view_y), free),
        ]),
    ]
    display = [call('s3k_air_show_number'), call('s3k_air_animate')]
    # * the pool is walked only while a slot is live (s3k_air_live)
    proc('s3k_air_bubbles', [when(V.s3k_air_live > 0, [V.s3k_air_i.set(1), repeat(slots, [
        routine.set(_slot('routine')),
        when(routine > FREE, [
            when(routine.eq(GONE) | routine.eq(DONE), free),
            # AirCountdown_Init: the subtype is the anim; the sway centres on the spawn x & the rise is 1 px a tick
            when(routine.eq(INIT), [_put('routine', ANIMATE), _put('base', _slot('x'))]),
            when(routine.eq(INIT) | routine.eq(ANIMATE), [call('s3k_air_animate')]),
            # AirCountdown_ChkWater: at the surface a bubble pops (a number flashes where it is, any other bubble goes)
            when(routine.eq(INIT) | routine.eq(ANIMATE) | routine.eq(RISE), [
                when(~(_slot('y') < L.water_surface[1]), [
                    _put('routine', POPPED), _put('anim', _slot('anim') + 7),
                    when(_slot('anim') > ANIM_POP, [_put('anim', ANIM_POP)]),
                ], else_=rise),
            ]),
            when(_slot('routine').eq(POPPED), display),
            # AirCountdown_AirLeft & _DisplayNumber: a number on the screen goes once the air is back over 12 s
            when(routine.eq(NUMBER) | routine.eq(FLASH), [
                when(restored, free, else_=[
                    when(routine.eq(NUMBER), [
                        _put('count', _slot('count') - 1),
                        when(_slot('count').eq(0), [_put('routine', FLASH), _put('anim', _slot('anim') + 7), *display],
                             else_=[call('s3k_air_animate')]),
                    ], else_=display),
                ]),
            ]),
        ]),
        V.s3k_air_i.change(1),
    ])])])

    # the stage reset (Level's object ram clear & Sonic_Init's air_left), which engine/game.py's stage_resets call; the
    # cursor & reads are set before every use
    proc('s3k_air_stage_reset', [
        *(V[id].set(value) for id, value in state.items() if id not in AIR_SCRATCH),
        V.s3k_air_i.set(1), repeat(slots, [_put('routine', FREE), V.s3k_air_i.change(1)]),
    ])
    return {'declarations': declarations, 'procedures': procedures}


def air_sprite(*, catalog, place, wet_sonic, recolour, emit, read_art, size, resolution):  # noqa: PLR0913
    """The bubbles & numbers' stamping sprite for engine/presentation/stage.py, in the player group after his particles.

    Priority $80: a world bubble at its level place, a number at its screen place, each in the water's palette below
    the drawn water line when the zone recolours sonic (wet_sonic & recolour). Returns the target & its art. Keeps
    engine/presentation/stage.py's keyword call as is, so its arg count stays.
    """
    dry = catalog['engine']['air']
    wet = [] if wet_sonic is None else [emit(entry['name'] + '-wet', recolour(read_art(entry)), entry['pivot'])
                                        for entry in dry]
    i = V.s3k_air_draw_i
    x, y = V.s3k_air_draw_x, V.s3k_air_draw_y

    def at(field):
        return L['s3k_air_' + field][i]

    name = join('air-countdown-', at('frame'))
    look = when(y < V.s3k_water_visual_y - V.camera_y, [costume(join(name, '-wet'))], else_=[costume(name)]) if wet \
        else costume(name)
    draw = [when(V.s3k_air_live > 0, [i.set(1), repeat(L.s3k_air_routine.length, [
        when((at('routine') > FREE) & ~at('frame').eq(EMPTY_FRAME), [
            x.set(at('x')), y.set(at('y')),
            when(at('routine') < NUMBER, [x.set(x - V.camera_x), y.set(y - V.camera_y)]),
            look, place(x, y), stamp(),
        ]),
        i.change(1),
    ])])]
    target = sprite('s3k_air_countdown', 'S3K Air Countdown', [declare(id) for id in ('s3k_air_draw_i', 's3k_air_draw_x',
                                                                                    's3k_air_draw_y')], [
        receive('s3k_air_countdown_render', 'particles_render', [when(active(), draw)]),
    ], [], {'size': size})
    return target, {'targetName': target['name'], 'entries': [*dry, *wet], 'bitmapResolution': resolution}
