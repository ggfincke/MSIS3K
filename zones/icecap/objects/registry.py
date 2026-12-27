# zones/icecap/objects/registry.py
# join icecap's object rules and costume roles around the authored placement tables

from engine.core.acts import act_names
from engine.objects.animals import animal_pass
from engine.core.blocks import V, call, floor, receive, when
from engine.core.js_compat import node_resolve
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects, join_families, over_top
from zones.icecap.bosses import encounter_visuals, miniboss
from zones.icecap.bosses.arenas import FROST, boss
from zones.icecap.events.end import capsule_animal_pass, capsule_tail_rows, end_objects, is_hidden_monitor
from zones.icecap.objects import badniks, barriers, freezer, ice_hazards, platforms, ride_children, terrain
from zones.icecap.objects.machinery import create_icz_machinery, partner_left, reset_partner
from zones.icecap.manifest import manifest

ENGINE_IDS = {
    1: 'monitor', 2: 'path', 7: 'spring', 40: 'invisible-block', 52: 'checkpoint', 106: 'hurt-h',
    107: 'hurt-v', 128: 'monitor', 133: 'special-ring',
}
FAMILIES = [terrain.family, platforms.family, barriers.family, ice_hazards.family, freezer.family, badniks.family, boss, end_objects]
ANIMALS = [{'type': 2, 'art': 'animal-penguin'}, {'type': 3, 'art': 'animal-seal'}]
HIGHLIGHT_LABELS = [f'icz-highlight-{phase}' for phase in range(16)]


def _kind_of(kinds, placement):
    try:
        return kinds[placement['id']]
    except KeyError as error:
        raise ValueError(f"IceCap object id {placement['id']} has no kind") from error


def _init_row(joined, row, placement, act, **context):
    if placement['id'] == 128:
        row.update(range=1, active=0, visible=0)
    joined['initRow'](row, placement, act, **context)


def _home_resets(c, joined):
    hidden = c['rowIs']('monitor') & get('range').eq(1)
    return [when(hidden, [put('active', 0), put('visible', 0)]), *joined['concat']('homeResets')(c)]


def _state_kinds(has, _acts):
    return {**badniks.STATE_KINDS, **barriers.DEBRIS_ART, FROST: 'icz-boss-frost',
            **({10: 'signpost', 11: 'signpost-stub'} if has(1) else {})}


def _draw_passes(c):
    row = V.obj_row
    shell = get('kind', row).eq(freezer.SHELL)
    overlay = 2 * shell
    layer = animal_pass() + overlay + ride_children.draw_pass(c) + miniboss.draw_pass(row)
    pass_matches = V.obj_draw_pass.eq(layer + encounter_visuals.rear_pass(c, row) + capsule_animal_pass(row))
    if c['live'](freezer.SHELL):
        pass_matches = pass_matches & (~shell | freezer.shell_shown(c, row))
    return {
        'condition': pass_matches,
        'before': [receive('icz_objects_rear', 'boss_bubble_rear_render', [
            V.obj_palette_set.set(1 + floor(V.stage_ticks / 6) % len(HIGHLIGHT_LABELS)),
            V.obj_draw_pass.set(1), call('s3k_objects_draw'),
        ])],
        'after': [receive('icz_swing_railing', 'icz_railing_render', [
            V.obj_draw_pass.set(3), call('s3k_objects_draw'),
        ]), receive('icz_objects_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


def _landing(c, land):
    row = V.obj_platform_row
    deck = c['rowIs'](ride_children.DECK, index=row)
    inside = over_top(get('x', row), get('width', row))
    return [when(~deck | inside | V.obj_standing.eq(row), barriers.platform_landing(c, land))]


def _arena_burst():
    # the arena uses the engine's regular burst when the catalog only has that sheet
    slot = V.obj_projectile_slot
    return when(V.obj_effect_type.eq(5), [put('state', 4, slot), put('timer', 36, slot), put('frame', 0, slot)])


def _zone_descriptor(boss_explosion=False):
    joined = join_families(FAMILIES, kinds=ENGINE_IDS)
    concat = joined['concat']
    motion = joined['motionGate']('icz_motion_kinds')
    def tail_rows(c):
        return [*(freezer.arena_shell_rows(c) or []), *miniboss.tail_rows(c), *capsule_tail_rows(c),
                *encounter_visuals.tail_rows(c)]

    return {
        'kinds': joined['kinds'], **joined['sets'], **joined['fragments'],
        'platformLanding': _landing,
        'platformSideContact': barriers.platform_side,
        'pools': lambda c: [*barriers.debris_rows(c), *ice_hazards.pools(c)],
        'kindOf': lambda placement, *_: _kind_of(joined['kinds'], placement),
        'initRow': lambda row, placement, act, **context: _init_row(joined, row, placement, act, **context),
        'childRows': joined['childRows'], 'tailRows': tail_rows,
        'reach': joined['reach'],
        'retained': lambda row, rows: is_hidden_monitor(row) or joined['retained'](row, rows),
        'homeResets': lambda c: _home_resets(c, joined),
        'resetTail': lambda c: [*concat('resetTail')(c), reset_partner(c)],
        'respawnTail': lambda c: [*concat('respawnTail')(c), reset_partner(c)],
        'afterWindow': lambda c: [*concat('afterWindow')(c), partner_left(c)],
        'declarationsAfterSprings': lambda c: [motion['declaration'](c), *concat('declarationsAfterSprings')(c)],
        'machinery': create_icz_machinery,
        'machineryMotion': motion['machineryMotion'],
        'enemyContactP2': lambda c: [*concat('enemyContact')(c), freezer.capture(c), barriers.sidekick_contact(c),
                                     ice_hazards.sidekick_contact(c), miniboss.sidekick_contact(c)],
        'spawnEffectTail': lambda c: [*concat('spawnEffectTail')(c), _arena_burst() if not boss_explosion else []],
        'animals': ANIMALS,
        'draw': {
            'drawAlias': {**freezer.DRAW_ALIAS, **platforms.DRAW_ALIAS},
            'stateKinds': _state_kinds,
            'effectArt': ['signpost', 'signpost-stub', 'star-spike', 'icz-boss-frost',
                          'icz-penguinator-snowdust', *barriers.DEBRIS_ART.values()],
            'paletteSets': HIGHLIGHT_LABELS, 'splitWet': ['path-platform'], 'splitWetActs': [2],
        },
        'drawPasses': _draw_passes,
    }


def create_icz_objects(*, view, acts, catalog, decoded, pin=None, tier, ui_root):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}
    assets, act2_assets = catalog['objects'], catalog['act2']['objects']
    boss_explosion = any(art['kind'] == 'boss-explosion' for art in assets)
    objects = create_objects(
        zone=_zone_descriptor(boss_explosion), manifest=manifest, view=view, acts=acts, placements=placements,
        assets=assets, act2_assets=act2_assets, pin=pin, tier=tier, art_root=node_resolve(ui_root, 'object-cuts'),
        oneup=(catalog.get('polish') or {}).get('oneUp'),
    )
    enemy_motion = next(entry for entry in objects['procedures'] if entry['id'] == 's3k_enemy_motion')
    enemy_motion['editorComment'] = badniks.STATE_NOTE
    return objects
