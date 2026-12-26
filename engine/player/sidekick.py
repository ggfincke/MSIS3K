# engine/player/sidekick.py
# the cpu sidekick's tick & spawn behind engine/game.py's hooks: tails as player 2 through the record swap

from engine.player import assist, sidekick_ai
from engine.core.blocks import L, V, block, call, repeat, when
from engine.objects.rows import standing_carry

# the sidekick's own scalars w/ their initial values beside engine/player/characters.py SIDEKICK_STATE (shared, never swapped)
STATE = {
    # the s3k_sidekick his last tick ran under (a mode-1 tick after any other seeds his plane sides)
    's3k_sidekick_was': 0,
    # the spring he last launched from & its cooldown
    's3k_sidekick_spring_row': 0, 's3k_sidekick_spring_ticks': 0,
    # frame_shift's history cursor
    's3k_sidekick_shift_i': 0,
    # the whole wraps between his y & the camera's, which his draw takes off (0 in an act w/o a wrap)
    's3k_sidekick_fold_y': 0,
}


# s3k_sidekick 1 (the cpu) or 4 (carrying sonic for the tails assist): the modes whose tails runs the player 2 pass
def passing():
    return V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(assist.CARRY)


# the player 2 pass while s3k_sidekick is 1 (the cpu) or 4, inside the swap: the cpu pad sampled, ordinary movement or the zone's
# carrier, then his contacts. no camera,
# look, homing target or zone tail runs for him. c is engine/game.py's
def _pass(c):
    movement = [
        when(V.obj_controlled, [V.obj_controlled.set(0), V.obj_tunnel.set(0)]),
        call('physics_sample_input'), standing_carry(count=False), call('physics_tick'),
    ]
    return [
        call('s3k_p2_enter'), V.s3k_contact_stamp.set(0.5),
        *c['sidekickMove'](c, movement),
        call('s3k_p2_wrap_tick') if c['wraps'] else [],
        when(passing() & _contacts_open(c), c['playerContacts'](c, [call('object_contacts_p2')], sidekick=True)),
        V.s3k_contact_stamp.set(0), call('s3k_p2_leave'),
    ]


# what closes sonic's contacts closes the sidekick's: a carry lock (2), a giant ring's hold (sonic's, stored in
# s3k_p1_* during the swap) or the zone's held player, so nothing he touches moves the shared count mid-hold
def _contacts_open(c):
    open_ = ~V.s3k_transition_lock.eq(2) & V.s3k_p1_s3k_ring_hold.eq(0)
    return open_ & V.s3k_p1_s3k_player_hold.eq(0) & V.s3k_player_hold.eq(0) if c['playerHold'] else open_


# s3k_sidekick_tick's body after the living or dead player while s3k_sidekick > 0: the assist's head, the cpu ai
# (engine/player/sidekick_ai.py), the player 2 pass in the cpu's mode 1 or the carry's 4, then the assist's carry; the fly-in
# (2) moves him w/o physics & a parked one (5) idles
def tick(c):
    spring_ticks = V.s3k_sidekick_spring_ticks
    was_passing = V.s3k_sidekick_was.eq(1) | V.s3k_sidekick_was.eq(assist.CARRY)
    return [
        assist.head(c),
        sidekick_ai.tick(c),
        when(passing(), [
            when(~was_passing, [call('s3k_path_reset_p2')]),
            _pass(c),
        ]),
        assist.after_pass(c),
        when(spring_ticks > 0, [spring_ticks.change(-1), when(spring_ticks.eq(0), [V.s3k_sidekick_spring_row.set(0)])]),
        V.s3k_sidekick_was.set(V.s3k_sidekick),
        _fold(c),
    ]


# Render_Sprites masks a sprite's screen y by Screen_Y_wrap_value: a wrapping act carries each player over the seam on
# his own tick, so between the two the sidekick's draw folds his y onto the camera's copy, as the object rows' does
def _fold(c):
    if not c['wraps']:
        return []
    wraps = block('operator_round', {'NUM': (V.s3k_p2_player_y - V.camera_y) / V.s3k_wrap_px})
    return V.s3k_sidekick_fold_y.set(V.s3k_wrap_px * wraps)


# s3k_sidekick_spawn's body, from begin_stage & the death respawn while s3k_sidekick > 0: player 1's fresh record
# cloned into player 2's as tails, $20 px behind (SpawnLevelMainSprites_SpawnPlayers), bare of sonic's extras
# detail: engine/NOTES.md#s3k_sidekick_spawn
def spawn(c):
    # engine/player/characters.py imports this module, so it is imported here, at build time
    from engine.player import characters

    record, jump = characters.P2, characters.JUMP['tails']
    return [
        call('s3k_p2_clone'),
        record.s3k_char.set(characters.CHAR['tails']),
        record.s3k_char_jump_dry.set(jump[0]), record.s3k_char_jump_wet.set(jump[1]),
        record.player_x.change(-0x20), record.previous_x.set(record.player_x),
        [record[id].set(0) for id in ('obj_shield', 'obj_invincibility_ticks', 'obj_standing', 'obj_controlled',
                                      'obj_tunnel', 's3k_ring_hold', 'invulnerable_ticks')],
        record.s3k_player_hold.set(0) if c['playerHold'] else [],
        record.obj_player_pose.set(''),
        when(~(V.s3k_sidekick.eq(3) | V.s3k_sidekick.eq(5)), [V.s3k_sidekick.set(1)]),
        assist.reset(), V.s3k_sidekick_was.set(0), V.s3k_sidekick_spring_row.set(0), V.s3k_sidekick_spring_ticks.set(0),
        V.s3k_sidekick_fold_y.set(0),
    ]


# engine/game.py shift_frame's sidekick part beyond his record's position: the cpu's history of player 1 (Pos_table
# & the read target, engine/player/sidekick_ai.py) moves by the frame's (dx, dy), None for an axis that stays
def frame_shift(dx, dy):
    i = V.s3k_sidekick_shift_i

    def axis(d, name):
        listed = L['s3k_cpu_pos_' + name]
        return [] if d is None else [
            V['s3k_cpu_target_' + name].change(d),
            i.set(1), repeat(listed.length, [listed.replace(i, listed[i] + d), i.change(1)]),
        ]

    return when(V.s3k_sidekick > 0, [axis(dx, 'x'), axis(dy, 'y')])
