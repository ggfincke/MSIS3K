# zones/hidden-palace/bosses/duel.py
# translate the guardian's guard, punch, glide, spin charge and eight hit duel

from engine.core.animate import cx, cy
from engine.core.blocks import L, V, abs_, add, broadcast, call, floor, list_, procedure, when
from engine.core.tables import read_table
from engine.objects.rows import damage, hit_request
from engine.player import assist
from engine.player.characters import P2, source_radius
from engine.player.physics import boss_rebound
from zones.hidden_palace.events.route import DIZZY, DUEL, KX, KY, PHASE, POSE, TIME, enter

# * the first nine values are public. the three source states added later follow them
WAIT, GUARD, PUNCH, JUMP, GLIDE, WINDUP, ROLL, HURT, RECOVER, RECOIL, PREPARE, LANDING = range(12)
MOVE, AGE, FACE = V.hpz_move, V.hpz_age, V.hpz_face
DX, DY = V.hpz_dx, V.hpz_dy
HP = V.obj_boss_hp
# FindFloor reports zero at $43F, one pixel above the first full tile, w/ y_radius $13
FLOOR = -0x42C

# what a touch does this tick, as loc_660BE's handler tables: nobody, a front that blocks (off_63F10), a front that
# hurts (off_63FE8), no defence at all (off_64122) or a spin that hurts from every side (off_64056)
NOBODY, BLOCK, STRIKE, OPEN, SPIN = range(5)
# game.py declares these beside its own & clears them on every reset
FIELDS = (
    'turn', 'touch', 'guard_ticks', 'homed', 'bird_hit', 'tossed',
    'near_dx', 'near_dy', 'near_rolling', 'near_safe', 'near_partner',
)
TURN, TOUCH, GUARD_TICKS = V.hpz_turn, V.hpz_touch, V.hpz_guard_ticks
HOMED, BIRD_HIT, TOSSED = V.hpz_homed, V.hpz_bird_hit, V.hpz_tossed
# hpz_nearest's pick: whole-pixel dx (right positive) & |dy|, whether it rolls or still blinks, & which player it is
NEAR_DX, NEAR_DY = V.hpz_near_dx, V.hpz_near_dy
NEAR_ROLLING, NEAR_SAFE, NEAR_PARTNER = V.hpz_near_rolling, V.hpz_near_safe, V.hpz_near_partner


# ---- raw animation scripts ----

# each script is its (frame, delay) pairs in source order
def _scripts():
    return {
        'wait': read_table('zones/hidden-palace/assets/tables/guardian.json', 'WAIT', tuple, 29),
        'guard': read_table('zones/hidden-palace/assets/tables/guardian.json', 'GUARD', tuple, 4),
        'recoil': read_table('zones/hidden-palace/assets/tables/guardian.json', 'RECOIL', tuple, 3),
        'jump': read_table('zones/hidden-palace/assets/tables/guardian.json', 'JUMP', tuple, 8),
        'prepare': read_table('zones/hidden-palace/assets/tables/guardian.json', 'PREPARE', tuple, 5),
        'landing': read_table('zones/hidden-palace/assets/tables/guardian.json', 'LANDING', tuple, 4),
        'raise': read_table('zones/hidden-palace/assets/tables/guardian.json', 'RAISE', tuple, 4),
        'spin': read_table('zones/hidden-palace/assets/tables/guardian.json', 'SPIN', tuple, 10),
    }


# Set_Raw_Animation steps before it reads, so a run opens on entry 1 & entry 0 only shows once the script loops
def _timeline(steps):
    return [frame for frame, delay in (*steps[1:], steps[0]) for _ in range(delay + 1)]


# the ticks before a script reaches its end marker for the first time
def _length(name):
    return sum(delay + 1 for _, delay in _scripts()[name][1:])


def declarations():
    return [list_('hpz_poses', [frame for steps in _scripts().values() for frame in _timeline(steps)])]


