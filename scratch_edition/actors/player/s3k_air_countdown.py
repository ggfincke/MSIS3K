# scratch_edition/actors/player/s3k_air_countdown.py
# the s3k air countdown sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, call, change, contains, costume_number, else_, eq, go_to, gt, if_, index_of, item, join, lt, not_, num,
    or_, repeat, replace, set_, stamp, switch_costume, text, var, x_position, y_position,
)

actor = Sprite('S3K Air Countdown', layer=15, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    's3k_air_draw_i': 0,
    's3k_air_draw_x': 0,
    's3k_air_draw_y': 0,
    'air zone row': 1,
    'previous air zone row': 1,
    'selected air costume': 1,
    'cached 1 4': 0,
    'cached 2 3': 0,
}
actor.lists = actor_data.lists('player.s3k_air_countdown')
actor.costumes = actor_data.costumes('player.s3k_air_countdown')


@actor.define('s3k air countdown render warp', at=(0, 490))
def s3k_air_countdown_render_warp():
    with if_(eq(var('mode_active'), 1)):
        with if_(gt(var('s3k_air_live'), text(0))):
            set_('s3k_air_draw_i', '1')
            with repeat(text(16)):
                set_('cached 1 4', item('media view s3k_air_frame', var('s3k_air_draw_i')))
                with if_(
                    and_(
                        gt(item('media view s3k_air_routine', var('s3k_air_draw_i')), text(0)),
                        not_(eq(var('cached 1 4'), 22)),
                    ),
                ):
                    set_('s3k_air_draw_x', item('media view s3k_air_x', var('s3k_air_draw_i')))
                    set_('s3k_air_draw_y', item('media view s3k_air_y', var('s3k_air_draw_i')))
                    with if_(lt(item('media view s3k_air_routine', var('s3k_air_draw_i')), text(12))):
                        set_('s3k_air_draw_x', var('s3k_air_draw_x') - var('camera_x'))
                        set_('s3k_air_draw_y', var('s3k_air_draw_y') - var('camera_y'))
                    with if_(
                        and_(
                            not_(eq(var('campaign zone'), 4)),
                            lt(var('s3k_air_draw_y'), var('s3k_water_visual_y') - var('camera_y')),
                        ),
                    ):
                        set_('cached 2 3', join(join('air-countdown-', var('cached 1 4')), '-wet'))
                        with if_(
                            and_(
                                or_(eq(var('campaign zone'), 2), eq(var('campaign zone'), 6)),
                                contains('alternate water costumes', var('cached 2 3')),
                            ),
                        ):
                            switch_costume(join('water ', var('cached 2 3')))
                        with else_():
                            switch_costume(var('cached 2 3'))
                    with else_():
                        switch_costume(join('air-countdown-', var('cached 1 4')))
                    set_('selected air costume', costume_number())
                    with if_(and_(eq(var('campaign zone'), 4), eq(var('selected air costume'), 31))):
                        set_('s3k_fence_costume', num(16))
                    with else_():
                        set_('s3k_fence_costume', item('source air costume numbers', var('selected air costume')))
                    switch_costume('hydro-fence')
                    go_to(var('s3k_air_draw_x'), var('s3k_air_draw_y'))
                    switch_costume(var('selected air costume'))
                    stamp()
                change('s3k_air_draw_i', text(1))


@actor.when_received('media air countdown', at=(0, 500))
def on_media_air_countdown():
    set_('air zone row', index_of('countdown zone numbers', var('campaign zone')))
    with if_(gt(var('air zone row'), 0)):
        with if_(not_(eq(var('air zone row'), var('previous air zone row')))):
            replace('saved s3k_air_draw_i', var('previous air zone row'), var('s3k_air_draw_i'))
            replace('saved s3k_air_draw_x', var('previous air zone row'), var('s3k_air_draw_x'))
            replace('saved s3k_air_draw_y', var('previous air zone row'), var('s3k_air_draw_y'))
            replace('saved sprite x', var('previous air zone row'), x_position())
            replace('saved sprite y', var('previous air zone row'), y_position())
            replace('saved sprite costume', var('previous air zone row'), costume_number())
            set_('previous air zone row', var('air zone row'))
            set_('s3k_air_draw_i', item('saved s3k_air_draw_i', var('air zone row')))
            set_('s3k_air_draw_x', item('saved s3k_air_draw_x', var('air zone row')))
            set_('s3k_air_draw_y', item('saved s3k_air_draw_y', var('air zone row')))
            switch_costume('hydro-fence')
            go_to(item('saved sprite x', var('air zone row')), item('saved sprite y', var('air zone row')))
            switch_costume(item('saved sprite costume', var('air zone row')))
        call('s3k air countdown render warp')
