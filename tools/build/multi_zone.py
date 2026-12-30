# tools/build/multi_zone.py
# merge the composed zones of the multi-zone project into one stage & one set of targets, w/ each zone's compare map

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import NotRequired, TypedDict

ROOT = Path(__file__).resolve().parents[2]
# run as a script, python puts tools/build/ first on the path; the twins import as engine.<module> from the repo root
if __name__ == '__main__':
    sys.path[0] = str(ROOT)
    # the workload launcher runs only at the cli boundary, outside the composition import graph
    from runpy import run_path
    run_path(str(ROOT / 'tools/verify/coordinator.py'))['guard_python']()

from engine.core.audio_targets import EFFECTS_TARGET, MUSIC_TARGET
from engine.core.blocks import L, V, block, call, chunked, list_, procedure, receive, repeat, stop, sub, when
from engine.core.campaign import HELD_COSTUME_TARGETS, MULTI_MESSAGES, MULTI_SCALARS, ZONE_CARRIED
from engine.core.js_compat import js_dumps, js_string, ordered_unique
from engine.core.maps import zone_maps
from scratch_agent.composition import (CompositionError, ModuleRef, ModuleStore, Namespace, blocks_with,
                                       called_procedures, check_unique, field_declarations, interleave, resolve_refs,
                                       rewrite_references, sha256_text, union_declarations, union_records)

# usage: uv run --locked --project "${SA3_TOOLKIT:-$HOME/Projects/Tools/agentic-scratch}" python tools/build/multi_zone.py --input merge-input.json --out merged.json
# the merge tools/build/multi-zone.mjs mergeZones runs for tools/build/build.mjs buildMulti: python makes every choice over the
# zones' code, node reads & writes the built archive. the split & io: tools/NOTES.md#merge_zones
# * this sits in tools/ beside tools/build/multi-zone.mjs: it is a build stage over built baselines, not a composition (no
# zone calls it), and tools/ may import engine/ & scratch_agent where engine/ imports engine/ & scratch_agent

# the project-wide scalar the refill copies by (multi-only, as MULTI_SCALARS are)
REFILL_INDEX = 's3k_zone_i'
# the list blocks that change a list's items
LIST_WRITES = {'data_addtolist', 'data_deleteoflist', 'data_deletealloflist', 'data_insertatlist', 'data_replaceitemoflist'}
# the sprites every zone fills w/ its own tracks, cues & tinted screens (engine/presentation/audio.py's music & effects, and
# engine/presentation/stage.py's menu, menu front & code), held once over the union of the zones' costumes & sounds
# * the runtime decodes every sound record & uploads every costume record, so per-zone copies cost decoded audio &
# textures; these pick media only by name (literal, join or variable), so a union keeps every name each zone plays
MEDIA_UNION_TARGETS = [MUSIC_TARGET, EFFECTS_TARGET, 'S3K Menu', 'S3K Menu Front', 'S3K Code']
# a media union sprite's local naming the zone whose values its locals hold (0 until a zone first starts there), its id
# taking the sprite's, as every local id is project-wide
OWNER = 's3k_zone_owner'
# the blocks that read or step a costume by number, which a union's order would change
COSTUME_NUMBERING = {'looks_nextcostume', 'looks_costumenumbername'}


# JSON.parse(JSON.stringify(value)) for the json-shaped values the merge reads
def _copy(value):
    if isinstance(value, dict):
        return {key: _copy(element) for key, element in value.items()}
    if isinstance(value, list):
        return [_copy(element) for element in value]
    return value


# the first entry of a list whose key holds value (js find), or None
def _find(entries, key, value):
    return next((entry for entry in entries if entry.get(key) == value), None)


# each value's first place in a list of distinct values (js indexOf over it)
def _places(values):
    places = {}
    for i, value in enumerate(values):
        places.setdefault(value, i)
    return places


def _is_receive(entry):
    root = entry['file'].get('root')
    hat = root.get('hat') if isinstance(root, dict) else None
    return isinstance(hat, dict) and hat.get('opcode') == 'event_whenbroadcastreceived'


# every list id a definition tree's list blocks change, added to ids
def _written_lists(tree, ids):
    ids |= field_declarations(tree, LIST_WRITES, 'LIST')


# keep each parameter and its local key when prefixing a held sprite's zone-specific block
def _zone_signature(signature, prefix):
    parts = signature['parts']
    if parts and parts[0]['kind'] == 'label':
        first = {**parts[0], 'text': prefix + ' ' + parts[0]['text']}
        return {**signature, 'parts': [first, *parts[1:]]}
    return {**signature, 'parts': [{'kind': 'label', 'text': prefix}, *parts]}


# a stage scalar's value written so turbowarp keeps its type: a number through a difference, which no costume name can
# turn into text (a literal can), a string as itself & a declared boolean as its own literal, which the dsl takes only
# spelled out (engine/core/blocks.py input_ refuses a bare python bool)
def _literal(value):
    if isinstance(value, bool):
        return {'valueKind': 'literal', 'value': value}
    if isinstance(value, (int, float)):
        return sub(value, 0)
    return value


# a zone entry's clear: every sprite & clone but the simulations hides & stops
def _leave(owner):
    return receive(owner + ':s3k_zone_clear_hide', 's3k_zone_clear', [
        stop('other scripts in sprite'), block('looks_hide'), block('control_delete_this_clone'),
    ])


# a list emptied then refilled item by item from its source copy
def _copy_back(id, source):
    return [
        L[id].clear(),
        V[REFILL_INDEX].set(1),
        repeat(L[source].length, [L[id].append(L[source][V[REFILL_INDEX]]), V[REFILL_INDEX].change(1)]),
    ]


# a block's named input value (its {valueKind, value})
def _input(node, name):
    return next(entry['value'] for entry in node['inputs'] if entry['name'] == name)


