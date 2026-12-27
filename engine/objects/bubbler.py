# engine/objects/bubbler.py
# rising bubbles (Obj_Bubbler) in a zone's effect slots: each subtype's growth, the breath at full size & the surface

from engine.core.tables import read_table
from engine.world.air import AIR_FULL, BUBBLE_SHIELD
from engine.core.blocks import V, broadcast, call, procedure, when
from engine.objects.rows import all_, get, put
from engine.objects.runtime import effect_slot_start, free_slot_search
from engine.player import assist, sidekick
from engine.player.characters import P1, P2

# Ani_Bubbler's rising scripts by subtype: a frame's ticks (its delay + 1) & its frames; reaching the breathable frame
# sets $2E (loc_2F9B0), so the smaller bubbles can't be breathed
BUBBLE_GROWTH = read_table('assets/tables/engine-objects-bubbler.json', 'BUBBLE_GROWTH', dict, 4)
BREATHABLE_FRAME = 6
# loc_2F996's y_vel -$88, px a tick up
BUBBLE_RISE = 0x88 / 256
# byte_3185A: the subtypes sub_317AE's four sub_3181E calls give an underwater balloon's bubbles
BALLOON_BUBBLES = read_table('assets/tables/engine-objects-bubbler.json', 'BALLOON_BUBBLES', list, 4)


# the shot & effect slots every zone shares (engine/objects/runtime.py's projectile rows)
SHARED_SLOTS = 16


# a write to the effect slot s3k_spawn_effect just took
def _slot_put(name, value):
    return put(name, value, V.obj_projectile_slot)


def bubble_pool_rows(count):
    """A zone's own bubble slots, for its pools or tailRows: projectile rows past the 16 every effect shares.

    The source's bubbles are objects of their own (sub_3181E's AllocateObject), so a cluster of them never costs a
    badnik its explosion. They tick & draw as the shared slots do, by their effect state.
    """
    return [{'kind': 'projectile', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'source': -2} for _ in range(count)]


# the row numbers of the zone's bubble slots: its projectile rows past the shared slots; c is engine/objects/runtime.py's
def _pool_slots(c):
    past = c['firstProjectile'] + SHARED_SLOTS
    return [n for n, row in enumerate(c['rows'], 1) if n >= past and row['kind'] == 'projectile']


def bubble_pool_spawn(c, spawns):
    """The zone's proceduresAfterEffects entry s3k_spawn_bubble: s3k_spawn_effect's take, from the bubble slots alone.

    It leaves the slot in obj_projectile_slot (0 when every bubble slot is busy) w/ the current row's place & the
    effect state obj_effect_type; spawns holds the zone's bubble_spawn parts, which s3k_spawn_effect's head no
    longer needs.
    """
    slots = _pool_slots(c)
    if not slots:
        raise ValueError('A bubble pool has no rows: add bubble_pool_rows to the pools, or the tailRows of an act 2 build')
    if slots != list(range(slots[0], slots[0] + len(slots))):
        raise ValueError("A bubble pool's rows (bubble_pool_rows) sit together in the zone's pools or tailRows")
    return procedure('s3k_spawn_bubble', [
        *free_slot_search(slots[0], len(slots)), when(V.obj_projectile_slot > 0, [*effect_slot_start(), *spawns]),
    ])


# sub_2FBA8 checks both centres against the same full-size bubble before it pops
def breathed(player=P1):
    return all_(player.s3k_dead.eq(0), ~player.obj_controlled, player.obj_tunnel.eq(0), player.player_x > get('x') - 16,
                ~(player.player_x > get('x') + 16), player.player_y < get('y'), ~(player.player_y < get('y') - 16),
                ~player.obj_shield.eq(BUBBLE_SHIELD))


def breathe_bubble(chars):
    """Check the rising bubble in obj_i during object motion, with player 1 live."""
    first = when(breathed(), [call('s3k_air_reset'), call('s3k_air_gulp'), put('vy', 0)])
    if not chars:
        return [first]
    return [first, when(sidekick.passing() & breathed(P2), [
        V.s3k_sidekick_air_left.set(AIR_FULL),
        call('s3k_p2_enter'), call('s3k_air_gulp'), call('s3k_char_clear'), call('s3k_p2_leave'),
        assist.drop(), put('vy', 0),
    ])]


def bubble_spawn(state, subtype, *, life, rise=BUBBLE_RISE):
    """The zone's spawnEffectHead part for a bubble of one subtype in effect state `state` (loc_2F996).

    It lives `life` ticks at most & rises `rise` px a tick (the source's $88/256 by default), from its first frame.
    """
    return when(V.obj_effect_type.eq(state), [_slot_put('timer', life), _slot_put('vy', rise),
                                              _slot_put('frame', BUBBLE_GROWTH[subtype][1][0])])


def bubble_tick(state, subtype, *, life):
    """The zone's projectileHead part for that bubble: Ani_Bubbler's growth on the slot's timer, gone at the surface.

    A breathable subtype is breathed at frame 6 (breathed) & then pops; `life` is bubble_spawn's.
    """
    step, frames = BUBBLE_GROWTH[subtype]
    rising = [
        put('frame', frames[0]), *(when(get('timer') < life - step * k, [put('frame', frame)])
                                   for k, frame in enumerate(frames) if k > 0),
    ]
    underwater = []
    if BREATHABLE_FRAME in frames:
        underwater = [when((get('timer') > 0) & get('frame').eq(BREATHABLE_FRAME), [
            call('s3k_air_bubble'),
            when(get('vy').eq(0), [broadcast('sfx_air_bubble'), put('timer', 10), put('frame', 7)]),
        ])]
    rising.append(when(~(get('y') < V.s3k_water_y), [put('timer', 0)], else_=underwater))
    if underwater:
        rising = [when(get('vy').eq(0), [put('frame', 8 - (get('timer') > 5))], else_=rising)]
    return when(get('state').eq(state), rising)


def balloon_bubbles(states, *, pool=False):
    """The four sub_3181E bubbles sub_317AE makes from the current row (the popped balloon), byte_3185A's subtypes.

    states maps each subtype to the effect state its bubble_spawn & bubble_tick use. Each bubble a slot takes is
    offset by one Random_Number's (low nibble - 8) on both axes; then the balloon's x_pos & y_pos writes land on a1,
    the last bubble, not sonic (engine/NOTES.md balloon_bubbles). pool takes the zone's bubble slots
    (bubble_pool_spawn) in place of the shared effect slots.
    """
    slot = V.obj_projectile_slot
    spawn = 's3k_spawn_bubble' if pool else 's3k_spawn_effect'
    spawns = []
    for subtype in BALLOON_BUBBLES:
        spawns.extend([V.obj_effect_type.set(states[subtype]), call(spawn), when(slot > 0, [
            call('s3k_random_number'), V.obj_ax.set(V.s3k_rng_word % 16 - 8),
            _slot_put('x', get('x') + V.obj_ax), _slot_put('y', get('y') - V.obj_ax),
        ])])
    spawns.append(when(slot > 0, [_slot_put('x', get('x')), _slot_put('y', get('y'))]))
    return spawns