def _animate(name, started=0):
    start = 1
    for script, steps in _scripts().items():
        if script == name:
            return POSE.set(L.hpz_poses[start + (AGE - 1 - started) % len(_timeline(steps))])
        start += len(_timeline(steps))
    raise ValueError(f'Unknown guardian script {name}')


# byte_667D4 holds its last frame for longer than any fall lasts
def _animate_fall():
    steps = read_table('zones/hidden-palace/assets/tables/guardian.json', 'FALL', tuple, 5)
    (first, delay), (last, _) = steps[1], steps[2]
    return POSE.set(first + (last - first) * (AGE > delay + 1))


# ---- places ----

# genesis y_pos words truncate positive downward y toward zero; scratch y is negated
def _y_word(y):
    return floor(0 - y)


# a source centre sits higher than the engine's over the same feet
def _player_y():
    return floor(V.collision_radius - source_radius(True) - V.player_y)


# the partner is always tails, whose y_radius is 15 standing & 14 in a ball
def _partner_y():
    return floor(P2.collision_radius - 15 + P2.rolling - P2.player_y)


def _player_dx():
    return floor(V.player_x) - floor(KX)


def _partner_dx():
    return floor(P2.player_x) - floor(KX)


# absent & returning partners never count
def _partner_here():
    return V.s3k_sidekick.eq(assist.CPU) | V.s3k_sidekick.eq(assist.CARRY)


# word_66152 is [-24, 24) both ways
def _in_reach(dx, dy):
    return ~(dx < -24) & (dx < 24) & ~(dy < -24) & (dy < 24)


def _nearest():
    # Find_SonicTails keeps player one on a tie
    return [
        NEAR_DX.set(_player_dx()), NEAR_DY.set(abs_(_player_y() - _y_word(KY))),
        NEAR_ROLLING.set(add(0, V.rolling)), NEAR_SAFE.set(add(0, V.invulnerable_ticks > 0)), NEAR_PARTNER.set(0),
        when(_partner_here() & (abs_(_partner_dx()) < abs_(NEAR_DX)), [
            NEAR_DX.set(_partner_dx()), NEAR_DY.set(abs_(_partner_y() - _y_word(KY))),
            NEAR_ROLLING.set(add(0, P2.rolling)), NEAR_SAFE.set(add(0, P2.invulnerable_ticks > 0)),
            NEAR_PARTNER.set(1),
        ]),
    ]


# sub_66094 turns right only for a player strictly to the right (d0 == 2)
def _look():
    return FACE.set((NEAR_DX > 0) * 2 - 1)


# sub_6615A tests the place he starts the tick at, so he can end up a step past either wall
def _stop_at_wall():
    left, right = (DX < 0) & (floor(KX) < 0x10F1), (DX > 0) & (floor(KX) > 0x120F)
    return when(left | right, [DX.set(0)])


# ObjCheckFloorDist lands him once his whole pixel is below the floor. the fraction stays
def _below_floor():
    return _y_word(KY) > 0 - FLOOR


def _stand_on_floor():
    return KY.change(_y_word(KY) + FLOOR)


# ---- changes of move ----

def _move(move):
    return [MOVE.set(move), AGE.set(0)]


# loc_63EBE
def _rest():
    return [*_move(WAIT), DX.set(0), DY.set(0)]


# loc_641C4
def _wind_up():
    return [*_move(WINDUP), DX.set(0), DY.set(0), broadcast('sfx_charging')]


# loc_64066 crouches through byte_667CC before every leap
def _prepare():
    return [*_move(PREPARE), DX.set(0), DY.set(0)]


def start():
    return [
        *enter(DUEL), *_rest(),
        V.obj_boss_started.set(1), HP.set(8), V.s3k_boss_camera_lock.set(1),
        V.s3k_cam_min_x.set(cx(0x10E0)), V.s3k_cam_max_x.set(cx(0x10E0)),
        V.s3k_cam_min_y.set(cy(0x380)), V.s3k_cam_max_y.set(cy(0x380)),
        V.s3k_music_override.set('fade'), broadcast('boss_music_fade'),
    ]


