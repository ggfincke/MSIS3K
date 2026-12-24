# scratch_edition/actors/player/s3k_spin_dust.py
# the s3k spin dust sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, change, elif_, else_, eq, floor, go_to, gt, if_, lt, not_, Note, or_, point_in_direction, set_, stamp,
    switch_costume, text, var,
)

actor = Sprite('S3K Spin Dust', layer=11, visible=False, size=200)
actor.variables = {
    's3k dust previous charge': 0,
    's3k dust ticks': 0,
    's3k dust release': 0,
    's3k dust phase': 0,
}
actor.costumes = actor_data.costumes('player.s3k_spin_dust')


@actor.when_received('media fresh stage', at=(520, 0))
def on_media_fresh_stage():
    set_('s3k dust previous charge', 0)
    set_('s3k dust ticks', 0)
    set_('s3k dust release', 0)


@actor.when_received(
    'dust_render',
    at=(0, 0),
    note=Note(
        'Direct left/right costume offset ((facing<0)*7) replaces the two spin-dust lookup lists; inlined loopless '
        'broadcast handlers and removed redundant s3k_fence_costume save/restore.',
        at=(0, -120),
        size=(320, 110),
        minimized=True,
    ),
)
def on_dust_render():
    with if_(eq(var('mode_active'), 1)):
        with if_(eq(var('mode'), 'play')):
            with if_(gt(var('spin_charge'), text(0))):
                with if_(gt(var('spin_charge'), var('s3k dust previous charge'))):
                    set_('s3k dust ticks', 0)
                with else_():
                    change('s3k dust ticks', text(2))
                set_('s3k dust release', 0)
            with elif_(
                and_(
                    gt(var('s3k dust previous charge'), text(0)),
                    and_(eq(var('grounded'), 1), eq(var('rolling'), 1)),
                ),
            ):
                set_('s3k dust release', 16)
            with elif_(gt(var('s3k dust release'), text(0))):
                change('s3k dust release', text(-2))
            set_('s3k dust previous charge', var('spin_charge'))
        with if_(
            and_(
                and_(
                    not_(eq(var('opt_detail'), 1)),
                    and_(eq(var('s3k_ring_hold'), 0), lt(var('s3k_dead'), text(2))),
                ),
                and_(
                    eq(var('obj_player_pose'), ''),
                    and_(
                        eq(var('grounded'), 1),
                        or_(
                            gt(var('spin_charge'), text(0)),
                            or_(gt(var('s3k dust release'), text(0)), gt(var('s3k_drop_release_ticks'), text(0))),
                        ),
                    ),
                ),
            ),
        ):
            point_in_direction(text(90) - var('surface_angle'))
            set_('s3k dust phase', var('s3k dust ticks'))
            with if_(eq(var('spin_charge'), 0)):
                set_('s3k dust phase', text(16) - var('s3k dust release'))
                with if_(gt(var('s3k_drop_release_ticks'), text(0))):
                    set_('s3k dust phase', text(16) - var('s3k_drop_release_ticks'))
                with if_(gt(var('s3k dust phase'), text(12))):
                    set_('s3k dust phase', 12)
            switch_costume(0)
            go_to(var('player_x') - var('camera_x'), var('player_y') - var('camera_y'))
            switch_costume(
                floor(var('s3k dust phase') / text(2)) % text(7) + text(1) + text(7) * lt(var('facing'), text(0)),
            )
            stamp()
