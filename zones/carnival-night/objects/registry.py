# zones/carnival-night/objects/registry.py
# carnival night's object descriptor: the engine kinds by id, the hidden monitors & the placements not yet ported

from engine.core.acts import act_names
from engine.objects.animals import animal_pass
from engine.core.blocks import V, call, receive, when
from engine.core.js_compat import js_string
from engine.objects.rows import get, put
from engine.objects.runtime import create_objects, join_families
from zones.carnival_night.bosses import miniboss as boss
from zones.carnival_night.events import triggers as events
from zones.carnival_night.events import act2_story
from zones.carnival_night.bosses import end_boss
from zones.carnival_night.objects.badniks import DRAW_ALIAS, STATE_KINDS, animals, family as badniks
from zones.carnival_night.objects.barriers import barriers, pools
from zones.carnival_night.objects.carriers import CANNON_PUFF, carriers
from zones.carnival_night.objects.bouncers import BUMPER_SCORE, bouncers
from zones.carnival_night.events.intro import intro_checkpoint, intro_poses
from zones.carnival_night.objects.machinery import create_cnz_machinery
from zones.carnival_night.manifest import manifest

# * every field joins the families in this order (engine/objects/runtime.py join_families): p2's, act 1's miniboss, act 2's
# story & end boss, act 1's events (bg-floor row, end sign); new families append (child rows join after their parent)
FAMILIES = [badniks, carriers, barriers, bouncers, boss.miniboss, act2_story.story, end_boss.end_boss, events.events,
            {'poses': intro_poses, 'afterContacts': intro_checkpoint}]

# the engine kinds by original id (sonic3k.asm's Object pointers - SK Set 1); Obj_HiddenMonitor (128) is a monitor row
# that waits hidden (range 1) for the end sign, which the act clears drop once the bosses are ported
ENGINE_IDS = {1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 40: 'invisible-block', 52: 'checkpoint',
              107: 'hurt-v', 128: 'monitor', 133: 'special-ring'}
# ? the zone's own objects, which later phases port, get no row yet: the bosses, the act 2 water objects & the
# knuckles cutscenes, each listed by the family that will port it. each is skipped by label so a new id still throws
NOT_PORTED = {**boss.NOT_PORTED, **act2_story.NOT_PORTED, **end_boss.NOT_PORTED}


# Obj_HiddenMonitor: a monitor row w/ range 1 starts & reloads inactive & unseen (neither a target nor a solid)
def _hidden_monitor():
    return get('kind').eq('monitor') & get('range').eq(1)


def _init_row(row, o, act=None, **_):
    if o['id'] == 128:
        row.update({'range': 1, 'active': 0, 'visible': 0})


# pass 1 draws freed animals (behind every object, engine/objects/animals.py animal_pass) & the cannon's launch puffs (under
# its $280 barrel), pass 2 their score & the cannon holding sonic w/ its lights (Obj_CNZCannon puts him at $380 under
# its $280 from the catch to 8 ticks after launch), the rest pass 0; no animal row is a cannon or puff, so terms add
# ? pass 2 also lands over the high terrain plane, which the $280 cannon sits under; none covers a cannon
# ? a puff's $280 is in front of sonic's $380 for the 8 ticks after the launch; pass 1 draws it behind him
def _cannon_pass():
    row = V.obj_row
    return (2 * ((V.cnz_cannon > 0) & (V.cnz_cannon.eq(row) | get('parent', row).eq(V.cnz_cannon)))
            + (get('kind', row).eq('projectile') & get('state', row).eq(CANNON_PUFF)))


def _draw_passes(c=None):
    return {
        'condition': V.obj_draw_pass.eq(animal_pass() + _cannon_pass()),
        'before': [receive('cnz_objects_animal_rear', 'boss_bubble_rear_render', [
            V.obj_draw_pass.set(1), call('s3k_objects_draw'),
        ])],
        'after': [receive('cnz_objects_front', 'boss_bubble_front_render', [
            V.obj_draw_pass.set(2), call('s3k_objects_draw'),
        ])],
    }


