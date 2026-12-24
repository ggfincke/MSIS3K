# scratch_edition/actors/world/level_data_sheets.py
# the level data sheets sprite: declarations, media & scripts

from scratch_edition import stored
from scratch_edition.actor import costume, Sprite
from scratch_edition.blocks import (
    broadcast, clear_effects, floor, go_to, go_to_layer, hide, if_, lt, Note, num, set_, show, switch_costume, var,
)

actor = Sprite('Level data sheets', layer=2, visible=False, x=-204, y=170, size=200)
actor.variables = {
    'sheet active tile': 0,
    'sheet tile zero': 0,
    'sheet tile slot': 0,
    'sheet tile col': 0,
    'sheet tile row': 0,
}
# the data sheets are rendered from scratch_edition/records, so their hashes come from stored
actor.costumes = tuple(
    costume(row['name'], row['md5ext'], row['rotationCenterX'], row['rotationCenterY'],
            row['bitmapResolution'])
    for row in stored.costumes()
)


@actor.when_received(
    'show level data page',
    at=(48, 48),
    note=Note(
        '2048x1024 POT four-bit sheet at size=200%, rc=(1,1) for exact float32 UV. 5x3 tiles of 408x340 (69,360 '
        'B/tile, 1,040,400 B/sheet). Front opaque sheet stops sampleColor3b above PenDrawable with zero effects.',
        at=(480, 48),
        size=(360, 130),
    ),
)
def on_show_level_data_page():
    set_('sheet tile zero', var('level page number') - 1)
    with if_(lt(var('sheet tile zero'), '0')):
        set_('sheet tile zero', num('0'))
    set_('sheet tile slot', var('sheet tile zero') % 15)
    set_('sheet tile col', var('sheet tile slot') % 5)
    set_('sheet tile row', floor(var('sheet tile slot') / 5))
    clear_effects()
    switch_costume(floor(var('sheet tile zero') / 15) + 1)
    go_to(-204 - var('sheet tile col') * 408, 170 + var('sheet tile row') * 340)
    show()
    go_to_layer('front')
    set_('sheet active tile', var('sheet tile zero') + 1)
    broadcast('sample the displayed data')


@actor.when_received('hide level data page', at=(48, 680))
def on_hide_level_data_page():
    hide()
    switch_costume(num('1'))
    set_('sheet active tile', num('0'))
    set_('level page number', num('0'))
