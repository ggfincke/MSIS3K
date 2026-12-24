# scratch_edition/actor.py
# stage & sprite records: declarations, costumes, sounds and the scripts each one registers

import json
from dataclasses import KW_ONLY, dataclass, field
from typing import ClassVar

from scratch_edition.blocks import BROADCAST, LIST, PARAMETER, VARIABLE, Emitter, Note, Ref, recording, short_id

STAGE = 'Stage'
# a covered menu falls back to these when the actor has no costume or sound to name
MENU_DEFAULTS = {'KEY_OPTION': 'space', 'CLONE_OPTION': '_myself_', 'OBJECT': '_stage_'}


@dataclass(frozen=True)
class Costume:
    name: str
    md5ext: str
    center_x: float
    center_y: float
    # None leaves bitmapResolution out of the record, as the vector costumes do
    resolution: int | None = 1

    def record(self) -> dict:
        asset_id, data_format = self.md5ext.rsplit('.', 1)
        row = {'name': self.name}
        if self.resolution is not None:
            row['bitmapResolution'] = self.resolution
        row.update(dataFormat=data_format, assetId=asset_id, md5ext=self.md5ext,
                   rotationCenterX=self.center_x, rotationCenterY=self.center_y)
        return row


@dataclass(frozen=True)
class Sound:
    name: str
    md5ext: str
    rate: int
    sample_count: int

    def record(self) -> dict:
        asset_id, data_format = self.md5ext.rsplit('.', 1)
        return {'name': self.name, 'assetId': asset_id, 'dataFormat': data_format, 'rate': self.rate,
                'sampleCount': self.sample_count, 'md5ext': self.md5ext}


def costume(name, md5ext, center_x, center_y, resolution=1):
    return Costume(name, md5ext, center_x, center_y, resolution)


def sound(name, md5ext, rate, sample_count):
    return Sound(name, md5ext, rate, sample_count)


@dataclass
class Script:
    """One top-level script: its hat, where it sits, its comment and the body that records its blocks."""

    hat: str
    body: object
    at: tuple
    note: Note | None = None
    fields: dict | None = None
    proccode: str | None = None
    arguments: tuple = ()
    defaults: tuple | None = None
    warp: bool = False


class Declarations:
    """Short ids for every variable, list and broadcast, allocated Stage first, then sprites in order."""

    def __init__(self, actors):
        self.ids = {}
        stage, = (actor for actor in actors if actor.is_stage)
        for owner in (stage, *(actor for actor in actors if not actor.is_stage)):
            for kind, names in ((VARIABLE, owner.variables), (LIST, owner.lists), (BROADCAST, owner.broadcasts)):
                for name in names:
                    self.ids[(owner.name, kind, name)] = short_id(len(self.ids))


class Scope:
    """Name lookup for one actor: its own declarations first, then the Stage's."""

    def __init__(self, actor, declarations):
        self.actor = actor
        self.ids = declarations.ids

    def declaration(self, kind, name):
        for owner in (self.actor.name, STAGE):
            if (owner, kind, name) in self.ids:
                return self.ids[(owner, kind, name)]
        what = {VARIABLE: 'variable', LIST: 'list', BROADCAST: 'broadcast'}[kind]
        raise KeyError(f'{self.actor.name}: no {what} named {name!r}')

    def first_message(self):
        return next(name for owner, kind, name in self.ids if kind == BROADCAST)

    def menu_default(self, opcode, socket):
        if socket == 'COSTUME' and self.actor.costumes:
            return self.actor.costumes[0].name
        if socket == 'SOUND_MENU' and self.actor.sounds:
            return self.actor.sounds[0].name
        return MENU_DEFAULTS.get(socket, '')


