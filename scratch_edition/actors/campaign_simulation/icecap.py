# scratch_edition/actors/campaign_simulation/icecap.py
# campaign simulation custom blocks: icecap systems

from scratch_edition import actor_data
from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import (
    abs_, add, and_, append, arg, broadcast, call, change, div, elif_, eq, floor, gt, if_, item, lt, mul, not_,
    Note, note, num, or_, repeat, replace, set_, sub, text, var,
)


@actor.define('ICZ board post render', at=(12787, 177649))
def icz_board_post_render():
    with if_(eq(item('scene registers', 250), num(1))):
        set_('camera_x', item('scene registers', 251))
        set_('camera_y', item('scene registers', 252))
        replace('scene registers', 67, item('scene registers', 253))
        replace('scene registers', 250, num(0))


@actor.define('shape ice contact', at=(14382, 177649))
def shape_ice_contact():
    set_('cached 2', item('obj_flip', var('obj_platform_row')))
    set_('cached 4', item('obj_x', var('obj_platform_row')))
    set_('cached 1', (var('player_x') - var('cached 4')) * var('cached 2'))
    set_('cached 3', item('obj_kind', var('obj_platform_row')))
    with if_(eq(var('cached 3'), 'collapse-platform')):
        set_('cached 5', floor((var('cached 1') + 48) / 2))
        with if_(and_(gt(var('cached 5'), -1), lt(var('cached 5'), 48))):
            change(
                'obj_platform_top',
                0 - floor(var('cached 5') / 12) - gt(var('cached 5'), 44) * (var('cached 5') - 44),
            )
    with if_(and_(eq(var('cached 3'), 'collapse-bridge'), eq(item('obj_state', var('obj_platform_row')), num(2)))):
        set_('cached 5', floor((80 + var('cached 1') * (1 - 2 * item('obj_vx', var('obj_platform_row')))) / 16))
        with if_(
            gt(
                item('obj_timer', var('obj_platform_row')),
                sub(
                    add(
                        40 - 4 * var('cached 5'),
                        mul(
                            item('obj_vx', var('obj_platform_row')),
                            40 - 4 * (10 - var('cached 5')) * gt(var('cached 5'), 0) - (40 - 4 * var('cached 5')),
                        ),
                    ),
                    1,
                ),
            ),
        ):
            set_('obj_platform_top', num(-100000))
    with if_(eq(var('cached 3'), 'swing-deck-contact')):
        with if_(
            and_(
                and_(
                    eq(
                        item(
                            'obj_state',
                            item('obj_parent', var('obj_platform_row')) - item('scene registers', 161) + 1,
                        ),
                        num(0),
                    ),
                    eq(var('grounded'), num(1)),
                ),
                and_(eq(var('coyote_ticks'), num(6)), eq(var('obj_standing'), num(0))),
            ),
        ):
            set_('cached 1', var('obj_platform_top') - (var('player_y') - var('collision_radius')))
            set_('cached 5', (var('cached 4') - var('player_x')) * var('cached 2'))
            with if_(
                and_(
                    and_(gt(var('vx') * var('cached 2'), 0), gt(var('cached 5'), 0)),
                    and_(
                        lt(var('cached 5'), item('obj_width', var('obj_platform_row')) + var('collision_radius')),
                        and_(gt(var('cached 1'), 0), lt(var('cached 1'), 4)),
                    ),
                ),
            ):
                set_('player_y', var('obj_platform_top') + var('collision_radius'))
    with if_(
        and_(
            eq(var('cached 3'), 'cork-floor'),
            and_(
                gt(item('obj_active', var('obj_platform_row')), 0),
                lt(abs_(var('player_x') - item('obj_x', var('obj_platform_row'))), 27),
            ),
        ),
    ):
        change(
            'obj_platform_top',
            sub(
                item(
                    'icz_cork_heights',
                    add(
                        floor(
                            div(
                                sub(
                                    add(
                                        27,
                                        mul(
                                            var('player_x') - item('obj_x', var('obj_platform_row')),
                                            item('obj_flip', var('obj_platform_row')),
                                        ),
                                    ),
                                    lt(item('obj_flip', var('obj_platform_row')), 0),
                                ),
                                2,
                            ),
                        ),
                        1,
                    ),
                ),
                36,
            ),
        )
        with if_(
            and_(
                eq(var('obj_standing'), var('obj_platform_row')),
                and_(eq(var('s3k_step_was_grounded'), num(1)), not_(gt(var('vy'), 0))),
            ),
        ):
            call('s3k platform land')
    with if_(
        and_(
            eq(var('s3k_step_was_grounded'), num(1)),
            and_(
                eq(var('cached 3'), 'tension-bridge-plank'),
                gt(item('obj_active', var('obj_platform_row')), 0),
            ),
        ),
    ):
        call('step onto ice bridge')
    with if_(eq(var('cached 3'), 'tension-platform')):
        call('record ice lift impact')


