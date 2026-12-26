# zones/hydrocity/objects/registry.py
# hydrocity's object descriptor: its kinds, machinery, set pieces & bosses on the engine object runtime

from engine.core.tables import read_frames, read_table
from engine.player import knuckles as knux
from engine.core.acts import act_names, for_act
from engine.objects.animals import animal_pass
from engine.core.animate import animate_multi_delay, flicker
from engine.core.blocks import (L, V, add, broadcast, call, floor, held, list_, math, not_, procedure, receive, repeat,
                           scalar, when)
from engine.player.assist import CARRY
from engine.player.characters import CHAR, P2, characters_live
from engine.objects.bubbler import bubble_spawn, bubble_tick
from engine.core.js_compat import node_resolve, ordered_unique
from engine.objects.cutscene_knuckles import knuckles_script, knuckles_state
from engine.objects.kinds import oscillator, zone_kinds
from engine.objects.rows import abs_, all_, any_, by_act, get, near, on_screen, put
from engine.objects.runtime import clamp, create_objects, define_block, hold_pose, number_param, row_damage, row_step
from engine.objects.terrain import FLOOR, object_tile_point
from engine.world.shake import shake_scalars, shake_tables, shake_tick
from zones.hydrocity.bosses.big_shaker import create_hydro_boss, rocket_fires
from zones.hydrocity.bosses.screw_mobile import create_hydro_boss2
from zones.hydrocity.game import SIGN, knuckles_bridge, knuckles_button_reset, knuckles_hcz2
from zones.hydrocity.objects.machinery import create_hydro_ducts
from zones.hydrocity.manifest import manifest

# placement ids are sonic3k.asm's (Object pointers - SK Set 1)
KINDS = {
    1: 'monitor', 2: 'path', 7: 'spring', 8: 'spikes', 13: 'breakable-wall', 15: 'bridge', 38: 'autospin',
    40: 'invisible-block', 47: 'still-sprite', 51: 'button', 52: 'checkpoint', 54: 'bar', 55: 'water-rush', 56: 'fan',
    57: 'large-fan', 58: 'handwheel', 59: 'water-wall', 60: 'door', 62: 'conveyor', 63: 'conveyor-spike', 64: 'block',
    81: 'platform', 84: 'bubbler', 103: 'snake-block', 104: 'spinning-column', 105: 'twisting-loop', 106: 'hurt',
    107: 'hurt-v', 108: 'tension-bridge', 109: 'waterfall-splash', 110: 'water-drop', 128: 'monitor', 130: 'knuckles',
    133: 'special-ring', 147: 'jawz', 148: 'blastoid', 149: 'buggernaut', 150: 'turbo-spiker', 151: 'mega-chopper',
    152: 'pointdexter', 153: 'big-shaker', 154: 'screw-mobile',
}
HANDWHEEL_IDLE_FRAME = 6
CONVEYOR_BOUNDS = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'CONVEYOR_BOUNDS', list, 16)
ENEMIES = ['blastoid', 'buggernaut', 'turbo-spiker', 'mega-chopper', 'pointdexter', 'jawz']
# word_1FC32 when sonic is right of the wall, else word_1FC52; s3 y-down velocities flipped to y-up
WALL_PIECE_VELOCITIES = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'WALL_PIECE_VELOCITIES', list, 16)
# BridgeBendData & byte_38428 for an eight-log bridge: log j's full sag while sonic stands on log i, at index i*8+j
BRIDGE_DEPTH = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'BRIDGE_DEPTH', list, 8)
BRIDGE_BEND = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'BRIDGE_BEND', list, 8)


def _bridge_sag(k):
    i, j = k >> 3, k & 7
    bend = BRIDGE_BEND[i][j] if j <= i else BRIDGE_BEND[7 - i][7 - j]
    return (bend + 1) * BRIDGE_DEPTH[i] / 256


BRIDGE_SAG = [_bridge_sag(k) for k in range(64)]
# word_302BE: 24 px circle offsets, x at k & y-down at k+16 for k = angle/2
SPIKE_PATH = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'SPIKE_PATH', list, 80)


# horizontal launches turn sonic toward their new velocity; preserved & vertical ones keep his facing
def _launch(x, y, preserve=0):
    turns = ~V.vx.eq(0) if preserve == 0 else not_(preserve) & ~V.vx.eq(0)
    return [V.launch_preserve_vx.set(preserve), V.launch_vx.set(x), V.launch_vy.set(y), call('physics_launch'),
            when(turns, [V.facing.set(1 - 2 * (V.vx < 0))])]


def _spike_path(k):
    return L.hcz_conveyor_spike_path[k + 1]


# a hand launcher's s3 $30 offset, i.e. how far it sits below its placement
def _hand_offset(row=None):
    row = V.obj_i if row is None else row
    return get('origin_y', row) - get('y', row)


# a fan subtype's bit (16 always-on, 32 trigger), as 0 or 1
def _subtype_bit(n):
    return floor(get('subtype') / n) % 2


# a periodic fan: neither the crate (bit 7), the trigger (bit 5) nor always-on (bit 4) subtype bit
def _fan_periodic():
    return (get('subtype') < 128) & (_subtype_bit(32).eq(0) & _subtype_bit(16).eq(0))


# a periodic fan runs while its $32 bit (state) is clear; machineryMotion counts its $30 (timer)
def _fan_running():
    crate = (get('subtype') > 127) & get('state').eq(0)
    triggered = _subtype_bit(32).eq(1) & V.obj_trigger_bits
    timed = _subtype_bit(32).eq(0) & ((_subtype_bit(16) > 0) | get('state').eq(0))
    return crate | ((get('subtype') < 128) & (triggered | timed))


# byte_87A10 under Animate_RawMultiDelay, whose first call steps past the opening pair: a volley's frame by tick, its
# frame 1 spans and the ticks that step to frame 1, each of which fires
BLASTOID_VOLLEY = animate_multi_delay(
    [*read_frames('zones/hydrocity/assets/tables/objects-registry.json', 'BLASTOID_VOLLEY_FRAMES', 14), 0xf4], 0)


def _frame1_spans(frames):
    spans = []
    for t, frame in enumerate(frames):
        if frame == 1 and (t == 0 or frames[t - 1] != 1):
            # js's indexOf: -1 where no frame 0 follows
            rest = frames[t:]
            gap = rest.index(0) if 0 in rest else -1
            spans.append([t, t + gap - 1])
    return spans


BLASTOID_SPANS = _frame1_spans(BLASTOID_VOLLEY['frames'])
# the Oscillating_table entries the floating platforms read (engine/objects/kinds.py oscillator), at the stage clock
OSCILLATORS = {'hcz_osc_0a': oscillator(2, 0x20), 'hcz_osc_1e': oscillator(4, 0x40)}


def _osc(id):
    return L[id][V.stage_ticks % len(OSCILLATORS[id]) + 1]


# a row's travel beyond its box, which widens its window reach
TRAVEL = {'platform': 128, 'spinning-column': 128, 'snake-block': 128, 'fan': 96, 'tension-bridge': 64}


# the rail's [origin_x, origin_x+width) bounds test sonic's centre with no body margin
def _on_conveyor():
    return ~(V.player_x < get('origin_x')) & (V.player_x < get('origin_x') + get('width'))


# a grab re-arms air actions & the shield move, as the old launch-based release did
def _conveyor_capture():
    return [
        call('s3k_cancel_air_moves'), V.player_y.set(get('y') - 20), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
        V.grounded.set(0), V.rolling.set(0), V.air_action_used.set(0), V.s3k_shield_used.set(0),
        V.obj_conveyor.set(V.obj_i), V.obj_controlled.set(1), V.obj_conveyor_ticks.change(1),
    ]


# the hand launcher's throw assist: our 0.32 slope gravity (s3 uses 0.125) stops a hands-free climb, so after a throw an
# idle arrow reads as the throw direction until a landing, capture, hit, launch or reset; any arrow overrides it
ASSIST_END = [V.s3k_hand_assist_ticks.set(0)]
# the bar & hand holds: a hit drops both, a kill these & the geyser's
HOLDS_END = [V.obj_bar.set(0), V.obj_grab.set(0)]
# hydrocity's fields of its physics descriptor (engine/player/collision.py create_player_physics; index.py adds the substep hook
# & the water run): the throw assist, the holds' releases and act 2's slide flag, which physics.py's slide sets (an act 2
# water slide keeps s3's infinite inertia, so no friction applies)
HYDRO_PLAYER = {
    'state': {'s3k_hand_assist_ticks': 0, 's3k_hand_assist_dir': 1, 's3k_slide_active': 0},
    'sampleInput': [when(V.s3k_hand_assist_ticks > 0, [
        V.s3k_hand_assist_ticks.change(-1), when(V.input_axis.eq(0), [
            V.input_axis.set(V.s3k_hand_assist_dir), when(~V.homing_active, [V.facing.set(V.s3k_hand_assist_dir)]),
        ]),
    ])],
    'groundFriction': [when(V.s3k_slide_active, [V.s3k_ground_friction.set(0)])],
    # the assist ends once sonic has been airborne & lands, e.g. on the ledge it was thrown at
    'releases': {
        'kill': [*HOLDS_END, V.obj_geyser.set(0)], 'hurt': [*HOLDS_END, *ASSIST_END], 'launch': ASSIST_END,
        'spring': ASSIST_END, 'landing': ASSIST_END, 'reset': [*ASSIST_END, V.s3k_slide_active.set(0)],
    },
}
# the object scalars only hydrocity's objects write, in their declaration order: the hand launcher's grab & throws, mega
# chopper's shakes, the fans' & belts' tick counts, the geysers, the bars, the spinning column holding sonic, the
# knuckles cutscene's bridge trigger (obj_trigger_bridge drops the $88 bridge) and the belt & fan holds
OWN_SCALARS = ['obj_grab', 'obj_shakes', 'obj_fan_ticks', 'obj_conveyor_ticks', 'obj_hand_launches', 'obj_geyser',
               'obj_geyser_lifts', 'obj_bar', 'obj_bar_facing', 'obj_bar_y', 'obj_column', 'obj_trigger_bridge',
               'obj_conveyor', 'obj_fan', 'obj_fan_family', 'obj_fan_family_previous', 'obj_fan_previous']


# ---- the placement hooks ----

# act 2's horizontal hurt blocks keep the source's solid faces; act 1's two keep their accepted touch box, and each belt
# rail (subtype & height) keeps one row
def _kind_of(o, act, state):
    # act 2's second Obj_HCZEndBoss sits in knuckles' arena (word_6AEA6); sonic's word_6AE96 range never has it
    # loaded, so it never starts
    if act == 2 and o['id'] == 154 and o['x'] >= 0x44e0:
        return None
    kind = 'hurt-h' if act == 2 and o['id'] == 106 else KINDS.get(o['id'], 'unsupported')
    if kind == 'conveyor':
        rail = (o.get('subtype'), o['y'])
        seen = state.setdefault('seen', set())
        if rail in seen:
            return None
        seen.add(rail)
    return kind


# Obj_HCZEndBoss: rows draw in order, so the parts behind the body (eggman's ship, head & flame at priority $280, the
# charges, part and propeller at $200) precede it and the ones in front ($100 explosion pieces, $80 column, platform &
# splashes) follow; boss2.py places & resets them all
def _screw_mobile_rows(row, rows):
    def child(kind, extra):
        return {**row, 'enemy': 0, 'visible': 0, 'width': 16, 'top': 16, **extra, 'kind': kind}

    rows.extend([child('boss2-ship', {'frame': 5}), child('boss2-head', {'frame': 0}),
                 child('boss2-flame', {'frame': 6})])
    slots_x, slots_y = (
        read_table('zones/hydrocity/assets/tables/objects-registry.json', 'CHARGE_SLOT_X', list, 3),
        read_table('zones/hydrocity/assets/tables/objects-registry.json', 'CHARGE_SLOT_Y', list, 3),
    )
    for j in range(5):
        rows.append(child('boss2-charge', {
            'frame': 6, 'active': 1 if j < 3 else 0, 'subtype': j * 2 if j < 3 else 0,
            'origin_x': slots_x[j] if j < 3 else 0, 'origin_y': slots_y[j] if j < 3 else 0,
        }))
    rows.extend([child('boss2-part', {'frame': 1}), child('boss2-propeller', {'frame': 2})])
    row.update({'enemy': 1, 'width': 16, 'top': 16, 'visible': 0})


# byte_1CFEA: an act 2 block is (n+1)*32 by 32; act 1's single block keeps its accepted 16 px box
def _init_block(row, o, act):
    if act == 2:
        row.update({'frame': o['subtype'] & 3, 'width': 16 * ((o['subtype'] & 3) + 1), 'top': 16})


# Obj_BreakableWall: subtype 2 is the wider knuckles-only wall
def _init_breakable_wall(row, o, act):
    zone_kinds['breakable-wall']['init'](row, o, {'width': lambda frame: 24 if frame == 2 else 16, 'top': 32})


# the door's shared kind init places it
def _init_door(row, o, act):
    zone_kinds['door']['init'](row, o)


# Obj_HCZSnakeBlocks starts on the square side its flips select
def _init_snake_block(row, o, act):
    row.update({'frame': 1, 'width': 16, 'top': 16,
                'state': (1 if o.get('flipX') else 0) + (2 if o.get('flipY') else 0)})


# CutsceneKnux_HCZ2 (loc_6215E) moves knuckles $9E right of his placement once its button child exists
def _init_knuckles(row, o, act):
    row['x'] += 0x9e
    row['origin_x'] += 0x9e


# hydrocity's tension bridges all have eight logs (any other count raises) & a 64 px box w/ an 8 px top
def _init_tension_bridge(row, o, act):
    if (o['subtype'] & 127) != 8:
        raise ValueError('Hydrocity tension bridges are expected to have eight logs')
    row.update({'width': 64, 'top': 8})


# a moving platform's shared init w/ its 8 px standing top
def _init_platform(row, o, act):
    zone_kinds['platform']['init'](row, o, {'top': 8})


# a hang bar's subtype bits 4-5 pick its length frame & grow its box 16 px a step
def _init_bar(row, o, act):
    row.update({'width': 4, 'top': 32 + ((o['subtype'] >> 4) & 3) * 16, 'frame': (o['subtype'] >> 4) & 3})


# a fan's pull reaches 128 px plus 16 per subtype step
def _init_fan(row, o, act):
    row['range'] = 128 + 16 * (o['subtype'] & 15)
    row['contactHeight'] = row['range']


# the handwheel sits 80 px above its placement on frame 6, 32 px wide w/ a 17 px top
def _init_handwheel(row, o, act):
    row['frame'] = HANDWHEEL_IDLE_FRAME
    row['y'] -= 80
    row.update({'top': 17, 'width': 32})


# a water wall's nonzero subtype picks its second frame
def _init_water_wall(row, o, act):
    row['frame'] = 1 if o['subtype'] else 0


# only act 1 has belts; Obj_HCZConveyorBelt widens the right-moving upper rail 8 px left and the left-moving lower
# rail 8 px right
def _init_conveyor(row, o, act):
    left, right = CONVEYOR_BOUNDS[o['subtype'] & 15]
    row['origin_x'] = left - 8 if row['flip'] == 1 else left
    row['width'] = right + (0 if row['flip'] == 1 else 8) - row['origin_x']
    row['x'] = (left + right) / 2


# each spike loops its subtype's belt span; range holds its s3 first-frame phase, unflipped on top & flipped below
def _init_conveyor_spike(row, o, act):
    left, right = CONVEYOR_BOUNDS[o['subtype'] & 15]
    if (o['x'] - left) % 2 or (right - o['x']) % 2:
        raise ValueError('Hydrocity conveyor spike cannot meet its belt ends in two-pixel steps')
    row['origin_x'] = left
    row['width'] = right - left
    row['y'] = row['origin_y'] + 24 * row['flip']
    row['range'] = (o['x'] - left) / 2 if row['flip'] == 1 else (right - left) / 2 + 32 + (right - o['x']) / 2


# pointdexter swims left at a quarter px a tick; its subtype sets the turn timer & patrol range
def _init_pointdexter(row, o, act):
    row.update({'vx': -0.25, 'timer': o['subtype'] * 4, 'range': o['subtype'] * 8})


# loc_87BEC: $2E = subtype*2, $3C = subtype*4; a y-flipped spiker (routine $A) keeps 3 as its home state, which
# enemyMotion reads once it comes on screen (homeResets parks every spiker at 0 to wait for that)
def _init_turbo_spiker(row, o, act):
    row.update({'vx': -0.5, 'timer': o['subtype'] * 2, 'range': o['subtype'] * 4,
                'state': 3 if o.get('flipY') else 0})