# decoded holds each built act's decoded data by act key ('act1', 'act2'), which index.py reads once per compose; pin
# is the zone's row pin (rows.pin.json, engine/objects/runtime.py read_row_pin)
def create_cnz_objects(*, view, acts, catalog, decoded, pin):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}
    # the families' c: engine/objects/runtime.py's w/ the zone's catalog & decoded acts
    def of_zone(c):
        return {**c, 'catalog': catalog, 'decoded': decoded}

    joined = join_families(FAMILIES, kinds=ENGINE_IDS, context=of_zone)
    kinds, concat = joined['kinds'], joined['concat']
    motion = joined['motionGate']('cnz_motion_kinds')

    # * every placed id has a kind or is a known unported object; a new id is an error
    def kind_of(o, act=None, state=None):
        if o['id'] in NOT_PORTED:
            if NOT_PORTED[o['id']] != o['label']:
                raise ValueError('Carnival Night object id ' + js_string(o['id']) + ' is not ' + NOT_PORTED[o['id']])
            return None
        if o['id'] not in kinds:
            raise ValueError('Carnival Night object id ' + js_string(o['id']) + ' has no kind')
        # Obj_Door's subtype bit 7 is loc_30FD2's horizontal door (engine/objects/kinds.py zone_kinds['door'])
        if o['id'] == 60 and o['subtype'] & 128:
            return 'door-horizontal'
        return kinds[o['id']]

    def init_row(row, o, act=None, **context):
        _init_row(row, o, act)
        joined['initRow'](row, o, act, **context)

    # the hidden monitors' resets, then the families'
    def home_resets(c):
        return [when(_hidden_monitor(), [put('active', 0), put('visible', 0)]), *concat('homeResets')(c)]

    zone = {
        'kinds': kinds,
        'kindOf': kind_of,
        **joined['sets'],
        # the animals a defeat frees (engine/objects/animals.py), kinds/badniks.py's byte_2C7BA pair
        'animals': animals,
        'initRow': init_row, 'childRows': joined['childRows'],
        'reach': joined['reach'],
        # the breakable walls' & cork floors' pieces (kinds/barriers.py)
        'pools': pools,
        # act 2's bubble slots, after its rings (kinds/act2_story.py)
        'tailRows': act2_story.bubble_rows,
        'retained': joined['retained'],
        'declarationsAfterSprings': lambda c: [motion['declaration'](c), *concat('declarationsAfterSprings')(c)],
        'machinery': lambda c: create_cnz_machinery(of_zone(c)),
        'machineryMotion': motion['machineryMotion'],
        'homeResets': home_resets,
        # effect states: the badniks' shots, 6 the cannon's puff, 9 the bumper's score, 10 & 11 act 1's end sign & stub,
        # then act 2's balloon bubbles (by their h2- art, since no act 2 row draws the bubbler); palette sets: act 2's
        # lights (events/story.py); the miniboss's top draws & flashes w/ its body (bosses/miniboss.py flash_name)
        'draw': {
            'drawAlias': {**DRAW_ALIAS, **boss.DRAW_ALIAS},
            'stateKinds': lambda has=None, acts=None: {
                **STATE_KINDS, CANNON_PUFF: 'explosion', BUMPER_SCORE: 'bumper-score',
                **({10: 'signpost', 11: 'signpost-stub'} if has(1) else {}),
                **({state: 'h2-bubbler' for state in act2_story.BUBBLE_STATES.values()} if has(2) else {}),
            },
            'defaultShot': 'explosion',
            'paletteSets': ['bright', 'dark'],
            'flashName': boss.flash_name, 'flashRows': boss.flash_rows,
        },
        'drawPasses': _draw_passes,
        **joined['fragments'],
    }
    return create_objects(zone=zone, manifest=manifest, view=view, acts=acts, placements=placements,
                          assets=catalog['objects'], act2_assets=catalog['act2']['objects'], pin=pin,
                          oneup=catalog['polish']['oneUp'])
