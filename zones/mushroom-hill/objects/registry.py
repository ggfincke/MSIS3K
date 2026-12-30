# zones/mushroom-hill/objects/registry.py
# join mushroom hill's engine kinds and each unit's family around the decoded placements

from engine.core.acts import act_names
from engine.core.blocks import V, call, receive, when
from engine.objects.animals import animal_pass
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects, join_families
from zones.mushroom_hill.bosses import end_boss, miniboss
from zones.mushroom_hill.events import story
from zones.mushroom_hill.manifest import manifest
from zones.mushroom_hill.objects import badniks, carriers, mushrooms, vines
from zones.mushroom_hill.world import world

# the engine kinds by original id (Object pointers - SK Set 2); Obj_HiddenMonitor (128) is a monitor row that waits
# hidden (range 2) until the end sign lands on it
GIANT_RING = 0x85
ENGINE_IDS = {
    1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 47: 'still-sprite', 52: 'checkpoint',
    107: 'hurt-v', 128: 'monitor', GIANT_RING: 'special-ring',
}
HIDDEN_MONITOR = 128
HIDDEN = 2
# * each unit owns its ids through its family, so a unit never edits this file
UNITS = [mushrooms, vines, badniks, story, miniboss, end_boss]
# byte_2C7BA's row for the zone: the squirrel is type 6 here (type 5 in launch base) and the chicken type 1
ANIMALS = [{'type': 6, 'art': 'animal-squirrel'}, {'type': 1, 'art': 'animal-chicken'}]
# engine/objects/end_sign.py's effect states
SIGN_STATES = {10: 'signpost', 11: 'signpost-stub'}
# word_2B31A gives the grass edges and wood columns high priority, so they draw in front of the players
FRONT_SPRITES = (0x18, 0x1C)
# the palette lines 3 and 4 of each season, which intake/intake_objects.py twins as palette sets; set 0 is unused
SEASONS = ['green', 'autumn', 'gold']
# the optional module functions a unit may export for the descriptor fields no family can hold, each (c) -> blocks
CONTACTS = {
    'side_contact': 'platformSideContact', 'bottom_contact': 'platformBottomContact',
    'crush_contact': 'platformCrushContact',
}
# (c) -> a number added to the draw pass, 2 for a row in front of the players
LAYERS = ('draw_pass', 'front_layer')
# (c, ordinary, land) -> blocks, folded in the units' order
TOP_CONTACT = 'platform_top_contact'


def _unit_kind(placement, act):
    key = (act, placement['id'])
    kinds = {unit.ACT_KINDS[key] for unit in UNITS if key in unit.ACT_KINDS}
    if len(kinds) > 1:
        raise ValueError(f"Mushroom Hill act {act} object id {placement['id']} has two kinds")
    return next(iter(kinds), None)


def _kind_of(kinds, placement, act):
    kind = _unit_kind(placement, act) or kinds.get(placement['id'])
    if kind is None:
        raise ValueError(f"Mushroom Hill object id {placement['id']} ({placement['label']}) has no kind")
    return kind


def _non_gameplay(placement, act):
    if act == 1 and placement['id'] == 130 and placement['subtype'] == 0x30:
        return 'CutsceneKnux_SKIntro deletes itself when SK_alone_flag is clear'
    return None


def _check_units():
    for unit in UNITS:
        if unit.NOT_PORTED:
            raise ValueError(f'{unit.__name__} leaves object ids {sorted(unit.NOT_PORTED, key=str)} unported')
        strays = [name for name in vars(unit) if name.endswith('_contact') and not name.startswith('_')
                  and name not in (*CONTACTS, TOP_CONTACT) and getattr(vars(unit)[name], '__module__', '') == unit.__name__]
        if strays:
            raise ValueError(f'{unit.__name__} exports {strays}, which the registry does not join')


def _init_row(joined, row, placement, act, **context):
    if placement['id'] == HIDDEN_MONITOR:
        row.update(range=HIDDEN, active=0, visible=0)
    joined['initRow'](row, placement, act, **context)


def _hidden(row):
    return row['kind'] == 'monitor' and row['range'] == HIDDEN


# a reload hides the sign's monitors again
def _home_resets(c, joined):
    hidden = c['rowIs']('monitor') & get('range').eq(HIDDEN)
    return [when(hidden, [put('active', 0), put('visible', 0)]), *joined['concat']('homeResets')(c)]


def _contact(name):
    return lambda c: [getattr(unit, name)(c) for unit in UNITS if hasattr(unit, name)]


def _top_contact(c, ordinary, land):
    for unit in UNITS:
        if hasattr(unit, TOP_CONTACT):
            ordinary = unit.platform_top_contact(c, ordinary, land)
    return ordinary


def _contact_fields():
    fields = {field: _contact(name) for name, field in CONTACTS.items() if any(hasattr(unit, name) for unit in UNITS)}
    if any(hasattr(unit, TOP_CONTACT) for unit in UNITS):
        fields['platformTopContact'] = _top_contact
    return fields