@actor.define('icz crumble cork', at=(25573, 177649))
def icz_crumble_cork():
    call(
        'scatter ice pieces starting at %s as kind %s count %s',
        item('obj_subtype', var('obj_platform_row')) + 1,
        text(15),
        14 - item('obj_subtype', var('obj_platform_row')),
    )
    call('icz crumble cork / obj_active %s', var('obj_platform_row'))
    set_('rolling', num(1))
    broadcast('sfx_collapse')


@actor.define('icz spawn traversal debris', at=(64, 179560))
def icz_spawn_traversal_debris():
    set_('obj_j', item('simulation registers', 36) + 32)
    set_('obj_projectile_slot', num(0))
    with repeat(64):
        with if_(and_(eq(var('obj_projectile_slot'), num(0)), eq(item('obj_active', var('obj_j')), num(0)))):
            set_('obj_projectile_slot', var('obj_j'))
        change('obj_j', 1)
    with if_(gt(var('obj_projectile_slot'), 0)):
        replace('obj_active', var('obj_projectile_slot'), num(1))
        set_('cached 1', item('scene registers', 102))
        replace('obj_state', var('obj_projectile_slot'), var('cached 1'))
        replace('obj_x', var('obj_projectile_slot'), item('obj_x', var('obj_i')))
        replace('obj_y', var('obj_projectile_slot'), item('obj_y', var('obj_i')))
        replace('obj_vx', var('obj_projectile_slot'), num(0))
        replace('obj_vy', var('obj_projectile_slot'), num(0))
        replace('obj_flip', var('obj_projectile_slot'), num(1))
        replace('obj_visible', var('obj_projectile_slot'), num(1))
        with if_(eq(var('cached 1'), num(18))):
            replace(
                'obj_x',
                var('obj_projectile_slot'),
                item('obj_x', var('obj_i')) + (var('icz_debris_index') - 1) % 4 * 8 - 12,
            )
            replace(
                'obj_y',
                var('obj_projectile_slot'),
                item('obj_y', var('obj_i')) + 8 - floor((var('icz_debris_index') - 1) / 4) * 8,
            )
            call(
                'hcz boss2 motion / obj_vx %s %s %s',
                var('obj_projectile_slot'),
                item('icz_shard_vx', var('icz_debris_index')),
                item('icz_shard_vy', var('icz_debris_index')),
            )
            call('s3k random number')
            replace('obj_range', var('obj_projectile_slot'), var('s3k_rng_word') % 4)
            replace('obj_subtype', var('obj_projectile_slot'), var('icz_debris_index') - 1)
            replace('obj_frame', var('obj_projectile_slot'), num(0))
            replace('obj_timer', var('obj_projectile_slot'), num(40))
        with if_(eq(var('cached 1'), num(17))):
            replace(
                'obj_x',
                var('obj_projectile_slot'),
                item('obj_x', var('obj_i')) + item('icz_wall_offset_x', var('icz_debris_index')),
            )
            replace(
                'obj_y',
                var('obj_projectile_slot'),
                item('obj_y', var('obj_i')) + item('icz_wall_offset_y', var('icz_debris_index')),
            )
            call(
                'hcz boss2 motion / obj_vx %s %s %s',
                var('obj_projectile_slot'),
                item('icz_cube_speed_x', var('icz_debris_index')),
                item('icz_cube_speed_y', var('icz_debris_index')),
            )
            replace('obj_frame', var('obj_projectile_slot'), num(0))
            replace('obj_timer', var('obj_projectile_slot'), num(96))
        with if_(eq(var('cached 1'), num(16))):
            replace(
                'obj_x',
                var('obj_projectile_slot'),
                item('obj_x', var('obj_i')) + item('icz_cube_offset_x', var('icz_debris_index')),
            )
            replace(
                'obj_y',
                var('obj_projectile_slot'),
                item('obj_y', var('obj_i')) + item('icz_cube_offset_y', var('icz_debris_index')),
            )
            replace(
                'obj_vx',
                var('obj_projectile_slot'),
                item('icz_cube_speed_x', var('icz_debris_index')) * item('obj_flip', var('obj_i')),
            )
            replace('obj_vy', var('obj_projectile_slot'), item('icz_cube_speed_y', var('icz_debris_index')))
            replace('obj_frame', var('obj_projectile_slot'), (var('icz_debris_index') - 1) % 4)
            replace('obj_timer', var('obj_projectile_slot'), num(40))
        with if_(eq(var('cached 1'), num(15))):
            replace(
                'obj_x',
                var('obj_projectile_slot'),
                item('obj_x', var('obj_i')) - 8 + 16 * ((var('icz_debris_index') - 1) % 2),
            )
            set_('read mathop in icz spawn traversal debris', floor((var('icz_debris_index') - 1) / 2))
            replace(
                'obj_y',
                var('obj_projectile_slot'),
                sub(
                    item('obj_y', var('obj_i')) + 36 + 4 * item('obj_subtype', var('obj_i')),
                    16 * var('read mathop in icz spawn traversal debris'),
                ),
            )
            call(
                'hcz boss2 motion / obj_vx %s %s %s',
                var('obj_projectile_slot'),
                mul(
                    1 - 2 * (var('icz_debris_index') % 2),
                    1.25 - var('read mathop in icz spawn traversal debris') / 8,
                ),
                add(
                    10 - var('read mathop in icz spawn traversal debris') + 0.5 * gt(var('icz_debris_index'), 10),
                    0.5 * gt(var('icz_debris_index'), 12),
                ),
            )
            replace('obj_frame', var('obj_projectile_slot'), var('icz_debris_index') - 1)
            replace('obj_timer', var('obj_projectile_slot'), num(60))
        append('ice active fragments', var('obj_projectile_slot'))


