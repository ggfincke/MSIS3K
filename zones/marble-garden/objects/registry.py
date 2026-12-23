# zones/marble-garden/objects/registry.py
# marble garden's object descriptor: the frozen rows, pool & tail rows, the families' fragments in one order, the draw policy

from engine.core.acts import act_names
from engine.objects.animals import animal_pass
from engine.core.blocks import V, call, receive, scalar, when
from engine.core.js_compat import js_shr, js_string, js_truthy, ordered_unique
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects, join_families
from engine.world.shake import shake_scalars
from zones.marble_garden.bosses.miniboss import boss, create_mgz_boss
from zones.marble_garden.bosses.end_boss import boss2, create_mgz_boss2
from zones.marble_garden.bosses.drill import turned
from zones.marble_garden.objects.badniks import badniks
from zones.marble_garden.objects.carriers import carriers
from zones.marble_garden.objects.gates import gates
from zones.marble_garden.objects.platforms import platforms
from zones.marble_garden.objects.machinery import create_mgz_machinery
from zones.marble_garden.manifest import manifest
from zones.marble_garden.events.story import create_mgz_story, story

# * every field joins the families in this order (engine/objects/runtime.py join_families)
FAMILIES = [platforms, gates, carriers, badniks, boss, story, boss2]
# the engine kinds by original id (sonic3k.asm's Object pointers - SK Set 1), act 2's stray layout Obj_Ring (id 0)
# as a ring, and the giant rings (Obj_SSEntryRing) inert until the special stages exist
ENGINE_IDS = {0: 'ring', 1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 52: 'checkpoint',
              107: 'hurt-v', 133: 'special-ring'}
# the act 2 tail rows, in their frozen order: one drill group for every drill appearance (the three quake robotniks &
# the end boss never coexist), the flying capsule & its propellers, tails, the collapse's 20 solids (upper then lower),
# and 4 rising background floor boxes; the capsule's button & the falling columns draw on the boss fx sprite w/o rows
TAIL_LAYOUT = [
    ('drill-boss', 1), ('drill-ship', 1), ('drill-arm', 1), ('drill-tip', 1), ('drill-part', 2), ('drill-flame', 2),
    ('drill-debris', 3),
    ('egg-capsule', 1), ('capsule-propeller', 2),
    ('mgz-tails', 1),
    ('collapse-solid', 20),
    ('bg-floor', 4),
]
TAIL_KINDS = {kind for kind, _ in TAIL_LAYOUT}
# the rows that never draw beside the families' own: tails draws on its own story sprite, and the collapse solids &
# background floor are boxes
INVISIBLE_TAILS = ['mgz-tails', 'collapse-solid', 'bg-floor']
# a row kind's art: links & anchors draw their parent's, tunnelbot the miniboss body (it blinks through visible, not
# the miniboss flash, and the two never share a screen), the drill & capsule rows act 2's h2- art
DRAW_ALIAS = {
    'swing-anchor': 'swinging-platform', 'swing-link': 'swinging-platform', 'spike-anchor': 'spike-ball',
    'spike-link': 'spike-ball', 'spiker-launcher': 'spiker', 'mantis-claw': 'mantis', 'pulley-rope': 'pulley',
    'pulley-handle': 'pulley',
    'tunnelbot': 'mgz-miniboss',
    **{kind: 'h2-mgz-end-boss' for kind in ['drill-boss', 'drill-arm', 'drill-tip', 'drill-part', 'drill-flame',
                                            'drill-debris']},
    'drill-ship': 'h2-robotnik-ship',
    **{kind: 'h2-egg-capsule' for kind in ['egg-capsule', 'capsule-propeller']},
}
# act 2's background scalars: its mode (0, 8 rising floor, $C frozen, 16 the end boss's fly-by), the floor's offset,
# the boss fly-by x & the cloud drift stop
ACT2_BG_SCALARS = ['mgz2_bg_mode', 'mgz2_bg_offset', 'mgz2_bg_fly_x', 'mgz2_bg_drift_stop']


# frozen: 32 pieces after the spilled rings, one act 1 sheet for every flying fragment (wall & bridge pieces,
# miniboss & drill debris, spires), so a breakup never evicts a shot from the 16 projectile slots
def _pools(c=None):
    return [{'kind': 'mgz-piece', 'x': 0, 'y': 0, 'active': 0, 'visible': 1, 'frame': 0, 'width': 8, 'top': 8,
             'source': -4} for _ in range(32)]


# frozen: act 2's tail rows; they start inactive & hidden, the drill parts' parent is the drill body and the
# capsule's its body, and subtype numbers each repeated kind
def _tail_rows(c):
    rows, tail = c['rows'], []

    # the row number a kind's first tail row takes (findIndex's -1 where it is not yet laid)
    def row_of(kind):
        return len(rows) + 1 + next((i for i, row in enumerate(tail) if row['kind'] == kind), -1)

    for kind, count in TAIL_LAYOUT:
        for k in range(count):
            if kind.startswith('drill-') and kind != 'drill-boss':
                parent = row_of('drill-boss')
            elif kind.startswith('capsule-'):
                parent = row_of('egg-capsule')
            else:
                parent = 0
            tail.append({'kind': kind, 'x': 0, 'y': 0, 'origin_x': 0, 'origin_y': 0, 'subtype': k, 'flip': 1,
                         'flip_y': 1, 'active': 0, 'visible': 0, 'parent': parent, 'width': 16, 'top': 16,
                         'source': -5})
    return tail