# the media names a switch's or play's value can make, as a full-match regex: a literal is itself & a join its two
# sides, while any other reporter stands for any text
def _name_pattern(value):
    if value['valueKind'] == 'literal':
        return re.escape(js_string(value['value']))
    node = value['value'] if value['valueKind'] == 'block' else None
    if node is not None and node.get('opcode') == 'operator_join':
        return _name_pattern(_input(node, 'STRING1')) + _name_pattern(_input(node, 'STRING2'))
    return '.*'


# whether scratch takes a media name as a number (a whole costume or sound number) or a costume step
def _by_number(text):
    if text in ('next costume', 'previous costume', 'random costume'):
        return True
    try:
        float(text)
    except ValueError:
        return False
    return text.strip() != ''


# a switch's value made to name prefix + each name it made: its leftmost literal takes the prefix, False when it starts w/
# another reporter
def _prefix_costume(value, prefix):
    if value['valueKind'] == 'literal':
        value['value'] = prefix + js_string(value['value'])
        return True
    node = value['value'] if value['valueKind'] == 'block' else None
    return node is not None and node.get('opcode') == 'operator_join' and _prefix_costume(_input(node, 'STRING1'), prefix)


# a definition's costume switches & sound plays, throwing on media the union would renumber or scratch reads as a number
def _media_inputs(name, d):
    if blocks_with(d, COSTUME_NUMBERING):
        raise ValueError(name + ' reads or steps a costume by number, which its union would renumber')
    switches = [_input(node, 'COSTUME') for node in blocks_with(d, {'looks_switchcostumeto'})]
    plays = [_input(node, 'SOUND_MENU') for node in blocks_with(d, {'sound_play', 'sound_playuntildone'})]
    for value in [*switches, *plays]:
        if value['valueKind'] == 'literal' and _by_number(js_string(value['value'])):
            raise ValueError(name + ' picks media by a name scratch reads as a number or a step: '
                             + js_string(value['value']))
    return switches, plays


# the names a zone holds w/ art an earlier zone (held) holds under them, grown by every name a switch (named) shares w/ them
def _renamed_costumes(costumes, held, named):
    renamed = {c['name'] for c in costumes if c['name'] in held and js_dumps(held[c['name']]) != js_dumps(c)}
    grown = True
    while grown:
        grown = False
        for names in named:
            if names & renamed and not names <= renamed:
                renamed |= names
                grown = True
    return renamed


# media_union's accumulated costumes & sounds (earlier zones' first) & each zone's switches & plays to check against them;
# each costume is (its zone's record, its new name or None)
class _MediaUnion:
    def __init__(self, name):
        self.name = name
        self.costumes, self.sounds, self.held, self.heard, self.checks = [], [], {}, {}, []

    # folds one zone in: its costumes (renamed where an earlier zone holds the name w/ other art) then its sounds
    def add_zone(self, d, raw, prefix):
        switches, plays = _media_inputs(self.name, d)
        own = [costume['name'] for costume in raw['costumes']]
        named = [{n for n in own if re.fullmatch(_name_pattern(value), n)} for value in switches]
        renamed = _renamed_costumes(raw['costumes'], self.held, named)
        for value, names in zip(switches, named):
            if names & renamed and not _prefix_costume(value, prefix + ':'):
                raise ValueError(self.name + ' switches to a renamed costume by a name w/o a leading literal')
        for costume in raw['costumes']:
            if costume['name'] in renamed:
                self.costumes.append((costume, prefix + ':' + costume['name']))
            elif costume['name'] not in self.held:
                self.held[costume['name']] = costume
                self.costumes.append((costume, None))
        self.checks.append((switches, {prefix + ':' + n if n in renamed else n for n in own}, plays,
                            {sound['name'] for sound in raw['sounds']}))
        for sound in raw['sounds']:
            if sound['name'] in self.heard and js_dumps(self.heard[sound['name']]) != js_dumps(sound):
                raise ValueError(self.name + ' holds the sound ' + sound['name'] + ' w/ another recording in a later zone')
            if sound['name'] not in self.heard:
                self.heard[sound['name']] = sound
                self.sounds.append(sound)

    # throws when a zone's switch or play can name another zone's costume or sound
    def check(self):
        union = [renamed or costume['name'] for costume, renamed in self.costumes]
        heard_union = [sound['name'] for sound in self.sounds]
        for switches, own, plays, own_sounds in self.checks:
            for value in switches:
                pattern = _name_pattern(value)
                if any(n not in own and re.fullmatch(pattern, n) for n in union):
                    raise ValueError(self.name + ' switches by a name that can make another zone\'s costume: ' + pattern)
            for value in plays:
                pattern = _name_pattern(value)
                if not pattern.startswith('.*') and any(n not in own_sounds and re.fullmatch(pattern, n) for n in heard_union):
                    raise ValueError(self.name + ' plays a name that can make another zone\'s sound: ' + pattern)


# one sprite of MEDIA_UNION_TARGETS over every zone, each costume & sound name once, earlier zones' first; a later
# zone's costume whose name an earlier zone holds w/ other art becomes '<prefix>:<name>', as does every costume a switch
# naming it can name (switches rewritten). a sound's name must hold one recording, as the music sprite plays variables
# * a switch that could name a costume its zone lacks would show another zone's art, so it throws, as do numbered
# costume reads or steps & names scratch reads as numbers; a sound name w/ a leading literal follows the same rule
def media_union(name, definitions, records, prefixes):
    union = _MediaUnion(name)
    for d, raw, prefix in zip(definitions, records, prefixes):
        union.add_zone(d, raw, prefix)
    union.check()
    return {'costumes': union.costumes, 'sounds': [(sound, None) for sound in union.sounds]}


