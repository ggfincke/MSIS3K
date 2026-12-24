# scratch_edition/actors/player/s3k_homing_reticle.py
# the s3k homing reticle sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, change, elif_, else_, eq, floor, go_to, if_, lt, not_, Note, or_, set_, set_effect, stamp, switch_costume,
    text, var,
)

actor = Sprite('S3K Homing Reticle', layer=23, visible=False, size=200, rotation_style="don't rotate")
actor.variables = {
    's3k reticle target': 0,
    's3k reticle age': 0,
    's3k reticle tick': 0,
}
actor.costumes = actor_data.costumes('player.s3k_homing_reticle')


@actor.when_received(
    'homing_target_render',
    at=(0, 0),
    note=Note(
        'Preserves full lock-on close/flash/bob reticle animation with direct costume slot math (removing media '
        'source name/slot lookup tables and redundant fence restore).',
        at=(0, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def on_homing_target_render():
    with if_(
        and_(
            and_(or_(eq(var('mode'), 'play'), eq(var('mode'), 'pause')), eq(var('grounded'), 0)),
            and_(
                and_(eq(var('target_valid'), 1), eq(var('media obj_active at target_index'), 1)),
                and_(
                    eq(var('obj_player_pose'), ''),
                    or_(eq(var('air_action_used'), 0), eq(var('homing_active'), 1)),
                ),
            ),
        ),
    ):
        with if_(not_(eq(var('s3k reticle target'), var('target_index')))):
            set_('s3k reticle target', var('target_index'))
            set_('s3k reticle age', 0)
            set_('s3k reticle tick', var('stage_ticks'))
        with if_(and_(eq(var('mode'), 'play'), not_(eq(var('s3k reticle tick'), var('stage_ticks'))))):
            set_('s3k reticle tick', var('stage_ticks'))
            change('s3k reticle age', text(2))
        set_effect('GHOST', lt(var('s3k reticle age'), text(4)) * (text(100) - var('s3k reticle age') * text(25)))
        switch_costume(0)
        go_to(var('target_x') - var('camera_x'), var('target_y') - var('camera_y'))
        with if_(lt(var('s3k reticle age'), text(8))):
            switch_costume(floor(var('s3k reticle age') / text(2)) + text(3))
        with elif_(lt(var('s3k reticle age'), text(10))):
            switch_costume(1)
        with elif_(lt(var('s3k reticle age'), text(18))):
            switch_costume(floor(var('s3k reticle age') / text(2)) + text(2))
        with else_():
            switch_costume(text(1) + floor(var('s3k reticle age') / text(8)) % text(2))
        stamp()
    with else_():
        set_('s3k reticle target', 0)
