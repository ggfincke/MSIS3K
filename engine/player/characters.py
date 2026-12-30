# engine/player/characters.py
# the playable characters' interface: modes, the per-character switch, the player record & its swap, and the seams

from typing import NotRequired, TypedDict

from engine.player import assist, knuckles as knux, sidekick, sidekick_ai, super_forms, tails
from engine.core.blocks import V, call, chunked, list_, named, procedure, stop, when
from engine.core.js_compat import flatten_truthy
from engine.objects.dispatch import list_writes, statement_nodes
from engine.objects.kinds import CARRIER_STATE
from engine.player.physics import buffered_jump, coyote_jump

# the characters (Player_mode's order, s3k_char) & the title's modes (Player_option's order, s3k_character)
# detail: engine/NOTES.md#characters
CHAR = {'sonic': 0, 'tails': 1, 'knuckles': 2}
MODE = {'sonic_tails': 0, 'sonic': 1, 'tails': 2, 'knuckles': 3}
# the CHARACTER row's label per mode
MODE_LABELS = ['SONIC & TAILS', 'SONIC', 'TAILS', 'KNUCKLES']
# * sonic & tails, s3k's own first option; a sonic-alone run (mode 1) still plays trace-identical to the pre-characters
#   engine, and a tape that needs it presets s3k_character 1 at tick 1
MODE_DEFAULT = MODE['sonic_tails']
# turbowarp's local storage key (namespace msis3, beside the options)
STORAGE_KEY = 's3k_character'
# the jump's dry & wet impulse per character: Tails_Jump's $680 is the port's 6.5 (4.5 wet), Knux_Jump's $600 scales the
# same way (6.0) & keeps the port's wet ratio; sonic's dry 6.875 ($6E0) is the port's raised jump (engine/README.md)
JUMP = {'sonic': (6.875, 4.5), 'tails': (6.5, 4.5), 'knuckles': (6.0, 6.0 * 4.5 / 6.5)}

# one pose's frames by facing, each a costume name of the characters sprite
class CharacterAnimation(TypedDict):
    left: list[str]
    right: list[str]
    ticksPerFrame: int
    # the first right/left pair in the compact sprite's local frame list
    firstFrame: NotRequired[int]


# one character's section of assets/characters-catalog.json, catalog['polish']['characters'][name] (engine/zone_entry.py)
class CharacterCatalog(TypedDict):
    # the characters sprite's costume entries, in assets/player-catalog.json's entry shape
    costumes: list[dict]
    # by <name>_<pose> (tails_idle, knuckles_glide, ...)
    animations: dict[str, CharacterAnimation]
    # the hud's life icon entry
    lifeIcon: dict
    # the character's own sound records, which join every zone's sounds (engine/zone_entry.py); tails' flight rips
    sounds: NotRequired[list[dict]]


# the record scalars every character shares, declared w/ the player's state: the character, its move state
# (double_jump_flag: tails 1 fly; knuckles 1 glide, 2 fall, 3 slide, 4 climb, 5 ledge), its timer, the attack it
# holds (1 knuckles' glide & slide break, 2 tails' flying cone) & its jump impulses
CHAR_STATE = {'s3k_char': 0, 's3k_char_state': 0, 's3k_char_timer': 0, 's3k_char_attack': 0,
              's3k_char_jump_dry': JUMP['sonic'][0], 's3k_char_jump_wet': JUMP['sonic'][1]}
# the cpu pad's held actions s3k_p2_enter feeds into s3k_held_* (no boost: tails has none)
CPU_ACTIONS = ['left', 'right', 'up', 'down', 'jump']
# the sidekick's shared scalars, declared w/ the game: s3k_sidekick (0 none, 1 cpu, 2 fly-in, 3 zone-scripted,
# 4 carrying, 5 parked), the second player's pass (1 between s3k_p2_enter & _leave), the cpu pad, Tails_CPU_routine
# ($0-$18), its flight timer, the assist & the contact stamp
SIDEKICK_STATE = {'s3k_sidekick': 0, 's3k_p2_pass': 0, **{'s3k_cpu_held_' + action: 0 for action in CPU_ACTIONS},
                  's3k_cpu_routine': 0, 's3k_cpu_flight_timer': 0, 's3k_assist': 0, 's3k_contact_stamp': 0}