# a zone of the multi-zone project
class MergeZone(TypedDict):
    id: str
    # its keyed messages' & a later zone's prefixed ids' prefix (prefix:id)
    prefix: str
    # a later zone's sprite whose name another zone uses is renamed '<label> <name>'
    label: str
    # a zone copy's (tools/build/build.mjs --replicate): the zone it copies & its number from 2; node alone reads them
    source: NotRequired[str]
    copy: NotRequired[int]


# one of merge_zones' parts, the zones in the project's order, as load_parts rebuilds it from merge-input.json
class MergePart(TypedDict):
    zone: MergeZone
    mapIds: NotRequired[list[int]]
    # {json: {targets}}: the built baseline's project json targets
    baseline: dict[str, dict[str, list[dict]]]
    # assembled & laid out, the stage first
    definitions: list[dict]
    # the sprite that takes the zone's flag defaults, reset & refill
    simulation: str
    # the sprites whose costumes ship under shortened names (tools/build/build.mjs)
    compactTargets: list[str]


# one part of merge-input.json, written by tools/build/multi-zone.mjs mergeZones; every file is a module file (ModuleRef)
class MergeInputPart(TypedDict):
    zone: MergeZone
    simulation: str
    compactTargets: list[str]
    # the zone's composition.json (engine/compose.py --input), whose assembly plan gives its definitions
    composition: ModuleRef
    # per definition [scripts, procedures], each entry's [file.workspace, note placements] after node's layout
    layout: ModuleRef
    # per definition the sha256 of node's JSON.stringify of it, which the rebuilt definition must match
    definitions: list[str]
    # each baseline target's record, in the baseline's order
    targets: list[ModuleRef]


# node lays the entries (definitions[target][category][index] per [category, index]) out as one column
# to the right of the retained stacks (tools/build/layout.mjs layoutColumns)
class MergePlacement(TypedDict):
    target: int
    entries: list[list[str | int]]


# a baseline target as a copy of one part's target record (part & target index it in merge-input.json's targets),
# its costumes & sounds replaced when listed (each [part, target, index] or [part, target, index, new name]), then
# its name & layer order set
class TargetSource(TypedDict):
    part: int
    target: int
    costumes: NotRequired[list[list[str | int] | None]]
    sounds: NotRequired[list[list[str | int] | None]]
    name: NotRequired[str]
    layerOrder: NotRequired[int]


# merge_zones' result, merged.json; shared, costumes, renamed, compare & compactTargets reach tools/build/multi-zone.mjs
# mergeZones' result as they are
class MergeResult(TypedDict):
    # the stage first & extra's last (module files once main writes them)
    definitions: list[dict] | list[ModuleRef]
    placements: list[MergePlacement]
    # the baseline's targets: the first zone's stage, then the sprites in layer order w/ their final names
    targets: list[TargetSource]
    # the part whose own sprite each target is (None for the stage & held sprites), which a zone copy's assets follow
    targetParts: list[int | None]
    # the sprites held once
    shared: list[str]
    # by zone id: each held sprite's 1-based costume numbers that moved from the zone's own archive's, old -> new
    costumes: dict[str, dict[str, dict[int, int]]]
    # by zone id: each own sprite's final name
    renamed: dict[str, dict[str, str]]
    # by zone id: its tools/replay/observe.mjs --rename-map against its own archive
    compare: dict[str, dict]
    # the parts' compactTargets under their final names
    compactTargets: list[str]
    # the factory each procedure the merge itself writes counts under (tools/build/size.mjs), by its id before any zone prefix
    owners: dict[str, str]


# the costume names each sprite a later zone numbers by (engine/presentation/stage.py HELD_COSTUME_TARGETS) holds after
# parts, the zones composed so far in the project's order: the first zone's, then each next zone's that the earlier lack
def held_costumes(parts: list[MergePart]):
    def names(part, name):
        target = _find(part['baseline']['json']['targets'], 'name', name)
        return [] if target is None else [costume['name'] for costume in target['costumes']]
    return {name: ordered_unique([costume for part in parts for costume in names(part, name)])
            for name in HELD_COSTUME_TARGETS}


# a definition's scripts but its message receivers, as json text
def _other_scripts(definition):
    return js_dumps([s for s in definition['scripts'] if not _is_receive(s)])


# the same wrapper can call a different map-specific helper. copy its callers too, up to the keyed receiver.
def _own_procedures(base, definition):
    original = {entry['id']: entry for entry in base['procedures']}
    own = {p['id'] for p in definition['procedures'] if js_dumps(p) != js_dumps(original.get(p['id']))}
    if own:
        dependencies = {p['id']: called_procedures(p) for p in definition['procedures'] if p['id'] not in own}
        while changed := {id for id, calls in dependencies.items() if id not in own and calls & own}:
            own.update(changed)
    return own


# a declaration's stored value as json text, None when it has none (js undefined)
def _value_text(d):
    key = 'initialItems' if d['kind'] == 'list' else 'initialValue'
    return js_dumps(d[key]) if key in d else None


# the stage names of declarations but broadcasts, each once in order
def _stage_names(declarations):
    return dict.fromkeys(d['name'] for d in declarations if d['kind'] != 'broadcast')


def _standalone_names(part, declarations):
    # the campaign picker exists even on a zone whose individual archive needs no picker
    zone = part['zone'].get('source', part['zone']['id'])
    omitted = set(MULTI_SCALARS)
    if 'mapIds' not in part:
        return _stage_names(d for d in declarations if d['id'] not in omitted)
    held = part['mapIds']
    if zone == 'doomsday':
        omitted.discard('s3k_ddz_entry')
    if len(held) < 2:
        omitted.update(('s3k_act_request', 's3k_act_clones'))
    if sum(entry['selectable'] and entry['act'] in held for entry in zone_maps(zone)) < 2:
        omitted.add('act_row')
    return _stage_names(d for d in declarations if d['id'] not in omitted)