# the rows the families read by number
def _setup(c):
    rows, has, act1_count = c['rows'], c['has'], c['act1Count']

    def numbers(test):
        return [i + 1 for i, row in enumerate(rows) if test(row)]

    # a kind's first row number, 0 where the build has none
    def one(kind):
        return next((i + 1 for i, row in enumerate(rows) if row['kind'] == kind), 0)

    def of(kind):
        return numbers(lambda row: row['kind'] == kind)

    miniboss_row = one('mgz-miniboss')
    if has(1) and len(of('mgz-miniboss')) != 1:
        raise ValueError('Marble Garden act 1 needs its one miniboss')
    drill_boss_row = one('drill-boss') if has(2) else 0
    return {
        'minibossRow': miniboss_row, 'tunnelbotRows': of('tunnelbot'),
        'hiddenMonitorRows': numbers(lambda row: row['kind'] == 'monitor' and row.get('range') == 1),
        'topRows': of('top'),
        'firstPiece': one('mgz-piece'), 'pieceCount': len(of('mgz-piece')),
        'firstTail': drill_boss_row, 'drillBossRow': drill_boss_row,
        'drill': {'ship': one('drill-ship'), 'arm': one('drill-arm'), 'tip': one('drill-tip'), 'parts': of('drill-part'),
                  'flames': of('drill-flame'), 'debris': of('drill-debris')},
        'capsule': {'body': one('egg-capsule'), 'propellers': of('capsule-propeller')},
        'tailsRow': one('mgz-tails'), 'collapseSolids': of('collapse-solid'), 'bgFloorRows': of('bg-floor'),
        # each pillar (a trigger platform w/ a high nibble) w/ its trigger item & act, for gates.py's pillars_away
        'pillarRows': [{'row': i + 1, 'range': row['range'], 'act': 1 if i < act1_count else 2}
                       for i, row in enumerate(rows) if row['kind'] == 'trigger-platform' and js_shr(row['subtype'], 4)],
    }


# effect states: 0 the default explosion shot, 1 the spiker's shot (hurts through the engine's state < 2), 2 the head
# trigger's arrow (hurts through damageKinds), 6 its sparkle, 10 & 11 act 1's end sign & its stub; 3-5 are the engine's
# * every state draws act 1 art, so a state keeps one sheet in both acts
def _state_kinds(has=None, acts=None):
    return {0: 'explosion', 1: 'spiker', 2: 'head-trigger', 6: 'head-trigger', 10: 'signpost', 11: 'signpost-stub'}


# the miniboss swaps to its boss-flash palette art, the end boss to its -flash frames; each flashes off its row's cooldown
def _flash_name(name, *, kind, flash, flash_of, **_):
    if kind == 'mgz-miniboss' and js_truthy(flash.get('mgz-miniboss')):
        found = flash_of.get(name)
        name = name if found is None else found
    if kind == 'h2-mgz-end-boss' and js_truthy(flash.get('h2-mgz-end-boss')):
        name += '-flash'
    return name


# Obj_MGZHeadTrigger's face & eyes & hit sparkle (loc_34432) carry the art_tile high bit, drawn over their high-plane
# pillars; at $280 & $200 they're behind sonic, which one front pass can't place, so they draw over him (as angel
# island's high pass does); its arrow (loc_3447C, drawing_mask low $300) stays in pass 0
def _front(row):
    return row['kind'] == 'head-trigger'