# the gameplay actions the swap stores for the first player while the cpu's pad holds them
HELD_ACTIONS = [*CPU_ACTIONS, 'boost']
# each object pose names tails' and knuckles' animations; a pose left out keeps the character's own draw
# detail: engine/NOTES.md#characters
OBJECT_POSES = {
    'twirl': ('roll', 'roll'), 'wireCage': ('roll', 'roll'),
    'hang': ('hang', 'hang'), 'vineGrip': ('fly', 'fall'), 'conveyor': ('hang', 'hang'), 'bar': ('fly', 'fall'),
    'fan': ('fly', 'fall'), 'boss-whirlpool': ('fly', 'fall'),
    'current': ('swim', 'glide'), 'slide': ('skid', 'slide'), 'column': ('idle', 'idle'),
    'hollowTree': ('run', 'run'), 'hand': ('run', 'run'),
}


# OBJECT_POSES by stand-in for a character (0 tails, 1 knuckles): each animation w/ the test that rec holds one of its
# poses, as (animation, test) pairs
def object_pose_tests(rec, character, enabled=None):
    by_animation = {}
    for pose, names in OBJECT_POSES.items():
        if enabled is not None and pose not in enabled:
            continue
        by_animation.setdefault(names[character], []).append(pose)
    tests = []
    for animation, poses in by_animation.items():
        held = rec.obj_player_pose.eq(poses[0])
        for pose in poses[1:]:
            held = held | rec.obj_player_pose.eq(pose)
        tests.append((animation, held))
    return tests

# the objects-owned player scalars the record swaps (those a build declares): the shield, the stand & carriers, the
# boss's hold, invincibility, the path & platform sides, priority, the giant ring's hold & the object pose
OBJECT_PLAYER = [
    'obj_shield', 'obj_standing', *CARRIER_STATE, 'obj_boss_controlled', 'obj_boss_capture_cooldown',
    'obj_invincibility_ticks', 'obj_path_cursor', 'obj_path_plane', 'obj_path_side', 'obj_path_saved_row',
    'obj_platform_row', 'obj_platform_top', 's3k_player_priority', 's3k_ring_hold', 'obj_player_pose',
    'obj_player_pose_ticks', 'obj_player_pose_facing', 'obj_player_pose_object', 'obj_player_anchor_x',
    'obj_player_anchor_y', 's3k_player_hold',
]
# the object pass's scratch the player's substeps write (s3k_platform_contact w/ its solid box & crush,
# s3k_directional_face & the effect spawn)
_OBJECT_SCRATCH = [
    'obj_ax', 'obj_ay', 'obj_i', 'obj_j', 'obj_phase', 'obj_effect_type', 'obj_projectile_slot', 'obj_platform_i',
    'obj_solid_ox', 'obj_solid_oy', 'obj_solid_dy', 'obj_current_kind', 'obj_current_kind_id',
    'obj_face_row', *('obj_face_' + id for id in ['active', 'best', 'bottom', 'dx', 'dy', 'half_x', 'index', 'kind',
                                                  'ox', 'oy', 'result', 'step_x', 'step_y', 'time', 'top', 'top_x',
                                                  'x', 'y']),
]
# what both players share, never swapped: the run (rings, lives, score, the checkpoint, deaths & the death record),
# the object pass's scratch & the sidekick's own state; a zone adds its own through its physics descriptor's shared
# * hfr_prev_player_[xy] is the display-rate blend's record of player 1, which knuckles' ledge writes (engine/player/knuckles.py)
SHARED = frozenset([
    'hfr_prev_player_x', 'hfr_prev_player_y',
    'rings', 'lives', 'score', 'deaths', 's3k_respawns', 's3k_life_flags', 'ring_loss', 'checkpoint_x', 'checkpoint_y',
    'checkpoint_facing', 's3k_checkpoint_plane', 's3k_death_x', 's3k_death_y', 's3k_death_cause', 's3k_death_object',
    's3k_death_plane', *_OBJECT_SCRATCH, 's3k_character', *SIDEKICK_STATE, *sidekick.STATE, *sidekick_ai.STATE,
    *assist.STATE, 's3k_gravity', 's3k_super_chord',
])


