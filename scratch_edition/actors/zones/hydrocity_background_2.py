# scratch_edition/actors/zones/hydrocity_background_2.py
# the hydrocity background 2 sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, change, div, else_, eq, floor, go_to, gt, if_, item, mul, not_, Note, repeat, repeat_until,
    set_, stamp, sub, switch_costume, text, var, whole,
)

actor = Sprite('Hydrocity Background 2', layer=61, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'hcz2 background row': 0,
    'hcz2 background strip': 0,
    'hcz2 background y': 0,
    'hcz2 background x': 0,
    'hcz2 background index': 0,
}
actor.lists = actor_data.lists('zones.hydrocity_background_2')
actor.costumes = actor_data.costumes('zones.hydrocity_background_2')


@actor.define(
    'hcz2 background render warp',
    at=(40, 40),
    note=Note(
        actor_data.baked_text('zones.hydrocity_background_2', 'hcz2_background_render_warp'),
        at=(400, 40),
        size=(340, 130),
        minimized=True,
    ),
)
def hcz2_background_render_warp():
    with if_(eq(var('s3k_act'), 2)):
        with if_(eq(var('s3k_wall_mode'), 1)):
            set_('hcz_bg2_y', -1460 - var('camera_y'))
        with else_():
            set_('hcz_bg2_y', floor((-180 - var('camera_y')) / 4))
        set_('hcz_bg2_first_strip', 0)
        with repeat_until(
            gt(
                add(
                    item('hcz2_bg_strip_top', var('hcz_bg2_first_strip') + 1),
                    item('hcz2_bg_strip_height', var('hcz_bg2_first_strip') + 1),
                ),
                var('hcz_bg2_y') % 1024,
            ),
        ):
            change('hcz_bg2_first_strip', 1)
        with if_(and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1)))):
            set_('hcz2 background row', 0)
            with repeat(whole(5)):
                set_('hcz2 background strip', var('hcz_bg2_first_strip') + var('hcz2 background row'))
                set_('hcz2 background y', 0)
                with if_(gt(var('hcz2 background strip'), text(7))):
                    change('hcz2 background strip', -8)
                    set_('hcz2 background y', 1024)
                set_(
                    'hcz2 background y',
                    sub(
                        var('hcz2 background y') + item('hcz2_bg_strip_top', var('hcz2 background strip') + 1),
                        var('hcz_bg2_y') % 1024,
                    ),
                )
                with if_(eq(var('s3k_wall_mode'), 1)):
                    set_('hcz2 background x', var('camera_x') - 752 + var('s3k_wall_offset'))
                with else_():
                    set_(
                        'hcz2 background x',
                        floor(
                            div(
                                mul(
                                    var('camera_x') - 240,
                                    item('hcz2_bg_strip_speed', var('hcz2 background strip') + 1),
                                ),
                                16,
                            ),
                        ),
                    )
                set_(
                    'hcz2 background index',
                    item(
                        'hcz2_bg_index',
                        add(
                            add(
                                var('hcz2 background strip') * 2,
                                not_(
                                    gt(
                                        sub(
                                            180 - var('hcz2 background y'),
                                            item('hcz2_bg_strip_height', var('hcz2 background strip') + 1) / 2,
                                        ),
                                        var('s3k_water_visual_y') - var('camera_y'),
                                    ),
                                ),
                            ),
                            1,
                        ),
                    ),
                )
                set_('hcz2 background x', -240 - var('hcz2 background x') % 512)
                with repeat(whole(2)):
                    switch_costume('0')
                    go_to(var('hcz2 background x'), 180 - var('hcz2 background y'))
                    switch_costume(var('hcz2 background index'))
                    stamp()
                    change('hcz2 background x', 512)
                change('hcz2 background row', 1)


@actor.define(
    'stamp hcz2 wall panel',
    at=(720, 40),
    note=Note(
        'Shared dry/wet stamp helper for HCZ2 moving-wall backdrop.',
        at=(1080, 40),
        size=(340, 130),
        minimized=True,
    ),
)
def stamp_hcz2_wall_panel():
    with if_(not_(gt(180 - var('hcz2 background y'), var('s3k_water_visual_y') - var('camera_y')))):
        change('hcz2 background index', 1)
    switch_costume('0')
    go_to(var('hcz2 background x'), 180 - var('hcz2 background y'))
    switch_costume(var('hcz2 background index'))
    stamp()


@actor.define('hcz2 background wall render warp', at=(720, 340))
def hcz2_background_wall_render_warp():
    with if_(and_(eq(var('mode_active'), 1), eq(var('s3k_wall_mode'), 1))):
        with if_(eq(var('s3k_act'), 2)):
            set_('hcz2 background x', 1024 - var('camera_x') - var('s3k_wall_offset'))
            set_('hcz2 background y', 256 - var('hcz_bg2_y'))
            set_('hcz2 background index', 13)
            call('stamp hcz2 wall panel')
            set_('hcz2 background y', 512 - var('hcz_bg2_y'))
            set_('hcz2 background index', 15)
            call('stamp hcz2 wall panel')


@actor.when_received('background_render', at=(1360, 40))
def on_background_render():
    with if_(eq(var('campaign zone'), 2)):
        call('hcz2 background render warp')


@actor.when_received('wall_render', at=(1360, 240))
def on_wall_render():
    with if_(eq(var('campaign zone'), 2)):
        call('hcz2 background wall render warp')