@actor.define(
    'strike ice column',
    at=(3690, 179560),
    note=Note(
        actor_data.baked_text('campaign_simulation.icecap', 'strike ice column note'),
        at=(4050, 179560),
        size=(320, 96),
        minimized=True,
    ),
)
def strike_ice_column():
    with if_(
        and_(
            and_(
                eq(item('obj_kind', var('obj_platform_row')), 'segment-column'),
                and_(
                    or_(
                        eq(item('obj_parent', var('obj_platform_row')), num(0)),
                        eq(item('obj_active', var('obj_platform_row') - 1), num(0)),
                    ),
                    eq(item('obj_state', var('obj_platform_row')), num(0)),
                ),
            ),
            and_(
                eq(item('obj_frame', var('obj_platform_row')), num(10)),
                or_(
                    and_(
                        eq(var('grounded'), num(1)),
                        and_(eq(var('rolling'), num(1)), not_(lt(abs_(var('vx')), 6))),
                    ),
                    or_(eq(var('boost_active'), num(1)), gt(var('air_boost_ticks'), 0)),
                ),
            ),
        ),
    ):
        set_('ground_speed', var('vx'))
        call('scatter ice pieces starting at %s as kind %s count %s', text(1), text(18), text(12))
        replace('obj_vx', var('obj_platform_row'), item('obj_vx', var('obj_platform_row')) + 1)
        call('icz crumble cork / obj_active %s', var('obj_platform_row'))
        broadcast('sfx_collapse')


@actor.define('icz shatter the cube', at=(8792, 179560))
def icz_shatter_the_cube():
    with if_(not_(eq(var('s3k_step_was_grounded'), num(1)))):
        replace('scene registers', 18, num(0))
        call('s3k air landing')
    call('scatter ice pieces starting at %s as kind %s count %s', text(1), text(16), text(12))
    call('icz crumble cork / obj_active %s', var('obj_platform_row'))
    set_('rolling', num(1))
    set_('vy', num(3))
    broadcast('sfx_boss_hit')


@actor.define('IceCap arenas enter', at=(2339, 219591))
def icecap_arenas_enter():
    call('run act %s at %s', 10, 55471)
    call('run code at %s', 96547)


@actor.define('original ice motion / obj_timer %s', 'value 2', at=(20755, 219591))
def original_ice_motion_obj_timer():
    call(
        'run stored %s count %s with %s %s %s %s',
        80536,
        2,
        var('traversal obj i'),
        arg('value 2'),
        text(''),
        text(''),
    )


@actor.define('icz crumble cork / obj_active %s', 'value', at=(20719, 221295))
def icz_crumble_cork_obj_active():
    replace('obj_active', arg('value'), num(0))
    replace('obj_visible', arg('value'), num(0))
    with if_(eq(var('obj_standing'), arg('value'))):
        set_('obj_standing', num(0))
        set_('grounded', num(0))


@actor.define(
    'step onto ice bridge',
    at=(40300, 972),
    note=Note(
        actor_data.baked_text('campaign_simulation.icecap', 'step onto ice bridge note'),
        at=(40840, 972),
        size=(320, 96),
        minimized=True,
    ),
)
def step_onto_ice_bridge():
    set_('ice plank dx', var('player_x') - item('obj_x', var('obj_platform_row')))
    with if_(lt(abs_(var('ice plank dx')), 8 + var('collision_radius'))):
        set_('ice plank dy', var('obj_platform_top') + var('collision_radius') - var('player_y'))
        with if_(eq(item('obj_parent', var('obj_standing')), item('obj_parent', var('obj_platform_row')))):
            with if_(and_(lt(abs_(var('ice plank dx')), 9), lt(abs_(var('ice plank dy')), 8))):
                call('s3k platform land')
        note(
            'loc_1E45A accepts end planks from 4 px below the feet to 12 px above them (-5 < dy < 13) so both flat '
            'and sloped sub_38D74 bridges meet their snow banks.',
            at=(40840, 1260),
            size=(340, 108),
            minimized=True,
        )
        with elif_(
            and_(
                and_(gt(var('ice plank dy'), -5), lt(var('ice plank dy'), 13)),
                and_(
                    lt(var('vx') * var('ice plank dx'), 0),
                    eq(
                        item('obj_subtype', var('obj_platform_row')),
                        lt(var('vx'), 0) * (item('obj_range', var('obj_platform_row')) - 1),
                    ),
                ),
            ),
        ):
            call('s3k platform land')


