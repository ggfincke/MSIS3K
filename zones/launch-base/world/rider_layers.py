# zones/launch-base/world/rider_layers.py
# place the machinery and both cup riders in the source sprite priority order

from engine.core.blocks import L, V, call, list_, receive, replace
from engine.player.characters import P1, P2, characters_live
from engine.objects.rows import all_, get
from zones.launch_base.events import tower_cutscene

# render order is rear, far deck and ordinary objects, pole and far arm, hub and near arm, players, foreground
REAR, ORDINARY, POLE, HUB, FRONT = 1, 0, 3, 4, 2
LAYERS = {
    'tube-interior': REAR, 'tube-elevator': FRONT, 'cup-elevator': FRONT,
    'cup-pole': POLE, 'cup-arm': POLE, 'cup-base': HUB,
    'ride-grapple': FRONT, 'lowering-grip': FRONT, 'grapple-link': FRONT, 'grapple-handle': FRONT,
    'gate-laser-front': FRONT, 'cork-floor-piece': FRONT, 'breakable-wall-piece': FRONT,
}


def declaration(c):
    layers = [FRONT if tower_cutscene.front(row) else LAYERS.get(row['kind'], ORDINARY) for row in c['rows']]
    return list_('lbz_object_layer', layers)


def cup_layers(row, angle, far):
    # the arm is the cup's first child; the base stays at $100 throughout its travel
    return [replace('lbz_object_layer', row, FRONT * (1 - far)),
            replace('lbz_object_layer', row + 1, POLE + (angle > 127))]


def _back(rec):
    row = rec.lbz_elevator_rider
    angle = L.lbz_elevator_angle[get('range', row)]
    return all_(row > 0, get('kind', row).eq('cup-elevator'), (angle + 32) % 256 < 192,
                rec.s3k_dead.eq(0), ~rec.hurt_active)


def player_order(view):
    lead = _back(P1)
    if characters_live(view):
        return {'sidekick_render': V.s3k_sidekick.eq(1) & _back(P2), 'sonic_render': lead, 'char_render': lead}
    return {'sonic_render': lead}


def draw_passes(existing):
    layer = L.lbz_object_layer[V.obj_row]
    # ordinary rows keep the animal, girder and projectile rules owned by the object dispatcher
    selected = (layer.eq(ORDINARY) & existing['condition']) | ((layer > ORDINARY) & V.obj_draw_pass.eq(layer))
    hardware = receive('lbz_draw_lift_hardware', 'zone_front_render', [
        V.obj_draw_pass.set(POLE), call('s3k_objects_draw'), V.obj_draw_pass.set(HUB), call('s3k_objects_draw'),
    ])
    return {**existing, 'condition': selected, 'after': [hardware, *existing['after']]}