# the bridge's art sets its half width & pivot height, falling back to 128 px wide & 16 px up
def _init_bridge(row, o, assets):
    row['frame'] = ((o['subtype'] >> 4) & 3) * 3
    art = next((a for a in assets if a.get('kind') == 'bridge' and a.get('frame') == row['frame']
                and not a.get('wet')), None)
    row['width'] = (art['width'] if art is not None and art.get('width') is not None else 128) / 2
    pivot = art.get('pivot') if art is not None else None
    row['top'] = pivot['y'] if pivot is not None and pivot.get('y') is not None else 16


# Obj_CollapsingBridge: a bit 7 bridge (loc_20AF6) reads Level_trigger_array at its subtype's low nybble, which the
# blastoid of that subtype sets when it is destroyed (sub_879A8): each such bridge's row w/ its blastoid's, the nearest
def _trigger_bridges(rows):
    links = []
    for n, row in enumerate(rows, 1):
        if row['kind'] == 'bridge' and row.get('subtype', 0) >= 0x80:
            blastoids = [m for m, other in enumerate(rows, 1)
                         if other['kind'] == 'blastoid' and other.get('subtype') == row['subtype'] & 15]
            if not blastoids:
                raise ValueError(f"Hydrocity trigger bridge row {n} has no blastoid of subtype {row['subtype'] & 15}")
            links.append((n, min(blastoids, key=lambda m: abs(m - n))))
    return links


# the kinds whose init row is a fixed set of fields; Obj_HCZWaterRush idles on mapping frame 2 until trigger zero
_INIT_FIELDS = {
    'button': {'width': 16, 'top': 2}, 'spinning-column': {'width': 16, 'top': 32}, 'bubbler': {'frame': 19},
    'water-rush': {'frame': 2}, 'big-shaker': {'enemy': 1, 'width': 24, 'top': 24, 'visible': 0},
    'blastoid': {'timer': 128},
}
# the kinds whose init row reads their placement; each takes (row, o, act)
_INIT_HANDLERS = {
    'block': _init_block, 'breakable-wall': _init_breakable_wall, 'door': _init_door,
    'snake-block': _init_snake_block, 'knuckles': _init_knuckles, 'tension-bridge': _init_tension_bridge,
    'platform': _init_platform, 'bar': _init_bar, 'fan': _init_fan, 'handwheel': _init_handwheel,
    'water-wall': _init_water_wall, 'conveyor': _init_conveyor, 'conveyor-spike': _init_conveyor_spike,
    'pointdexter': _init_pointdexter, 'turbo-spiker': _init_turbo_spiker,
}


def _init_row(row, o, act, *, rows, assets):
    kind = row['kind']
    if kind in _INIT_FIELDS:
        row.update(_INIT_FIELDS[kind])
    if kind in _INIT_HANDLERS:
        _INIT_HANDLERS[kind](row, o, act)
    if kind == 'bridge':
        _init_bridge(row, o, assets)
    if kind == 'screw-mobile':
        _screw_mobile_rows(row, rows)
    # ChildObjDat_87EE6: the shell (loc_87D4C, mapping frame 3) is the row before its spiker, whose body draws over its
    # foot; the spiker places it (_turbo_spiker_motion)
    if kind == 'turbo-spiker':
        rows.append({**row, 'kind': 'spiker-shell', 'enemy': 0, 'frame': 3, 'state': 0})


def _child_rows(row, o, act, *, rows):
    kind = row['kind']
    if kind == 'screw-mobile':
        def child(kind, extra):
            return {**row, 'enemy': 0, 'active': 0, 'visible': 0, 'width': 16, 'top': 16, **extra, 'kind': kind}

        rows.extend(child('boss2-column', {'frame': 8, 'subtype': k}) for k in range(5))
        # loc_49078's SolidObjectTop is $1F wide (16 + this engine's 8 px landing margin + 7) & $C tall
        rows.extend([
            child('boss2-whirl', {'frame': 13}), child('boss2-platform', {'frame': 0x17, 'width': 23, 'top': 12}),
            child('boss2-ripple', {'frame': 0x1a}), child('boss2-ripple', {'frame': 0x1a}),
            child('boss2-splash', {'frame': 0x18}), child('boss2-anchor', {}),
        ])
        # loc_6B0E8 places sonic's Obj_EggCapsule once the boss is beaten, right of the arena the
        # camera holds until then (SolidObjectFull $2B, 32 + sonic's $B, by $18); loc_54672's button sits $28 above it
        # and loc_5472C's five pieces wait for it to open
        x, y = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'CAPSULE_AT', tuple, 2)
        capsule = {**row, 'kind': 'egg-capsule', 'x': x, 'y': y, 'origin_x': x, 'origin_y': y,
                   'subtype': 0, 'flip': 1, 'flip_y': 1, 'enemy': 0, 'visible': 1, 'frame': 0, 'width': 32, 'top': 24}
        rows.extend([capsule, {**capsule, 'kind': 'capsule-button', 'frame': 5, 'y': capsule['y'] + 40,
                               'origin_y': capsule['origin_y'] + 40, 'width': 16, 'top': 8}])
        rows.extend({**capsule, 'kind': 'capsule-piece', 'frame': frame, 'active': 0, 'visible': 0, 'width': 8, 'top': 8}
                    for frame in read_table('zones/hydrocity/assets/tables/objects-registry.json', 'CAPSULE_PIECE_FRAMES', list, 5))
        # the exit after the results (loc_495C6): the cutscene geyser ($20 by $60) and sub_49AF4's eight debris pieces
        # ($18 square), mapping frames 7 down to 0 in byte_2EC7A's order, wait unused until boss2.py spawns them
        rows.append({**capsule, 'kind': 'end-geyser', 'frame': 1, 'flip': 1, 'active': 0, 'visible': 0, 'width': 32,
                     'top': 96})
        rows.extend({**capsule, 'kind': 'end-debris', 'frame': 7 - j, 'flip': 1, 'active': 0, 'visible': 0, 'width': 12,
                     'top': 12} for j in range(8))
    # ChildObjDat_665A2: knuckles' Obj_CutsceneButton (subtype 2) at his placement x, $C below it; the button draws 4 px
    # lower still and is never solid
    if kind == 'knuckles':
        rows.append({**row, 'kind': 'cutscene-button', 'x': o['x'], 'origin_x': o['x'], 'y': -(o['y'] + 12) - 4,
                     'origin_y': -(o['y'] + 12), 'subtype': 2, 'visible': 1})
    if kind == 'big-shaker':
        parent = len(rows)
        for j in range(4):
            rows.append({**row, 'kind': 'boss-rocket', 'parent': parent, 'enemy': 0, 'frame': 1, 'subtype': j,
                         'width': 16, 'top': 16, 'flip': 1 if j < 2 else -1})
            rows.append({**row, 'kind': 'boss-flame', 'parent': len(rows), 'enemy': 0, 'frame': 14, 'width': 16,
                         'top': 16})
        rows.append({**row, 'kind': 'boss-engine', 'parent': parent, 'enemy': 0, 'frame': 21, 'width': 16, 'top': 24})
        rows.append({**row, 'kind': 'boss-propeller', 'parent': parent, 'enemy': 0, 'frame': 22, 'y': row['y'] - 328,
                     'width': 16, 'top': 40})
        rows.extend({**row, 'kind': 'boss-debris', 'parent': parent, 'enemy': 0, 'frame': 27 + j, 'subtype': j,
                     'active': 0, 'width': 16, 'top': 16} for j in range(9))
    if kind == 'fan' and o['subtype'] >= 128:
        rows.append({**row, 'kind': 'fan-base', 'parent': len(rows), 'frame': 0, 'y': row['y'] - 28,
                     'origin_y': row['origin_y'] - 28, 'top': 16, 'width': 16})
    # the loc_2E5C8 child is a 16 by 32 half-size solid block $30 px left, drawn as Map_HCZWaterRushBlock frame 1
    if kind == 'water-rush':
        rows.append({**row, 'kind': 'rush-block', 'parent': len(rows), 'frame': 1, 'x': row['x'] - 48,
                     'origin_x': row['origin_x'] - 48, 'width': 16, 'top': 32})
    # the loc_2F96C disc rides the buried hand and only draws once the hand is up
    if kind == 'handwheel':
        rows.append({**row, 'kind': 'handwheel-base', 'parent': len(rows), 'enemy': 0, 'frame': 0, 'visible': 0})
    if kind == 'buggernaut':
        rows.append({**row, 'kind': 'buggernaut-baby', 'x': o['x'] + 32, 'origin_x': o['x'] + 32, 'parent': len(rows),
                     'enemy': 0, 'frame': 3})
    # the bridge's eight 16 px logs sag with it and fall on their own byte_38076 delays when it collapses
    if kind == 'tension-bridge':
        parent = len(rows)
        rows.extend({**row, 'kind': 'tension-log', 'parent': parent, 'subtype': j, 'range': delay,
                     'x': o['x'] - 64 + 16 * j, 'origin_x': o['x'] - 64 + 16 * j, 'width': 8, 'top': 8, 'visible': 1}
                    for j, delay in enumerate(read_table('zones/hydrocity/assets/tables/objects-registry.json', 'TENSION_BRIDGE_DELAYS', list, 8)))


# js's findIndex(...) + 1: a row's 1-based number, 0 where none matches
def _row_number(rows, test):
    return next((i + 1 for i, row in enumerate(rows) if test(row)), 0)


def _kind_row(rows, kind):
    return _row_number(rows, lambda row: row['kind'] == kind)


# the original propeller creates one thirty-bubble batch without borrowing projectile slots
def _pools(c):
    boss_propeller = _kind_row(c['rows'], 'boss-propeller')
    return [{'kind': 'boss-bubble', 'x': 0, 'y': 0, 'active': 0, 'visible': 0, 'parent': boss_propeller, 'frame': 22,
             'width': 8, 'top': 8, 'source': -4} for _ in range(30)]


# HCZ2_WallMove's background wall is a 512 px square of bg chunks, solid on every edge, and its bg x is camera
# x - $200 + offset, so it spans world x [1024-offset, 1536-offset) by native y [1536, 2048); offset runs 0 to -$600
# * one synthetic act 2 row carries that box as a solid while Background_collision_flag would be set
def _tail_rows(c):
    return [{'kind': 'wall-chase', 'x': 1280, 'y': -1792, 'origin_x': 1280, 'origin_y': -1792, 'subtype': 0, 'flip': 1,
             'flip_y': 1, 'active': 0, 'visible': 0, 'width': 256, 'top': 256, 'source': -5}]


def _reach(row):
    kind = row['kind']
    # a belt's x is its centre and its width the span plus 8; a spike loops its belt's span w/ a 24 px circle at each
    # end
    if kind == 'conveyor':
        return [row['home_x'] - row['width'] / 2 - 4, row['home_x'] + row['width'] / 2 + 4]
    if kind == 'conveyor-spike':
        return [row['origin_x'] - 24, row['origin_x'] + row['width'] + 24]
    if kind in TRAVEL:
        extra = TRAVEL[kind]
    elif kind == 'water-wall' and not row.get('subtype'):
        extra = 256
    elif kind in ('path', 'pointdexter', 'turbo-spiker', 'spiker-shell'):
        extra = row['range']
    else:
        extra = 0
    return [row['home_x'] - row['width'] - extra, row['home_x'] + row['width'] + extra]


# bosses & their parts, the capsule, the exit's geyser & debris, the knuckles cutscene & its button, the wall, large fans,
# buttons, and the $88
# bridge the cutscene drops w/ its logs keep their rows
RETAINED = ['big-shaker', 'screw-mobile', 'egg-capsule', 'capsule-button', 'capsule-piece', 'end-geyser', 'end-debris',
            'knuckles', 'cutscene-button', 'wall-chase', 'large-fan', 'button']


def _retained(row, rows):
    kind = row['kind']
    return (kind in RETAINED or kind.startswith('boss')
            or (kind == 'tension-bridge' and row.get('subtype') == 0x88)
            or (kind == 'tension-log' and rows[row['parent'] - 1].get('subtype') == 0x88))


# the rows the bosses, the cutscene, the fans & the wall read by number, and the modules built over them
def _setup(c):
    rows, has, acts = c['rows'], c['has'], c['acts']
    boss_row = _kind_row(rows, 'big-shaker')
    boss2_row, boss2_whirl = _kind_row(rows, 'screw-mobile'), _kind_row(rows, 'boss2-whirl')
    # CutsceneKnux_HCZ2's actor & the Obj_CutsceneButton it lands on
    knux_row, button_row = _kind_row(rows, 'knuckles'), _kind_row(rows, 'cutscene-button')
    if has(2) and (not knux_row or not button_row):
        raise ValueError('Hydrocity act 2 cutscene knuckles or button is missing')
    boss_children = [i + 1 for i, row in enumerate(rows)
                     if row['kind'].startswith('boss-') and row['kind'] != 'boss-bubble']
    boss_propeller, first_boss_bubble = _kind_row(rows, 'boss-propeller'), _kind_row(rows, 'boss-bubble')
    wall_row = _kind_row(rows, 'wall-chase')
    # the source switched fans read trigger zero, which the button beside them holds
    fan_button = _row_number(rows[:c['act1Count']], lambda row: row['kind'] == 'button' and row['origin_x'] == 13424) \
        if has(1) else 0
    if has(1) and not fan_button:
        raise ValueError('Original Hydrocity fan button is missing')
    ducts = create_hydro_ducts(rows, c['rowRanges'], acts, site=c['site'], chars=characters_live(c['view']))
    boss = create_hydro_boss(rows=rows, boss={'body': boss_row, 'children': boss_children, 'propeller': boss_propeller,
                                              'first_bubble': first_boss_bubble},
                             view=c['view'], acts=acts, attacking=c['attacking'])
    boss2 = create_hydro_boss2(rows=rows, view=c['view'], attacking=c['attacking'], acts=acts) if has(2) else None
    return {'bossRow': boss_row, 'boss2Row': boss2_row, 'boss2Whirl': boss2_whirl, 'knuxRow': knux_row,
            'buttonRow': button_row, 'bossChildren': boss_children, 'bossPropeller': boss_propeller,
            'firstBossBubble': first_boss_bubble, 'wallRow': wall_row, 'fanButton': fan_button, 'ducts': ducts,
            'boss': boss, 'boss2': boss2}


# * the flag fills exactly these hydrocity columns, so a change to the rows that moves one shows here
def _check_fill(copies, zeros):
    def same_names(found, expected):
        return len(found) == len(expected) and all(name in found for name in expected)

    if (not same_names(copies, ['x', 'y', 'flip', 'state', 'frame'])
            or not same_names(zeros, ['cooldown', 'vy', 'dx', 'dy', 'contact_face', 'contact_tick', 'win_roaming'])):
        raise ValueError('Hydrocity object columns filled at the flag changed: copies ' + ','.join(copies) + ', zeros '
                         + ','.join(zeros))


# ---- the draw policy ----

# the end boss whitens frames 0-7 & big shaker swaps to its flash art; each flashes off its own row's hit cooldown
def _flash_name(name, *, kind, frame, flash, flash_of, has):
    if has(2) and kind == 'h2-end-boss' and frame is not None and frame < 8 and flash.get('h2-end-boss'):
        name += '-flash'
    if has(1) and kind == 'big-shaker' and flash.get('big-shaker'):
        name = flash_of.get(name, name)
    return name


# both wall mappings have eight debris pieces in the following frame
def _check_rows(rows):
    if any(row['kind'] == 'breakable-wall' and row.get('frame') not in (0, 2) for row in rows):
        raise ValueError('Hydrocity breakable walls are expected on mapping frame 0 or 2')


