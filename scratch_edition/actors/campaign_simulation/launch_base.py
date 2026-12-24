# scratch_edition/actors/campaign_simulation/launch_base.py
# campaign simulation custom blocks: launch base systems

from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.blocks import append, call, clear, eq, if_, Note, num, repeat_until, var


@actor.define(
    'publish LBZ breakables',
    at=(61700, 6840),
    note=Note(
        'Stream visible LBZ plugs, corks, walls, debris and exhaust drops from stored VM into Stage stamp queues.',
        at=(62260, 6840),
        size=(320, 76),
        minimized=True,
    ),
)
def publish_lbz_breakables():
    clear('lbz breakables stamp code')
    clear('lbz breakables stamp x')
    clear('lbz breakables stamp y')
    clear('lbz breakables stamp dir')
    with if_(eq(var('campaign zone'), num(6))):
        call('run code at %s', 129822)
        with repeat_until(eq(var('obj_ax'), num(0))):
            append('lbz breakables stamp code', var('obj_ax'))
            append('lbz breakables stamp x', var('obj_i'))
            append('lbz breakables stamp y', var('obj_j'))
            append('lbz breakables stamp dir', var('obj_player_dy'))
            call('run code at %s', 128150)
