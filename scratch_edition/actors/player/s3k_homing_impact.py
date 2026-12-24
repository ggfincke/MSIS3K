# scratch_edition/actors/player/s3k_homing_impact.py
# the s3k homing impact sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import and_, eq, floor, go_to, if_, lt, not_, Note, stamp, switch_costume, text, var

actor = Sprite('S3K Homing Impact', layer=25, visible=False, rotation_style="don't rotate")
actor.costumes = actor_data.costumes('player.s3k_homing_impact')


@actor.when_received(
    'impact_render',
    at=(0, 0),
    note=Note(
        'Direct costume slot math (floor(hit_age/2)+1) replaces media lookup lists and fence restore.',
        at=(0, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def on_impact_render():
    with if_(
        and_(
            and_(eq(var('mode_active'), 1), not_(eq(var('opt_detail'), 1))),
            lt(var('s3k_homing_fx_hit_age'), text(10)),
        ),
    ):
        switch_costume(0)
        go_to(var('s3k_homing_fx_target_x') - var('camera_x'), var('s3k_homing_fx_target_y') - var('camera_y'))
        switch_costume(floor(var('s3k_homing_fx_hit_age') / text(2)) + text(1))
        stamp()