DRAW = {
    # the row kinds that draw another kind's art
    'drawAlias': {
        'boss-bubble': 'bubbler', 'buggernaut-baby': 'buggernaut', 'fan-base': 'water-rush-block',
        'rush-block': 'water-rush-block', 'handwheel-base': 'handwheel', 'tension-log': 'tension-bridge',
        'spiker-shell': 'turbo-spiker',
        'capsule-button': 'egg-capsule', 'capsule-piece': 'egg-capsule',
        **{kind: 'big-shaker' for kind in ['boss-rocket', 'boss-flame', 'boss-engine', 'boss-propeller', 'boss-debris']},
        # the screw mobile draws from the act 2 end boss art & eggman's ship from the robotnik ship's
        **{kind: 'h2-end-boss' for kind in ['screw-mobile', 'boss2-charge', 'boss2-part', 'boss2-propeller',
                                            'boss2-column', 'boss2-whirl', 'boss2-platform', 'boss2-ripple',
                                            'boss2-splash']},
        **{kind: 'h2-robotnik-ship' for kind in ['boss2-ship', 'boss2-head', 'boss2-flame']},
    },
    # boss bubbles draw on their own sheet, which picks their render pass
    'rowVariant': {'boss-bubble': 'bubble'},
    # the shots, bubbles, act 2's drops & wall pieces, the sink bubbles and act 1's end sign; an unreachable state draws
    # as a blastoid shot
    'stateKinds': lambda has, acts: {
        1: 'turbo-spiker', 2: 'bubbler',
        **({6: 'h2-water-drop', 7: 'h2-breakable-wall', 8: 'h2-water-drop'} if has(2) else {}),
        **({9: 'bubbler'} if len(acts) > 1 else {}),
        **({10: 'h2-signpost', 11: 'h2-signpost-stub'} if has(1) else {}),
    },
    'defaultShot': 'blastoid',
    # the debris sheet holds eight pieces per mapping, in the order hcz_wall_break emits them
    'stateVariant': lambda state, kind: 'piece' if state == 7 and kind == 'h2-breakable-wall' else '',
    'flashName': _flash_name,
    'flashRows': lambda c: {'big-shaker': c['z']['bossRow'], 'h2-end-boss': c['z']['boss2Row']},
    # the bubbler's bubbles ride the effect pool; act 1's end sign & its stub come from act 2's intake
    'effectArt': ['bubbler'],
    'crossActArt': ['signpost', 'signpost-stub'],
    'checkRows': _check_rows,
    # big shaker dives through act 1's arena water & the act 2 exit geyser rises out of it, both tall enough that a
    # whole-sprite switch reads as a pop, so their rows split at the line as the h-int draws them (loc_6A55C's copy of
    # Pal_HCZMinibossWater into Water_palette_line_2)
    'splitWet': ['big-shaker', 'end-geyser'],
}


# ---- the fragments, each f(c) ----

def _declarations_after_springs(c):
    live, has = c['live'], c['has']
    declarations = []
    if live('conveyor-spike'):
        declarations.append(list_('hcz_conveyor_spike_path', SPIKE_PATH))
    if live('platform'):
        declarations.extend(list_(id, items) for id, items in OSCILLATORS.items())
    if has(2):
        declarations.extend([
            list_('hcz_wall_piece_vx', [x for x, _ in WALL_PIECE_VELOCITIES]),
            list_('hcz_wall_piece_vy', [y for _, y in WALL_PIECE_VELOCITIES]),
            list_('hcz_bridge_sag', BRIDGE_SAG),
        ])
    declarations.extend(scalar(id) for id in OWN_SCALARS)
    declarations.append(c['kindList']('hcz_enemy_kinds', _enemy_kinds(c['rows'])))
    if c['has'](1):
        sheet = _boss_sheet(c)
        declarations.append(c['kindList']('hcz_boss_sheet_kinds',
                                          ordered_unique(row['kind'] for row in c['rows'] if row['sheet'] == sheet)))
        declarations.append(c['kindList']('hcz_under_body_kinds', UNDER_BODY_KINDS))
    return declarations


# * the kinds whose rows can hold enemy 1: the rows built w/ it, since the only enemy writes at run time are a mega
# chopper's own (its fling clears it, its home reset sets it back), so the badnik contact skips every other kind
def _enemy_kinds(rows):
    return ordered_unique(row['kind'] for row in rows if row.get('enemy') == 1)


# grips take precedence over wind
def _poses(c):
    acts, z = c['acts'], c['z']

    def at_sonic(name, row):
        return hold_pose(name, row, V.facing, V.player_x, V.player_y)

    return [
        when(V.s3k_slide_active, [V.obj_player_pose.set('slide')]),
        when((V.obj_fan > 0) & ~V.grounded, [
            hold_pose('fan', V.obj_fan, V.facing, get('x', V.obj_fan), get('y', V.obj_fan)),
        ]),
        # face upstream while the current carries sonic instead of retaining the last input direction
        when(V.obj_tunnel > 0, [
            at_sonic('fan', V.obj_tunnel_fan),
            when(~V.obj_tunnel_vx.eq(0), [V.obj_player_pose_facing.set(2 * (V.obj_tunnel_vx < 0) - 1)]),
            when(abs_(V.vy) < 1, [V.obj_player_pose.set('current')]),
        ]),
        # the geyser keeps the fan spin; a duct or fan hand-off keeps its object so the spin phase carries on
        when(V.obj_geyser > 0, [when(V.obj_previous_pose.eq('fan'), at_sonic('fan', V.obj_previous_pose_object),
                                     else_=at_sonic('fan', V.obj_geyser))]),
        when(V.obj_boss_controlled, [for_act(acts, 1, at_sonic('boss-whirlpool', z['bossRow']),
                                             at_sonic('boss-whirlpool', z['boss2Whirl']))]),
        when(V.obj_column > 0, at_sonic('column', V.obj_column)),
        when(V.obj_conveyor > 0, [
            hold_pose('conveyor', V.obj_conveyor, get('flip', V.obj_conveyor), V.player_x, get('y', V.obj_conveyor)),
            when(~V.input_axis.eq(0), [V.obj_player_pose_facing.set(V.input_axis)]),
        ]),
        # the hand anchor is its held player center, standing on the moving palm
        when(V.obj_grab > 0, hold_pose('hand', V.obj_grab, get('flip', V.obj_grab),
                                       get('x', V.obj_grab) - 2 * get('flip', V.obj_grab),
                                       get('y', V.obj_grab) + get('top', V.obj_grab) + V.collision_radius)),
        when(V.obj_bar > 0, hold_pose('bar', V.obj_bar, V.obj_bar_facing, get('x', V.obj_bar), V.player_y)),
    ]


# * a column keeps the number its stored list holds, so a reset writes 0 + 1 where a literal 1 would be turbowarp's
# string
def _home_resets(c):
    live, kind_is = c['live'], c['rowIs']

    return [
        when(kind_is('handwheel-base'), [put('visible', 0)]),
        when(kind_is('bar'), [put('visible', add(0, 1))]) if live('bar') else [],
        when(kind_is('pointdexter'), [put('vx', -0.25), put('timer', get('subtype') * 4)]),
        # a homed spiker waits off screen again (state 0), drawn
        when(kind_is('turbo-spiker'), [put('vx', -0.5), put('timer', get('subtype') * 2), put('state', 0),
                                       put('visible', add(0, 1))]),
        when(kind_is('blastoid'), [put('timer', 128)]) if live('blastoid') else [],
        when(kind_is('mega-chopper'), [put('state', 0), put('enemy', add(0, 1))]),
        when(kind_is('bridge'), [put('state', 0)]) if live('bridge') else [],
        # a baby whose parent is destroyed fled for good, so the window reloads it inactive (loc_87B24)
        when(kind_is('buggernaut-baby') & ~get('active', get('parent')).eq(1), [put('active', 0)])
        if live('buggernaut-baby') else [],
    ]


# the holds, the bridge trigger & the counters start each stage clear, a bar's facing right
def _reset_state(c):
    return [
        V.obj_bar.set(0), V.obj_bar_facing.set(1), V.obj_bar_y.set(0), V.obj_geyser.set(0), V.obj_geyser_lifts.set(0),
        V.obj_grab.set(0), V.obj_column.set(0), V.obj_trigger_bridge.set(0),
        *(V[id].set(0) for id in ['obj_fan_ticks', 'obj_conveyor_ticks', 'obj_hand_launches']),
    ]


# the belt & fan holds drop w/ the pose
def _pose_reset(c):
    return [V.obj_conveyor.set(0), V.obj_fan.set(0), V.obj_fan_family.set(0), V.obj_fan_family_previous.set(0),
            V.obj_fan_previous.set(0)]


# a write to the effect slot s3k_spawn_effect (or s3k_spawn_projectile) just took
def _slot_put(name, value):
    return put(name, value, V.obj_projectile_slot)


# loc_87D72: the shell (ChildObjDat_87EE6, 4 px behind the turned spiker) flies back at $100 against its new facing,
# drawn in the spiker's x-flip (Refresh_ChildPositionAdjusted), since the slot keeps its last user's
def _spawn_projectile(c):
    return c['onKind']('turbo-spiker', [
        _slot_put('state', 1), _slot_put('flip', get('flip')), _slot_put('x', get('x') + 4 * get('flip')),
        _slot_put('vx', get('flip')), _slot_put('vy', 4), _slot_put('frame', 3),
    ])


# the makers' subtype 2 bubbles (engine/objects/bubbler.py) take effect state 2
# adaptation: each lives 120 ticks at most & rises 1.25 px a tick (the source's y_vel is -$88) w/o AirCountdown's sway
BUBBLE_STATE, BUBBLE_LIFE = 2, 120


def _spawn_effect_head(c):
    return bubble_spawn(BUBBLE_STATE, 2, life=BUBBLE_LIFE, rise=1.25)


def _spawn_effect_tail(c):
    has, acts = c['has'], c['acts']
    return [
        # a water drop forms for 20 ticks before it falls; a wall piece takes its velocity & frame from hcz_wall_break
        [when(V.obj_effect_type.eq(6), [_slot_put('timer', 300), _slot_put('frame', 0)]),
         when(V.obj_effect_type.eq(7), [_slot_put('timer', 90)])] if has(2) else [],
        # a sink bubble lives $BF ticks; hcz_sink_bubble sets its place, sway & frame
        when(V.obj_effect_type.eq(9), [_slot_put('timer', 191)]) if len(acts) > 1 else [],
        # the end sign (10) & its stub (11)
        SIGN['objects']['spawnEffectTail']({'has': has}),
    ]


# the spiker hugs the floor a pixel a tick: down while the pixel under its feet is clear, up while the one above that
# is solid too, & at rest between the two (ObjHitFloor2_DoRoutine snaps & holds)
def _spiker_floor():
    return [V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(get('y') - 17), object_tile_point(FLOOR),
            when(V.s3k_probe_solid.eq(0), [put('y', get('y') - 1)], else_=[
                V.s3k_probe_y.set(get('y') - 16), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, [put('y', get('y') + 1)]),
            ])]


# site-only warp helpers shared across hydrocity respawn, enemy motion & hold contacts
def _site_procedures(c, proc, procedures):
    kind_is, live = c['rowIs'], c['live']
    proc('hcz_respawn_reset_rows', [
        V.obj_i.set(V.obj_row_start),
        repeat(V.obj_row_count, [
            when(kind_is('mega-chopper'), [
                when(get('state').eq(2) | get('state').eq(4), [put('state', 0), put('timer', 0)]),
            ]) if live('mega-chopper') else [],
            when(kind_is('handwheel'), [
                put('state', 0), put('timer', 0), put('cooldown', 0),
                put('frame', HANDWHEEL_IDLE_FRAME), put('y', get('home_y')),
            ]) if live('handwheel') else [],
            when(kind_is('handwheel-base'), [
                put('y', get('home_y')), put('frame', 0), put('visible', 0),
            ]) if live('handwheel-base') else [],
            V.obj_i.change(1),
        ]),
    ], label='reset hydrocity rows on respawn')
    if _trigger_bridges(c['rows']):
        linked_proc = define_block(
            'hcz_respawn_linked_bridge',
            ['reset linked bridge', number_param('bridge', key='b'), 'and blastoid',
             number_param('blastoid', key='m')],
            lambda bridge, blastoid: [
                when(~get('state', bridge).eq(0) | ~get('active', bridge).eq(1), [
                    V.obj_i.set(blastoid), call('s3k_object_home'),
                    V.obj_i.set(bridge), call('s3k_object_home'),
                ]),
            ],
        )
        c['z']['linkedBridgeProc'] = linked_proc
        procedures.append(linked_proc)
    if live('turbo-spiker'):
        proc('hcz_spiker_floor', _spiker_floor(), label='snap turbo spiker to floor')
    if live('mega-chopper'):
        proc('hcz_chopper_fling', _chopper_fling(), label='fling mega chopper')
    proc('hcz_machinery_clear_hold_moves', [
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
        V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0),
        V.air_dash_ticks.set(0), V.air_boost_ticks.set(0),
    ], label='clear moves during hold')


def _procedures_after_effects(c):
    has, acts, site = c['has'], c['acts'], c['site']
    procedures = []

    def proc(id, body, *, label=None):
        procedures.append(procedure(id, body, label=label))

    if site:
        _site_procedures(c, proc, procedures)

    # BreakObjectToPieces: eight pieces of the next mapping frame scatter from the wall's centre under $70 gravity, w/
    # sfx_Collapse
    # the two eight-piece families occupy consecutive frames in the debris sheet
    if has(2):
        proc('hcz_wall_break', [
            put('active', 0), V.obj_ay.set(8 * ~(get('x') < V.player_x)), V.obj_effect_type.set(7), V.obj_phase.set(0),
            repeat(8, [
                call('s3k_spawn_effect'),
                when(V.obj_projectile_slot > 0, [
                    _slot_put('vx', L.hcz_wall_piece_vx[V.obj_phase + V.obj_ay + 1]),
                    _slot_put('vy', L.hcz_wall_piece_vy[V.obj_phase + V.obj_ay + 1]),
                    _slot_put('frame', get('frame') * 4 + V.obj_phase if characters_live(c['view']) else V.obj_phase),
                ]),
                V.obj_phase.change(1),
            ]),
            broadcast('sfx_collapse'),
        ])
    # the end sign's drop & its place across the act switch
    procedures.extend(SIGN['objects']['proceduresAfterEffects'](c))
    # loc_48554: a bubble starts 8-39 px under the surface at the sink centre plus a signed byte, sways about that centre
    # as sub_4875A does and is pulled down $200 (2 px) a tick; its x speed is sub_48784's |2b|<<4, mapping frame 0-3
    # adaptation: a fixed byte sequence stands in for Random_Number
    if len(acts) > 1:
        proc('hcz_sink_bubble', [
            V.obj_effect_type.set(9), call('s3k_spawn_effect'),
            when(V.obj_projectile_slot > 0, [
                V.obj_ax.set(V.s3k_transition_ticks * 73 % 256 - 128),
                _slot_put('origin_x', 0x80 + 0xa0), _slot_put('x', 0x80 + 0xa0 + V.obj_ax),
                _slot_put('parent', add(0, V.obj_ax < 0)),
                _slot_put('y', V.s3k_water_y - 8 - V.s3k_transition_ticks * 19 % 32),
                _slot_put('vx', abs_(V.obj_ax) / 8), _slot_put('vy', -2), _slot_put('frame', V.s3k_transition_ticks % 4),
            ]),
        ])
    return procedures


# onScreen (engine/objects/rows.py on_screen) is render_flags bit 7; Obj_WaitOffscreen holds a badnik at $20 by $20 until
# then
def _enemy_motion(c):
    on_kind, view = c['onKind'], c['view']
    spiker_floor = [call('hcz_spiker_floor')] if c['site'] else _spiker_floor()
    return [
        # Obj_Jawz waits until it is on screen, then swims straight at 2 px/tick toward the side sonic was on, two-frame
        # bite every tick (flicker: every drawn frame on the scratch profile)
        on_kind('jawz', [
            when(all_(get('state').eq(0), abs_(get('x') - V.camera_x) < view['halfWidth'],
                      abs_(get('y') - V.camera_y) < 180), [
                put('state', 1), put('vx', 4 * (V.player_x > get('x')) - 2),
            ]),
            put('x', get('x') + get('vx')), put('flip', 1 - 2 * (get('vx') > 0)), put('frame', flicker(view, V.stage_ticks)),
        ]),
        _blastoid_motion(c),
        _buggernaut_motion(c),
        # Obj_Buggernaught_Baby trails its parent; once the parent is gone loc_87B24 sends it off at $200 away from sonic
        # (state 1) & it is gone for good once it leaves the view (homeResets keeps an orphan's reload inactive)
        # adaptation: it adopts no other buggernaut (sub_87B56)
        on_kind('buggernaut-baby', [
            when(get('state').eq(0), [when(get('active', get('parent')).eq(1), [
                put('x', get('x') + (get('x', get('parent')) + 32 - get('x')) / 16),
                put('y', get('y') + (get('y', get('parent')) - get('y')) / 16), put('flip', get('flip', get('parent'))),
            ], else_=[
                put('state', 1), put('vx', 4 * ~(get('x') < V.player_x) - 2), put('flip', 1 - 2 * (get('vx') > 0)),
            ])], else_=[put('x', get('x') + get('vx')), when(_out_of_view(c), [put('active', 0)])]),
            put('frame', 3 + V.stage_ticks % 3),
        ]),
        _pointdexter_motion(c),
        _turbo_spiker_motion(c, spiker_floor),
        _mega_chopper_motion(c),
    ]