# merge_zones' steps over the parts, run in order by merge: each reads the keyed zones & what earlier steps chose, and
# the slot steps append to definitions, placements & layers
class _ZoneMerge:
    def __init__(self, parts: list[MergePart]):
        self.parts = parts
        self.count = len(parts)
        self.zone_ids = [part['zone']['id'] for part in parts]
        self.spaces = [Namespace(part['zone']['prefix'], part['zone']['label']) for part in parts]
        self.definitions = []
        self.placements = []
        # (final name, the TargetSource it copies, the part whose own sprite it is or None) in layer order
        self.layers = []
        # a later zone's own sprite whose name another zone uses takes the zone's label; its id takes the zone's prefix
        self.renamed = [{} for _ in parts]
        self.owners = {}
        # each part's baseline sprites by name (the first of a name, as js find takes it) w/ their target indexes, &
        # every costume & sound record's [part, target, index]
        self.sprite_at, self.media_refs = [], {}
        for k, part in enumerate(parts):
            sprites = {}
            for i, t in enumerate(part['baseline']['json']['targets']):
                if not t.get('isStage'):
                    sprites.setdefault(t['name'], (i, t))
                for kind in ('costumes', 'sounds'):
                    for j, record in enumerate(t.get(kind) or []):
                        self.media_refs[id(record)] = [k, i, j]
            self.sprite_at.append(sprites)

    def prefixed(self, k, id):
        return self.spaces[k].id(id)

    # zone k's baseline sprite of name, or None
    def sprite(self, k, name):
        found = self.sprite_at[k].get(name)
        return found[1] if found else None

    def merge(self, extra) -> MergeResult:
        self.key_messages()
        self.hold_media()
        self.pick_shared()
        slots = self.layer_slots()
        self.merge_stage()
        self.definitions.append({'id': 'stage', 'name': 'Stage', 'declarations': self.stage_declarations,
                                 'scripts': [], 'procedures': []})
        for k, name in slots:
            if k is None:
                self.add_shared(name)
            else:
                self.add_own(k, name)
        extra_name = self.add_extra(extra)
        sprite_names = [final for final, _, _ in self.layers] + [extra_name]
        check_unique([*((final, 'the held sprites' if k is None else self.zone_ids[k]) for final, _, k in self.layers),
                      (extra_name, 'the project')], 'sprite name')
        renamed, count = self.renamed, self.count
        return {
            'definitions': self.definitions,
            'placements': self.placements,
            'targets': self.baseline_targets(),
            'targetParts': [None, *(k for _, _, k in self.layers)],
            'shared': self.shared,
            'costumes': self.costume_moves(),
            'renamed': {self.zone_ids[k]: dict(renamed[k]) for k in range(count)},
            'compare': self.compare_maps(sprite_names),
            'compactTargets': [renamed[k].get(name, name) for k in range(count)
                               for name in self.parts[k]['compactTargets']],
            'owners': self.owners,
        }

    # each zone's definitions w/ its messages keyed, its sprites by name, its baseline sprites & its own stage
    # declaration of each id
    # * each part's definitions are its own fresh objects (load_parts), so keying rewrites them in place
    def key_messages(self):
        # a synthetic zone needs its own data tables even when it copies an earlier zone verbatim
        owners = Counter(d['id'] for part in self.parts if 'copy' not in part['zone']
                         for d in part['definitions'][0]['declarations'] if d['kind'] == 'list')
        self.keyed, self.by_name, self.sprites, self.declared = [], [], [], []
        for k, part in enumerate(self.parts):
            stage = part['definitions'][0]
            keys = {d['id']: self.prefixed(k, d['id']) for d in stage['declarations']
                    if d['kind'] == 'broadcast' and d['id'] not in MULTI_MESSAGES}
            if 'copy' in part['zone']:
                self.key_replica_tables(k, stage, owners, keys)
            definitions = [rewrite_references(d, declarations=keys) for d in part['definitions']]
            for d in definitions[0]['declarations']:
                if d['id'] in keys:
                    d['id'] = d['name'] = keys[d['id']]
            self.keyed.append(definitions)
            self.by_name.append({d['name']: d for d in definitions[1:]})
            self.sprites.append([t for t in part['baseline']['json']['targets'] if not t.get('isStage')])
            # the zone's own stage declaration of each id (the first, as js find takes it)
            own = {}
            for d in definitions[0]['declarations']:
                own.setdefault(d['id'], d)
            self.declared.append(own)

    # only synthetic copies rotate data. keep the original zones playable for the frame measurements
    def key_replica_tables(self, k, stage, owners, keys):
        shift = self.parts[k]['zone']['copy'] - 1
        for decl in stage['declarations']:
            if decl['kind'] != 'list' or owners[decl['id']] != 1 or not decl.get('initialItems'):
                continue
            keys[decl['id']] = self.prefixed(k, decl['id'])
            items = decl['initialItems']
            cut = shift % len(items)
            decl['initialItems'] = items[cut:] + items[:cut]

    # the held costumes' unions & each media union's costumes & sounds, over the zones' keyed definitions (media_union
    # rewrites their switches)
    def hold_media(self):
        count = self.count
        self.held = held_costumes(self.parts)
        self.held_places = {name: _places(names) for name, names in self.held.items()}
        self.unions = {name: self.held_union(name) for name in HELD_COSTUME_TARGETS}
        self.media_unions = {name: media_union(name, [self.by_name[k][name] for k in range(count)],
                                               [self.sprite(k, name) for k in range(count)],
                                               [part['zone']['prefix'] for part in self.parts])
                             for name in MEDIA_UNION_TARGETS
                             if all(self.sprite(k, name) and name in self.by_name[k] for k in range(count))}

    # a sprite numbered by the held costumes holds every zone's, each name once, in held_costumes' order; None when two
    # zones' costumes of one name differ
    def held_union(self, name):
        targets = [self.sprite(k, name) for k in range(self.count)]
        records, conflicts = union_records(((t.get('costumes') or []) if t else [] for t in targets), 'name', js_dumps)
        return None if conflicts else [records.get(costume) for costume in self.held[name]]

    # a sprite is held once when every zone has it w/ the same properties, media (by name when numbered by the held
    # costumes, any for a media union), scripts but message receivers (kept keyed per zone) & locals agreeing on shared
    # ids (it holds their union); a later zone's differing procedure is its own copy, so none both share may call one
    def pick_shared(self):
        count, unions = self.count, self.unions
        self.names = [{t['name'] for t in zone_sprites} for zone_sprites in self.sprites]
        self.shared = ordered_unique([t['name'] for t in self.sprites[0]
                                      if (t['name'] not in unions or unions[t['name']] is not None)
                                      and all(self.held_alike(k, t['name']) for k in range(count))])
        self.shared_set = set(self.shared)
        # * a later zone numbers such a sprite by the held costumes, so its own copy would show the wrong ones
        for name in unions:
            if name not in self.shared_set and any(name in self.names[k] for k in range(1, count)):
                raise ValueError('The zones number ' + name + ' by its held costumes, but differ in its code, locals or media')
        # * a media union's switches now name its union's costumes, so a zone's own copy would miss its renamed ones
        for name in self.media_unions:
            if name not in self.shared_set:
                raise ValueError('The zones hold ' + name + ' as a media union, but differ in its code, locals or properties')

    # whether zone k's sprite of name matches the first zone's in media & code (never its simulation)
    def held_alike(self, k, name):
        t, d = self.sprite(k, name), self.by_name[k].get(name)
        return (t is not None and d is not None and name != self.parts[k]['simulation']
                and self.media(t) == self.media(self.sprite(0, name)) and self.code(k, name))

    # a baseline sprite's properties & media as json text, its costumes by name when numbered by the held costumes
    def media(self, t):
        name, costumes, sounds = t['name'], t['costumes'], t.get('sounds')
        unions = self.unions
        if name in self.media_unions:
            shown, sounds, current = 'union', 'union', 'union'
        elif name not in unions:
            shown, current = costumes, t.get('currentCostume')
        elif unions[name] is None:
            shown, current = None, t.get('currentCostume')
        else:
            at = t.get('currentCostume')
            costume = costumes[at] if isinstance(at, int) and 0 <= at < len(costumes) else None
            shown = [c['name'] for c in unions[name]]
            current = self.held_places[name].get(costume.get('name') if costume else None, -1)
        return js_dumps([shown, sounds, current, t.get('visible'), t.get('size'), t.get('direction'),
                         t.get('rotationStyle'), t.get('x'), t.get('y')])

    # only message receivers can select a zone's version of a procedure. a clone or flag hat has no such key.
    def code(self, k, name):
        base, d = self.by_name[0][name], self.by_name[k][name]
        own = _own_procedures(base, d)

        def local_text(declaration):
            # list_fills restores the numbered pose tables at each game_init
            if name in self.unions and declaration['kind'] == 'list':
                return js_dumps({**declaration, 'initialItems': []})
            return js_dumps(declaration)

        original = {x['id']: local_text(x) for x in base.get('declarations') or []}
        locals_agree = all(x['id'] not in original or original[x['id']] == local_text(x)
                           for x in d.get('declarations') or [])
        return (locals_agree and _other_scripts(base) == _other_scripts(d)
                and not any(called_procedures(s) & own for s in d['scripts'] if not _is_receive(s)))

    # the layer order: each zone's sprites keep their order around the shared ones, which every zone must order alike;
    # a slot is (k, name) for zone k's own sprite or (None, name) for a shared one
    def layer_slots(self):
        try:
            return interleave([[t['name'] for t in zone_sprites] for zone_sprites in self.sprites], self.shared_set)
        except CompositionError as error:
            raise ValueError('The zones order their shared sprites differently') from error

    # ? '<label> <name>' when any other zone holds the name, so appending a zone that shares a later zone's sprite name
    # renames that zone's sprite; only earlier zones would keep names stable but change --replicate builds
    def final_name(self, k, name):
        if k == 0 or not any(name in self.names[j] for j in range(self.count) if j != k):
            return name
        return self.spaces[k].name(name)

    # the stage: the union of every zone's declarations; a variable whose value or a list whose items differ between zones
    # stores the first zone's & each other zone writes its own at its flag (s3k_zone_defaults) or entry (s3k_zone_reset);
    # such a list's every zone keeps a source copy, prefix:src:name, that s3k_zone_refill copies back
    def merge_stage(self):
        keyed, declared = self.keyed, self.declared
        stage, declarers = union_declarations([definitions[0]['declarations'] for definitions in keyed], self.zone_ids)
        self.differing = [d for d in stage.values() if d['kind'] != 'broadcast'
                          and any(_value_text(declared[k][d['id']]) != _value_text(d) for k in declarers[d['id']])]
        # * a zone entry keeps what ZONE_CARRIED names (the run, the options & the character mode), so the zones must store
        # it alike: else the flag's start would depend on the zone it starts in (s3k_zone_defaults)
        carried = sorted(d['id'] for d in self.differing if d['id'] in ZONE_CARRIED)
        if carried:
            raise ValueError('The zones store the carried ' + ', '.join(carried) + ' differently')
        self.refilled = [d for d in self.differing if d['kind'] == 'list']
        refilled_ids = {d['id'] for d in self.refilled}
        # a list stored alike for every zone but changed in play goes back to its stored items at a zone entry: cleared, or
        # copied back from its one source copy, src:name, when it stores items
        written = set()
        for definitions in keyed:
            for d in definitions:
                _written_lists(d, written)
        self.restored = [d for d in stage.values()
                         if d['kind'] == 'list' and d['id'] not in refilled_ids and d['id'] in written]
        restored_sources = [list_('src:' + d['id'], d['initialItems']) for d in self.restored if d['initialItems']]
        self.stage_declarations = [*stage.values(), *restored_sources,
                                   {'id': REFILL_INDEX, 'kind': 'variable', 'name': REFILL_INDEX, 'initialValue': 0}]

    # each zone's flag defaults, full reset & refill, on its own simulation; the reset leaves the run & options a zone
    # entry carries (ZONE_CARRIED) alone
    def zone_procedures(self, k):
        own = self.declared[k]
        scalars = [d for d in self.keyed[k][0]['declarations'] if d['kind'] == 'variable'
                   and d['id'] not in MULTI_SCALARS and d['id'] not in ZONE_CARRIED]
        flagged = [d for d in self.differing if d['kind'] == 'variable' and d['id'] in own]
        defaults = [] if k == 0 else chunked('s3k_zone_defaults', [
            V[d['id']].set(_literal(own[d['id']]['initialValue'])) for d in flagged])
        reset = chunked('s3k_zone_reset', [
            *[V[d['id']].set(_literal(d['initialValue'])) for d in scalars],
            *[_copy_back(d['id'], 'src:' + d['id']) if d['initialItems'] else L[d['id']].clear()
              for d in self.restored if d['id'] in own],
        ])
        refill = chunked('s3k_zone_refill', [_copy_back(d['id'], self.prefixed(k, 'src:' + d['id']))
                                              for d in self.refilled if d['id'] in own])
        return [*defaults, *reset, *refill]

    # a later zone's own target takes the zone's prefix on its locals, scripts & procedures, whose ids the workspace
    # holds project-wide, & its code reads & calls them by those ids
    def prefix_target(self, k, definition):
        ids = {d['id']: self.prefixed(k, d['id']) for d in definition.get('declarations') or []}
        calls = {p['id']: self.prefixed(k, p['id']) for p in definition['procedures']}
        rewrite_references(definition, declarations=ids, procedures=calls)
        definition['declarations'] = [{**d, 'id': ids[d['id']]} for d in definition.get('declarations') or []]
        definition['procedures'] = [{**p, 'id': self.prefixed(k, p['id'])} for p in definition['procedures']]
        definition['scripts'] = [{**s, 'id': self.prefixed(k, s['id'])} for s in definition['scripts']]

    # register the added entries for placement beside the retained stacks
    def place(self, entries):
        self.placements.append({'target': len(self.definitions), 'entries': entries})

    # a held sprite: the first zone's code w/ every later zone's keyed receivers added, its locals' union, & the
    # receivers that swap or refill those locals at each zone's game_init
    def add_shared(self, name):
        count, by_name = self.count, self.by_name
        base, added = _copy(by_name[0][name]), []
        for j in range(1, count):
            added.extend(self.zone_receivers(base, j, name))
        # the locals' union, each id at its first place w/ its last zone's declaration
        local_union = list({d['id']: d for j in range(count)
                            for d in by_name[j][name].get('declarations') or []}.values())
        owners, local_union = self.owner_swaps(name, base, local_union)
        fills = self.list_fills(name, base)
        leading = [*owners, *fills]
        scripts = [*added, _leave(base['id'])]
        # the owners & refills go first, so each runs before the zone's own receivers of its game_init here
        self.place([*(['scripts', i] for i in range(len(leading))),
                    *(['scripts', len(leading) + len(base['scripts']) + i] for i in range(len(scripts))),
                    *(['procedures', i] for i, p in enumerate(base['procedures']) if ':' in p['id'])])
        self.definitions.append({**base, **({'declarations': local_union} if local_union else {}),
                                 'scripts': [*leading, *base['scripts'], *scripts], 'sourceDir': 'shared/' + base['id']})
        source = {'part': 0, 'target': self.sprite_at[0][name][0]}
        if name in self.media_unions:
            source.update({kind: [self.media_ref(record, renamed) for record, renamed in pairs]
                           for kind, pairs in self.media_unions[name].items()})
        elif name in self.unions:
            source['costumes'] = [self.media_ref(record) for record in self.unions[name]]
        self.layers.append((name, source, None))

    # a costume or sound record's [part, target, index], w/ its new name when renamed
    def media_ref(self, record, renamed=None):
        if record is None:
            return None
        return [*self.media_refs[id(record)], *([] if renamed is None else [renamed])]

    # zone j's keyed receivers of a held sprite, calling its own copy of each procedure its keying changed, which is
    # added to base w/ the zone's prefix (id & label)
    def zone_receivers(self, base, j, name):
        zone_def, calls, prefix, added = _copy(self.by_name[j][name]), {}, self.parts[j]['zone']['prefix'], []
        own = _own_procedures(self.by_name[0][name], zone_def)
        base_scripts = {}
        for s in base['scripts']:
            base_scripts.setdefault(s['id'], s)
        for p in zone_def['procedures']:
            if p['id'] not in own:
                continue
            id = self.prefixed(j, p['id'])
            calls[p['id']] = id
            copy = {**p, 'id': id, 'file': {**p['file'], 'signature': _zone_signature(p['file']['signature'], prefix)}}
            base['procedures'].append(copy)
        for s in zone_def['scripts']:
            if not _is_receive(s):
                if js_dumps(s) != js_dumps(base_scripts.get(s['id'])):
                    raise ValueError(name + ' runs a non-message script that differs by zone: ' + s['id'])
                continue
            added.append(rewrite_references({**s, 'id': self.prefixed(j, s['id'])}, procedures=calls))
        for p in base['procedures']:
            if self.spaces[j].owns(p['id']):
                rewrite_references(p, procedures=calls)
        return added

    # a media union's sprite stands for each zone's own, whose locals kept their values across other zones' play (a
    # footstep counter no game_init resets): they hold the values of the zone that last started there, & a zone's
    # game_init swaps them when another zone owns them (the owner's to its keep copies by one save, its own back)
    def owner_swaps(self, name, base, local_union):
        if name not in self.media_unions:
            return [], local_union
        count, by_name = self.count, self.by_name
        written = set()
        for j in range(count):
            _written_lists(by_name[j][name], written)
        if any(d['kind'] == 'list' and d['id'] in written for d in local_union):
            raise ValueError(name + ' changes a local list, which its media union would carry between zones')
        scalars = [d for d in local_union if d['kind'] == 'variable']
        if not scalars:
            return [], local_union
        owner = base['id'] + ':' + OWNER

        def keep(j, d):
            return self.prefixed(j, 'keep:' + d['id'])

        def stored(j, d):
            return _find(by_name[j][name].get('declarations') or [], 'id', d['id']) or d

        # game_init saves the previous owner's locals before restoring the incoming zone's. owner 0 has nothing to save
        save = base['id'] + ':s3k_zone_save'
        base['procedures'].append(procedure(save, [
            when(V[owner].eq(i + 1), [V[keep(i, d)].set(V[d['id']]) for d in scalars]) for i in range(count)
        ], label='save previous zone locals',
            comment='One sprite serves every zone. Before a switch, remember its current values so a return can resume them.'))
        owners = [receive(self.prefixed(j, base['id'] + ':s3k_zone_own'), self.prefixed(j, 'game_init'), [
            when(~V[owner].eq(j + 1), [
                call(save),
                [V[d['id']].set(V[keep(j, d)]) for d in scalars],
                V[owner].set(j + 1),
            ]),
        ]) for j in range(count)]
        return owners, [*local_union,
                        *({**stored(j, d), 'id': keep(j, d), 'name': keep(j, d)} for j in range(count) for d in scalars),
                        {'id': owner, 'kind': 'variable', 'name': owner, 'initialValue': 0}]

    # a local list the zones declare w/ different items (sonic's pose lists, which number the held costumes each zone's
    # own animation shows) would keep only the last zone's, so each zone's game_init refills the ones it declares
    # * only a list no zone writes is refilled, since a written one would carry between zones
    def list_fills(self, name, base):
        count, by_name = self.count, self.by_name
        zone_lists = [{d['id']: d for d in by_name[j][name].get('declarations') or [] if d['kind'] == 'list'}
                      for j in range(count)]
        split_lists = [id for id in ordered_unique(id for j in range(count) for id in zone_lists[j])
                       if len({js_dumps(zone_lists[j][id].get('initialItems'))
                               for j in range(count) if id in zone_lists[j]}) > 1]
        if split_lists:
            list_writes = set()
            for j in range(count):
                _written_lists(by_name[j][name], list_writes)
            if list_writes & set(split_lists):
                raise ValueError(name + ' changes a local list its zones declare differently: '
                                 + ', '.join(sorted(list_writes & set(split_lists))))
        return [receive(self.prefixed(j, base['id'] + ':s3k_zone_lists'), self.prefixed(j, 'game_init'), [
            [L[id].clear(), *(L[id].append(item) for item in zone_lists[j][id].get('initialItems') or [])]
            for id in split_lists if id in zone_lists[j]
        ]) for j in range(count) if any(id in zone_lists[j] for id in split_lists)]

    # zone k's own sprite under its final name: its simulation gains the zone procedures, any other its clear script,
    # & a later zone's takes the zone's prefix
    def add_own(self, k, name):
        final, zone_def = self.final_name(k, name), _copy(self.by_name[k][name])
        self.renamed[k][name] = final
        first = k == 0
        target = {**zone_def, 'name': final, 'id': zone_def['id'] if first else self.prefixed(k, zone_def['id']),
                  'sourceDir': self.zone_ids[k] + '/' + zone_def['id']}
        if name == self.parts[k]['simulation']:
            added = self.zone_procedures(k)
            self.owners.update({procedure['id']: 'game' for procedure in added})
            self.place([['procedures', len(target['procedures']) + i] for i in range(len(added))])
            target['procedures'] = [*target['procedures'], *added]
        else:
            self.place([['scripts', len(target['scripts'])]])
            target['scripts'] = [*target['scripts'], _leave(target['id'])]
        if not first:
            self.prefix_target(k, target)
        # only this zone's simulation reads its refill templates; keeping them local leaves room on the shared stage
        if name == self.parts[k]['simulation']:
            own = self.declared[k]
            target['declarations'] = [*target.get('declarations', []),
                                      *(list_(self.prefixed(k, 'src:' + d['id']), own[d['id']]['initialItems'])
                                        for d in self.refilled if d['id'] in own)]
        self.definitions.append(target)
        self.layers.append((final, {'part': k, 'target': self.sprite_at[k][name][0]}, k))

    # the project's own sprite above every zone's, laid out from x 0; returns its name
    def add_extra(self, extra):
        extra_target = extra['target']
        extra_def = {**extra_target, 'scripts': [*extra_target['scripts'], _leave(extra_target['id'])],
                     'sourceDir': 'multi/' + extra_target['id']}
        self.place([*(['scripts', i] for i in range(len(extra_def['scripts']))),
                    *(['procedures', i] for i in range(len(extra_def['procedures'])))])
        self.definitions.append(extra_def)
        return extra_target['name']

    # the baseline: the first zone's stage & backdrop, then the sprites in layer order w/ their final names (node adds
    # the extra sprite above them)
    def baseline_targets(self) -> list[TargetSource]:
        stage = next(i for i, t in enumerate(self.parts[0]['baseline']['json']['targets']) if t.get('isStage'))
        return [{'part': 0, 'target': stage},
                *({**source, 'name': final, 'layerOrder': i + 1} for i, (final, source, _) in enumerate(self.layers))]

    # each zone's compare map against its own archive (tools/replay/observe.mjs --rename-map): its sprites renamed back, & every
    # name it lacks dropped, plus the names its flag fills that the stage stores for the first zone (compared from tick 1)
    def compare_maps(self, sprite_names):
        all_names = _stage_names(self.stage_declarations)
        lists = {d['name'] for d in self.stage_declarations if d['kind'] == 'list'}
        compare = {}
        for k in range(self.count):
            declared, renamed = self.declared[k], self.renamed[k]
            own_names = _standalone_names(self.parts[k], self.keyed[k][0]['declarations'])
            own_sprites = set(renamed.values())
            dropped = [name for name in all_names if name not in own_names]
            targets_map = {source: final for source, final in renamed.items() if source != final}
            fill = {'variables': [], 'lists': []} if k == 0 else {
                'variables': [d['name'] for d in self.differing if d['kind'] == 'variable'
                              and d['id'] in declared and d['name'] in own_names],
                'lists': [d['name'] for d in self.refilled if d['id'] in declared],
            }
            compare[self.zone_ids[k]] = {
                **({'targets': targets_map} if targets_map else {}),
                'drop': {
                    'variables': [name for name in dropped if name not in lists],
                    'lists': [name for name in dropped if name in lists],
                    'targets': [name for name in sprite_names if name not in own_sprites and name not in self.shared_set],
                },
                'fill': fill,
            }
        return compare

    # each later zone's costume numbers (1-based) in a held sprite that moved from its own archive's: old -> new
    def costume_moves(self):
        costumes = {}
        for k in range(self.count):
            costumes[self.zone_ids[k]] = {}
            for name in self.unions:
                if name not in self.shared_set:
                    continue
                places = self.held_places[name]
                numbers = [(i + 1, places.get(c['name'], -1) + 1) for i, c in enumerate(self.sprite(k, name)['costumes'])]
                moved = {old: new for old, new in numbers if old != new}
                if moved:
                    costumes[self.zone_ids[k]][name] = moved
        return costumes


