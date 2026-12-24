# scratch_edition/actors/player/s3k_shield_front.py
# the s3k shield front sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, arg, call, change, elif_, else_, eq, floor, go_to, gt, if_, item, lt, Note, point_in_direction, set_,
    set_rotation_style, stamp, switch_costume, text, var,
)

actor = Sprite('S3K Shield Front', layer=12, visible=False, size=200, rotation_style='left-right')
actor.variables = {
    's3k shield frame front': 0,
}
actor.lists = actor_data.lists('player.s3k_shield_front')
actor.costumes = actor_data.costumes('player.s3k_shield_front')


@actor.define(
    'render shield pass %s',
    'pass',
    at=(0, 0),
    note=Note(
        'Collapsed shield bank: pass=-1 renders shield_rear_render (before Sonic) and pass=+1 renders '
        'shield_front_render (after Sonic). Signed list codes encode pass (+/-), +100 HFLIP (lightningShield 5-8), '
        'and +200 ROT180 (bubbleShield 5-8). Dead bubble rear pass removed.',
        at=(360, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def render_shield_pass():
    with if_(
        and_(
            and_(
                and_(eq(var('mode_active'), 1), and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2)))),
                eq(var('obj_invincibility_ticks'), 0),
            ),
            gt(var('obj_shield'), text(4)),
        ),
    ):
        set_('s3k shield frame front', floor(var('stage_ticks') / text(2)))
        with if_(eq(var('obj_shield'), 5)):
            with if_(and_(eq(var('s3k_shield_action'), 5), gt(var('s3k_shield_ticks'), text(0)))):
                set_(
                    's3k shield frame front',
                    text(10) + floor((text(12) - var('s3k_shield_ticks')) / text(2)) % text(6),
                )
            with else_():
                set_(
                    's3k shield frame front',
                    item('s3k_fireShield_front_right', var('s3k shield frame front') % text(18) + text(1)),
                )
        with elif_(eq(var('obj_shield'), 6)):
            set_(
                's3k shield frame front',
                item('s3k_lightningShield_front_right', var('s3k shield frame front') % text(42) + text(1)),
            )
        with elif_(and_(eq(var('obj_shield'), 7), eq(arg('pass'), 1))):
            with if_(and_(eq(var('s3k_shield_action'), 7), eq(var('grounded'), 0))):
                set_(
                    's3k shield frame front',
                    item(
                        's3k_bubbleBounce_front_right',
                        floor((text(12) - var('s3k_shield_ticks')) / text(6)) % text(3) + text(1),
                    ),
                )
            with else_():
                set_(
                    's3k shield frame front',
                    item('s3k_bubbleShield_front_right', var('s3k shield frame front') % text(54) + text(1)),
                )
        with else_():
            set_('s3k shield frame front', 0)
        set_('s3k shield frame front', arg('pass') * var('s3k shield frame front'))
        with if_(gt(var('s3k shield frame front'), text(0))):
            with if_(gt(var('s3k shield frame front'), text(200))):
                set_rotation_style('all around')
                point_in_direction(text(-90))
                change('s3k shield frame front', text(-200))
            with else_():
                set_rotation_style('left-right')
                with if_(gt(var('s3k shield frame front'), text(100))):
                    point_in_direction(text(-90) * var('facing'))
                    change('s3k shield frame front', text(-100))
                with else_():
                    point_in_direction(text(90) * var('facing'))
            switch_costume(0)
            go_to(var('sonic_body_x') - var('camera_x'), var('sonic_body_y') - var('camera_y'))
            switch_costume(var('s3k shield frame front'))
            stamp()


@actor.when_received('shield_front_render', at=(560, 0))
def on_shield_front_render():
    call('render shield pass %s', text(1))


@actor.when_received('shield_rear_render', at=(560, 140))
def on_shield_rear_render():
    call('render shield pass %s', text(-1))
