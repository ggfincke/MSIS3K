# zones/icecap/objects/machinery.py
# hold each frozen player until they escape, take a hit or are helped by the other player

from engine.core.blocks import V, broadcast, call, held, procedure, scalar, when
from engine.player.assist import CARRY
from engine.player.characters import P2, characters_live
from engine.objects.kinds import default_carrier
from engine.objects.rows import abs_, all_, any_, get, put
from engine.player.physics import carried_tick
from zones.icecap.objects.freezer import (
    BOSS_KIND, ESCAPE_PRESSES, SHELL, move_shell, shell_row,
)

FROZEN = ('icz_frozen_row', 'icz_thaw_timer', 'icz_escape_taps')
PLAYER_STATE = (*FROZEN, 'icz_freeze_grace')


def _release(c):
    return [
        when(V.icz_frozen_row > 0, [put('visible', 0, shell_row(c, V.icz_frozen_row))]),
        *(V[name].set(0) for name in FROZEN), V.obj_controlled.set(0),
    ]


def reset_partner(c):
    if not characters_live(c['view']) or not c['live'](SHELL):
        return []
    # the stage resets both player records outside the sidekick swap
    return [
        when(P2.icz_frozen_row > 0, [
            put('visible', 0, shell_row(c, P2.icz_frozen_row, sidekick=True)),
            P2.obj_controlled.set(0),
        ]),
        *(P2[name].set(0) for name in PLAYER_STATE),
    ]


def partner_left(c):
    if not characters_live(c['view']) or not c['live'](SHELL):
        return []
    # a sidekick despawn or death leaves the swap without running s3k_machinery_reset
    return [when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)) & (P2.icz_frozen_row > 0), [
        put('visible', 0, shell_row(c, P2.icz_frozen_row, sidekick=True)),
        *(P2[name].set(0) for name in FROZEN), P2.obj_controlled.set(0),
    ])]


def _reset(c):
    return [
        *_release(c), V.icz_freeze_grace.set(0),
        V.obj_tunnel.set(0), V.obj_tunnel_previous.set(0), V.obj_tunnel_fan.set(0),
    ]


def _select(c):
    when_hit = V.hurt_active | V.obj_boss_controlled
    if c['live'](BOSS_KIND):
        when_hit = when_hit | (V.obj_boss_defeated & c['rowIs'](BOSS_KIND, index=V.icz_frozen_row))
    return [
        when(V.icz_freeze_grace > 0, [V.icz_freeze_grace.change(-1)]),
        when(when_hit, _release(c)),
        V.obj_tunnel_previous.set(V.obj_tunnel), V.obj_tunnel.set(0), V.obj_tunnel_fan.set(0),
        V.obj_controlled.set(V.icz_frozen_row > 0),
    ]


def _rescue_contact(c, prefix, shell):
    partner = {name: V[prefix + name] for name in (
        'icz_frozen_row', 'player_x', 'player_y', 'vy', 'rolling', 's3k_char_attack', 'boost_active',
        'obj_controlled', 'obj_boss_controlled', 'hurt_active', 's3k_dead',
    )}
    attacking = partner['rolling'] | (partner['s3k_char_attack'] > 0) | partner['boost_active']
    return all_(
        partner['icz_frozen_row'].eq(0), ~partner['obj_controlled'], ~partner['obj_boss_controlled'],
        ~partner['hurt_active'], partner['s3k_dead'].eq(0), attacking, ~(partner['vy'] > 0),
        abs_(get('x', shell) - partner['player_x']) < 28,
        abs_(c['wdy'](get('y', shell) - partner['player_y'])) < 24,
    )


def _partner_rescue(c, shell):
    first = ~V.s3k_p2_pass & _rescue_contact(c, 's3k_p2_', shell)
    second = V.s3k_p2_pass & _rescue_contact(c, 's3k_p1_', shell)
    return all_(V.s3k_sidekick.eq(1), any_(first, second))


def _shatter(c, shell):
    return [
        put('timer', V.stage_ticks + 1, shell),
        V.icz_freeze_grace.set(120), *_release(c),
        broadcast('sfx_collapse'),
    ]


def _escape(c):
    shell = shell_row(c, V.icz_frozen_row)
    rescue = _partner_rescue(c, shell) if characters_live(c['view']) else None
    breakout = [
        *_shatter(c, shell), V.invulnerable_ticks.set(120), V.grounded.set(0), V.vy.set(3),
    ]
    timeout = [
        V.damage_source_x.set(get('x', shell)), V.icz_timeout_facing.set(get('flip', shell)),
        V.obj_current_kind.set(get('kind', V.icz_frozen_row)), V.obj_current_kind_id.set(get('kind_id', V.icz_frozen_row)),
        *_shatter(c, shell), call('physics_damage'),
        # the shell kicks a surviving rider opposite their captured facing, even underwater
        when(V.hurt_active & V.s3k_dead.eq(0), [
            V.facing.set(V.icz_timeout_facing), V.s3k_hurt_facing.set(V.facing), V.vx.set(-2 * V.facing),
        ]),
    ]
    escaped = V.icz_escape_taps > ESCAPE_PRESSES - 1
    if rescue is not None:
        escaped = escaped | rescue
        breakout.insert(0, when(rescue, [
            when(V.s3k_p2_pass, [V.s3k_p1_vy.set(0 - V.s3k_p1_vy)],
                 else_=[P2.vy.set(0 - P2.vy)]),
        ]))
    return carried_tick([
        move_shell(c), V.vx.set(0), V.vy.set(0), V.icz_thaw_timer.change(-1),
        when(held('jump') & ~V.z_prev, [V.icz_escape_taps.change(1)]),
        when(V.icz_thaw_timer < 1, timeout, else_=[when(escaped, breakout)]),
    ])


def sidekick_move(c, default):
    return [
        call('s3k_machinery_controlled'),
        when(V.icz_frozen_row > 0, [
            call('physics_sample_input'), call('s3k_cancel_air_moves'),
            call('s3k_controlled_tick'), call('s3k_char_carried_pose'),
        ], else_=default),
    ]


def create_icz_machinery(c):
    if not c['live'](SHELL):
        return default_carrier(c)
    return {
        'declarations': [scalar(name) for name in (*PLAYER_STATE, 'icz_timeout_facing')],
        'procedures': [
            procedure('s3k_machinery_reset', _reset(c)),
            procedure('s3k_machinery_controlled', _select(c)),
            procedure('s3k_controlled_tick', [
                when(V.icz_frozen_row > 0, _escape(c), else_=carried_tick([V.vx.set(0), V.vy.set(0)])),
            ]),
        ],
    }