# loc_6429E throws him away from the player & first moves him next tick
def _knockback():
    return [
        BIRD_HIT.set(0), HP.change(-1), *_move(HURT), DX.set(-3 + 6 * (_player_dx() < 0)), DY.set(3),
        POSE.set(0x8D), broadcast('sfx_floor_thump'),
        when(HP.eq(0), [
            # the retreat counts the hit tick as its first
            *enter(DIZZY), TIME.set(1), V.obj_boss_defeated.set(1), POSE.set(258),
            V.s3k_music_override.set(''), broadcast('music_start'),
        ]),
    ]


# ---- touches ----

# loc_63E7C, loc_64016 & loc_64258 never reach loc_660BE, so nothing touches him while he waits, crouches or reels
def exposed():
    return ~MOVE.eq(WAIT) & ~MOVE.eq(HURT) & ~MOVE.eq(PREPARE)


# birds strike during player one's contacts. the duel spends the hit after the players' own touches
def bird_targets(c):
    return {'guardian': {'vulnerable': PHASE.eq(DUEL) & (HP > 0) & exposed(), 'hit': [BIRD_HIT.set(1)]}}


# the contact pass forgets a homing arrival when it ends, so keep it for the duel later in the tick
def contact(c):
    return c['onKind']('guardian', [when(hit_request(), [HOMED.set(1)])])


# loc_63F7A turns the live player's speeds around, w/ at least 1 px of x speed (right for a standstill)
def _block(c):
    dashing = V.homing_active | (V.hit_request > 0) | V.stomp_active | V.boost_active | (V.air_boost_ticks > 0)
    return [
        *_move(RECOIL), DX.set(FACE * -2.75), TOSSED.set(add(0, dashing & ~(V.grounded & V.rolling))),
        when(c['attacking'](), boss_rebound(sound=False), else_=[
            V.obj_ax.set(V.vx), V.vx.set(0 - V.vx), V.vy.set(0 - V.vy), V.ground_speed.set(0 - V.ground_speed),
        ]),
        # adaptation: his fists throw the port's own dashes clear
        when(TOSSED.eq(1), [V.vx.set(FACE * 4), V.vy.set(3), V.grounded.set(0)], else_=[
            when(abs_(V.obj_ax) < 1, [V.vx.set(2 * (V.obj_ax < 0) - 1)]),
        ]),
        broadcast('sfx_floor_thump'),
    ]


def _guardian_kind(c):
    return [V.obj_current_kind.set('guardian'), V.obj_current_kind_id.set(c['kindId']('guardian'))]


# sub_660E2 for the live player. an invincible player who isn't in a ball hits through everything
def _touch(c):
    dx, dy = _player_dx(), _player_y() - _y_word(KY)
    front = (((dx < 0) & (FACE < 0)) | (~(dx < 0) & (FACE > 0))) & (abs_(dy) < 16)
    invincible = (V.s3k_super_active | (V.obj_invincibility_ticks > 0)) & ~V.rolling
    hit = invincible | TOUCH.eq(OPEN) | (~front & ~TOUCH.eq(SPIN))
    apart_x, apart_y = V.obj_player_dx, V.obj_player_dy
    return [
        *_guardian_kind(c),
        apart_x.set(KX - V.player_x), apart_y.set(KY - V.player_y),
        V.obj_distance.set(apart_x * apart_x + apart_y * apart_y),
        when(hit, [
            *_knockback(), when(c['attacking'](), boss_rebound(sound=False, last=HP.eq(0))),
        ], else_=[
            when(TOUCH.eq(BLOCK), _block(c), else_=damage(floor(KX))),
        ]),
    ]