# pass 1 draws freed animals behind every object, pass 2 the high priority scenery and the units' front layers
def _draw_passes(c):
    row = V.obj_row
    first, last = FRONT_SPRITES
    scenery = 2 * (c['rowIs']('still-sprite', index=row) & ~(get('frame', row) < first) & ~(get('frame', row) > last))
    layers = [getattr(unit, name)(c) for unit in UNITS for name in LAYERS if hasattr(unit, name)]
    return {
        'condition': V.obj_draw_pass.eq(sum(layers, animal_pass() + scenery)),
        'before': [receive('mhz_objects_rear', 'boss_bubble_rear_render', [
            V.obj_palette_set.set(world.object_season()), V.obj_draw_pass.set(1), call('s3k_objects_draw'),
        ])],
        'after': [receive('mhz_objects_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


def _state_kinds(has, _acts):
    states = dict(SIGN_STATES) if has(1) else {}
    for unit in UNITS:
        for state, kind in getattr(unit, 'SHOT_ART', {}).items():
            if states.setdefault(state, kind) != kind:
                raise ValueError(f'Mushroom Hill units draw projectile state {state} as both {states[state]} and {kind}')
    return states


# every kind a projectile state draws
def _effect_art():
    shots = [kind for unit in UNITS for kind in getattr(unit, 'SHOT_ART', {}).values()]
    return list(dict.fromkeys([*SIGN_STATES.values(), *shots]))


def _zone_descriptor():
    _check_units()
    joined = join_families([unit.family for unit in UNITS], kinds=ENGINE_IDS)
    motion = joined['motionGate']('mhz_motion_kinds')
    # the receipt checks ids alone. actual placements resolve the act first because id 130 changes roles
    act_kinds = {number: kind for unit in UNITS for (_, number), kind in unit.ACT_KINDS.items()}
    return {
        'kinds': {**joined['kinds'], **act_kinds}, **joined['sets'], **joined['fragments'], **_contact_fields(),
        'kindOf': lambda placement, act=None, *_: _kind_of(joined['kinds'], placement, act),
        'nonGameplay': _non_gameplay,
        'birdTargets': lambda c: {**badniks.bird_targets(c), **miniboss.bird_targets(c), **end_boss.bird_targets(c)},
        'behavior': {story.A1_CTRL: 'mhz_story_act1_tick', story.KNUX_A2: 'mhz_story_act2_tick',
                     miniboss.TREE: 'mhz_update_miniboss_tree'},
        'initRow': lambda row, placement, act, **context: _init_row(joined, row, placement, act, **context),
        'childRows': joined['childRows'],
        'pools': lambda c: [row for unit in UNITS if hasattr(unit, 'pool_rows') for row in unit.pool_rows(c)],
        'reach': joined['reach'],
        'retained': lambda row, rows: _hidden(row) or joined['retained'](row, rows),
        'homeResets': lambda c: _home_resets(c, joined),
        'declarationsAfterSprings': lambda c: [motion['declaration'](c),
                                               *joined['concat']('declarationsAfterSprings')(c)],
        'machinery': carriers.machinery,
        'machineryMotion': motion['machineryMotion'],
        'animals': ANIMALS,
        'draw': {'paletteSets': SEASONS, 'effectArt': _effect_art(), 'stateKinds': _state_kinds,
                 'poolMaps': {badniks.LEAF: [2]}},
        'drawPasses': _draw_passes,
    }


def _season_art(catalog):
    """Return each act's object art with the act 2 kinds the seasons recolour moved beside act 1's.

    The draw reads palette set twins from act 1's list alone. An act 2 record act 1 already names only recolours it,
    so that record's own twins stand in for it.
    """
    first, second, kinds = catalog['objects'], catalog['act2']['objects'], set(catalog['seasonKinds'])
    prefix, names = act_names(2)['art'], {record['name'] for record in first}
    moved = []
    for record in second:
        name = record['name'].removeprefix(prefix)
        if record['kind'] not in kinds or name in names:
            continue
        variants = {label: twin.removeprefix(prefix) for label, twin in record.get('paletteVariants', {}).items()}
        moved.append({**record, 'name': name, **({'paletteVariants': variants} if variants else {})})
    return [*first, *moved], [record for record in second if record['kind'] not in kinds]


def create_mhz_objects(*, view, acts, catalog, decoded, pin=None):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}
    # collection keys use the raw subtype byte, including bit 7 on the first two rings
    for act, placement in placements.items():
        rings = [row for row in placement['objects'] if row['id'] == GIANT_RING]
        subtypes = {row['subtype'] for row in rings if row['label'] == 'Obj_SSEntryRing' and not row.get('parked')}
        if len(rings) != len(subtypes) or len(subtypes) != {1: 5, 2: 6}[act]:
            raise ValueError(f'Mushroom Hill act {act} needs distinct live giant ring placements')
    assets, act2_assets = _season_art(catalog)
    # a projectile state w/o art draws nothing at all, so the end sign would be missing in silence
    if missing := set(_effect_art()) - {record['kind'] for record in [*assets, *act2_assets]}:
        raise ValueError(f'The Mushroom Hill intakes prepare no art for the projectile kinds {sorted(missing)}')
    return create_objects(
        zone=_zone_descriptor(), manifest=manifest, view=view, acts=acts, placements=placements,
        assets=assets, act2_assets=act2_assets, pin=pin, oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