@actor.define(
    'record ice lift impact',
    at=(54200, 5240),
    note=Note(
        'Record vy * environment_speed into obj_contact_face on lift approach before platform land zeroes vy.',
        at=(54760, 5240),
        size=(340, 104),
        minimized=True,
    ),
)
def record_ice_lift_impact():
    with if_(
        and_(
            gt(item('obj_active', var('obj_platform_row')), 0),
            not_(eq(var('obj_standing'), var('obj_platform_row'))),
        ),
    ):
        with if_(
            and_(
                not_(lt(var('player_x'), item('obj_x', var('obj_platform_row')) - (item('obj_width', var('obj_platform_row')) + 8))),
                lt(var('player_x'), item('obj_x', var('obj_platform_row')) + (item('obj_width', var('obj_platform_row')) + 8)),
            ),
        ):
            with if_(not_(and_(gt(var('vy'), item('obj_dy', var('obj_platform_row'))), gt(var('vy'), 0)))):
                with if_(
                    and_(
                        gt(var('previous_y') - var('collision_radius'), var('obj_platform_top') - 4),
                        lt(var('player_y') - var('collision_radius'), var('obj_platform_top') + 3),
                    ),
                ):
                    replace('obj_contact_face', var('obj_platform_row'), var('vy') * var('environment_speed'))


@actor.define(
    'step icecap hazards',
    at=(54200, 7768),
    note=Note(
        'IceCap pre-physics motion for stalactites, loose spikes, shatter shards, and solidity '
        '(zones/icecap/kinds/ice_hazards.py).',
        at=(54760, 7768),
        size=(340, 104),
        minimized=True,
    ),
)
def step_icecap_hazards():
    call('run code at %s', 93805)


@actor.define(
    'check icecap hazard contacts',
    at=(54200, 8392),
    note=Note(
        'IceCap post-physics damage for stalactites, fixed/loose ice spikes, and shattering harmful-ice with '
        'sfx_ice_spikes.',
        at=(54760, 8392),
        size=(340, 104),
        minimized=True,
    ),
)
def check_icecap_hazard_contacts():
    call('run code at %s', 94398)


@actor.define(
    'queue icecap hazard art',
    at=(56700, 80),
    note=Note(
        'Appends visible IceCap stalactites, ice spikes, harmful-ice, ice blocks, lift supports, and shards to ice '
        'ride lists.',
        at=(57260, 80),
        size=(340, 104),
        minimized=True,
    ),
)
def queue_icecap_hazard_art():
    call('run code at %s', 94595)


@actor.define(
    'init icecap hazards',
    at=(56700, 704),
    note=Note(
        'Clears IceCap hazard debris pool slots and strips platform/solid flags from Act 2 loose ice spikes on act '
        'entry.',
        at=(57260, 704),
        size=(340, 104),
        minimized=True,
    ),
)
def init_icecap_hazards():
    call('run code at %s', 94814)


@actor.define(
    'reset icecap hazards',
    at=(56700, 1328),
    note=Note(
        'Clears live IceCap shatter shards and resets stalactites, shattering ice, and loose spikes on same-act '
        'respawn.',
        at=(57260, 1328),
        size=(340, 104),
        minimized=True,
    ),
)
def reset_icecap_hazards():
    call('run code at %s', 94887)


@actor.define(
    'scatter ice pieces starting at %s as kind %s count %s',
    'first piece',
    'debris kind',
    'piece count',
    at=(69200, 3584),
    note=Note(
        'Breaks the platform row into debris, then puts the caller back on its own object row.',
        at=(69760, 3584),
        size=(360, 150),
        minimized=True,
    ),
)
def scatter_ice_pieces_starting_at_as_kind_count():
    replace('simulation registers', 42, var('obj_i'))
    set_('obj_i', var('obj_platform_row'))
    set_('icz_debris_index', arg('first piece'))
    replace('scene registers', 102, arg('debris kind'))
    with repeat(arg('piece count')):
        call('icz spawn traversal debris')
        change('icz_debris_index', 1)
    set_('obj_i', item('simulation registers', 42))