# Obj_Blastoid: loc_87952 starts a volley (state 1) once sonic is within $80 in x; loc_87976 runs it to its end whatever
# sonic does, firing as each step to frame 1 happens on screen, and loc_879A0 re-arms it the tick after (state 0)
def _blastoid_motion(c):
    showing = any_(*(~(get('timer') < start) & ~(get('timer') > end) for start, end in BLASTOID_SPANS))
    firing = any_(*(get('timer').eq(start) for start, _ in BLASTOID_SPANS)) & on_screen(c, 20, 12)
    return c['onKind']('blastoid', [
        when(get('state').eq(1), [
            put('timer', get('timer') + 1),
            when(~(get('timer') < BLASTOID_VOLLEY['end']), [put('state', 0)], else_=[
                put('frame', add(0, showing)),
                when(firing, [call('s3k_spawn_projectile')]),
            ]),
        ], else_=[when(abs_(get('x') - V.player_x) < 128, [put('state', 1), put('timer', 0)])]),
    ])


# Obj_Buggernaut hovers 64 ticks (loc_87A74), then chases 128 (loc_87A92) facing sonic (Change_FlipX) under
# Chase_Object's $10 pull, kept $200 above the surface (sub_87B88); a chase tick it spends off screen does nothing, its
# timer included
def _buggernaut_motion(c):
    def cap(axis):
        return [when(get(axis) > 2, [put(axis, 2)]), when(get(axis) < -2, [put(axis, -2)])]

    return c['onKind']('buggernaut', [
        when(any_(get('timer') < 63, get('timer') > 190, on_screen(c, 16, 12)), [
            put('timer', (get('timer') + 1) % 192), put('frame', get('timer') % 3),
            when(get('timer') > 63, [
                put('flip', 1 - 2 * (V.player_x > get('x'))),
                put('vx', get('vx') + 0.0625 * (1 - 2 * (get('x') > V.player_x))),
                put('vy', get('vy') + 0.0625 * (1 - 2 * (get('y') > V.player_y))),
                *cap('vx'), *cap('vy'),
                when(get('y') < V.s3k_water_y + 8, [put('vy', 2)]), *row_step(c['site']),
            ]),
        ]),
    ])


# Obj_Poindexter waits off screen (state 0), then loc_88298 heads it toward sonic at $40 (Set_VelocityXTrackSonic) &
# Swing_UpAndDown bobs it ~2 px over 126 ticks (1/256 a tick within +-$20/256, speed kept on the turn; 1 up, 2 down);
# loc_882E6 moves, then its timer turns it, reloading subtype*8 ($3A, loc_8830E)
def _pointdexter_motion(c):
    inflate, deflate, rest, loop = read_table(
        'zones/hydrocity/assets/tables/objects-registry.json', 'POINTDEXTER_STEPS', list, 4)
    swing = when(get('state').eq(1), [
        when(get('vy') + 1 / 256 < 0.125, [put('vy', get('vy') + 1 / 256)], else_=[put('state', 2)]),
    ], else_=[
        when(get('vy') - 1 / 256 > -0.125, [put('vy', get('vy') - 1 / 256)], else_=[put('state', 1)]),
    ])
    return c['onKind']('pointdexter', [
        when(get('state').eq(0), [when(on_screen(c, 32, 32), [
            put('vx', 0.5 * (V.player_x > get('x')) - 0.25), put('vy', -0.125), put('state', 1), put('range', 0),
            put('frame', 0),
        ])], else_=[
            swing,
            *row_step(c['site']),
            put('timer', get('timer') - 1),
            when(get('timer') < 0, [put('timer', get('subtype') * 8), put('vx', get('vx') * -1)]),
            # AniRaw_Poindexter from loc_88298: range counts the badnik's ticks since it came on screen;
            # Animate_RawMultiDelay's first call steps past the opening pair, & frame 2 is the inflated one
            put('range', get('range') + 1), V.obj_phase.set((get('range') - 1) % loop),
            put('frame', 0), when(V.obj_phase < rest, [put('frame', 1)]),
            when(~(V.obj_phase < inflate) & (V.obj_phase < deflate), [put('frame', 2)]),
        ]),
        put('flip', 1 - 2 * (get('vx') > 0)),
    ])


# Obj_TurboSpiker waits off screen, then loc_87BEC heads it toward sonic at $80 & patrols, a y-flipped one hiding
# until sonic is near; sonic within $60 in front makes loc_87C8E flee, fire its shell back at him & run
# detail: zones/hydrocity/docs/NOTES.md#_turbo_spiker_motion
# * the states run off a snapshot, so a state entered this tick starts next tick as an s3 routine change does
def _turbo_spiker_motion(c, spiker_floor):
    def phase(n):
        return V.obj_phase.eq(n)

    def near_sonic():
        return abs_(get('x') - V.player_x) < 96

    ahead = (get('flip').eq(1) & ~(V.player_x > get('x'))) | (get('flip').eq(-1) & (V.player_x > get('x')))
    shell = V.obj_i - 1
    return c['onKind']('turbo-spiker', [
        V.obj_phase.set(get('state')),
        when(phase(0) & on_screen(c, 32, 32), [
            put('vx', (V.player_x > get('x')) - 0.5), put('flip', 1 - 2 * (V.player_x > get('x'))),
            when(get('home_state').eq(3), [put('state', 3), put('visible', 0)], else_=[put('state', 4)]),
        ]),
        when(phase(3) & near_sonic(), [put('state', 6), put('timer', 19), put('visible', 1), broadcast('sfx_splash')]),
        when(phase(6), [put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 4)])]),
        when(phase(4), [
            when(near_sonic() & ahead, [
                put('state', 1), put('timer', 15), put('vx', 2 * get('flip')), put('flip', 0 - get('flip')),
            ], else_=[
                put('frame', floor(V.stage_ticks / 6) % 3), put('x', get('x') + get('vx')),
                put('timer', get('timer') - 1), when(get('timer') < 0, [put('state', 5), put('timer', 15)]), spiker_floor,
            ]),
        ]),
        when(phase(5), [put('timer', get('timer') - 1), when(get('timer') < 0, [
            put('state', 4), put('vx', 0 - get('vx')), put('flip', 0 - get('flip')), put('timer', get('range')),
        ])]),
        when(phase(1), [put('timer', get('timer') - 1), when(get('timer') < 0, [
            put('state', 2), call('s3k_spawn_projectile'),
        ])]),
        # byte_87F2B: the run turns frames every 2 ticks
        when(phase(2), [put('frame', floor(V.stage_ticks / 2) % 3), put('x', get('x') + get('vx')), spiker_floor]),
        # loc_87D5E: the shell (the row before) rides 4 px behind, drawn w/ its spiker, until the run has fired it
        put('active', add(0, ~get('state').eq(2)), shell), put('x', get('x') + 4 * get('flip'), shell),
        put('y', get('y'), shell), put('flip', get('flip'), shell), put('visible', get('visible'), shell),
    ])


# a row past the draw admission's box around the camera (engine/objects/runtime.py _object_row's drawn)
def _out_of_view(c):
    return ~on_screen(c, 80, 70)


# loc_88108: a chopper lets go at $200 away from its player & $200 up, harmless (MoveChkDel, state 3)
def _chopper_fling():
    return [put('state', 3), put('enemy', 0), put('vx', 4 * ~(get('x') < V.player_x) - 2), put('vy', 2)]


# loc_88062 on the live player (the bitten one, loc_8813A's $44): the chopper rides him & sub_881FE takes a ring a
# second, killing him at none; released (his own tests) flings it first, so no drain tick meets a hurt or flashing player
def _chopper_attached(released, fling):
    drain = when((get('timer') % 60).eq(0), [
        when(V.rings > 0, [V.rings.change(-1)], else_=[call('physics_respawn'), *fling]),
    ])
    return [
        put('x', V.player_x + -12 * V.facing), put('y', V.player_y - 4), put('timer', get('timer') + 1),
        when(released, fling, else_=[drain]),
    ]


# the hit & its flashing, which the source's routine 4 test & s3air's invulnerability test shake a chopper off on
def _chopper_hurt():
    return [V.hurt_active, V.invulnerable_ticks > 0]


# Obj_MegaChopper swims (0), leaps at the surface toward sonic at $200 (loc_87FFC, 1) & brakes its fall below it by
# $20 a tick (loc_88024); attached to sonic (2) or the cpu sidekick (4) it drains the rings; let go, loc_88108 flings
# it until it leaves the view (3). detail: zones/hydrocity/docs/NOTES.md#_mega_chopper_motion
def _mega_chopper_motion(c):
    swim = [
        put('vx', get('vx') + 0.03125 * (1 - 2 * (get('x') > V.player_x))), when(get('vx') > 2, [put('vx', 2)]),
        when(get('vx') < -2, [put('vx', -2)]),
        put('x', get('x') + get('vx')),
        when((V.stage_ticks % 8).eq(0), [put('y', get('y') + (1 - 2 * (get('y') > V.player_y)))]),
        when((get('y') > V.s3k_water_y - 8) & ~V.in_water, [
            put('state', 1), put('vy', 4), put('vx', 4 * (V.player_x > get('x')) - 2),
        ]),
        put('flip', 1 - 2 * (get('vx') > 0)),
    ]
    site = c['site']
    leap = when((get('vy') > 0) | (get('y') > V.s3k_water_y), [
        *row_step(site), put('vy', get('vy') - 0.125),
    ], else_=[
        put('vy', get('vy') + 0.125),
        when(get('vy') < 0, row_step(site),
             else_=[put('state', 0), put('vy', 0)]),
    ])
    flung = [
        put('frame', 2), *row_step(site),
        put('vy', get('vy') - 0x38 / 256),
        when(_out_of_view(c), [put('active', 0)]),
    ]
    # sonic also shakes it off rolling, on a jump press or w/ six direction changes; a dying sonic drops it (s3air)
    released = any_(V.rolling, V.edge_z, V.obj_shakes > 5, *_chopper_hurt(), V.s3k_dead > 0)
    fling = [call('hcz_chopper_fling')] if site else _chopper_fling()
    on_sonic = [
        when(~V.input_axis.eq(V.obj_previous_input), [V.obj_shakes.change(1)]),
        *_chopper_attached(released, [*fling, V.obj_shakes.set(0)]),
    ]
    # the sidekick's pass moves & drains his chopper & stamps the tick in range (_badnik_contact); a chopper that pass
    # did not reach last tick (tails gone, his contacts shut, or too far from sonic) has no player & lets go
    left = ~get('range').eq(V.stage_ticks - 1)
    riding = [when(get('state').eq(4), [when(left, _chopper_fling())], else_=on_sonic)] if characters_live(c['view']) \
        else on_sonic
    return c['onKind']('mega-chopper', [
        put('frame', floor(V.stage_ticks / 3) % 2),
        when(get('state').eq(0), swim, else_=[when(get('state').eq(1), [leap], else_=[
            when(get('state').eq(3), flung, else_=[
                # loc_88062: a biting chopper shows frame 2 while bit 2 of the frame counter is set, else frame 0
                put('frame', 2 * (floor(V.stage_ticks / 4) % 2)), *riding,
            ]),
        ])]),
    ])


def _machinery_motion(c, K):
    on_kind, live, view, ducts = c['onKind'], c['live'], c['view'], c['z']['ducts']
    step_x, step_y = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'RUSH_STEP_AT', tuple, 2)
    standing = V.obj_standing.eq(V.obj_i)
    if characters_live(view):
        standing = standing | (V.s3k_sidekick.eq(1) & P2.obj_standing.eq(V.obj_i))
    # each trigger bridge's test that its blastoid is gone (act 1's four; none in an act 2 build)
    triggered = [V.obj_i.eq(n) & ~get('active', m).eq(1) for n, m in _trigger_bridges(c['rows'])]
    return [
        # Obj_FloatingPlatform (FloatingPlatformIndex) on Oscillating_table+$0A & +$1E; index 7 is Platform_Rising
        # adaptation: the rising platform climbs 1 px a tick while stood on and holds where it stops
        zone_kinds['platform']['motion'](c, lambda n: _osc(f'hcz_osc_{n:02x}'), [
            when(V.obj_standing.eq(V.obj_i), [put('timer', get('timer') + 1)]),
            put('y', get('origin_y') + get('timer') * get('flip')),
        ]),
        # a plain bridge falls 30 ticks after sonic stands on it; a bit 7 one (loc_20AF6) ignores him & waits for its
        # blastoid (_trigger_bridges) to be destroyed, then counts its $38 of 8 from the tick after
        on_kind('bridge', [
            when(get('state').eq(0), [when(get('subtype') > 127, [
                when(any_(*triggered), [put('state', 1), put('timer', 9)]) if triggered else [],
            ], else_=[when(standing, [put('state', 1), put('timer', 30)])])]),
            when(get('state').eq(1), [put('timer', get('timer') - 1),
                                      when(get('timer') < 0, [put('state', 2), put('vy', -0.5)])]),
            when(get('state').eq(2), [
                put('y', get('y') + get('vy')), put('vy', get('vy') - 0.25),
                when(get('y') < get('origin_y') - 400, [
                    put('active', 0),
                    when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)])
                    if characters_live(view) else [],
                ]),
            ]),
        ]),
        _fan_motion(c),
        on_kind('fan-base', [put('x', get('x', get('parent'))), put('y', get('y', get('parent')) - 28)]),
        # loc_2E54A/loc_2E574: the rush waits on trigger zero, then flips frames every two ticks and steps 32 px per wrap
        # one step climbs 32 px instead, and the rush leaves at x $980
        on_kind('water-rush', [
            when(get('state').eq(1), [
                put('timer', get('timer') - 1),
                when(get('timer') < 0, [
                    put('timer', 1), put('frame', get('frame') + 1),
                    when(get('frame').eq(2), [
                        put('x', get('x') + 32),
                        when(get('x').eq(step_x) & get('y').eq(step_y), [put('x', get('x') - 32), put('y', get('y') + 32)]),
                    ]),
                    put('frame', get('frame') % 2),
                ]),
                when(~(get('x') < 2432), [put('active', 0)]),
            ], else_=[when(ducts['introOpen'](), [put('state', 1), put('frame', 3), put('timer', 1)])]),
        ]) if live('water-rush') else [],
        # loc_2E5D4: trigger zero lifts the block 16 px a tick until it leaves 64 px above home
        on_kind('rush-block', [when(ducts['introOpen'](), [
            put('y', get('y') + 16), when(~(get('y') < get('origin_y') + 64), [put('active', 0)]),
        ])]) if live('rush-block') else [],
        # the source fan deploys into the duct before its water-tunnel gate opens
        on_kind('large-fan', [
            when(get('state').eq(0), [
                put('visible', 0),
                when(all_(~(V.player_x < get('origin_x') + 32), ~(V.player_y > get('origin_y') - 32),
                          V.player_y > get('origin_y') - 96), [
                    put('state', 1), put('timer', 8), put('visible', 1), broadcast('sfx_fan_latch'),
                ]),
            ]),
            when(get('state').eq(1), [put('y', get('y') - 8), put('timer', get('timer') - 1),
                                      when(get('timer').eq(0), [put('state', 2)])]),
            when(get('state') > 0, [put('frame', V.stage_ticks % 5),
                                    when(get('cooldown').eq(0), [put('cooldown', 16), broadcast('sfx_fan_large')])]),
        ]),
        _conveyor_spike_motion(c),
        K['checkpoint']['motion'](c),
        # ambient bubbles spawn quietly; sfx_Bubble plays when sonic breathes one (engine/objects/bubbler.py breathed)
        # adaptation: Obj_Bubbler's maker (subtype $80, loc_2FA50) times its bursts by Random_Number; here each maker
        # emits every 90 ticks at a phase its home x sets
        on_kind('bubbler', [
            put('frame', 19 + floor(V.stage_ticks / 16) % 3),
            when(((V.stage_ticks + get('home_x')) % 90).eq(0), [
                V.obj_effect_type.set(BUBBLE_STATE), call('s3k_spawn_effect'),
            ]),
        ]),
        _handwheel_motion(c),
        # loc_2F96C: the disc follows the hand and turns one frame a tick, drawn only while the hand is at 24 or above
        on_kind('handwheel-base', [
            put('y', get('y', get('parent'))), put('visible', 1 - (_hand_offset(get('parent')) > 24)),
            when(get('visible').eq(1), [put('frame', (get('frame') + 1) % 6)]),
        ]),
        K['spring']['motion'](c),
        zone_kinds['door']['motion'](c),
        _snake_block_motion(c),
        _spinning_column_motion(c),
        *_tension_bridge_motion(c),
        # loc_37A3C: four frames of 8 ticks
        on_kind('waterfall-splash', [put('frame', floor(V.stage_ticks / 8) % 4)]),
        # Obj_WaterDrop drips every subtype*4+1 ticks while its spot is on screen
        when(all_(c['is']('water-drop'), (V.stage_ticks % (get('subtype') * 4 + 1)).eq(0),
                  abs_(get('x') - V.camera_x) < view['halfWidth'], abs_(get('y') - V.camera_y) < 180),
             [V.obj_effect_type.set(6), call('s3k_spawn_effect')]) if live('water-drop') else [],
    ]