# the freed animals draw in pass 1, behind every object, & their score in pass 2, after the player group & high
# terrain (engine/objects/animals.py animal_pass), as do the head triggers (obj_front, _front) & their eyes & sparkle
# (effect state 6, kinds/gates.py); every other row draws in pass 0
def _draw_passes(c):
    eyes = c['rowIs']('projectile', index=V.obj_row) & get('state', V.obj_row).eq(6)
    front = get('front', V.obj_row) + eyes if c['live']('head-trigger') else get('front', V.obj_row)
    return {
        'condition': V.obj_draw_pass.eq(animal_pass() + front * 2),
        'before': [receive('mgz_objects_animal_rear', 'boss_bubble_rear_render', [
            V.obj_draw_pass.set(1), call('s3k_objects_draw'),
        ])],
        'after': [receive('mgz_objects_animal_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


# builds marble garden's objects on engine/objects/runtime.py: the descriptor joins the families (platforms, gates, carriers,
# badniks, boss, story, boss2) per field in that order & fills module slots from machinery, boss, story & boss2. decoded
# is each built act's decoded data by act key, read once per compose; pin is rows.pin.json (engine/objects/runtime.py read_row_pin)
def create_mgz_objects(*, view, acts, catalog, decoded, pin):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}

    # the families' c: engine/objects/runtime.py's w/ the zone's catalog & decoded acts
    def of_zone(c):
        return {**c, 'catalog': catalog, 'decoded': decoded}

    # the families' kinds over the engine's by id, their sets, hooks & fragments
    joined = join_families(FAMILIES, kinds=ENGINE_IDS, context=of_zone)
    kinds, union, concat = joined['kinds'], joined['union'], joined['concat']
    # every kind w/ machinery motion in one list, whose lookup skips the kind tests for every other near row (rings
    # included)
    motion = joined['motionGate']('mgz_motion_kinds')

    # * every placed id has a kind; a new id is an error, not an unsupported row
    def kind_of(o, act=None, state=None):
        # ? act 2's Obj_MGZEndBossKnux (id 162), knuckles' end boss, isn't modelled: it starts w/ the camera inside
        # word_6C688, the act's top east end, which no tape reaches
        if o['id'] == 162:
            return None
        if not js_truthy(kinds.get(o['id'])):
            raise ValueError('Marble Garden object id ' + js_string(o['id']) + ' has no kind')
        return kinds[o['id']]

    def retained(row, rows):
        return row['kind'] in TAIL_KINDS or joined['retained'](row, rows)

    # the zone's interface variables, then the families': world shake & act 2 background state, the chunk art redirect
    def declarations_after_springs(c):
        # MGZ2_ChunkEvent's per-chunk art redirect (world.py reads it, story.py writes it): identity over act 2's chunk
        # ids at load
        act2 = []
        if c['has'](2):
            chunk_count = max(decoded['act2']['collision']['layout']) + 1
            act2 = [
                *map(scalar, ACT2_BG_SCALARS),
                {'id': 'mgz2_chunk_art', 'kind': 'list', 'name': 'mgz2_chunk_art', 'initialItems': list(range(chunk_count))},
            ]
        return [
            # engine/world/shake.py's request scalars & offset
            *shake_scalars(),
            *act2,
            motion['declaration'](c),
            *concat('declarationsAfterSprings')(c),
        ]

    # the tail rows reload inactive; the families' resets follow
    def home_resets(c):
        first_tail = c['z']['firstTail']
        tail_reset = when(~(V.obj_i < first_tail), [put('active', 0)]) if first_tail else []
        return [tail_reset, *concat('homeResets')(c)]

    zone = {
        'kinds': kinds,
        'kindOf': kind_of,
        **joined['sets'],
        'invisible': ordered_unique([*union('invisible'), *INVISIBLE_TAILS]),
        # the animals a defeat frees (engine/objects/animals.py): MGZ's byte_2C7BA pair, type 5 w/ PLC_Animals_MGZ's Blue Flicky
        # at ArtTile_Animals1 & type 1 w/ its Chicken at ArtTile_Animals2
        'animals': [{'type': 5, 'art': 'animal-blue-flicky'}, {'type': 1, 'art': 'animal-chicken'}],
        'initRow': joined['initRow'], 'childRows': joined['childRows'],
        'pools': _pools,
        'tailRows': _tail_rows,
        # a row's reach widens by its travel; the swinging platform's & spike ball's children share their pivot's
        'reach': joined['reach'],
        'retained': retained,
        'setup': _setup,
        'draw': {
            'drawAlias': DRAW_ALIAS,
            'stateKinds': _state_kinds,
            'defaultShot': 'explosion',
            'flashName': _flash_name,
            'flashRows': lambda c: {'mgz-miniboss': c['z']['minibossRow'], 'h2-mgz-end-boss': c['z']['drillBossRow']},
            # the miniboss turns over without flipped frames: drill.py turns its draw half around while flip_y is -1
            'turned': turned,
            # the state kinds an act 2 build carries w/o act 1's rows
            'effectArt': ['head-trigger', 'signpost', 'signpost-stub'],
        },
        'declarationsAfterSprings': declarations_after_springs,
        'machinery': lambda c: create_mgz_machinery(of_zone(c)), 'boss': create_mgz_boss,
        'story': lambda c: create_mgz_story(of_zone(c)), 'boss2': lambda c: create_mgz_boss2(of_zone(c)),
        'machineryMotion': motion['machineryMotion'],
        'homeResets': home_resets,
        'zoneRows': lambda c: {'tailsRow': c['z']['tailsRow']},
        'drawPasses': _draw_passes,
        'front': _front,
        **joined['fragments'],
    }
    # the collapse columns have no rows: story_sprites.py's Boss FX sprite draws them, so the objects sprite skips them
    act2_assets = [a for a in catalog['act2']['objects'] if a.get('kind') != 'collapse-column']
    return create_objects(zone=zone, manifest=manifest, view=view, acts=acts, placements=placements,
                          assets=catalog['objects'], act2_assets=act2_assets, pin=pin, oneup=catalog['polish']['oneUp'])