@dataclass(eq=False)
class Actor:
    """A Stage or sprite: declarations, media and the scripts registered by its module, in order."""

    is_stage: ClassVar[bool] = False
    name: str
    _: KW_ONLY
    layer: int = 0
    current_costume: int = 0
    volume: float = 100
    # filled in by the actor's module after construction
    variables: dict = field(default_factory=dict, init=False)
    lists: dict = field(default_factory=dict, init=False)
    broadcasts: tuple = field(default=(), init=False)
    costumes: tuple = field(default=(), init=False)
    sounds: tuple = field(default=(), init=False)
    scripts: list = field(default_factory=list, init=False)
    notes: list = field(default_factory=list, init=False)

    def _register(self, **script):
        def decorate(body):
            self.scripts.append(Script(body=body, **script))
            return body
        return decorate

    def when_flag(self, *, at, note=None):
        return self._register(hat='event_whenflagclicked', at=at, note=note)

    def when_key(self, key, *, at, note=None):
        return self._register(hat='event_whenkeypressed', at=at, note=note, fields={'KEY_OPTION': key})

    def when_received(self, message, *, at, note=None):
        return self._register(hat='event_whenbroadcastreceived', at=at, note=note, fields={'BROADCAST_OPTION': message})

    def when_cloned(self, *, at, note=None):
        return self._register(hat='control_start_as_clone', at=at, note=note)

    def define(self, proccode, *arguments, warp=True, at, note=None, defaults=None):
        """Register a custom block; `arguments` name its %s slots in order."""
        if len(PARAMETER.findall(proccode)) != len(arguments):
            raise ValueError(f'{self.name}: {proccode!r} needs one argument name per %s')
        return self._register(hat='procedures_definition', at=at, note=note, proccode=proccode,
                              arguments=arguments, defaults=defaults, warp=warp)

    def note(self, text, *, at, size, minimized=False):
        """Add a comment that sits on the workspace without a block."""
        self.notes.append(Note(text, at, size, minimized))

    def target(self, declarations) -> dict:
        scope = Scope(self, declarations)
        emitter = Emitter(scope)
        for script in self.scripts:
            _emit_script(emitter, script)
        for workspace_note in self.notes:
            emitter.workspace_note(workspace_note)

        def own(kind, values):
            return {scope.ids[(self.name, kind, name)]: [name, value] for name, value in values.items()}

        record = {'isStage': self.is_stage, 'name': self.name, 'variables': own(VARIABLE, self.variables),
                  'lists': {key: [name, list(items)] for key, (name, items) in own(LIST, self.lists).items()},
                  'broadcasts': {scope.ids[(self.name, BROADCAST, name)]: name for name in self.broadcasts},
                  'blocks': emitter.blocks, 'comments': emitter.comments, 'currentCostume': self.current_costume,
                  'costumes': [item.record() for item in self.costumes],
                  'sounds': [item.record() for item in self.sounds], 'volume': self.volume,
                  'layerOrder': self.layer}
        record.update(self.properties())
        return record

    def properties(self) -> dict:
        raise NotImplementedError


@dataclass(eq=False, kw_only=True)
class Stage(Actor):
    is_stage: ClassVar[bool] = True
    name: str = STAGE
    tempo: float = 60
    video_transparency: float = 50
    video_state: str = 'on'
    text_to_speech_language: str | None = None

    def properties(self) -> dict:
        return {'tempo': self.tempo, 'videoTransparency': self.video_transparency, 'videoState': self.video_state,
                'textToSpeechLanguage': self.text_to_speech_language}


@dataclass(eq=False, kw_only=True)
class Sprite(Actor):
    visible: bool = True
    x: float = 0
    y: float = 0
    size: float = 100
    direction: float = 90
    draggable: bool = False
    rotation_style: str = 'all around'

    def properties(self) -> dict:
        return {'visible': self.visible, 'x': self.x, 'y': self.y, 'size': self.size, 'direction': self.direction,
                'draggable': self.draggable, 'rotationStyle': self.rotation_style}


def _emit_script(emitter, script):
    with recording() as statements:
        script.body()
    if script.hat == 'procedures_definition':
        top = _emit_definition(emitter, script)
    else:
        top = emitter.add(script.hat, None, top=True)
        emitter.place(top, script.at)
        for name, value in (script.fields or {}).items():
            emitter.blocks[top]['fields'][name] = emitter.field(name, _field_value(name, value))
    if script.note is not None:
        emitter.attach(top, script.note)
    emitter.blocks[top]['next'] = emitter.stack(statements, top)


def _field_value(name, value):
    return Ref(BROADCAST, value) if name == 'BROADCAST_OPTION' else value


def _emit_definition(emitter, script):
    top = emitter.add('procedures_definition', None, top=True)
    emitter.place(top, script.at)
    prototype = emitter.add('procedures_prototype', top, shadow=True)
    emitter.blocks[top]['inputs']['custom_block'] = [1, prototype]
    ids = [short_id(index) for index in range(len(script.arguments))]
    for argument_id, name in zip(ids, script.arguments):
        reporter = emitter.add('argument_reporter_string_number', prototype, shadow=True)
        emitter.blocks[reporter]['fields']['VALUE'] = [name]
        emitter.blocks[prototype]['inputs'][argument_id] = [1, reporter]
    defaults = list(script.defaults) if script.defaults is not None else [''] * len(ids)
    emitter.blocks[prototype]['mutation'] = {
        'tagName': 'mutation', 'children': [], 'proccode': script.proccode,
        'argumentids': json.dumps(ids, separators=(',', ':')),
        'argumentnames': json.dumps(list(script.arguments), separators=(',', ':')),
        'argumentdefaults': json.dumps(defaults, separators=(',', ':')), 'warp': 'true' if script.warp else 'false'}
    return top