def _fan_motion(c):
    # the composite's crate controls the rotor; its vertical dead band keeps the lift usable
    crate = when(get('subtype') > 127, [
        V.obj_ax.set(32 * (floor(get('subtype') / 16) % 4)),
        when(~(V.player_y > get('origin_y') - 60), [
            when(get('state').eq(0), [put('state', 1), put('vx', 0), broadcast('sfx_fan_latch')]),
            put('timer', get('timer') + 8),
        ]),
        when(V.player_y > get('origin_y') + 20, [
            when(get('state').eq(1), [put('state', 0), put('vy', 0), broadcast('sfx_fan_latch')]),
            put('timer', get('timer') - 8),
        ]),
        when(get('timer') < 0, [put('timer', 0)]), when(get('timer') > V.obj_ax, [put('timer', V.obj_ax)]),
        put('x', get('origin_x') + get('timer') * get('flip')),
    ])
    # loc_3066C: a periodic fan's own $30 (timer) counts down from the 0 it loads with; past zero it reloads 120 & flips
    # $32 (state), reloading 180 when that leaves the fan running, so it coasts 121 ticks, then runs 181
    # adaptation: the count runs while the fan is near sonic, where its motion runs
    periodic = when(_fan_periodic(), [put('timer', get('timer') - 1), when(get('timer') < 0, [
        put('timer', 120), put('state', 1 - get('state')), when(get('state').eq(0), [put('timer', 180)]),
    ])])
    # stopped rotors coast down using the original 0x2a timing accumulator
    rotor = when(_fan_running(), [put('vx', 0), put('vy', 0), put('frame', (get('frame') + 1) % 5)], else_=[
        put('vy', get('vy') - 1), when((get('vy') < 0) & (get('vx') < 1024), [
            put('vx', get('vx') + 42), put('vy', floor(get('vx') / 256)), put('frame', (get('frame') + 1) % 5),
        ]),
    ])
    return c['onKind']('fan', [crate, periodic, rotor])


# Obj_HCZConveryorSpike: 2 px/tick along each run & a 32-tick half circle at each end, 24 px off the belt's mid-gap
# the stage clock drives the loop from s3's first-frame phase instead of restarting it whenever the belt loads
def _conveyor_spike_motion(c):
    right_end = when(V.obj_phase < V.obj_ax + 32, [
        V.obj_ay.set(V.obj_ax + 31 - V.obj_phase),
        put('x', get('origin_x') + get('width') + _spike_path(V.obj_ay)),
        put('y', get('origin_y') - _spike_path(V.obj_ay + 16)),
    ], else_=[
        when(V.obj_phase < V.obj_ax * 2 + 32, [
            put('x', get('origin_x') + get('width') - 2 * (V.obj_phase - V.obj_ax - 31)), put('y', get('origin_y') - 24),
        ], else_=[
            V.obj_ay.set(V.obj_ax * 2 + 95 - V.obj_phase), put('x', get('origin_x') + _spike_path(V.obj_ay)),
            put('y', get('origin_y') - _spike_path(V.obj_ay + 16)),
        ]),
    ])
    return c['onKind']('conveyor-spike', [
        V.obj_ax.set(get('width') / 2), V.obj_phase.set((V.stage_ticks + get('range')) % (get('width') + 64)),
        when(V.obj_phase < V.obj_ax, [put('x', get('origin_x') + 2 * (V.obj_phase + 1)), put('y', get('origin_y') + 24)],
             else_=[right_end]),
    ])


# Obj_HCZHandLauncher keeps its s3 $30 offset below the placement: 80 buried, 24 flush with the floor, 0 raised
# idle (state 0) it rises 8 px a tick to 24 while sonic is within 32 px in x at any height, else sinks back to 80
# a grab (state 1) holds 19 ticks, lifts to 0, holds 60 (state 2), then sinks (state 3) and throws at 24
def _handwheel_motion(c):
    chars = characters_live(c['view'])

    def counting_down(otherwise):
        return when(get('timer') > 0, [put('timer', get('timer') - 1)], else_=otherwise)

    near_hand = all_(~(V.player_x < get('x') - 32), V.player_x < get('x') + 32)
    if chars:
        near_hand = near_hand | all_(V.s3k_sidekick.eq(1), ~(P2.player_x < get('x') - 32), P2.player_x < get('x') + 32)
    idle = when(near_hand, [
        when(V.obj_ay > 24, [V.obj_ay.set(V.obj_ay - 8)]),
    ], else_=[when(V.obj_ay < 80, [V.obj_ay.set(V.obj_ay + 8)])])
    # sub_2F7FC throws a held sonic along the floor at an unscaled 16 instead of launching him
    throw = [
        when(V.obj_grab.eq(V.obj_i), [
            V.obj_grab.set(0), V.obj_controlled.set(0), V.obj_standing.set(0), put('cooldown', 10),
            V.obj_hand_launches.change(1),
            V.vx.set(16 * get('flip')), V.ground_speed.set(V.vx), V.vy.set(0), V.grounded.set(1), V.surface_angle.set(0),
            V.rolling.set(0), V.spin_charge.set(0), V.facing.set(get('flip')),
            # the assist (HYDRO_PLAYER's sampleInput) also covers this tick, whose input was sampled before the throw
            V.s3k_hand_assist_ticks.set(90), V.s3k_hand_assist_dir.set(get('flip')),
            when(V.input_axis.eq(0), [V.input_axis.set(get('flip')), V.s3k_raw_input_axis.set(get('flip'))]),
        ]),
        when(P2.obj_grab.eq(V.obj_i), [
            P2.obj_grab.set(0), P2.obj_controlled.set(0), P2.obj_standing.set(0), put('vx', V.stage_ticks + 10),
            P2.vx.set(16 * get('flip')), P2.ground_speed.set(P2.vx), P2.vy.set(0), P2.grounded.set(1),
            P2.surface_angle.set(0), P2.rolling.set(0), P2.spin_charge.set(0), P2.facing.set(get('flip')),
            P2.s3k_hand_assist_ticks.set(90), P2.s3k_hand_assist_dir.set(get('flip')),
        ]) if chars else [],
    ]
    sinking = when(V.obj_ay.eq(80), [put('state', 0), broadcast('sfx_dash')], else_=[
        when(V.obj_ay.eq(24), [put('frame', 6), *throw]),
        V.obj_ay.set(V.obj_ay + 8),
    ])
    return c['onKind']('handwheel', [
        V.obj_ay.set(_hand_offset()),
        when(get('state').eq(0), [idle], else_=[
            when(get('state').eq(1), [
                counting_down([when(V.obj_ay > 0, [V.obj_ay.set(V.obj_ay - 8)],
                                    else_=[put('state', 2), put('timer', 59)])]),
            ], else_=[
                when(get('state').eq(2), [counting_down([put('state', 3)])]),
                when(get('state').eq(3), [sinking]),
            ]),
        ]),
        # a sonic merely standing on the palm rides it down to the floor (loc_2F7D0); below that the hand lets him go
        when(all_(V.obj_ay > _hand_offset(), V.obj_ay > 24, V.obj_standing.eq(V.obj_i)), [V.obj_standing.set(0)]),
        when(all_(V.obj_ay > _hand_offset(), V.obj_ay > 24, P2.obj_standing.eq(V.obj_i)), [P2.obj_standing.set(0)])
        if chars else [],
        put('y', get('origin_y') - V.obj_ay),
    ])


# Obj_HCZSnakeBlocks runs a 128 px square: angle steps 1 a tick (bit 7 reverses), each side is cos/4 of the angle
# clamped to $80..$FF (a 128-tick hold, then a 128-tick glide) and the wrap moves to the next side clockwise
# * the stage clock drives the phase from the source start angle instead of restarting it whenever the group loads
def _snake_block_motion(c):
    def side(n, x, y):
        return when(V.obj_ay.eq(n), [put('x', x), put('y', y)])

    return c['onKind']('snake-block', [
        V.obj_phase.set(get('subtype') % 128 + V.stage_ticks * (1 - 2 * (get('subtype') > 127))),
        V.obj_ax.set(V.obj_phase % 256), when(V.obj_ax < 128, [V.obj_ax.set(128)]),
        V.obj_ax.set(floor(64 * math('cos', V.obj_ax * (360 / 256)))),
        V.obj_ay.set((get('state') + floor(V.obj_phase / 256)) % 4),
        side(0, get('origin_x') + V.obj_ax, get('origin_y') + 64),
        side(1, get('origin_x') + 64, get('origin_y') - V.obj_ax),
        side(2, get('origin_x') - V.obj_ax, get('origin_y') - 64),
        side(3, get('origin_x') - 64, get('origin_y') + V.obj_ax),
    ])


# Obj_HCZSpinningColumn turns through frames 2, 1, 0 every 8 ticks; subtype&3 picks still, a 1 px/tick sweep over +-112
# starting at the high nybble (X flip mirrors it), or the Oscillating_table+$1E bob
# * that oscillator swings 0..127 with a 360-tick period; 64-64cos tracks it within 4 px
def _spinning_column_motion(c):
    return c['onKind']('spinning-column', [
        put('frame', 2 - floor(V.stage_ticks / 8) % 3),
        when((get('subtype') % 4).eq(1), [
            V.obj_ax.set((get('subtype') - get('subtype') % 16 + V.stage_ticks) % 448),
            when(V.obj_ax > 224, [V.obj_ax.set(448 - V.obj_ax)]),
            put('x', get('origin_x') + (V.obj_ax - 112) * get('flip')),
        ]),
        when((get('subtype') % 4).eq(2), [
            V.obj_ay.set(floor(64 - 64 * math('cos', V.stage_ticks))),
            when(get('flip').eq(1), [put('y', get('origin_y') - V.obj_ay)],
                 else_=[put('y', get('origin_y') - 128 + V.obj_ay)]),
        ]),
    ])


# Obj_TensionBridge: standing eases the sag in 4/tick to $40 and out again; sonic's log sets every log's bend
# the row sits at the bend under sonic so the shared landing & carry apply; the $88 bridge collapses on its trigger
def _tension_bridge_motion(c):
    on_kind = c['onKind']

    def sag(index, timer):
        return floor(L.hcz_bridge_sag[index] * math('sin', timer * (360 / 256)))

    bridge = on_kind('tension-bridge', [
        when(all_(get('subtype') > 127, V.obj_trigger_bridge, get('vy').eq(0)), [
            put('vy', 1), put('vx', 14), broadcast('sfx_collapse'),
        ]),
        when(get('vy').eq(1), [
            put('vx', get('vx') - 1), when(get('vx') < 0, [
                put('active', 0), when(V.obj_standing.eq(V.obj_i), [V.obj_standing.set(0), V.grounded.set(0)]),
                when(P2.obj_standing.eq(V.obj_i), [P2.obj_standing.set(0), P2.grounded.set(0)])
                if characters_live(c['view']) else [],
            ]),
        ], else_=[
            when(V.obj_standing.eq(V.obj_i), [
                put('state', floor((V.player_x - get('x') + 72) / 16)), when(get('state') < 0, [put('state', 0)]),
                when(get('state') > 7, [put('state', 7)]),
                when(get('timer') < 64, [put('timer', get('timer') + 4)]),
            ], else_=[when(get('timer') > 0, [put('timer', get('timer') - 4)])]),
            put('y', get('origin_y') - sag(get('state') * 9 + 1, get('timer'))),
        ]),
    ])
    log = on_kind('tension-log', [
        when(get('vy', get('parent')).eq(1), [
            put('timer', get('timer') + 1), when(get('timer') > get('range'), [
                put('vy', get('vy') - 0.21875), put('y', get('y') + get('vy')),
                when(get('y') < get('origin_y') - 400, [put('active', 0)]),
            ]),
        ], else_=[
            put('y', get('origin_y') - sag(get('state', get('parent')) * 8 + get('subtype') + 1,
                                           get('timer', get('parent')))),
        ]),
    ])
    return [bridge, log]


def _respawn_head(c):
    rows, row_ranges = c['rows'], c['rowRanges']

    # attached choppers (sonic's 2, the sidekick's 4) let go so a respawn never inherits their ring drain
    def chopper(row, n):
        attached = get('state', n).eq(2) | get('state', n).eq(4)
        return [when(attached, [put('state', 0, n), put('timer', 0, n)])] if row['kind'] == 'mega-chopper' else []

    # hands drop back to their buried idle so none resumes a cycle without sonic
    def hand(row, n):
        if row['kind'] == 'handwheel':
            return [put('state', 0, n), put('timer', 0, n), put('cooldown', 0, n), put('frame', row['home_frame'], n),
                    put('y', row['home_y'], n)]
        if row['kind'] == 'handwheel-base':
            return [put('y', row['home_y'], n), put('frame', 0, n), put('visible', 0, n)]
        return []

    # a death reloads the level, so a trigger bridge that fell returns w/ the blastoid whose defeat dropped it
    links = dict(_trigger_bridges(rows))

    def linked(row, n):
        if n not in links:
            return []
        if c['site']:
            return [c['z']['linkedBridgeProc'].call(n, links[n])]
        fell = ~get('state', n).eq(0) | ~get('active', n).eq(1)
        return [when(fell, [[V.obj_i.set(m), call('s3k_object_home')] for m in (links[n], n)])]

    if c['site']:
        return [
            when(V.obj_geyser > 0, [put('state', 0, V.obj_geyser), put('x', get('home_x', V.obj_geyser), V.obj_geyser),
                                    put('y', get('home_y', V.obj_geyser), V.obj_geyser)]),
            call('hcz_respawn_reset_rows'), V.obj_shakes.set(0),
            by_act(rows, row_ranges, linked) if links else [],
            # then sonic leaves every hold
            V.obj_bar.set(0), V.obj_grab.set(0), V.obj_column.set(0), V.obj_geyser.set(0),
        ]
    return [
        when(V.obj_geyser > 0, [put('state', 0, V.obj_geyser), put('x', get('home_x', V.obj_geyser), V.obj_geyser),
                                put('y', get('home_y', V.obj_geyser), V.obj_geyser)]),
        by_act(rows, row_ranges, chopper), V.obj_shakes.set(0),
        by_act(rows, row_ranges, hand),
        by_act(rows, row_ranges, linked),
        # then sonic leaves every hold
        V.obj_bar.set(0), V.obj_grab.set(0), V.obj_column.set(0), V.obj_geyser.set(0),
    ]


def _projectile_head(c):
    return [
        when(get('state').eq(0), [put('frame', 2 + flicker(c['view'], V.stage_ticks))]),
        bubble_tick(BUBBLE_STATE, 2, life=BUBBLE_LIFE),
    ]


