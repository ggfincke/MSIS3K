# zones/hidden-palace/game.py
# reset the map before spawn and sequence the bypass, duel and theft on simulation time

from engine.core.animate import cx, cy
from engine.core.blocks import V, call, procedure, when
from engine.game import bound_left, bound_right, create_game, level_bound
from engine.player.sidekick_ai import ROUTINE
from zones.hidden_palace.bosses import duel
from zones.hidden_palace.events import teleporter, theft
from zones.hidden_palace.events.route import (
    CHASE, DIZZY, DUEL, DUO, EXIT, FALL, GALLERY, HALL, KNUCKLES, KX, KY, LIFT, PHASE, POSE, PURSUIT,
    SHOCK, THEFT, TIME, enter, script_players,
)
from zones.hidden_palace.manifest import manifest
from zones.hidden_palace.world.world import floor_tiles

FIELDS = (
    'phase', 'time', 'open', 'intro', 'shake', 'knuckles_x', 'knuckles_y', 'pose', 'face', 'dx', 'dy', 'age', 'move',
    'ship_x', 'ship_y', 'ship_stun', 'cable', 'pan', 'lineup', 'pad_x', 'pad_y', 'beam', *duel.FIELDS,
)


def _restore():
    return [
        [V['hpz_' + field].set(0) for field in FIELDS], *floor_tiles(False),
        KX.set(0x11F0), KY.set(duel.FLOOR), POSE.set(0xD8), V.hpz_face.set(-1),
        V.obj_boss_hp.set(8), V.obj_boss_started.set(0), V.obj_boss_defeated.set(0), V.obj_boss_phase.set(0),
        V.s3k_music_override.set(''), V.s3k_boss_camera_lock.set(0), V.s3k_ctrl_locked.set(0),
        V.s3k_player_hold.set(0), V.s3k_transition_lock.set(0), V.obj_boss_controlled.set(0),
        when(DUO, [V.s3k_sidekick.set(1), V.s3k_p2_s3k_player_hold.set(0), V.s3k_cpu_routine.set(ROUTINE['init'])]),
        V.s3k_cam_min_x.set(cx(0)), V.s3k_cam_max_x.set(cx(0x1880)),
        when(KNUCKLES, [V.s3k_cam_max_x.set(cx(0xAA0))]),
        V.s3k_cam_min_y.set(cy(0xB20)), V.s3k_cam_max_y.set(-180),
        when(V.hpz_saved_hall, [
            *enter(HALL), TIME.set(49), V.s3k_cam_min_x.set(cx(0xAA0)), V.s3k_cam_max_x.set(cx(0x10E0)),
        ]),
    ]


def _start(c):
    x, y = manifest['acts']['1']['knucklesStart']
    return [
        when(KNUCKLES, [V.checkpoint_x.set(x), V.checkpoint_y.set(y)]),
        V.obj_checkpoint_number.set(0), V.s3k_card_at.set(0), V.hpz_saved_hall.set(0), call('hpz_reset'),
    ]


def _hall():
    return [
        when(TIME < 49, [call('hpz_arrival')]),
        when(V.player_x > cx(0x10E0) - 1, duel.start()),
    ]


def _events():
    # dispatch in reverse route order so a phase transition cannot tick the new phase twice
    stages = [
        (EXIT, 'depart'), (GALLERY, 'board'), (GALLERY, 'gallery'), (FALL, 'fall'), (SHOCK, 'shock'),
        (PURSUIT, 'follow'), (THEFT, 'grab'), (CHASE, 'chase'), (DIZZY, 'retreat'), (DUEL, 'duel'),
        (HALL, 'hall'), (LIFT, 'lift'),
    ]
    return [
        TIME.change(1), when(V.hpz_shake > 0, [V.hpz_shake.change(-1)]),
        when(V.s3k_transition_lock.eq(0), level_bound(bound_left(), bound_right())),
        [when(PHASE.eq(phase), [call('hpz_' + name)]) for phase, name in stages],
        # keep the final duel hit and hide the guardian on the actual transport tick
        when(PHASE.eq(DUEL) | V.obj_boss_phase.eq(DUEL) | ((PHASE > THEFT - 1) & (PHASE < FALL)) | PHASE.eq(EXIT), [
            call('hpz_sync_guardian'),
        ]),
        when(((PHASE > THEFT - 1) & (PHASE < GALLERY)) | V.obj_boss_phase.eq(FALL), [call('hpz_sync_ship')]),
        script_players(), V.obj_boss_phase.set(PHASE),
    ]


def _procedures(c):
    return [
        procedure('hpz_reset', _restore(), label='restore the palace',
                  comment='The only star post is beyond the lift. Rebuild the floor before either player probes it.'),
        procedure('hpz_events', _events(), label='advance the palace story',
                  comment='Later scenes are checked first so changing scenes never runs two clocks on the same tick.'),
        procedure('hpz_hall', _hall(), label='enter the duel chamber'),
        *duel.procedures(), *theft.procedures(), *teleporter.procedures(),
    ]


def _camera(c):
    return [
        when(PHASE.eq(DUEL) | PHASE.eq(DIZZY), [V.camera_x.set(cx(0x10E0)), V.camera_y.set(cy(0x380))]),
        when(PHASE.eq(THEFT) | PHASE.eq(PURSUIT), [V.camera_x.set(V.hpz_pan), V.camera_y.set(cy(0x300))]),
        when(PHASE.eq(SHOCK), [V.camera_x.set(cx(0x17D0)), V.camera_y.set(cy(0x300))]),
        # time over must let the death arc fall past the frozen camera, even inside the beam
        when(PHASE.eq(LIFT) & V.s3k_player_hold, [
            when(V.s3k_dead.eq(0), [
                V.camera_x.set(cx(0xAA0)), V.camera_y.set(V.player_y + 16),
            ], else_=[V.s3k_player_hold.set(0)]),
        ]),
        when(PHASE.eq(EXIT), [V.camera_x.set(cx(0x1520)), V.camera_y.set(cy(0x5C0))]),
        V.hpz_intro.set(1 * (V.camera_x < cx(0x460))),
    ]


def _shake(c):
    offset = 2 - (V.stage_ticks % 2) * 4
    return [when(V.mode.eq('play') & V.opt_shake & V.s3k_dead.eq(0) & (V.hpz_shake > 0), [
        V.s3k_shake_y.change(offset), V.camera_y.change(offset),
    ])]


def create_hpz_game(**kwargs):
    zone = {
        'titleCard': True, 'playerHold': True, 'controlLock': True, 'killFromBound': True, 'startNewLevel': True,
        'stageState': lambda c: {'hpz_' + field: 0 for field in (*FIELDS, 'saved_hall')},
        'stageStart': _start, 'gameProcedures': _procedures,
        'checkpointSave': lambda c: [V.hpz_saved_hall.set(1 * (V.obj_checkpoint_number > 0))],
        'checkpointLoad': lambda c: [call('hpz_reset')],
        'afterPlayers': lambda c: [when(V.s3k_dead.eq(0) & V.s3k_over.eq(0), [call('hpz_events')])],
        'cameraLock': _camera, 'viewShake': _shake, 'blend': teleporter.blend,
    }
    return create_game(zone=zone, manifest=manifest, **kwargs)
