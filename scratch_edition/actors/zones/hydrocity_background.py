# scratch_edition/actors/zones/hydrocity_background.py
# the hydrocity background sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, change, eq, floor, go_to, gt, if_, not_, Note, or_, repeat, set_, sin, stamp, switch_costume, var,
    whole,
)

actor = Sprite('Hydrocity Background', layer=60, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    'hcz background column': 0,
    'hcz background row': 0,
    'hcz background strip': 0,
    'hcz background water': 0,
    'hcz background offset': 0,
    'hcz background index': 0,
}
actor.costumes = actor_data.costumes('zones.hydrocity_background')


@actor.define(
    'hcz background render warp',
    at=(40, 40),
    note=Note(
        'Scenery cut: 32 static 512x32 strips packed into 8 512x128 dry/wet bands + intro bands (26->8 stamps/f).',
        at=(400, 40),
        size=(340, 130),
        minimized=True,
    ),
)
def hcz_background_render_warp():
    with if_(and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1)))):
        with if_(eq(var('s3k_act'), 1)):
            set_('hcz background row', floor((-180 - var('camera_y')) / 128))
            set_('hcz background column', -240 - (var('camera_x') * '0.18' - 240) % 512)
            with repeat(whole(4)):
                set_('hcz background strip', var('hcz background row') % 8)
                set_(
                    'hcz background water',
                    not_(gt(var('hcz background row') * -128 - 64, var('s3k_water_visual_y'))),
                )
                set_('hcz background index', var('hcz background strip') + 1 + var('hcz background water') * 8)
                with if_(and_(eq(var('s3k_intro_palette'), 1), eq(var('hcz background water'), 0))):
                    with if_(or_(eq(var('hcz background strip'), 1), eq(var('hcz background strip'), 2))):
                        set_('hcz background index', var('hcz background strip') + 16)
                set_('hcz background offset', var('hcz background column'))
                with if_(eq(var('hcz background water'), 1)):
                    change(
                        'hcz background offset',
                        sin(var('stage_ticks') * 6 + var('hcz background row') * 36) * 2,
                    )
                with repeat(whole(2)):
                    switch_costume('0')
                    go_to(var('hcz background offset'), var('hcz background row') * -128 - var('camera_y'))
                    switch_costume(var('hcz background index'))
                    stamp()
                    change('hcz background offset', 512)
                change('hcz background row', 1)


@actor.when_received('background_render', at=(700, 40))
def on_background_render():
    with if_(eq(var('campaign zone'), 2)):
        call('hcz background render warp')