# extra is the project's own sprite, {target}, added above every zone's (the zone pick). which sprites are held once:
# tools/NOTES.md#merge_zones
# * every zone message is keyed to it (prefix:name) bar MULTI_MESSAGES, so each zone's clock reaches exactly its own
# archive's receivers: its targets & the engine targets held once, which receive every zone's keyed copy
def merge_zones(*, parts: list[MergePart], extra) -> MergeResult:
    return _ZoneMerge(parts).merge(extra)


# each laid-out entry's workspace & note as node placed them (MergeInputPart layout), on the definitions in place
def _place_entries(zone, definitions, layout):
    for d, places in zip(definitions, layout, strict=True):
        for kind, kind_places in zip(('scripts', 'procedures'), places, strict=True):
            entries = d.get(kind) or []
            if len(entries) != len(kind_places):
                raise CompositionError(f'{zone} {d["name"]} lays out {len(kind_places)} {kind}, not its {len(entries)}')
            for entry, (workspace, placement) in zip(entries, kind_places, strict=True):
                if workspace is not None:
                    entry['file']['workspace'] = workspace
                if placement.keys() - {'editorCommentWorkspace', 'editorCommentSize', 'editorAnchoredWorkspace'}:
                    raise CompositionError(f'{zone} has an unexpected layout field')
                entry.update(placement)