def _projectile_tail(c):
    has, acts = c['has'], c['acts']
    # Ani_HCZWaterDrop: a water drop forms, falls at 8/256 gravity, then splashes
    drops = [
        when(get('state').eq(6), [
            put('frame', floor((300 - get('timer')) / 5)), when(get('frame') > 2, [put('frame', 2)]),
            when(get('timer') < 281, [
                put('frame', 3), put('vy', get('vy') - 8 / 256), V.s3k_probe_x.set(get('x')),
                V.s3k_probe_y.set(get('y') - 7), object_tile_point(FLOOR),
                when(V.s3k_probe_solid, [put('state', 8), put('timer', 10), put('vy', 0)]),
            ]),
        ]),
        when(get('state').eq(8), [put('frame', 4 + (get('timer') < 6))]),
    ]
    # sub_4875A: a sink bubble gains 1 px/tick toward its centre (origin x), twice on the tick it crosses it
    sink_bubble = when(get('state').eq(9), [
        V.obj_ay.set(2 * (get('x') < get('origin_x')) - 1), put('vx', get('vx') + V.obj_ay),
        when(~get('parent').eq(add(0, get('x') < get('origin_x'))), [
            put('parent', add(0, get('x') < get('origin_x'))), put('vx', get('vx') + V.obj_ay),
        ]),
    ])
    return [
        drops if has(2) else [],
        # the end sign & its stub
        SIGN['objects']['projectileTail'](c),
        when(get('state').eq(7), [put('vy', get('vy') - 0.4375)]) if has(2) else [],
        sink_bubble if len(acts) > 1 else [],
    ]


# big shaker's rows alone draw from its sheet, so only they enter its per-row dispatch
# * no hydrocity code writes the sheet column, so the sheet test passes only for those rows' kinds
# (hcz_boss_sheet_kinds) & the kind gate lets every other row skip it
def _near_motion(c):
    if not c['has'](1):
        return []
    sheet = _boss_sheet(c)
    return when(c['inKinds']('hcz_boss_sheet_kinds'), [when(get('sheet').eq(sheet), [call('hcz_boss_motion')])])


def _boss_sheet(c):
    rows, z = c['rows'], c['z']
    sheet, own = rows[z['bossRow'] - 1]['sheet'], {z['bossRow'], *z['bossChildren']}
    if any((row['sheet'] == sheet) != (i + 1 in own) for i, row in enumerate(rows)):
        raise ValueError('Hydrocity big shaker rows no longer own their draw sheet')
    return sheet


def _platform_contact_head(c):
    if not c['live']('breakable-wall'):
        return [[]]

    # a column of the row obj_platform_row names
    def wall(name):
        return get(name, V.obj_platform_row)

    # ordinary walls keep their attack contact box
    breaks = all_(
        c['rowIs']('breakable-wall', index=V.obj_platform_row), wall('active') > 0, ~wall('frame').eq(2),
        zone_kinds['breakable-wall']['breaker'](),
        abs_(V.player_x - wall('x')) < wall('width') + V.collision_radius + 1,
        abs_(V.player_y - wall('y')) < wall('top') + V.collision_radius + 1,
    )
    return [when(breaks, [V.obj_i.set(V.obj_platform_row), call('hcz_wall_break')])]


# sub_218CE handles a knuckles side hit after the solid has ruled out a top or bottom contact
def _platform_side_contact(c):
    if not characters_live(c['view']) or not c['live']('breakable-wall'):
        return []
    row = V.obj_platform_row
    return when(all_(V.s3k_char.eq(CHAR['knuckles']), c['rowIs']('breakable-wall', index=row), get('frame', row).eq(2)), [
        V.obj_i.set(row), call('hcz_wall_break'), V.ground_speed.set(V.vx), V.s3k_push_side.set(0), knux.wall_break(),
    ])


# ---- the set pieces: act 2's wall chase & knuckles cutscene ----

def _story(c):
    has, acts, view, rows, z = c['has'], c['acts'], c['view'], c['rows'], c['z']
    # only act 2 has the wall chase & the knuckles cutscene
    if not has(2):
        return None
    wall_row, knux_row, button_row = z['wallRow'], z['knuxRow'], z['buttonRow']
    procedures = []

    def proc(id, body):
        procedures.append(procedure(id, body))

    # the wall's shake runs on engine/world/shake.py: its tables, request scalars & offset
    declarations = [*shake_tables(), *shake_scalars()]
    cam_left, cam_top = V.camera_x - view['halfWidth'], 0 - V.camera_y - 180
    # HCZ2_BackgroundInit: a load or respawn left of camera x $C00 & at or below camera y $500 starts the wall chase over
    starts = all_(*([V.s3k_act.eq(2)] if len(acts) > 1 else []), cam_left < 0xc00, ~(cam_top < 0x500))
    proc('hcz_wall_reset', [
        V.s3k_wall_offset.set(0), V.s3k_shake_offset.set(0), V.s3k_shake_timed.set(0), V.s3k_wall_shake_flag.set(0),
        V.s3k_wall_mode.set(add(0, starts)), put('x', 1280, wall_row), put('active', 0, wall_row),
    ])
    # each tick it moves the wall holds the constant shake, whose Do_ShakeSound test is HCZ2_WallMove's own sfx_Rumble2
    # every 16th frame
    wall_advance = [V.s3k_wall_offset.change(0 - V.obj_ax), V.s3k_shake_hold.set(1)]
    # HCZ2_WallMove: sonic at x $680 starts the wall & a constant shake (s3k_wall_shake_flag -1, Screen_shake_flag's
    # sign); it moves $E000 (0.875 px) a tick, $14000 (1.25) while sonic is past $A88, rumbling every 16th frame, until
    # its offset reaches -$600: then a 14-tick timed shake & the crash
    wall_move = [
        V.obj_ax.set(0xe000 / 65536), when(~(V.player_x < 0xa88), [V.obj_ax.set(0x14000 / 65536)]),
        when(V.s3k_wall_offset.eq(0), [when(~(V.player_x < 0x680), [V.s3k_wall_shake_flag.set(-1), *wall_advance])],
             else_=[when(floor(V.s3k_wall_offset) > -0x600, wall_advance, else_=[
                 when(V.s3k_wall_shake_flag < 0, [
                     V.s3k_wall_shake_flag.set(0), V.s3k_shake_timed.set(0xe), broadcast('sfx_crash'),
                 ]),
             ])]),
    ]
    # HCZ2BGE_WallMove sets Background_collision_flag only while sonic is in its box
    left, right, top, bottom = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'WALL_BOX', tuple, 4)
    solid = all_(~(V.player_x < left), V.player_x < right, ~(V.player_y > -top), V.player_y > -bottom)
    # CheckLeftWallDist: the moved right face pushes a sonic whose centre is beside the slab
    pushed = all_(get('active', wall_row) > 0, V.player_x < V.obj_ax, V.player_x > get('x', wall_row),
                  abs_(V.player_y + 1792) < 256)
    # * modern-sonic crush: as sub_10BA2, a push that leaves the centre (probed 4 px up) in wall-solid foreground kills;
    # a sonic the kill line already took this tick keeps that death's record
    crushed = all_(V.s3k_probe_solid, V.s3k_probe_solidity > 1, V.s3k_dead.eq(0))
    proc('hcz_wall_chase_tick', [when(V.s3k_wall_mode, [
        # HCZ2_Resize raises Events_fg_5 once the camera reaches x $C00; the background keeps its bands from then on
        when(~(cam_left < 0xc00), [
            V.s3k_wall_mode.set(0), V.s3k_shake_offset.set(0), V.s3k_shake_timed.set(0), V.s3k_wall_shake_flag.set(0),
            put('active', 0, wall_row),
        ], else_=[
            *wall_move,
            # HCZ2BGE_WallMove's ShakeScreen_Setup; HCZ2_ScreenEvent adds the offset to the drawn camera (game.py
            # view_shake)
            shake_tick(),
            put('x', 1280 - V.s3k_wall_offset, wall_row),
            put('active', add(0, solid), wall_row),
            V.obj_ax.set(1536 - V.s3k_wall_offset + V.collision_radius),
            when(pushed, [
                V.player_x.set(V.obj_ax), when(V.vx < 0, [V.vx.set(0), V.ground_speed.set(0)]),
                V.s3k_probe_x.set(V.player_x), V.s3k_probe_y.set(V.player_y + 4), call('s3k_tile_point'),
                # * the kind's number follows its name, as s3k_object_delta writes both
                when(crushed, [V.obj_current_kind.set('wall-chase'),
                               V.obj_current_kind_id.set(c['kindId']('wall-chase')), call('physics_respawn'),
                               V.s3k_death_cause.set('crush')]),
            ]),
        ]),
    ])])
    # CutsceneKnux_HCZ2 (engine/objects/cutscene_knuckles.py) lands on the Obj_CutsceneButton row
    button = {'row': button_row, 'x': rows[button_row - 1]['x'], 'y': rows[button_row - 1]['y']}
    procedures.extend(knuckles_script({'view': view}, knuckles_hcz2(half=view['halfWidth'], row=knux_row, button=button)))
    if characters_live(view):
        procedures.append(knuckles_bridge(bridge_row=_knuckles_bridge_row(c, button), button_row=button_row))
    return {'declarations': declarations, 'procedures': procedures}


# the $88 tension bridge the cutscene's button drops: act 2's one nearest the button
def _knuckles_bridge_row(c, button):
    first = c['act1Count']
    bridges = [(abs(row['x'] - button['x']), first + i + 1) for i, row in enumerate(c['rows'][first:])
               if row['kind'] == 'tension-bridge' and row.get('subtype') == 0x88]
    if not bridges:
        raise ValueError('Hydrocity act 2 has no $88 tension bridge for the knuckles cutscene')
    return min(bridges)[1]


# big shaker & the screw mobile take homing only while they can be hit; big shaker also not while a rocket fires (its
# states 3 & 4, loc_6A384's hurting $8B): the rockets orbit the body, so a dash at the centre would cross a flame; a
# badnik that is not there to hit takes none
def _target_exclusions(c):
    live, is_ = c['live'], c['is']
    rockets = [i + 1 for i, row in enumerate(c['rows']) if row['kind'] == 'boss-rocket']
    firing = [rocket_fires(n) for n in rockets]
    # the always harmful engine sits 36 px below the centre; approach the body from level or above
    below_engine = V.player_y < get('y')
    shaker = is_('big-shaker') & any_(~V.obj_boss_started, V.obj_boss_defeated, get('state') < 2, below_engine, *firing)
    screw = is_('screw-mobile') & any_(V.obj_boss_defeated, get('state') < 3)
    # a turbo spiker still hidden in its waterfall & a flung mega chopper both sit in state 3, undrawn or harmless
    unseen = is_('turbo-spiker', 'mega-chopper') & get('state').eq(3)
    return [*([not_(shaker)] if live('big-shaker') else []), *([not_(screw)] if live('screw-mobile') else []),
            not_(unseen)]


# loc_2FF2E re-arms only the released rail, for 60 ticks or 90 underwater; loc_2FF44 lets go of sonic curled
def _procedures_after_contacts(c):
    if not c['live']('conveyor'):
        return []
    p1_rearm = [put('cooldown', 60, V.obj_conveyor), when(V.in_water, [put('cooldown', 90, V.obj_conveyor)])]
    rearm = [when(V.s3k_p2_pass, [
        put('vy', V.stage_ticks + 60 + 30 * V.in_water, V.obj_conveyor),
    ], else_=p1_rearm)] if characters_live(c['view']) else p1_rearm
    return [
        procedure('hcz_conveyor_release', [
            *rearm,
            # a hurt arc keeps its own pose and must not turn into a rolling attack
            when(~V.hurt_active, [V.rolling.set(1), V.player_pose.set('jump')]),
            V.grounded.set(0), V.obj_controlled.set(0), V.obj_conveyor.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0),
            V.edge_z.set(0), V.z_prev.set(held('jump')),
        ]),
        *([procedure('hcz_conveyor_capture', _conveyor_capture(), label='catch conveyor belt')] if c['site'] else []),
    ]


# a fresh z press's edge is consumed: the next press must be a new one
def _consume_jump():
    return [V.edge_z.set(0), V.z_prev.set(held('jump'))]


def _machinery_contact(c):
    on_kind, live, z = c['onKind'], c['live'], c['z']
    fan_button, intro_bars = z['fanButton'], z['ducts']['introBars']
    return [
        on_kind('twisting-loop', [call('hcz_twist_capture')]),
        _water_wall_contact(c),
        _fan_contact(c),
        _handwheel_contact(c),
        _conveyor_contact(c),
        _bar_contact(c, intro_bars) if live('bar') else [],
        _column_contact(c),
        when(c['is']('autospin') & near(16, 64), [V.rolling.set(1)]) if live('autospin') else [],
        # a top landing latches the effect; walking beside the raised switch cannot press it
        when(all_(c['is']('button'), get('state').eq(0), get('contact_tick').eq(V.stage_ticks),
                  get('contact_face').eq(1), V.obj_standing.eq(V.obj_i), V.grounded, V.deaths.eq(V.deaths_before)), [
            when(V.obj_i.eq(fan_button), [V.obj_trigger_bits.set(1)]), put('state', 1), put('frame', 1),
            broadcast('sfx_switch'),
        ]) if live('button') else [],
    ]


# sub_2F15C skips a player whose routine is 4 or more, so a hurt sonic falls out of the airflow; the lift restores air
# boost & the z action only on a new fan family (fans side by side at one height), adapting the source's per-tick
# double_jump_flag clear so sonic homes stack to stack; sub_2F15C's asr #6 is 1.2-6 px a tick
def _fan_contact(c):
    def lift(window):
        return zone_kinds['fan']['lift'](
            window=window, height=get('y') + get('range') - V.player_y, shift=6, low=1.2, high=6,
            before=zone_kinds['fan']['handoff'](family='obj_fan_family', previous='obj_fan_family_previous'),
            after=[V.obj_fan.set(V.obj_i), V.obj_fan_ticks.change(1),
                   when(get('cooldown').eq(0), [put('cooldown', 60), broadcast('sfx_fan_small')])],
        )

    in_airflow = [abs_(V.obj_player_dx) < 24, V.player_y > get('y') - 48, V.player_y < get('y') + get('range')]
    body = [when(all_(*in_airflow, ~V.hurt_active), [lift(_fan_running())])] if c['site'] else [
        lift(all_(*in_airflow, _fan_running(), ~V.hurt_active)),
    ]
    return c['onKind']('fan', body)


def _water_wall_contact(c):
    # subtype 1 is the geyser: it lifts a sonic beside its base 8 px a tick (10 near the top) and throws him up
    geyser = [
        when(all_(get('state').eq(0), abs_(V.obj_player_dx) < 48, V.player_y > get('origin_y') + 46,
                  V.player_y < get('origin_y') + 68), [
            put('state', 1), put('timer', 96), V.obj_geyser.set(V.obj_i), V.obj_geyser_lifts.change(1),
            broadcast('sfx_splash'),
        ]),
        when(get('state').eq(1) & V.obj_geyser.eq(V.obj_i), [
            V.obj_ay.set(8), when(get('timer') < 41, [V.obj_ay.set(10)]), put('y', get('y') + V.obj_ay),
            V.player_y.set(get('y') + 56),
            *(
                [call('hcz_machinery_clear_hold_moves')] if c['site'] else [
                    V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0),
                    V.rolling.set(0), V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0),
                    V.air_dash_ticks.set(0), V.air_boost_ticks.set(0),
                ]
            ),
            V.obj_controlled.set(1), put('timer', get('timer') - 1),
            when(get('timer') < 1, [
                put('state', 2), put('active', 0), V.obj_geyser.set(0), V.obj_tunnel.set(0), V.obj_controlled.set(0),
                _launch(0, 12), V.vy.set(12), broadcast('sfx_splash'),
            ]),
        ]),
    ]
    # the other water wall slides open 8 px a tick once sonic passes it
    wall = [
        when(all_(get('state').eq(0), V.player_x > get('origin_x') + 96, V.player_x < get('origin_x') + 160,
                  abs_(V.obj_player_dy) < 64), [put('state', 1), put('timer', 32)]),
        when(get('state').eq(1), [put('x', get('x') + 8), put('timer', get('timer') - 1),
                                  when(get('timer') < 1, [put('state', 2)])]),
    ]
    return c['onKind']('water-wall', [when(get('subtype').eq(1), geyser, else_=wall)])