# the attack test belongs to the object runtime, so registry.py adds this one there
def touch_procedures(c):
    return [
        procedure('hpz_touch', _touch(c), label='touch Knuckles',
                  comment='A front guard turns the player around. A punch, glide or spin hurts. Anything else hits him.'),
        procedure('hpz_jab', [*_guardian_kind(c), *damage(floor(KX))], label='punch the nearest player'),
    ]


def _contacts():
    # loc_660BE takes player one, then player two against the same table unless the first touch beat him
    return [
        when(TOUCH > NOBODY, [
            when(HOMED.eq(1) | _in_reach(_player_dx(), _player_y() - _y_word(KY)), [
                V.hit_request.set(HOMED), call('hpz_touch'), V.hit_request.set(0),
            ]),
            when((HP > 0) & _partner_here() & _in_reach(_partner_dx(), _partner_y() - _y_word(KY)), [
                call('s3k_p2_enter'), call('hpz_touch'), call('s3k_p2_leave'),
            ]),
        ]),
        HOMED.set(0),
        # a player hit already spent the bird's strike. changing moves alone cannot cancel it
        when(BIRD_HIT.eq(1) & (HP > 0), _knockback()),
    ]


# ---- moves ----

def _wait():
    # loc_63E7C charges on the second loop of byte_66771 w/ the arena ready. loc_85CA4 readies it 121 ticks in, before
    # any first loop can end
    second_loop = _length('wait') + 1 + len(_timeline(_scripts()['wait']))
    return [
        _animate('wait'), _look(),
        when(AGE.eq(second_loop), _wind_up(), else_=[
            when((abs_(NEAR_DX) < 48) & (NEAR_DY < 64), [*_move(GUARD), GUARD_TICKS.set(119), POSE.set(0xDA)]),
        ]),
    ]


def _guard():
    in_range = (abs_(NEAR_DX) < 32) & (NEAR_DY < 16) & NEAR_ROLLING.eq(0)
    punch = [
        *_move(PUNCH), POSE.set(0xDE),
        when(NEAR_PARTNER.eq(1), [
            call('s3k_p2_enter'), call('hpz_jab'), call('s3k_p2_leave'),
        ], else_=[call('hpz_jab')]),
    ]
    return [
        _animate('guard'), _look(),
        # loc_63FF8 gives up the whole turn, guard timer & touches too, while the nearest stander still blinks
        when(in_range, [when(NEAR_SAFE.eq(0), punch)], else_=[
            GUARD_TICKS.change(-1), when(GUARD_TICKS < 0, _prepare(), else_=[TOUCH.set(BLOCK)]),
        ]),
    ]


def _recoil():
    # loc_63F58 tests N after loc_846BE clears anim_frame, even on the callback to wait
    return [
        _stop_at_wall(), when(~DX.eq(0), [DX.change(FACE / 8), KX.change(DX), KY.change(DY)]),
        when(AGE > _length('recoil'), _rest(), else_=[_animate('recoil')]), TOUCH.set(BLOCK),
    ]


def _landing():
    # loc_6414C still takes touches on the tick its script ends
    return [
        when(AGE > _length('landing'), _rest(), else_=[_animate('landing')]), _look(), TOUCH.set(BLOCK),
    ]


def _stand():
    return [
        when(TURN.eq(WAIT) | TURN.eq(GUARD) | TURN.eq(LANDING), [call('hpz_nearest')]),
        when(TURN.eq(WAIT), _wait()),
        when(TURN.eq(GUARD), _guard()),
        when(TURN.eq(PUNCH), [when(AGE > 7, _rest(), else_=[TOUCH.set(STRIKE)])]),
        when(TURN.eq(RECOIL), _recoil()),
        when(TURN.eq(LANDING), _landing()),
    ]


def _fall():
    return [KX.change(DX), KY.change(DY), DY.change(-0x38 / 256)]