# one zone's merge part from its merge-input.json part: its definitions are its composition's assembly plan resolved
# & laid out as node laid them out, which must match node's own definitions byte for byte
# * json.loads, not js_loads: node read the composition (its -0 as -0) & would write -0 as 0
def load_part(store: ModuleStore, part: MergeInputPart) -> MergePart:
    zone = part['zone']['id']
    composition = store.read(part['composition'], keep=False)
    map_ids = composition['mapIds']
    plan = composition['assembly']
    definitions = resolve_refs(plan['definitions'], composition)
    del composition
    _place_entries(zone, definitions, store.read(part['layout']))
    if len(definitions) != len(part['definitions']):
        raise CompositionError(f'{zone} assembles {len(definitions)} definitions where the build holds '
                               f'{len(part["definitions"])}')
    for d, sha in zip(definitions, part['definitions']):
        if sha256_text(js_dumps(d)) != sha:
            raise CompositionError(f'{zone} {d["name"]} as its composition assembles it differs from the build\'s')
    return {'zone': part['zone'], 'mapIds': map_ids,
            'baseline': {'json': {'targets': [store.read(t) for t in part['targets']]}},
            'definitions': definitions, 'simulation': part['simulation'], 'compactTargets': part['compactTargets']}


def main():
    parser = argparse.ArgumentParser(description='Merge the multi-zone project\'s composed zones (tools/build/multi-zone.mjs mergeZones).')
    parser.add_argument('--input', required=True, help='merge-input.json: {parts: [MergeInputPart], extra: ModuleRef}')
    parser.add_argument('--out', required=True, help='the merged.json to write beside it; its definitions are module files')
    args = parser.parse_args()
    input_path = Path(args.input)
    store = ModuleStore(input_path.parent / 'modules', input_path.parent, js_dumps, json.loads)
    request = json.loads(input_path.read_text(encoding='utf-8'))
    parts = [load_part(store, part) for part in request['parts']]
    merged = merge_zones(parts=parts, extra={'target': store.read(request['extra'])})
    merged['definitions'] = [store.write(d) for d in merged['definitions']]
    Path(args.out).write_text(js_dumps(merged), encoding='utf-8')


if __name__ == '__main__':
    main()
