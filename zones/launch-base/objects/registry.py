# zones/launch-base/objects/registry.py
# join launch base's engine kinds and each wave unit's family around the decoded placements

from engine.core.acts import act_names
from engine.objects.animals import animal_pass
from engine.core.blocks import V, call, receive, when
from engine.objects.rows import abs_, all_, by_act, get, put
from engine.objects.runtime import create_objects, join_families
from zones.launch_base.world import rider_layers
from zones.launch_base.objects import carriers
from zones.launch_base.bosses import end_boss, final_boss, miniboss
from zones.launch_base.events import act1_story
from zones.launch_base.objects import badniks, elevators, grapples, hazards, pipe_plug, platforms, transport
from zones.launch_base.objects import breakables, corkey, ribot, snale_blaster
from zones.launch_base.events import tower_cutscene
from zones.launch_base.manifest import manifest
from zones.launch_base.events.route import route_placements

# the engine kinds by original id (Object pointers - SK Set 1); Obj_HiddenMonitor (128) is a monitor row that waits
# hidden (range 1) until a boss falls
ENGINE_IDS = {
    1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 47: 'still-sprite', 52: 'checkpoint',
    107: 'hurt-v', 128: 'monitor', 133: 'special-ring',
}
# * one module per wave unit; each owns its ids through its NOT_PORTED and family, so a unit never edits this file
UNITS = [badniks, corkey, ribot, snale_blaster, platforms, elevators, transport, grapples, hazards, act1_story, tower_cutscene, pipe_plug, miniboss, end_boss,
         final_boss, breakables]
FAMILIES = [unit.family for unit in UNITS]
# PLC_Animals_LBZ's pair by byte_2C7BA's row for the zone: the squirrel (type 5) and the chicken (type 1)
ANIMALS = [{'type': 5, 'art': 'animal-squirrel'}, {'type': 1, 'art': 'animal-chicken'}]


def _unported(act, placement):
    """The label a unit has yet to port this placement under, by its id in that act or in every act."""
    for unit in UNITS:
        for key in ((act, placement['id']), placement['id']):
            if key in unit.NOT_PORTED:
                return unit.NOT_PORTED[key]
    return None


def _kind_of(kinds, placement, act):
    label = _unported(act, placement)
    if label is not None:
        if label != placement['label']:
            raise ValueError(f"Launch Base object id {placement['id']} is not {label}")
        return None
    for unit in UNITS:
        if (act, placement['id']) in unit.ACT_KINDS:
            return unit.ACT_KINDS[act, placement['id']]
    if placement['id'] not in kinds:
        raise ValueError(f"Launch Base object id {placement['id']} has no kind")
    return kinds[placement['id']]


def _check_ownership(kinds):
    for unit in UNITS:
        for key in unit.NOT_PORTED:
            if (key if isinstance(key, int) else key[1]) in kinds and isinstance(key, int):
                raise ValueError(f'Launch Base object id {key} is both ported and unported')


def _init_row(joined, row, placement, act, **context):
    if placement['id'] == 128:
        row.update(range=1, active=0, visible=0)
    joined['initRow'](row, placement, act, **context)


def _hidden(row):
    return row['kind'] == 'monitor' and row['range'] == 1


def _home_resets(c, joined):
    hidden = c['rowIs']('monitor') & get('range').eq(1)
    return [when(hidden, [put('active', 0), put('visible', 0)]), *joined['concat']('homeResets')(c)]


# Obj_HiddenMonitor shows itself near the player once the act's boss is defeated
def _reveal_cache(c):
    def reveal(row, number):
        if not _hidden(row):
            return []
        nearby = all_(get('state', number).eq(0), abs_(V.player_x - get('x', number)) < 104,
                      abs_(c['wdy'](V.player_y - get('y', number))) < 74)
        return when(nearby, [put('active', 1, number), put('visible', 1, number), put('state', 1, number)])

    return when(V.obj_boss_defeated, by_act(c['rows'], c['rowRanges'], reveal))


# pass 1 draws freed animals behind every object, pass 2 the units' front layers, the rest pass 0
def _draw_passes(c):
    return {
        'condition': V.obj_draw_pass.eq(animal_pass() + platforms.girder_layer(c) + snale_blaster.shot_draw_pass()),
        'before': [receive('lbz_objects_rear', 'boss_bubble_rear_render', [
            V.obj_palette_set.set(V.lbz_knux_palette) if c['has'](1) else [],
            V.obj_draw_pass.set(1), call('s3k_objects_draw'),
        ])],
        'after': [receive('lbz_objects_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


def _zone_descriptor(acts):
    joined = join_families(FAMILIES, kinds=ENGINE_IDS)
    _check_ownership(joined['kinds'])
    concat = joined['concat']
    motion = joined['motionGate']('lbz_motion_kinds')
    return {
        'kinds': joined['kinds'], **joined['sets'], **joined['fragments'],
        'kindOf': lambda placement, act=None, *_: _kind_of(joined['kinds'], placement, act),
        'initRow': lambda row, placement, act, **context: _init_row(joined, row, placement, act, **context),
        'platformSideContact': lambda c: [pipe_plug.solid_side(c), breakables.side_contact(c)],
        'childRows': joined['childRows'],
        'pools': badniks.pool_rows,
        'reach': joined['reach'],
        'retained': lambda row, rows: _hidden(row) or joined['retained'](row, rows),
        'homeResets': lambda c: _home_resets(c, joined),
        'declarationsAfterSprings': lambda c: [motion['declaration'](c), rider_layers.declaration(c), *concat('declarationsAfterSprings')(c)],
        'platformTopContact': breakables.platform_top_contact,
        'platformCrushContact': breakables.cork_contact,
        'platformBottomContact': breakables.bottom_contact,
        'machinery': carriers.machinery,
        'machineryMotion': motion['machineryMotion'],
        'afterWindow': lambda c: [*concat('afterWindow')(c), _reveal_cache(c)],
        'animals': ANIMALS,
        'draw': {
            **({'paletteSets': ['tower']} if 1 in acts else {}),
            'effectArt': list(miniboss.SIGN_STATES.values()),
            'stateKinds': lambda has, acts: {**snale_blaster.SHOT_ART, **(miniboss.SIGN_STATES if has(1) else {})},
        },
        'drawPasses': lambda c: rider_layers.draw_passes(_draw_passes(c)),
    }


def create_lbz_objects(*, view, acts, catalog, decoded, pin=None):
    placements = {act: route_placements(decoded[act_names(act)['key']]['placements'], act) for act in acts}
    assets = catalog['objects']
    if 1 not in acts:
        assets = [entry for entry in assets if entry.get('paletteVariant') != 'tower']
    objects = create_objects(
        zone=_zone_descriptor(acts), manifest=manifest, view=view, acts=acts, placements=placements,
        assets=assets, act2_assets=catalog['act2']['objects'], pin=pin,
        oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
    return transport.attach_stamps(objects, catalog=catalog, acts=acts, view=view)