# loc_2F8CE: a sonic standing within 8 px of a raised hand's centre is caught on its palm, facing the throw
# loc_2F786 re-catches one who lands back on it during the top hold, keeping that cycle's timing and throw
# sub_2F878: until the hand starts sinking, a fresh z jumps clear at an unscaled 8 across and 4 up
def _handwheel_contact(c):
    available = get('state').eq(0) | (get('state').eq(2) & (get('timer') > 0))
    reset_cycle = get('state').eq(1)
    if characters_live(c['view']):
        shared = P2.obj_grab.eq(V.obj_i)
        available = available | (reset_cycle & shared)
        reset_cycle = reset_cycle & ~shared
    catchable = all_(
        V.obj_grab.eq(0), available, get('cooldown').eq(0),
        ~(_hand_offset() > 24), V.obj_standing.eq(V.obj_i), V.grounded, V.obj_controlled.eq(0), ~V.hurt_active,
        V.deaths.eq(V.deaths_before), ~(V.player_x < get('x') - 8), V.player_x < get('x') + 8,
    )
    return c['onKind']('handwheel', [
        when(catchable, [
            when(get('state').eq(0), [put('state', 1), put('timer', 19)]), V.obj_grab.set(V.obj_i), put('frame', 7),
            *_consume_jump(), broadcast('sfx_boss_roll'),
        ]),
        when(all_(V.obj_grab.eq(V.obj_i), V.edge_z, get('state') < 3), [
            V.obj_grab.set(0), V.obj_controlled.set(0), put('cooldown', 10),
            when(reset_cycle, [put('state', 0), put('frame', 6)]),
            V.vx.set(8 * get('flip')), V.ground_speed.set(V.vx), V.vy.set(4), V.grounded.set(0), V.rolling.set(0),
            V.jump_cut_possible.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0), *_consume_jump(),
        ]),
        when(V.obj_grab.eq(V.obj_i), [
            # the hand owns sonic like a belt, so no ability survives the hold
            V.player_x.set(get('x') - 2 * get('flip')), V.player_y.set(get('y') + get('top') + V.collision_radius),
            V.facing.set(get('flip')),
            *(
                [call('hcz_machinery_clear_hold_moves'), V.obj_standing.set(0), V.dash_recovery_ticks.set(0),
                 V.spin_charge.set(0)] if c['site'] else [
                    V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
                    V.obj_standing.set(0), V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0),
                    V.air_boost_ticks.set(0), V.air_dash_ticks.set(0), V.dash_recovery_ticks.set(0),
                    V.spin_charge.set(0),
                ]
            ),
        ]),
    ])


def _conveyor_contact(c):
    capture = [call('hcz_conveyor_capture')] if c['site'] else _conveyor_capture()
    # loc_30030: a fan-lifted sonic 4..20 px over the rail is taken straight to the hang point, skipping the swing
    lifted = [
        V.obj_ay.set(V.player_y - get('y')), when(~(V.obj_ay < 4) & (V.obj_ay < 20), capture),
    ]
    # loc_2FF88: a sonic that is not rising and sits up to 16 px under the hang point; a faster fall reaches its last step
    falling = [
        V.obj_ay.set(get('y') - 20 - V.player_y),
        when(all_(V.obj_ay > 0, ~(V.obj_ay > 16) | ~(V.obj_ay > 0 - V.vy), ~(V.vy > 0)), capture),
    ]
    held_on = all_(V.obj_conveyor.eq(V.obj_i), ~V.hurt_active, V.deaths.eq(V.deaths_before))
    grabbable = all_(V.obj_conveyor.eq(0), V.obj_controlled.eq(0), V.obj_grab.eq(0), get('cooldown').eq(0),
                     ~V.hurt_active, _on_conveyor())
    return c['onKind']('conveyor', [
        # sub_2FE80 holds sonic until a release: input nudges 1 px, a fresh z jumps off, else the belt carries 2 px
        when(held_on, [
            V.player_x.change(V.input_axis),
            # loc_2FF1A: the unscaled 5 (2 underwater) px/tick release keeps variable jump height & skips the belt step
            when(V.edge_z, [
                V.vx.set(0), V.vy.set(5), when(V.in_water, [V.vy.set(2)]), V.jump_cut_possible.set(1),
                call('hcz_conveyor_release'),
            ], else_=[
                V.player_x.change(2 * get('flip')),
                when(_on_conveyor(), [V.player_y.set(get('y') - 20), V.obj_conveyor_ticks.change(1)],
                     else_=[V.vx.set(0), V.vy.set(0), call('hcz_conveyor_release')]),
            ]),
        ], else_=[
            when(grabbable, [when((V.obj_fan > 0) | (V.obj_fan_previous > 0), lifted, else_=falling)]),
        ]),
    ])


# a spent bar (state 1) stays loaded & undrawn until the window reloads it, as loc_1EBAA clears its respawn bit once the
# broken bar leaves the screen
# * all six act one bars stand in +x currents, so the s3 grab window sits 20..36 px downstream of the pole
def _bar_contact(c, intro_bars):
    grabbing = all_(V.obj_bar.eq(0), get('state').eq(0), ~V.hurt_active, V.player_x > get('x') + 20,
                    ~(V.player_x > get('x') + 36), abs_(V.obj_player_dy) < get('top'))
    spent = [put('state', 1), put('visible', 0)]
    # adaptation: the two opening bars stay gone, since a spent one holds the opening current open (introOpen)
    broken = when(any_(*(V.obj_i.eq(row) for row in intro_bars)), [put('active', 0)],
                  else_=[put('state', 1), put('visible', 0)]) if intro_bars else spent
    return when(c['is']('bar') & (V.obj_bar.eq(V.obj_i) | grabbing), [
        # the grab must not also be the release
        when(V.obj_bar.eq(0), [
            V.obj_bar.set(V.obj_i), V.obj_bar_facing.set(-1), V.obj_bar_y.set(V.player_y),
            put('timer', get('subtype') % 16 * 60), *_consume_jump(),
        ]),
        put('timer', get('timer') - 1),
        when(V.edge_z | (get('timer') < 1), [
            broken, V.obj_bar.set(0), V.obj_controlled.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
            V.grounded.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0), V.z_prev.set(held('jump')),
            broadcast('sfx_hit'),
        ], else_=[
            when(held('up'), [V.obj_bar_y.change(1)]), when(held('down'), [V.obj_bar_y.change(-1)]),
            clamp('obj_bar_y', get('y') - (get('top') - 12), get('y') + (get('top') - 12)),
            # pinned 20 px downstream & facing upstream, so the hands hold the pole while the body streams with the
            # current
            V.player_x.set(get('x') + 20), V.player_y.set(V.obj_bar_y), V.facing.set(V.obj_bar_facing),
            *(
                [V.player_pose.set('bar'), call('hcz_machinery_clear_hold_moves'), V.skid_active.set(0)] if c['site']
                else [
                    V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.player_pose.set('bar'),
                    V.rolling.set(0), V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0),
                    V.air_boost_ticks.set(0), V.air_dash_ticks.set(0), V.skid_active.set(0),
                ]
            ),
        ]),
    ])


# Obj_HCZSpinningColumn sub_319AE: standing on top hands sonic to the column, which twists him 2 angle units a tick while
# his offset from its centre shrinks 1 px a tick; a fresh z leaves curled straight up at an unscaled 6.5
def _column_contact(c):
    boards = all_(V.obj_column.eq(0), V.obj_standing.eq(V.obj_i), V.grounded, V.obj_controlled.eq(0), ~V.hurt_active,
                  V.deaths.eq(V.deaths_before))
    leap = [
        V.obj_column.set(0), V.obj_controlled.set(0), V.vx.set(0), V.ground_speed.set(0), V.vy.set(6.5),
        V.grounded.set(0), V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1),
        V.air_action_used.set(0), V.air_boost_used.set(0), V.player_pose.set('jump'), V.jump_buffer.set(0),
        V.coyote_ticks.set(0), *_consume_jump(), broadcast('sfx_jump'),
    ]
    # adaptation: the offset shrinks 1 px a tick, so he winds in to the column's axis
    carry = [
        V.player_x.set(get('x') + math('cos', get('range') * (360 / 256)) * get('timer')),
        V.player_y.set(get('y') + get('top') + V.collision_radius),
        put('range', (get('range') + 2) % 256),
        call('hcz_machinery_clear_hold_moves'), V.obj_standing.set(0), V.dash_recovery_ticks.set(0),
        V.spin_charge.set(0),
    ] if c['site'] else zone_kinds['twist-carry']['carry'](
        x=get('x'), angle=get('range'), offset=get('timer'),
        y=get('y') + get('top') + V.collision_radius, step=put('range', (get('range') + 2) % 256),
    )
    twist = [
        when(get('timer') > 0, [put('timer', get('timer') - 1)]),
        *carry,
    ]
    return c['onKind']('spinning-column', [
        when(boards, [
            V.obj_column.set(V.obj_i), put('timer', floor(abs_(V.obj_player_dx))),
            put('range', 128 * (V.player_x < get('x'))), *_consume_jump(),
        ]),
        when(V.obj_column.eq(V.obj_i), [
            when(V.hurt_active | ~V.deaths.eq(V.deaths_before), [V.obj_column.set(0)], else_=[
                when(V.edge_z, leap, else_=twist),
            ]),
        ]),
    ])


# cpu tails contact for hydrocity's machinery & carriers (buttons stay p1-only)
def _machinery_contact_p2(c):
    on_kind, live, z = c['onKind'], c['live'], c['z']
    intro_bars = z['ducts']['introBars']
    pose_sync = call('s3k_player_pose_update')
    clear_hold_moves = [
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
        V.homing_active.set(0), V.stomp_active.set(0), V.boost_active.set(0),
        V.air_boost_ticks.set(0), V.air_dash_ticks.set(0),
    ]
    # p2 joins an already-rising geyser so he never consumes p1's one-shot water wall early
    geyser_p2 = on_kind('water-wall', [when(get('subtype').eq(1) & get('state').eq(1), [
        when(all_(V.obj_geyser.eq(0), V.obj_controlled.eq(0), ~V.hurt_active,
                  abs_(V.obj_player_dx) < 48, abs_(V.player_y - (get('y') + 56)) < 64), [
            call('s3k_char_clear'), V.obj_geyser.set(V.obj_i),
        ]),
        when(V.obj_geyser.eq(V.obj_i), [
            V.player_y.set(get('y') + 56), *clear_hold_moves, V.obj_controlled.set(1), pose_sync,
        ]),
    ])]) if live('water-wall') else []
    in_airflow = [abs_(V.obj_player_dx) < 24, V.player_y > get('y') - 48, V.player_y < get('y') + get('range')]
    fan_p2 = on_kind('fan', [zone_kinds['fan']['lift'](
        window=all_(*in_airflow, _fan_running(), ~V.hurt_active),
        height=get('y') + get('range') - V.player_y, shift=6, low=1.2, high=6,
        before=[call('s3k_char_clear'),
                *zone_kinds['fan']['handoff'](family='obj_fan_family', previous='obj_fan_family_previous')],
        after=[V.obj_fan.set(V.obj_i), pose_sync],
    )]) if live('fan') else []
    hand_catch = all_(
        V.s3k_sidekick.eq(1), V.obj_grab.eq(0), get('state') < 3, ~(V.stage_ticks < get('vx')),
        ~(_hand_offset() > 24), V.obj_standing.eq(V.obj_i), V.grounded, V.obj_controlled.eq(0), ~V.hurt_active,
        ~(V.player_x < get('x') - 8), V.player_x < get('x') + 8,
    )
    hand_p2 = on_kind('handwheel', [
        when(hand_catch, [
            call('s3k_char_clear'),
            when(get('state').eq(0), [put('state', 1), put('timer', 19)]),
            V.obj_grab.set(V.obj_i), put('frame', 7), *_consume_jump(), broadcast('sfx_boss_roll'),
        ]),
        when(all_(V.obj_grab.eq(V.obj_i), V.edge_z, get('state') < 3), [
            V.obj_grab.set(0), V.obj_controlled.set(0), put('vx', V.stage_ticks + 10),
            when(get('state').eq(1) & ~V.s3k_p1_obj_grab.eq(V.obj_i), [put('state', 0), put('frame', 6)]),
            V.vx.set(8 * get('flip')), V.ground_speed.set(V.vx), V.vy.set(4), V.grounded.set(0), V.rolling.set(0),
            V.jump_cut_possible.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0), *_consume_jump(), pose_sync,
        ]),
        when(V.obj_grab.eq(V.obj_i), [
            V.player_x.set(get('x') - 2 * get('flip')), V.player_y.set(get('y') + get('top') + V.collision_radius),
            V.facing.set(get('flip')), *clear_hold_moves, V.obj_standing.set(0), V.dash_recovery_ticks.set(0),
            V.spin_charge.set(0), pose_sync,
        ]),
    ]) if live('handwheel') else []
    conv_capture = [
        call('s3k_cancel_air_moves'), call('s3k_char_clear'), V.player_y.set(get('y') - 20),
        V.vx.set(0), V.vy.set(0), V.ground_speed.set(0), V.grounded.set(0), V.rolling.set(0),
        V.air_action_used.set(0), V.s3k_shield_used.set(0), V.obj_conveyor.set(V.obj_i), V.obj_controlled.set(1),
        pose_sync,
    ]
    conv_lifted = [V.obj_ay.set(V.player_y - get('y')), when(~(V.obj_ay < 4) & (V.obj_ay < 20), conv_capture)]
    conv_falling = [
        V.obj_ay.set(get('y') - 20 - V.player_y),
        when(all_(V.obj_ay > 0, ~(V.obj_ay > 16) | ~(V.obj_ay > 0 - V.vy), ~(V.vy > 0)), conv_capture),
    ]
    conv_grabbable = all_(
        V.s3k_sidekick.eq(1), V.obj_conveyor.eq(0), V.obj_controlled.eq(0), V.obj_grab.eq(0),
        ~(V.stage_ticks < get('vy')), ~V.hurt_active, _on_conveyor(),
    )
    conveyor_p2 = on_kind('conveyor', [
        when(V.obj_conveyor.eq(V.obj_i) & ~V.hurt_active, [
            V.player_x.change(V.input_axis),
            when(V.edge_z, [
                V.vx.set(0), V.vy.set(5), when(V.in_water, [V.vy.set(2)]), V.jump_cut_possible.set(1),
                call('hcz_conveyor_release'), pose_sync,
            ], else_=[
                V.player_x.change(2 * get('flip')),
                when(_on_conveyor(), [V.player_y.set(get('y') - 20), pose_sync],
                     else_=[V.vx.set(0), V.vy.set(0), call('hcz_conveyor_release'), pose_sync]),
            ]),
        ], else_=[when(conv_grabbable, [when((V.obj_fan > 0) | (V.obj_fan_previous > 0), conv_lifted, else_=conv_falling)])]),
    ]) if live('conveyor') else []
    bar_grab = all_(
        V.s3k_sidekick.eq(1), V.obj_bar.eq(0), get('state').eq(0), ~V.hurt_active, V.player_x > get('x') + 20,
        ~(V.player_x > get('x') + 36), abs_(V.obj_player_dy) < get('top'),
    )
    not_intro = ~any_(*(V.obj_i.eq(row) for row in intro_bars)) if intro_bars else 1
    bar_p2 = when(c['is']('bar') & (V.obj_bar.eq(V.obj_i) | bar_grab), [
        when(V.obj_bar.eq(0), [
            call('s3k_char_clear'), V.obj_bar.set(V.obj_i), V.obj_bar_facing.set(-1), V.obj_bar_y.set(V.player_y),
            put('vx', get('subtype') % 16 * 60), *_consume_jump(),
        ]),
        put('vx', get('vx') - 1),
        when(any_(V.edge_z, get('vx') < 1, get('state') > 0), [
            when(all_(~V.s3k_p1_obj_bar.eq(V.obj_i), get('state').eq(0), not_intro), [
                put('state', 1), put('visible', 0), broadcast('sfx_hit'),
            ]),
            V.obj_bar.set(0), V.obj_controlled.set(0), V.vx.set(0), V.vy.set(0), V.ground_speed.set(0),
            V.grounded.set(0), V.jump_buffer.set(0), V.coyote_ticks.set(0), V.z_prev.set(held('jump')), pose_sync,
        ], else_=[
            when(held('up'), [V.obj_bar_y.change(1)]), when(held('down'), [V.obj_bar_y.change(-1)]),
            clamp('obj_bar_y', get('y') - (get('top') - 12), get('y') + (get('top') - 12)),
            V.player_x.set(get('x') + 20), V.player_y.set(V.obj_bar_y), V.facing.set(V.obj_bar_facing),
            *clear_hold_moves, V.player_pose.set('bar'), V.skid_active.set(0), pose_sync,
        ]),
    ]) if live('bar') else []
    col_boards = all_(
        V.s3k_sidekick.eq(1), V.obj_column.eq(0), V.obj_standing.eq(V.obj_i), V.grounded,
        V.obj_controlled.eq(0), ~V.hurt_active,
    )
    col_leap = [
        V.obj_column.set(0), V.obj_controlled.set(0), V.vx.set(0), V.ground_speed.set(0), V.vy.set(6.5),
        V.grounded.set(0), V.rolling.set(1), V.s3k_jumping.set(1), V.jump_cut_possible.set(1),
        V.air_action_used.set(0), V.air_boost_used.set(0), V.player_pose.set('jump'), V.jump_buffer.set(0),
        V.coyote_ticks.set(0), *_consume_jump(), broadcast('sfx_char_jump'), pose_sync,
    ]
    col_twist = [
        when(get('vx') > 0, [put('vx', get('vx') - 1)]),
        *zone_kinds['twist-carry']['carry'](
            x=get('x'), angle=get('vy'), offset=get('vx'),
            y=get('y') + get('top') + V.collision_radius, step=put('vy', (get('vy') + 2) % 256),
        ),
        pose_sync,
    ]
    column_p2 = on_kind('spinning-column', [
        when(col_boards, [
            call('s3k_char_clear'), V.obj_column.set(V.obj_i), put('vx', floor(abs_(V.obj_player_dx))),
            put('vy', 128 * (V.player_x < get('x'))), *_consume_jump(),
        ]),
        when(V.obj_column.eq(V.obj_i), [
            when(V.hurt_active, [V.obj_column.set(0), pose_sync], else_=[when(V.edge_z, col_leap, else_=col_twist)]),
        ]),
    ]) if live('spinning-column') else []
    return [
        on_kind('twisting-loop', [call('hcz_twist_capture')]) if c['has'](2) else [],
        geyser_p2, fan_p2, hand_p2, conveyor_p2, bar_p2, column_p2,
        when(c['is']('autospin') & near(16, 64), [V.rolling.set(1)]) if live('autospin') else [],
    ]