# the separate &k campaign opts into the same roster on stock scratch
def characters_live(view):
    return view['runtimeTarget']['runtime'] == 'turbowarp' or view.get('mhzCharacters') is True


# the live player's y_radius in the source: $13 standing, tails $F, & $E in a roll. the engine's collision_radius is one
# size w/ the same feet, so a source centre sits higher by the difference
def source_radius(chars):
    standing = 19 - 4 * V.s3k_char.eq(CHAR['tails']) if chars else 19
    return standing + (14 - standing) * V.rolling


# the runtime switch on the live character (s3k_char): sonic's blocks, else tails' or knuckles' (None: nothing)
# * sonic's branch holds his blocks unchanged, so a sonic run takes today's path
def by_char(sonic, tails=None, knuckles=None):
    others = when(V.s3k_char.eq(CHAR['tails']), tails or [], else_=knuckles or [])
    return when(V.s3k_char.eq(CHAR['sonic']), sonic, else_=others)


class PlayerRec:
    """One player's record by prefix: rec.player_x reads the live player's ('') or a stored copy's ('s3k_p2_').

    The live player is the first one outside the swap (s3k_p2_enter .. s3k_p2_leave) and the second inside it, so
    the renderers, which run outside it, read the first through PlayerRec('') & the second through PlayerRec('s3k_p2_').
    A shared id (SHARED) has no stored copy, so a prefixed record refuses it.
    """

    def __init__(self, prefix=''):
        self.prefix = prefix

    def __getattr__(self, id):
        if id.startswith('__'):
            raise AttributeError(id)
        return self[id]

    def __getitem__(self, id):
        return V[self.id(id)]

    # the variable id rec holds id under
    def id(self, id):
        if self.prefix and id in SHARED:
            raise ValueError(id + ' is shared by both players, so ' + self.prefix + id + ' does not exist')
        return self.prefix + id


P1 = PlayerRec('')
P2 = PlayerRec('s3k_p2_')


# begin_stage's derivation from the picked mode (consumed at the stage start, so a tape's tick-1 preset starts it):
# player 1's character (mode 2 tails, 3 knuckles, else sonic), the cpu sidekick (mode 0), the character's jump & no
# tails assist
def stage_start():
    jumps = [[V.s3k_char_jump_dry.set(JUMP[name][0]), V.s3k_char_jump_wet.set(JUMP[name][1])] for name in CHAR]
    return [
        V.s3k_char.set(CHAR['sonic']),
        when(V.s3k_character.eq(MODE['tails']), [V.s3k_char.set(CHAR['tails'])]),
        when(V.s3k_character.eq(MODE['knuckles']), [V.s3k_char.set(CHAR['knuckles'])]),
        V.s3k_sidekick.set(0), when(V.s3k_character.eq(MODE['sonic_tails']), [V.s3k_sidekick.set(1)]),
        by_char(jumps[0], jumps[1], jumps[2]), assist.reset(),
        # the poll masks boost by s3k_char, so the keys are read again under the picked one before physics_reset records
        # them: a boost key held through a switch back to sonic is no press on his first tick
        call('s3k_input_poll'),
    ]


# a seam's procedure: the toolkit refuses an empty body, so a seam no character fills yet returns at once
def _seam(id, body):
    return procedure(id, flatten_truthy(body) or [stop('this script')])


# the seams' procedures the physics calls (engine/player/physics.py, engine/player/collision.py), each dispatching to the character's
# module; c is {view}. the air start keeps sonic's buffered jump ahead of the character's own press, as his list does
def _seam_procedures(c):
    def seam(id, part):
        return _seam(id, [by_char([], getattr(tails, part)(c), getattr(knux, part)(c))])

    return [
        seam('s3k_char_tick', 'tick'),
        procedure('s3k_char_air_start', [when(buffered_jump(), coyote_jump(), else_=[
            by_char([], tails.air_start(c), knux.air_start(c)),
        ])]),
        seam('s3k_char_after_steps', 'after_steps'),
        seam('s3k_char_pose', 'pose'),
        # the pose step of a tick that replaced physics_tick: a carrier, a hold or the results (engine/game.py)
        seam('s3k_char_carried_pose', 'carried_pose'),
        seam('s3k_char_landing', 'landing'),
        # sonic never holds a character state, so the physics calls the clear for tails & knuckles alone
        procedure('s3k_char_clear', [
            V.s3k_char_state.set(0), V.s3k_char_timer.set(0), V.s3k_char_attack.set(0),
            by_char([], tails.clear(c), knux.clear(c)),
        ]),
    ]


