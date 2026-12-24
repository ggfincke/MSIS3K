# scratch_edition/actors/zones/icz_board.py
# the icz board sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    add, and_, call, change, div, else_, eq, floor, go_to, gt, if_, item, lt, mod, num, round_, set_, stamp,
    switch_costume, var,
)

actor = Sprite('ICZ Board', layer=47, visible=False, size=200)
actor.variables = {
    'icz_board_pose': 0,
}
actor.lists = actor_data.lists('zones.icz_board')
actor.costumes = actor_data.costumes('zones.icz_board')


@actor.when_received('zone_front_render', at=(0, 0))
def on_zone_front_render():
    with if_(
        and_(
            and_(eq(var('campaign act index'), num(9)), eq(var('s3k_dead'), num(0))),
            eq(var('campaign phase'), 'play'),
        ),
    ):
        with if_(eq(var('icz_entry_phase'), num(1))):
            with if_(eq(var('icz_entry_board_launched'), num(1))):
                call('select snowboard costume')
                go_to(var('player_x') - var('camera_x'), var('icz_entry_board_y') - var('camera_y'))
            with else_():
                set_('icz_board_pose', num(8))
                switch_costume(num(0))
                go_to(192 - var('camera_x'), var('icz_entry_board_y') - var('camera_y'))
            switch_costume(var('icz_board_pose'))
            stamp()
        with if_(eq(var('icz_entry_board_crash'), num(1))):
            call('select snowboard costume')
            go_to(var('icz_entry_board_x') - var('camera_x'), var('icz_entry_board_y') - var('camera_y'))
            switch_costume(var('icz_board_pose'))
            stamp()
        with if_(eq(var('icz_entry_phase'), num(2))):
            with if_(gt(var('icz_entry_ramp'), 0)):
                set_('icz_board_pose', var('icz_entry_board_frame'))
                with if_(lt(var('icz_board_pose'), 1)):
                    set_('icz_board_pose', num(1))
                with if_(gt(var('icz_board_pose'), 12)):
                    set_('icz_board_pose', num(12))
            with else_():
                set_('icz_board_pose', floor(var('icz_entry_age') / 8) % 3 + 6)
                with if_(
                    and_(
                        eq(var('grounded'), num(1)),
                        gt(
                            item(
                                'icz_rider_ground_frame',
                                floor((round_(var('surface_angle') * -0.7111111111111111) + 5) % 256 / 16) + 1,
                            ),
                            0,
                        ),
                    ),
                ):
                    set_(
                        'icz_board_pose',
                        item(
                            'icz_rider_ground_frame',
                            floor((round_(var('surface_angle') * -0.7111111111111111) + 5) % 256 / 16) + 1,
                        ),
                    )
            change('icz_board_pose', 8)
            switch_costume(num(0))
            go_to(var('player_x') - var('camera_x'), var('player_y') - var('camera_y'))
            switch_costume(var('icz_board_pose'))
            stamp()


@actor.define('select snowboard costume', at=(2300, 80))
def select_snowboard_costume():
    set_(
        'icz_board_pose',
        add(
            mod(
                floor(
                    div(
                        add(
                            var('icz_entry_age') * eq(var('icz_entry_phase'), num(1)),
                            var('icz_entry_board_frame') * var('icz_entry_board_crash'),
                        ),
                        2,
                    ),
                ),
                8,
            ),
            1,
        ),
    )
    switch_costume(num(0))