# clear cpu tails's carrier state outside the player-2 swap on reset, respawn or exit from mode 1
def _reset_partner(c):
    if not characters_live(c['view']):
        return []
    twist = [P2[name].set(0) for name in ('hcz_twist', 'hcz_twist_entry', 'hcz_twist_stage', 'hcz_twist_progress',
                                          'hcz_twist_speed')] if c['has'](2) else [P2.hcz_twist.set(0)]
    return [
        P2.obj_controlled.set(0), P2.obj_tunnel.set(0), P2.obj_tunnel_previous.set(0), P2.obj_tunnel_fan.set(0),
        *twist, P2.obj_geyser.set(0), P2.obj_bar.set(0), P2.obj_bar_facing.set(1), P2.obj_bar_y.set(0),
        P2.obj_grab.set(0), P2.obj_column.set(0), P2.obj_conveyor.set(0),
        P2.obj_fan.set(0), P2.obj_fan_previous.set(0), P2.obj_fan_family.set(0), P2.obj_fan_family_previous.set(0),
        P2.obj_player_pose.set(''), P2.obj_player_pose_object.set(0), P2.obj_player_pose_ticks.set(0),
    ]


def _after_window(c):
    boss2 = for_act(c['acts'], 2, [call('hcz_boss2_motion')])
    if not characters_live(c['view']):
        return boss2
    broken_wall = when(all_(
        P2.obj_standing > 0, c['rowIs']('breakable-wall', index=P2.obj_standing), get('active', P2.obj_standing).eq(0),
    ), [P2.obj_standing.set(0), P2.grounded.set(0)]) if c['live']('breakable-wall') else []
    return [boss2, broken_wall, when(~(V.s3k_sidekick.eq(1) | V.s3k_sidekick.eq(CARRY)), _reset_partner(c))]


# the bosses' contacts are their own (hcz_boss_contacts, hcz_boss2_contacts), so the badnik test leaves them out;
# sidekick builds the cpu sidekick's pass (enemyContactP2), where the live player is tails
def _badnik_contact(c, *, sidekick):
    live, is_, on_kind, attacking = c['live'], c['is'], c['onKind'], c['attacking']
    struck = all_(get('enemy').eq(1), ~is_(*(kind for kind in ['big-shaker', 'screw-mobile'] if live(kind))),
                  near(22, 22) | V.hit_request.eq(V.obj_i))
    # an inflated pointdexter hurts even an attacking sonic; the rest are defeated
    spiked = all_(is_('pointdexter'), get('frame').eq(2), V.obj_invincibility_ticks.eq(0))
    # a destroyed spiker takes its unfired shell (the row before) w/ it
    hurt_now = row_damage(c['site'] and not sidekick)
    attacked = when(spiked, [*hurt_now, V.hit_request.set(0)],
                    else_=[on_kind('turbo-spiker', [put('active', 0, V.obj_i - 1)]), call('s3k_object_defeat')])
    # a swimming or leaping mega chopper bites on & keeps its player (loc_8813A's $44: state 2 sonic, 4 the sidekick),
    # every other badnik hurts him
    stamp = put('range', V.stage_ticks)
    bite = [put('state', 4), put('timer', 0), stamp] if sidekick else [put('state', 2), put('timer', 0),
                                                                      V.obj_shakes.set(0)]
    bitten = when(is_('mega-chopper'), [when(get('state') < 2, bite)], else_=hurt_now)
    touch = when(struck, [
        when(attacking(), [attacked], else_=[
            bitten,
            # loc_556E4: a jawz that is not attacked bursts into a harmful blast, so it is gone either way
            on_kind('jawz', [V.obj_effect_type.set(4), call('s3k_spawn_effect'), put('active', 0)]),
        ]),
    ])
    if sidekick:
        # tails shakes his chopper off rolling or hurt (the cpu pad has no shake); it rides him otherwise, stamped
        # w/ the tick so _mega_chopper_motion can tell a chopper this pass no longer reaches
        on_tails = [stamp, *_chopper_attached(any_(V.rolling, *_chopper_hurt()), _chopper_fling())]
        touch = when(is_('mega-chopper') & get('state').eq(4), on_tails, else_=[touch])
    return [when(c['inKinds']('hcz_enemy_kinds'), [touch])]


def _enemy_contact(c):
    return _badnik_contact(c, sidekick=False)


def _enemy_contact_p2(c):
    return _badnik_contact(c, sidekick=True)


# the rows the source draws in front of sonic & the high plane: a priority word under sonic's $100 w/ the art_tile
# high bit (Obj_StillSprite's word_2B968 frames & the end boss's ArtTile_HCZEndBoss parts)
# detail: zones/hydrocity/docs/NOTES.md#FRONT_STILL_FRAMES
# * the wave splash stays behind the terrain (README.md, Water presentation); low rows ahead of sonic (the hand
# launcher's closed hand & the water rush at $80) & high rows behind him (big shaker, the badniks) keep pass 0
FRONT_STILL_FRAMES = read_table('zones/hydrocity/assets/tables/objects-registry.json', 'FRONT_STILL_FRAMES', set, 8)
FRONT_KINDS = {'boss2-platform', 'boss2-whirl', 'boss2-ripple', 'boss2-splash'}


# big shaker's $280 children that draw under its body (_draw_passes)
UNDER_BODY_KINDS = ['boss-engine', 'boss-propeller']


def _front(row):
    return row['kind'] in FRONT_KINDS or (row['kind'] == 'still-sprite' and row['frame'] in FRONT_STILL_FRAMES)


# rear bubbles (pass 1) precede the boss & front bubbles & rows (pass 2) follow sonic; freed animals draw in pass 1 &
# their score in pass 2; big shaker's UNDER_BODY_KINDS in pass 3 right after pass 1; every other row in pass 0
# detail: zones/hydrocity/docs/NOTES.md#_draw_passes
# * the column (loc_6A51E) & the engine (Obj_HCZMiniboss_Engine) run after the body at its $280, so pass 3 draws them
# under it in order (engine, then column) & over the $300 rear bubbles, which pass 0's last-on-top order wouldn't
def _draw_passes(c):
    rows, z, has, acts = c['rows'], c['z'], c['has'], c['acts']
    bubble_sheet = rows[z['firstBossBubble'] - 1]['sheet']
    bubble_pass = get('sheet', V.obj_row).eq(bubble_sheet) * (2 - (get('vx', V.obj_row) < 0))
    under_body = []
    if has(1):
        bubble_pass = bubble_pass + c['inKinds']('hcz_under_body_kinds', get('kind_id', V.obj_row)) * 3
        # the extra walk runs only while boss.py's _engine_motion & _propeller_motion can show a row
        under_body = for_act(acts, 1, [when(V.obj_boss_started & ~V.obj_boss_defeated, [
            V.obj_draw_pass.set(3), call('s3k_objects_draw'),
        ])])
    return {
        'condition': V.obj_draw_pass.eq(bubble_pass + animal_pass() + get('front', V.obj_row) * 2),
        'before': [receive('hcz_objects_bubble_rear', 'boss_bubble_rear_render',
                           [V.obj_draw_pass.set(1), call('s3k_objects_draw'), under_body])],
        'after': [receive('hcz_objects_bubble_front', 'boss_bubble_front_render',
                          [V.obj_draw_pass.set(2), call('s3k_objects_draw')])],
    }


def _metadata(c):
    z = c['z']
    return {
        'boss': {
            'hitPoints': 6, 'hitCooldownTicks': 32, 'originalPlacement': True,
            'motion': 'source dive pattern, floor sweeps, staged rocket orbit and controlled propeller cycle; widescreen '
                      'arena and defeat presentation adapted',
            'defeatTicks': 180,
            'bubbles': {
                'slots': 30, 'spawnPhase': 12, 'flickerTicks': 32, 'fadeTicks': 32, 'horizontalAcceleration': 0.25,
                'verticalEase': 0.5,
                'source': 'skdisasm ChildObjDat_48BD6 and sub_48874; deterministic initial offsets and two renderer '
                          'passes adapted',
            },
        },
        'boss2': z['boss2']['metadata'] if z['boss2'] is not None else None,
    }


# hydrocity's object descriptor for engine/objects/runtime.py: both acts' kinds & their row setup, the ducts (machinery.py),
# big shaker (boss.py), the screw mobile (boss2.py), act 2's wall chase & knuckles cutscene, and its draw policy
HYDROCITY = {
    'kinds': KINDS,
    'kindOf': _kind_of,
    'enemies': ENEMIES,
    # the animals a defeat frees (engine/objects/animals.py): HCZ's byte_2C7BA pair, type 0 w/ PLC_Animals_HCZ's Rabbit at
    # ArtTile_Animals1 & type 3 w/ its Seal at ArtTile_Animals2
    'animals': [{'type': 0, 'art': 'animal-rabbit'}, {'type': 3, 'art': 'animal-seal'}],
    # the cutscene knuckles row draws on its own sprite (presentation.py), not in the object pool
    'invisible': ['autospin', 'conveyor', 'tension-bridge', 'water-drop', 'twisting-loop', 'wall-chase', 'knuckles'],
    'solidKinds': ['block', 'fan-base', 'rush-block', 'breakable-wall', 'door', 'snake-block', 'spinning-column',
                   'wall-chase', 'egg-capsule', 'capsule-button'],
    'faceKinds': ['button'],
    # buttons are solid boxes like s3's SolidObjectFull, so sonic stands anywhere over one plus his width
    'fullTopKinds': ['button'],
    'platformKinds': ['platform', 'bridge', 'handwheel', 'tension-bridge', 'boss2-platform'],
    'initRow': _init_row,
    'childRows': _child_rows,
    'pools': _pools,
    'tailRows': _tail_rows,
    'reach': _reach,
    'retained': _retained,
    'setup': _setup,
    'checkFill': _check_fill,
    'draw': DRAW,
    'declarationsAfterSprings': _declarations_after_springs,
    'machinery': lambda c: c['z']['ducts'],
    'poses': _poses,
    'homeResets': _home_resets,
    'resetState': _reset_state,
    'poseReset': _pose_reset,
    'resetTail': lambda c: [
        *([call('hcz_boss2_reset'), knuckles_button_reset(c['view'], c['z']['buttonRow'])] if c['has'](2) else []),
        *_reset_partner(c),
    ],
    'spawnProjectile': _spawn_projectile,
    'spawnEffectHead': _spawn_effect_head,
    'spawnEffectTail': _spawn_effect_tail,
    'proceduresAfterEffects': _procedures_after_effects,
    'enemyMotion': _enemy_motion,
    'machineryMotion': _machinery_motion,
    'boss': lambda c: c['z']['boss'],
    'respawnHead': _respawn_head,
    # the level restart frees the end sign & its stub (engine/objects/end_sign.py), then act 2's cutscene & end boss
    'respawnTail': lambda c: [SIGN['objects']['respawnTail'](c),
                              for_act(c['acts'], 2, [call('s3k_cutscene_respawn'), call('hcz_boss2_respawn')]),
                              *_reset_partner(c)],
    'rowEach': lambda c: when(c['is']('boss-bubble'), [call('hcz_boss_bubble_motion')]),
    'projectileHead': _projectile_head,
    'projectileTail': _projectile_tail,
    'nearMotion': _near_motion,
    # the screw mobile & capsule move once per tick by row number
    'afterWindow': _after_window,
    'platformContactHead': _platform_contact_head,
    'platformSideContact': _platform_side_contact,
    # the cutscene knuckles' state (engine/objects/cutscene_knuckles.py)
    'knuckles': knuckles_state,
    'story': _story,
    'targetExclusions': _target_exclusions,
    'recheckTargetExclusions': True,
    'boss2': lambda c: c['z']['boss2'],
    'proceduresAfterContacts': _procedures_after_contacts,
    'machineryContact': _machinery_contact,
    'machineryContactP2': _machinery_contact_p2,
    'enemyContact': _enemy_contact,
    # the sidekick's pass keeps a mega chopper's bite on tails (engine/objects/runtime.py enemyContactP2)
    'enemyContactP2': _enemy_contact_p2,
    # sub_37914: a drop that touches sonic splashes at once
    'contactsDrop': lambda c: [
        when(all_(c['is']('projectile'), get('state').eq(6), near(12, 20)), [
            put('state', 8), put('timer', 10), put('vy', 0),
        ]) if c['has'](2) else [],
    ],
    # a belt hold persists across ticks; the fan flag also remembers last tick for the lifted catch
    'contactsHead': lambda c: [V.obj_fan_previous.set(V.obj_fan), V.obj_fan.set(0)],
    # conveyor spikes use s3 touch size $B (8 px half extents) plus sonic's 8 px half width & 11 px body
    'damageKinds': lambda c: [c['is']('conveyor-spike') & near(16, 19)] if c['live']('conveyor-spike') else [],
    'afterContactsP2': lambda c: for_act(c['acts'], 1, [call('hcz_boss_contacts')], [call('hcz_boss2_contacts')]),
    'afterContacts': lambda c: [
        for_act(c['acts'], 1, [call('hcz_boss_contacts')], [call('hcz_boss2_contacts')]),
        # a hit anywhere in the pass releases the belt like s3's routine >= 4 check; a respawn just drops it
        when(V.obj_conveyor > 0, [
            when(V.deaths.eq(V.deaths_before), [when(V.hurt_active, [call('hcz_conveyor_release')])],
                 else_=[V.obj_conveyor.set(0)]),
        ]) if c['live']('conveyor') else [],
    ],
    'drawPasses': _draw_passes,
    'front': _front,
    # CutsceneKnux_HCZ2's actor, which presentation.py draws
    'zoneRows': lambda c: {'knuxRow': c['z']['knuxRow']},
    'metadata': _metadata,
}


# decoded: each built act's placements & collision by 'act1' / 'act2' (index.py reads it once per compose); acts: the
# held acts, a single-act build keeping only its rows, kinds & art beside the shared pools (act 2's rows follow act 1's,
# under the h2- intake names); pin: rows.pin.json; tier: the archive tier's levers; ui_root: the generated art's root
def create_hydro_objects(*, view, acts, catalog, decoded, pin=None, tier, ui_root):
    placements = {act: decoded[act_names(act)['key']]['placements'] for act in acts}
    mappings = (1, 3) if characters_live(view) else (1,)
    draw = {**DRAW, 'pieceFrames': [f'{frame}-p{piece}' for frame in mappings for piece in range(8)]}
    return create_objects(zone={**HYDROCITY, 'draw': draw}, manifest=manifest, view=view, acts=acts, placements=placements,
                          assets=catalog['objects'], act2_assets=catalog['act2']['objects'], pin=pin, tier=tier,
                          art_root=node_resolve(ui_root, 'object-cuts'), oneup=catalog['polish']['oneUp'])