# the physics part's share (engine/player/collision.py create_player_physics): the characters' record scalars & the seams,
# plus what finish reads back: the zone's own shared ids (its physics descriptor's shared)
def physics_part(view, shared=()):
    c = {'view': view}
    state = {**CHAR_STATE, **tails.STATE, **knux.STATE}
    return {
        'declarations': [{'id': id, 'kind': 'variable', 'name': id, 'initialValue': value} for id, value in state.items()],
        'procedures': _seam_procedures(c),
        'characters': {'shared': list(shared)},
    }


# the game part's share (engine/game.py create_game): the mode & the sidekick's shared state, its tick & spawn, the
# tails assist's hold of sonic & the mode's save; c is engine/game.py's
def game_part(c):
    state = {'s3k_character': MODE_DEFAULT, 's3k_character_raw': '', **SIDEKICK_STATE, **sidekick.STATE,
             **sidekick_ai.STATE, **assist.STATE}
    if c['view']['runtimeTarget']['runtime'] != 'turbowarp':
        del state['s3k_character_raw']
    return {
        'declarations': [*(named(id, value) for id, value in state.items()),
                         *(list_(id, items) for id, items in sidekick_ai.LISTS.items())],
        'procedures': [
            _seam('s3k_sidekick_tick', sidekick.tick(c)), _seam('s3k_sidekick_spawn', sidekick.spawn(c)),
            _seam('s3k_assist_input', assist.air_input(c)), procedure('s3k_assist_hold', assist.hold_tick()),
        ],
    }


# ---- the record & its swap, over a composed zone's parts ----

_PART_DECLARATIONS = (('physics', 'declarations'), ('game', 'declarations'), ('objects', 'declarations'),
                      ('presentation', 'stageDeclarations'), ('audio', 'stageDeclarations'))


class _Composed:
    """A composed zone's parts as the record reads them, each index built once.

    It holds every stage declaration by id (the first, as the build keeps one owner), every procedure by id & the
    shared ids: SHARED plus the zone's own (its physics descriptor's shared, carried in the physics part's share).
    """

    def __init__(self, parts):
        self.parts = parts
        self.declared, self.procedures = {}, {}
        for part, key in _PART_DECLARATIONS:
            for declaration in parts[part][key]:
                self.declared.setdefault(declaration['id'], declaration)
        for part in ('physics', 'game', 'objects', 'presentation', 'audio'):
            for entry in parts[part].get('procedures') or []:
                self.procedures.setdefault(entry['id'], entry)
        self.shared = SHARED | set((parts['physics'].get('characters') or {}).get('shared', []))

    # the procedures root reaches through its calls, root first
    def reached(self, root):
        seen, pending = {}, [root]
        while pending:
            id = pending.pop(0)
            if id in seen or id not in self.procedures:
                continue
            seen[id] = self.procedures[id]
            pending += [node['procedureId'] for node in statement_nodes(seen[id]['file']['body']['blocks'])
                        if node.get('nodeKind') == 'procedureCall']
        return list(seen.values())

    # the variable ids root & every procedure it reaches write, in first-written order
    def written(self, root):
        writes = {}
        for entry in self.reached(root):
            for node in statement_nodes(entry['file']['body']['blocks']):
                if node.get('opcode') in ('data_setvariableto', 'data_changevariableby'):
                    writes.setdefault(node['fields'][0]['value']['value']['id'], None)
        return list(writes)

    def record(self):
        declared = self.declared
        physics = [d['id'] for d in self.parts['physics']['declarations'] if d['kind'] == 'variable']
        ids = dict.fromkeys([*physics, *(id for id in OBJECT_PLAYER if id in declared), *self.written('s3k_kill_clear')])
        return [id for id in ids if id not in self.shared and declared.get(id, {}).get('kind') == 'variable']

    # * every scalar physics_tick can write is in the record or shared, so the swap leaves no player state behind;
    # lists never swap, so each list it writes must be the object pool's (the objects part's) or the zone's shared
    def check(self, record):
        known = set(record) | self.shared
        loose = [id for id in self.written('physics_tick') if id not in known]
        objects = {d['id'] for d in self.parts['objects']['declarations'] if d['kind'] == 'list'}
        lists = sorted(id for id in list_writes(self.reached('physics_tick')) if id not in objects | self.shared)
        if loose or lists:
            raise ValueError('physics_tick writes ' + ', '.join([*loose, *lists]) + ', which are neither in the player '
                             'record nor shared (engine/player/characters.py OBJECT_PLAYER & SHARED, or the zone physics '
                             'descriptor shared)')


