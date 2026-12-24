# scratch_edition/actors/world/level_byte_probe.py
# the level byte probe sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    append, broadcast, broadcast_and_wait, call, change, change_x, clear, color_touching, elif_, else_, eq, floor,
    go_to, gt, if_, lt, menu, not_, Note, num, of, repeat, repeat_until, set_, var, wait_until,
)

actor = Sprite('Level byte probe', layer=3, visible=False, x=-204, y=170)
actor.variables = {
    'level byte cursor': 0,
    'level byte end': 0,
    'level tile end': 0,
    'level tile number': 0,
    'level tile offset': 0,
    'level row bytes': 0,
    'level byte': 0,
    'level nibble': 0,
    'probe mask colour': 16711680,
}
actor.costumes = actor_data.costumes('world.level_byte_probe')


@actor.define(
    'read level nibble',
    at=(48, 48),
    note=Note(
        'Zero-effect 16-color opaque palette: R in {0,255}, G in {0,255}, B in {0,88,168,255} (>=7 LSB margin in '
        'Scratch 5-5-4 colorMatches). Masked color-touching-color avoids Silhouette.isTouchingNearest 3x3 bleed; '
        'ordered by corpus nibble frequency.',
        at=(560, 48),
        size=(360, 140),
    ),
)
def read_level_nibble():
    with if_(color_touching(var('probe mask colour'), '#000000')):
        set_('level nibble', num('0'))
    with elif_(color_touching(var('probe mask colour'), '#0000ff')):
        set_('level nibble', num('3'))
    with elif_(color_touching(var('probe mask colour'), '#000058')):
        set_('level nibble', num('1'))
    with elif_(color_touching(var('probe mask colour'), '#ffffff')):
        set_('level nibble', num('15'))
    with elif_(color_touching(var('probe mask colour'), '#0000a8')):
        set_('level nibble', num('2'))
    with elif_(color_touching(var('probe mask colour'), '#00ff00')):
        set_('level nibble', num('4'))
    with elif_(color_touching(var('probe mask colour'), '#00ffa8')):
        set_('level nibble', num('6'))
    with elif_(color_touching(var('probe mask colour'), '#00ffff')):
        set_('level nibble', num('7'))
    with elif_(color_touching(var('probe mask colour'), '#00ff58')):
        set_('level nibble', num('5'))
    with elif_(color_touching(var('probe mask colour'), '#ff0000')):
        set_('level nibble', num('8'))
    with elif_(color_touching(var('probe mask colour'), '#ff00a8')):
        set_('level nibble', num('10'))
    with elif_(color_touching(var('probe mask colour'), '#ffffa8')):
        set_('level nibble', num('14'))
    with elif_(color_touching(var('probe mask colour'), '#ff0058')):
        set_('level nibble', num('9'))
    with elif_(color_touching(var('probe mask colour'), '#ffff00')):
        set_('level nibble', num('12'))
    with elif_(color_touching(var('probe mask colour'), '#ffff58')):
        set_('level nibble', num('13'))
    with else_():
        set_('level nibble', num('11'))


@actor.define('scan level row', at=(1020, 48))
def scan_level_row():
    with repeat(var('level row bytes')):
        set_('probe mask colour', num('16711680'))
        call('read level nibble')
        set_('level byte', var('level nibble') * 16)
        set_('probe mask colour', num('65280'))
        call('read level nibble')
        append('level page buffer', var('level byte') + var('level nibble'))
        change_x('2')


@actor.define('scan level tile', at=(1020, 460))
def scan_level_tile():
    with repeat_until(eq(var('level byte cursor'), var('level tile end'))):
        set_('level tile offset', var('level byte cursor') % 69360)
        go_to(-204 + var('level tile offset') % 204 * 2, 170 - floor(var('level tile offset') / 204))
        set_('level row bytes', 204 - var('level tile offset') % 204)
        with if_(gt(var('level byte cursor') + var('level row bytes'), var('level tile end'))):
            set_('level row bytes', var('level tile end') - var('level byte cursor'))
        call('scan level row')
        change('level byte cursor', var('level row bytes'))


@actor.when_received(
    'fetch level data symbols',
    at=(1020, 1160),
    note=Note(
        'Skip redundant show broadcasts when the active tile is already visible on front layer (keeps '
        'redrawRequested=false across consecutive 2048-byte batches). Non-wait hide on final partial batch (<2048 '
        'B) hides the sheet in the same tick before draw.',
        at=(1520, 1160),
        size=(360, 130),
    ),
)
def on_fetch_level_data_symbols():
    clear('level page buffer')
    set_('level byte cursor', var('packed byte start'))
    set_('level byte end', var('level byte cursor') + var('packed byte count'))
    with if_(gt(var('packed byte count'), '2048')):
        set_('level byte end', var('level byte cursor') + 2048)
    with repeat_until(eq(var('level byte cursor'), var('level byte end'))):
        set_('level tile number', floor(var('level byte cursor') / 69360) + 1)
        set_('level tile end', var('level tile number') * 69360)
        with if_(gt(var('level tile end'), var('level byte end'))):
            set_('level tile end', var('level byte end'))
        with if_(not_(eq(of('sheet active tile', menu('Level data sheets')), var('level tile number')))):
            set_('level page number', var('level tile number'))
            broadcast_and_wait('show level data page')
        wait_until(eq(var('level byte cursor'), var('level tile end')))
    with if_(lt(var('packed byte count'), '2048')):
        broadcast('hide level data page')


@actor.when_received('sample the displayed data', at=(1760, 2950))
def on_sample_the_displayed_data():
    call('scan level tile')
    broadcast('hide level data page')