def _leap():
    # loc_6403A -> loc_640DC launches the glide at the apex, facing the way he crouched
    return [
        _animate('jump'), *_fall(),
        when(DY > 0, [TOUCH.set(SPIN)], else_=[
            *_move(GLIDE), DX.set(FACE * 4), DY.set(-0.5), POSE.set(0xC0),
        ]),
    ]


def _glide():
    # loc_64090 lets go at a wall or once 48 whole pixels past the nearest player
    return [
        _stop_at_wall(), KX.change(DX), KY.change(DY), call('hpz_nearest'),
        when(DX.eq(0) | (0 - NEAR_DX * FACE > 47), [
            *_move(RECOVER), FACE.set(0 - FACE), DX.set(0),
        ], else_=[TOUCH.set(STRIKE)]),
    ]


def _recover():
    return [
        _animate_fall(), *_fall(),
        when(_below_floor(), [_stand_on_floor(), DY.set(0), *_move(LANDING)], else_=[TOUCH.set(OPEN)]),
    ]


def _charge():
    raised = _length('raise')
    return [
        # byte_667F5 jumps into its spin loop on entry 0
        when(AGE > raised, [_animate('spin', raised + 1)], else_=[_animate('raise')]),
        when(AGE.eq(60), [
            *_move(ROLL), DX.set(FACE * 8), KY.change(-4), broadcast('sfx_sk_jump'),
        ], else_=[TOUCH.set(SPIN)]),
    ]


def _roll():
    return [
        _animate('jump'), _stop_at_wall(),
        when(DX.eq(0), [FACE.set(0 - FACE), KY.change(4), *_rest()], else_=[
            DX.change(FACE / -16), KX.change(DX), TOUCH.set(SPIN),
        ]),
    ]


def _reel():
    # loc_64258 charges from the middle of the arena & leaps from either side
    return [
        _stop_at_wall(), *_fall(),
        when(~(DY > 0) & _below_floor(), [
            _stand_on_floor(), call('hpz_nearest'), _look(),
            when(abs_(floor(KX) - 0x1180) < 0x60, _wind_up(), else_=_prepare()),
        ]),
    ]


def _attack():
    crouched = _length('prepare')
    return [
        when(TURN.eq(PREPARE), [
            when(AGE > crouched, [*_move(JUMP), DY.set(6), broadcast('sfx_sk_jump')], else_=[_animate('prepare')]),
        ]),
        when(TURN.eq(JUMP), _leap()),
        when(TURN.eq(GLIDE), _glide()),
        when(TURN.eq(RECOVER), _recover()),
        when(TURN.eq(WINDUP), _charge()),
        when(TURN.eq(ROLL), _roll()),
        when(TURN.eq(HURT), _reel()),
    ]


def procedures():
    return [
        procedure('hpz_nearest', _nearest(), label='find the nearest player',
                  comment='Player 1 wins a tie. A partner who is flying back does not count.'),
        procedure('hpz_guard', _stand(), label='face the challenger and guard',
                  comment='A standing player who comes too close takes one punch. Only the nearest player is hit.'),
        procedure('hpz_attack', _attack(), label='spin, leap or glide',
                  comment='The glide guards the front. Once Knuckles turns and drops, any touch hits him.'),
        procedure('hpz_contacts', _contacts(), label='let both players touch him',
                  comment='Both touches count on the same tick, so two players can land two hits at once.'),
        procedure('hpz_duel', [
            when(TIME.eq(120), [V.s3k_music_override.set('knuckles'), broadcast('boss_music_start')]),
            # a move that ends this tick leaves the next one for the next tick
            AGE.change(1), TURN.set(MOVE), TOUCH.set(NOBODY),
            call('hpz_guard'), call('hpz_attack'), call('hpz_contacts'),
        ], label='fight Knuckles', comment='Knuckles blocks a roll from the front. Jump over his fists.'),
    ]