def record_ids(parts):
    """The ids a player's record swaps, over a composed zone's parts, in declaration order.

    They are the physics part's scalars, OBJECT_PLAYER and every scalar the kill's clears write (s3k_kill_clear: the
    carriers' holds through s3k_machinery_reset & the zone's releases), less SHARED & the zone's own shared ids.
    """
    return _Composed(parts).record()


# the swap: s3k_p2_enter stores the first player in s3k_p1_* & loads the second w/ the cpu pad as the held actions,
# s3k_p2_leave stores the second back & reloads the first, s3k_p2_clone copies the live player into the second's record
def _swap(record, declared):
    def copies(prefix):
        return [named(prefix + id, declared[id].get('initialValue', 0)) for id in record]

    def transfer(name, source, destination):
        return chunked(name, [V[destination + id].set(V[source + id]) for id in record])

    pad = [named('s3k_p1_held_' + action, False) for action in HELD_ACTIONS]
    save_p1 = 's3k_save_live_to_p1'
    load_p2 = 's3k_load_p2_to_live'
    load_p1 = 's3k_load_p1_to_live'
    enter = [
        call(save_p1), call(load_p2),
        *(V['s3k_p1_held_' + action].set(V['s3k_held_' + action]) for action in HELD_ACTIONS),
        *(V['s3k_held_' + action].set(V['s3k_cpu_held_' + action]) for action in CPU_ACTIONS),
        V.s3k_held_boost.set(0), V.s3k_p2_pass.set(1),
    ]
    leave = [
        call('s3k_save_live_to_p2'), call(load_p1),
        *(V['s3k_held_' + action].set(V['s3k_p1_held_' + action]) for action in HELD_ACTIONS), V.s3k_p2_pass.set(0),
    ]
    return {
        'declarations': [*copies('s3k_p1_'), *copies('s3k_p2_'), *pad],
        'procedures': [procedure('s3k_p2_enter', enter), procedure('s3k_p2_leave', leave),
                       *transfer(save_p1, '', 's3k_p1_'), *transfer(load_p2, 's3k_p2_', ''),
                       procedure('s3k_p2_clone', [call('s3k_save_live_to_p2')]),
                       *transfer('s3k_save_live_to_p2', '', 's3k_p2_'), *transfer(load_p1, 's3k_p1_', '')],
    }


# engine/compose.py's last step: a characters build's record checked & its swap added to the physics part; a build w/o
# the characters passes through, and a characters build whose physics missed its view (no physics_part share) raises
def finish(parts, view):
    if not characters_live(view):
        return parts
    if 'characters' not in parts['physics']:
        raise ValueError('A characters build composes its physics w/ its view (engine/player/collision.py create_player_physics)')
    # game fragments own optional control locks. build the form check only once those declarations are known
    zone_id = parts['physics']['characters'].get('zoneId')
    if super_forms.enabled(zone_id) and zone_id != 'doomsday':
        declared = {entry['id'] for entry in parts['game']['declarations']}
        parts['physics']['procedures'].append(super_forms.tick(zone_id, declared))
    composed = _Composed(parts)
    record = composed.record()
    composed.check(record)
    swap = _swap(record, composed.declared)
    # a character's cue no part declares yet (its sound lands w/ the art units' audio) still gets its broadcast
    cues = [{'id': id, 'kind': 'broadcast', 'name': id} for id in knux.CUES if id not in composed.declared]
    physics = parts['physics']
    physics.pop('characters')
    physics['declarations'] = [*physics['declarations'], *swap['declarations'], *cues]
    physics['procedures'] = [*physics['procedures'], *swap['procedures']]
    return parts
