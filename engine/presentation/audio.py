# engine/presentation/audio.py
# route a zone's sonic 3 effects & music loops and modern sonic's unleashed move sounds & voice

from collections.abc import Callable
from typing import Required, TypedDict

from engine.core.acts import act_shown, for_act
from engine.core.blocks import V, block, broadcast, call, floor, join, procedure, receive, scalar, stop, until, when
from engine.player.characters import CHAR, characters_live
from engine.core.js_compat import coalesce, js_truthy
from engine.presentation.menus import VOLUME_DEFAULTS

from engine.core.audio_targets import MUSIC_TARGET, EFFECTS_TARGET, BOOST_LOOP_TARGET, VOICE_TARGET


def play(name):
    return block('sound_play', {'SOUND_MENU': name})


def play_until_done(name):
    return block('sound_playuntildone', {'SOUND_MENU': name})


def volume(value):
    return block('sound_setvolumeto', {'VOLUME': value})


def live():
    return V.mode.eq('play')


# the results card is up: Obj_LevelResultsWait's mus_GotThroughAct is the last music until the results end, so no track
# starts or restarts under the tally (the act's own plays on until the jingle)
def results():
    return V.s3k_transition_state.eq(2)


def stop_workers():
    return stop('other scripts in sprite')


# every sound on every sprite; only audio_stop runs it here, and engine/game.py's fresh loads run their own
def stop_all():
    return block('sound_stopallsounds')


def hide():
    return block('looks_hide')


# the cues the engine itself sends (moves, shields, water, rings, monitors, springs, checkpoints, moving spikes, the
# shot pool & the results tally) w/ hydrocity's sounds; a zone's effectNames maps each, or passes this map as is.
# modern sonic's moves take day sonic's unleashed sounds; the world, objects & sonic 3 abilities keep their rips
ENGINE_EFFECTS = {
    'sfx_ring': 'ring', 'sfx_hit': 'break', 'sfx_spring': 'spring', 'sfx_checkpoint': 'checkpoint',
    'sfx_jump': 'unleashed-jump', 'sfx_boost': 'unleashed-boost', 'sfx_homing': 'unleashed-homing', 'sfx_dash': 'dash',
    'sfx_brake': 'skid', 'sfx_splash': 'splash', 'sfx_projectile': 'projectile', 'sfx_switch': 'switch',
    'sfx_water_skid': 'water-skid', 'sfx_fire_shield': 'fire-shield', 'sfx_bubble_shield': 'bubble-shield',
    'sfx_lightning_shield': 'lightning-shield', 'sfx_fire_attack': 'fire-attack', 'sfx_bubble_attack': 'bubble-attack',
    'sfx_electric_attack': 'electric-attack', 'sfx_register': 'register', 'sfx_big_ring': 'big-ring',
    'sfx_spike_move': 'spike-move',
}
# the cues the engine owns outright, w/ no zone mapping: the 1-up jingle as an effect over the act-complete tally, which
# the music sprite plays from its own jingle record, since scratch-audio decodes & keeps every record separately
OWNED_EFFECTS = {'sfx_one_up': '1-up'}
# the engine catalog's one-shot jingles, which every build's music sprite holds for music_once
JINGLES = ['1-up', 'game-over', 'emerald']
# private edge events keep playback outside the receiver restarted by each audio tick; a hit that drops no rings (a
# shield's, or a zone's hurtGuard knockback) plays HurtCharacter's sfx_Death w/o the death line (s3k_watch_hit)
WATCHED_EFFECTS = {
    's3k_watch_death': 'death', 's3k_watch_ring_loss': 'ring-loss', 's3k_watch_hit': 'death', 's3k_watch_roll': 'roll',
    's3k_watch_spindash': 'spindash', 's3k_watch_stomp': 'unleashed-stomp',
    's3k_watch_stomp_land': 'unleashed-stomp-land',
}
BOOST_LOOP = 'unleashed-boost-loop'
# unleashed's walk steps: water while running on the surface, metal plate on an object, concrete on the ground, none submerged
STEP_SURFACES = ['conc', 'mtlp', 'watr']
STEP_TAKES = 5
STEP_NAMES = [f'unleashed-step-{surface}-{take}' for surface in STEP_SURFACES for take in range(1, STEP_TAKES + 1)]

# sonic's air underwater (engine/world/air.py) in a zone w/ water (wetActs): its warning chime cue, the drown's sound (the
# death watch's, by s3k_death_cause) & mus_Drowning, which plays once & ends before he drowns
AIR_EFFECTS = {'sfx_air_ding': 'air-ding'}
AIR_WATCHED = {'s3k_watch_drown': 'drown'}
# a characters build's own cues (turbowarp only, engine/player/characters.py characters_live): tails' Tails_Move_FlySwim
# sfx_Flying & sfx_FlyTired (assets/characters-catalog.json, apart from marble garden's own flying) & knuckles'
# Knuckles_Gliding_HitWall sfx_Grab, Knuckles_Fall_From_Glide sfx_GlideLand & Knuckles_Sliding sfx_GroundSlide
CHARACTER_EFFECTS = {'sfx_char_fly': 'char-flying', 'sfx_char_fly_tired': 'char-fly-tired',
                     'sfx_char_grab': 'knuckles-grab', 'sfx_char_glide_land': 'knuckles-glide-land',
                     'sfx_char_slide': 'knuckles-ground-slide'}
DROWNING = 'drowning'

# the engine catalog's shared tracks that open w/ an intro (the driver's loop starts after it): each plays its intro once,
# then loops one driver pass, wherever a zone requests the track
ENGINE_INTROS = {'miniboss': 'miniboss-intro', 'invincibility': 'invincibility-intro'}


# a sound's name, or None for no sound (js's sound?.name)
def _name_of(sound):
    return None if sound is None else sound['name']


# the boss music hydrocity & marble garden share, spread into a zone's descriptor (opt-in: an engine default would give
# a zone w/o the arena loop the miniboss track): act 1's miniboss arena plays mus_Miniboss's intro once before its loop,
# and act 2's end boss the end boss intro once before its loop
def _boss_track(has, by_name):
    return by_name.get('miniboss') if has(1) else None


def _boss_music_start(*, acts, has, music, boss_music=None):
    boss_name = _name_of(boss_music)
    return [
        [V.s3k_music_name.set(music['name'] if boss_name is None else boss_name),
         V.s3k_music_intro.set(ENGINE_INTROS.get(boss_name, ''))] if has(1) else [],
        for_act(acts, 2, [V.s3k_music_name.set('end-boss'), V.s3k_music_intro.set('end-boss-intro')]),
    ]


BOSS_MUSIC = {'bossTrack': _boss_track, 'bossMusicStart': _boss_music_start}

# acts lists the acts this build holds; a single-act build carries only that act's tracks & cues; view is the build's
# profile, whose frame covers ticksPerFrame ticks (or the display-rate clock's count)
# every field an audio descriptor may set; create_audio throws on any other
AUDIO_FIELDS = ('effectNames', 'tracks', 'actEffects', 'bossTrack', 'streamedTracks', 'intros', 'validate', 'bossEffects',
                'bossMusicStart', 'voiceExtras', 'apparentAct', 'wetActs')


class AudioDescriptor(TypedDict, total=False):
    """A zone's audio descriptor (AUDIO_FIELDS; see zones/hydrocity/world/audio.py): act tracks & cues, the rest opt-in.

    by_name is the sounds by name (js's Map) & has(act) tests the held acts; the hooks get both as is.
    """

    # every cue -> its sound, in receiver order
    effectNames: Required[dict[str, str]]
    # act -> its loop
    tracks: Required[dict[int | str, str]]
    # act -> the cues only that act sends
    actEffects: dict[int | str, list[str]]
    # (has, by_name) -> the arena's loop sound, or None
    bossTrack: Callable[..., dict | None]
    # (has) -> the other tracks the build streams, in order (each held act's track must be the act music or one of them)
    streamedTracks: Callable[..., list[str] | None]
    # track -> the intro played once before it
    intros: dict[str, str]
    # (by_name, has): the zone's own checks, which raise
    validate: Callable[..., None]
    # (by_name) -> boss cues -> sounds
    bossEffects: Callable[..., dict[str, str] | None]
    # bossMusicStart(acts=, has=, music=, boss_music=) -> boss_music_start's track picks
    bossMusicStart: Callable[..., list | None]
    # (say) -> more voice lines
    voiceExtras: Callable[..., list | None]
    # the act track follows the shown act (engine/core/acts.py act_shown)
    apparentAct: bool
    # the acts w/ water (engine/world/air.py wet_acts), whose air's chime, drown & drowning track a build holding one carries
    wetActs: list[int]


# zone.hook?.(...): a hook the zone leaves out gives None
def _call_hook(zone, name, *args, **kwargs):
    hook = zone.get(name)
    return None if hook is None else hook(*args, **kwargs)


# an act-keyed map (tracks, actEffects) by act number: a js object's keys are strings, so a twin may key acts 1 & 2 and
# a json case '1' & '2'; both read the same
def _by_act(mapping):
    return {int(act): value for act, value in mapping.items()}


# a value in a thrown message as js concatenates it: a missing one (None) reads 'undefined'
def _text(value):
    return 'undefined' if value is None else value


# a sound's own fields by name, leaving out any the record lacks (JSON.stringify drops an undefined value)
def _fields(sound, *names):
    return {name: sound[name] for name in names if name in sound}


# a sound's loop span for the mapping: a missing or null loop point is the whole recording
def _loop_span(sound):
    start, end = sound.get('loopStartSample'), sound.get('loopEndSample')
    span = {'loopStartSample': 0 if start is None else start}
    if end is not None:
        span['loopEndSample'] = end
    elif 'sampleCount' in sound:
        span['loopEndSample'] = sound['sampleCount']
    return span


# the voice option silences the lines but keeps their cooldowns & take counters running
def _say(name, cooldown):
    line = 'unleashed-voice-' + name if isinstance(name, str) else join('unleashed-voice-', name)
    return [when(V.opt_voice, [play(line)]), V.s3k_voice_cooldown.set(cooldown)]


# audio_update comes once a drawn frame, so the cooldown counts down by the frame's ticks, stopping at 0
def _voice_cool_down(view):
    if view['interpolated']:
        frame_ticks = V.hfr_frame_ticks
        count_down = V.s3k_voice_cooldown.change(0 - frame_ticks)
    else:
        frame_ticks = view['ticksPerFrame']
        count_down = V.s3k_voice_cooldown.change(-frame_ticks)
    one_tick = not view['interpolated'] and frame_ticks == 1
    return when(V.s3k_voice_cooldown > 0, [
        count_down,
        [] if one_tick else when(V.s3k_voice_cooldown < 0, [V.s3k_voice_cooldown.set(0)]),
    ])


# defeats at most 2 s apart make a streak; its third defeat says "feeling good" once, over any cooldown, in place of
# that defeat's cheer
def _voice_streak(quiet):
    new_defeats = V.obj_enemy_defeats - V.s3k_voice_defeats
    return when(V.obj_enemy_defeats > V.s3k_voice_defeats, [
        when(V.stage_ticks - V.s3k_voice_streak_tick > 120, [V.s3k_voice_streak.set(0)]),
        V.s3k_voice_streak_tick.set(V.stage_ticks),
        when((V.s3k_voice_streak < 3) & ~(V.s3k_voice_streak + new_defeats < 3), [
            *_say('feeling-good', 60),
        ], else_=[when(quiet, [
            *_say(join('cheer-', V.s3k_voice_cheers % 3 + 1), 20), V.s3k_voice_cheers.change(1),
        ])]),
        V.s3k_voice_streak.change(new_defeats),
    ])


# sonic's render sends a step as each foot plants; the takes cycle in order, as the game has no randomness
def _footstep_script():
    return receive('s3k_audio_sfx_footstep', 'sfx_footstep', [when(live() & ~V.in_water, [
        V.s3k_audio_step.set(V.s3k_audio_step % STEP_TAKES + 1),
        when(V.s3k_water_running, [play(join('unleashed-step-watr-', V.s3k_audio_step))], else_=[
            when(V.obj_standing > 0, [play(join('unleashed-step-mtlp-', V.s3k_audio_step))],
                 else_=[play(join('unleashed-step-conc-', V.s3k_audio_step))]),
        ]),
    ])])


def _media_assignment(target_name, name):
    return {'targetName': target_name, 'sourceId': name, 'name': name}


def _track(sound, *extra, **fields):
    return {'name': sound['name'], 'targetName': MUSIC_TARGET, **_fields(sound, 'durationSeconds', *extra), **fields,
            **_loop_span(sound)}


# the mapping's prose, which describes how the sprites below behave
MAPPING_NOTES = {
    'pause': 'Music and effects mute; music playhead continues. M changes music_volume through the game clock.',
    'loop': 'The source begins at loop start; the non-waited worker restarts the exact loop recording when '
            'playback completes. Scratch scheduling may add a frame between repeats.',
    'lifecycle': 'Title is quiet; a fresh stage load (a new game, restart, zone entry or death respawn) cancels '
                 'every preceding sound, while any other music change stops only the music sprite\'s own '
                 'sounds, so effects, voice lines and the boost loop play on through it; invincibility replaces '
                 'the act loop until its timer expires outside the boss arena; the arena silences the current loop for the boss fade '
                 'wait (121 ticks, 91 for the Marble Garden act 1 miniboss) before starting the admitted miniboss '
                 'loop, which powerups cannot replace; audio_stop ends music and active effects. The act 1 clear '
                 'restores the act 1 track at the signpost, plays act-complete once through music_once, and act 2 '
                 'starts its own track at the act switch; an override track wins over invincibility and the act '
                 'track, and the override fade holds the music silent either side of the Knuckles cutscene theme. '
                 'The Knuckles theme, the boss tracks, invincibility and any act track whose song opens before its '
                 'loop play a separate intro once, then loop one driver pass.',
    'jinglesLifecycle': 'A jingle (act-complete, 1-up, emerald, game-over) arrives through music_once: it stops '
                        'the loop, plays once, and the watch then restarts the requested track from its loop '
                        'start, since Scratch cannot resume a sound mid-way; a boss track the jingle cut restarts '
                        'through boss_music_start, its intro included, and a level track cut inside the boss '
                        'arena, where the watch is shut, through music_start; the watch stays quiet while the '
                        'GAME / TIME OVER panel is up. Nothing follows act-complete: no track starts while the '
                        'results card is up, and the act switch or the next stage starts the next one. A 1-up '
                        'during an act clear plays as the effect sfx_one_up over act-complete instead of cutting '
                        'it, from the one 1-up record on the music sprite. The jingles are encoded as the tier '
                        'of the archive encodes music (tools/core/tiers.mjs).',
}


class _AudioBuilder:
    """The state create_audio's steps share while they validate the zone's descriptor & emit the audio targets.

    __init__ runs the checks in the order the descriptor errors surface; build then makes each sprite in the
    archive's order, so the zone's hooks run in a fixed sequence.
    """

    def __init__(self, zone: AudioDescriptor, sounds, acts, view):
        self.zone, self.sounds, self.acts, self.view = zone, sounds, acts, view
        self._check_descriptor()
        self._read_cues()
        self._find_music()
        self._check_act_tracks()
        self._check_catalog()
        self._derive_music_blocks()

    def has(self, act):
        return act in self.acts

    def _check_descriptor(self):
        for key in self.zone:
            if key not in AUDIO_FIELDS:
                raise ValueError('Unknown audio descriptor field ' + key)
        if not js_truthy(self.view):
            raise ValueError('createAudio needs the build profile (view) for its frame ticks')

    def _read_cues(self):
        zone = self.zone
        self.effect_names, self.tracks = zone['effectNames'], _by_act(zone['tracks'])
        self.act_effects = {1: [], 2: [], **_by_act(coalesce(zone.get('actEffects'), {}))}
        for event in ENGINE_EFFECTS:
            if not js_truthy(self.effect_names.get(event)):
                raise ValueError('The zone maps no sound to the engine cue ' + event)

    # the act music, the boss & invincibility tracks, & the zone's own checks & streamed tracks
    def _find_music(self):
        zone, has = self.zone, self.has
        first_track = self.tracks.get(1 if has(1) else 2)
        self.music = next((sound for sound in self.sounds if sound['name'] == first_track), None)
        if self.music is None:
            raise ValueError('Act music has not been admitted to the sound catalog: ' + _text(first_track))
        self.by_name = {sound['name']: sound for sound in self.sounds}
        self.boss_music = _call_hook(zone, 'bossTrack', has, self.by_name)
        self.invincibility_music = self.by_name.get('invincibility')
        if self.invincibility_music is None:
            raise ValueError('Invincibility music has not been admitted to the sound catalog')
        _call_hook(zone, 'validate', self.by_name, has)
        self.live_music = coalesce(_call_hook(zone, 'streamedTracks', has), [])

    # each held act's track must be in the sound catalog & the music sprite (the act music, or a streamed track), or that
    # act would play silence
    def _check_act_tracks(self):
        for act in [act for act in [1, 2] if self.has(act)]:
            track = self.tracks.get(act)
            if track not in self.by_name:
                raise ValueError(f'Act {act} music is missing: {_text(track)}')
            if track != self.music['name'] and track not in self.live_music:
                raise ValueError(f'Act {act} music is not in the music sprite: {_text(track)}')

    # every jingle, intro, air & effect sound the build plays must be in the catalog; then which cues the build holds
    def _check_catalog(self):
        zone, by_name = self.zone, self.by_name
        for name in JINGLES:
            if name not in by_name:
                raise ValueError('Jingle has not been admitted to the sound catalog: ' + name)
        boss_name, invincibility_name = _name_of(self.boss_music), self.invincibility_music['name']
        self.engine_intros = [intro for intro in (ENGINE_INTROS.get(name) for name in (boss_name, invincibility_name))
                              if intro]
        for name in self.engine_intros:
            if name not in by_name:
                raise ValueError('Track intro has not been admitted to the sound catalog: ' + name)
        # a build holding a wet act carries the air's sounds
        self.air = any(self.has(act) for act in coalesce(zone.get('wetActs'), []))
        self.air_watched = AIR_WATCHED if self.air else {}
        for name in [DROWNING, *AIR_EFFECTS.values(), *AIR_WATCHED.values()] if self.air else []:
            if name not in by_name:
                raise ValueError('Air sound has not been admitted to the sound catalog: ' + name)
        # only a turbowarp build carries the characters' sounds, so a scratch archive keeps its bytes
        # * sfx_char_jump is the cpu sidekick's jump: the zone's jump sound w/o sonic's jump line (s3k_voice_jump)
        cpu_jump = {'sfx_char_jump': self.effect_names['sfx_jump']}
        self.char_effects = {**CHARACTER_EFFECTS, **cpu_jump} if characters_live(self.view) else {}
        for name in self.char_effects.values():
            if name not in by_name:
                raise ValueError('Character sound has not been admitted to the sound catalog: ' + name)
        self.music_names = [self.music['name'], boss_name, invincibility_name, *self.engine_intros,
                            *self.live_music, *JINGLES, *([DROWNING] if self.air else [])]
        boss_effects = coalesce(_call_hook(zone, 'bossEffects', by_name), {})
        absent = {event for act in [1, 2] if not self.has(act) for event in self.act_effects[act]}
        self.all_effects = {event: name for event, name in {**self.effect_names, **boss_effects}.items()
                            if event not in absent}
        owned = [*self.effect_names.values(), *OWNED_EFFECTS.values(), *WATCHED_EFFECTS.values()]
        for name in [*dict.fromkeys(owned), BOOST_LOOP, *STEP_NAMES]:
            if name not in by_name:
                raise ValueError('Effect sound is missing: ' + name)

    # the track request, intro picks & drowning reset the music sprite's scripts share
    def _derive_music_blocks(self):
        music_name = self.music['name']
        # an override (a cutscene theme) wins, then invincibility, then the shown act's track (Restore_LevelMusic reads
        # Apparent_zone_and_act); the override 'fade' keeps the music silent
        act_track = for_act(self.acts, 1, [V.s3k_music_requested.set(music_name)],
                            [V.s3k_music_requested.set(self.tracks.get(2))], act_shown(self.zone.get('apparentAct')))
        self.request_track = when(V.s3k_music_override.eq(''), [
            when(V.obj_invincibility_ticks > 0, [V.s3k_music_requested.set(self.invincibility_music['name'])],
                 else_=[act_track]),
        ], else_=[V.s3k_music_requested.set(V.s3k_music_override)])
        # a track w/ an intro starts w/ it, then loops from the driver's loop point; the music sprite holds the intro of
        # every engine track it holds
        intros = {**ENGINE_INTROS, **coalesce(self.zone.get('intros'), {})}
        self.track_intro = [V.s3k_music_intro.set(''), *(when(V.s3k_music_name.eq(track), [V.s3k_music_intro.set(intro)])
                                                         for track, intro in intros.items())]
        # every other music start ends the drowning track's hold
        self.drown_ends = [V.s3k_music_drown.set(0)] if self.air else []

    def build(self):
        return {
            'targets': [self._music_sprite(), self._effects_sprite(), self._boost_loop_sprite(), self._voice_sprite()],
            'stageDeclarations': self._stage_declarations(),
            'mediaAssignments': self._media_assignments(),
            'mapping': self._mapping(),
        }

    def _music_sprite(self):
        return {
            'id': 's3k_audio_music', 'name': MUSIC_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar(id) for id in ['s3k_music_active', 's3k_music_name', 's3k_music_requested',
                                                   's3k_music_intro', 's3k_music_once', 's3k_music_boss',
                                                   *(['s3k_music_drown'] if self.air else [])]],
            'procedures': [self._music_watch()],
            'scripts': self._music_scripts(),
        }

    # settle track state before volume can yield and the next tick restarts its receiver
    # * a one-shot jingle owns the music until it ends; the watch then restarts the requested track
    def _music_watch(self):
        # the watch's gate: in play, outside the boss arena & the results, w/ no jingle, fade or GAME / TIME OVER panel
        # holding the music; mus_Drowning holds it from its start until a track replaces it, silent once it ends
        held = V.obj_boss_started | results() | V.s3k_music_once | V.s3k_music_override.eq('fade')
        watch_open = live() & ~held & V.s3k_over.eq(0)
        if self.air:
            watch_open = watch_open & ~V.s3k_music_drown
        return procedure('s3k_music_watch', [
            # the GAME / TIME OVER panel's jingle holds the music until the panel closes
            when(watch_open, [
                self.request_track,
                when(~V.s3k_music_active | ~V.s3k_music_requested.eq(V.s3k_music_name), [
                    V.s3k_music_name.set(V.s3k_music_requested), *self.track_intro, V.s3k_music_active.set(1),
                    broadcast('s3k_music_switch'),
                ]),
            ]),
        ])

    # Player_ResetAirTimer's restore once the countdown started: the boss's track where it was playing, else the level's
    # (invincibility's while it lasts), as music_start picks it; the drowning track's hold w/o a restore (a track already
    # replaced it) keeps that track
    def _air_scripts(self):
        if not self.air:
            return []
        return [
            receive('s3k_music_drowning', 'music_drowning', [
                stop_workers(), V.s3k_music_drown.set(1), V.s3k_music_once.set(0),
                volume(V.music_volume), play_until_done(DROWNING),
            ]),
            receive('s3k_music_air_restore', 'music_air_restore', [when(V.s3k_music_drown, [
                V.s3k_music_drown.set(0),
                when(V.s3k_music_boss, [broadcast('boss_music_start')], else_=[broadcast('music_start')]),
            ])]),
        ]

    def _music_scripts(self):
        drown_ends, track_intro, request_track = self.drown_ends, self.track_intro, self.request_track
        return [
            receive('s3k_music_init', 'game_init', [
                hide(), V.s3k_music_active.set(0), V.s3k_music_name.set(self.music['name']), V.s3k_music_intro.set(''),
                V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *drown_ends, volume(0),
            ]),
            # Restore_LevelMusic: the start of a stage or the signpost picks the same track the watch would
            # * a music change stops only the music sprite's waited sounds (stop_workers' STOP_FOR_TARGET), so effects,
            # voice & boost loop play on, unlike zStopAllSound; a fresh load (begin_stage, s3k_dead_respawn) stops all
            receive('s3k_music_start', 'music_start', [
                stop_workers(), request_track, V.s3k_music_name.set(V.s3k_music_requested), *track_intro,
                V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *drown_ends, V.s3k_music_active.set(1),
                volume(V.music_volume), broadcast('s3k_music_worker'),
            ]),
            receive('s3k_boss_music_fade', 'boss_music_fade', [
                stop_workers(), V.s3k_music_active.set(0), V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *drown_ends,
                volume(0),
            ]),
            # the zone picks the boss track & its intro
            receive('s3k_boss_music_start', 'boss_music_start', [
                stop_workers(),
                coalesce(_call_hook(self.zone, 'bossMusicStart', acts=self.acts, has=self.has, music=self.music,
                                    boss_music=self.boss_music), []),
                V.s3k_music_once.set(0), V.s3k_music_boss.set(1), *drown_ends, V.s3k_music_active.set(1),
                volume(V.music_volume), broadcast('s3k_music_worker'),
            ]),
            # this private event is never awaited by the simulation or rendering clock
            receive('s3k_music_loop', 's3k_music_worker', [
                when(~V.s3k_music_intro.eq(''), [play_until_done(V.s3k_music_intro)]),
                until(~V.s3k_music_active, [play_until_done(V.s3k_music_name)]),
            ]),
            # a jingle stops the loop & plays once; the track it cut then restarts from its loop start, as scratch can't
            # resume a sound (detail: engine/NOTES.md#s3k_music_once_play)
            # * s3k_music_active stays set through a jingle & mus_Drowning, so the jingle's end knows a track was cut
            receive('s3k_music_once_play', 'music_once', [
                stop_workers(), V.s3k_music_once.set(1), *drown_ends, volume(V.music_volume),
                play_until_done(V.s3k_music_once_name), V.s3k_music_once.set(0),
                when(V.s3k_over.eq(0) & ~results(), [
                    when(V.s3k_music_boss, [broadcast('boss_music_start')], else_=[
                        when(V.s3k_music_active & V.obj_boss_started, [broadcast('music_start')]),
                    ]),
                ]),
                V.s3k_music_active.set(0),
            ]),
            # track changes restart the music worker once; the tick receiver only queues them
            receive('s3k_music_switch', 's3k_music_switch', [
                stop_workers(), V.s3k_music_active.set(1), volume(V.music_volume),
                broadcast('s3k_music_worker'),
            ]),
            # the arena owns its silence and miniboss loop, including powerup pickups
            receive('s3k_music_volume', 'audio_update', [
                call('s3k_music_watch'), when(live(), [volume(V.music_volume)], else_=[volume(0)]),
            ]),
            receive('s3k_music_stop', 'audio_stop', [
                stop_workers(), V.s3k_music_active.set(0), V.s3k_music_once.set(0), V.s3k_music_boss.set(0), *drown_ends,
                volume(0), stop_all(),
            ]),
            *self._air_scripts(),
            # an owned effect plays over the music, not through music_once, so the jingle it plays over runs on; it waits
            # on its sound so the next music change's stop_workers ends it as it ends the track (the 1-up is music)
            *(receive('s3k_audio_' + event, event, [when(live(), [volume(V.music_volume), play_until_done(name)])])
              for event, name in OWNED_EFFECTS.items()),
        ]

    def _effects_sprite(self):
        return {
            'id': 's3k_audio_effects', 'name': EFFECTS_TARGET, 'properties': {'visible': False, 'volume': VOLUME_DEFAULTS['sfx_volume']},
            'declarations': [scalar(id) for id in ['s3k_audio_deaths', 's3k_audio_invulnerability', 's3k_audio_roll',
                                                   's3k_audio_charge', 's3k_audio_rings', 's3k_audio_stomp',
                                                   's3k_audio_step']],
            'procedures': [self._effects_watch()],
            'scripts': self._effects_scripts(),
        }

    # detect each edge and cache it atomically before any sound primitive can yield
    def _effects_watch(self):
        # a drown (engine/world/air.py) plays sfx_Drown in place of the kill's sfx_Death
        death_cue = broadcast('s3k_watch_death')
        if self.air:
            death_cue = when(V.s3k_death_cause.eq('drown'), [broadcast('s3k_watch_drown')], else_=[death_cue])
        return procedure('s3k_effects_watch', [
            when(live(), [
                when(V.deaths > V.s3k_audio_deaths, [death_cue], else_=[
                    when((V.invulnerable_ticks > V.s3k_audio_invulnerability) & (V.invulnerable_ticks > 60), [
                        when(V.rings < V.s3k_audio_rings, [broadcast('s3k_watch_ring_loss')],
                             else_=[broadcast('s3k_watch_hit')]),
                    ]),
                ]),
                when(V.grounded & V.rolling & (~V.s3k_audio_roll & V.spin_charge.eq(0)), [broadcast('s3k_watch_roll')]),
                when(V.spin_charge > V.s3k_audio_charge, [broadcast('s3k_watch_spindash')]),
                # the down stomp whooshes on its start and thuds where it lands; the bubble shield's bounce has its
                # own sound
                when(V.stomp_active & ~V.s3k_audio_stomp & ~V.s3k_shield_action.eq(7), [broadcast('s3k_watch_stomp')]),
                when(V.s3k_audio_stomp & (V.grounded & ~V.stomp_active), [broadcast('s3k_watch_stomp_land')]),
            ]),
            V.s3k_audio_deaths.set(V.deaths), V.s3k_audio_invulnerability.set(V.invulnerable_ticks),
            V.s3k_audio_roll.set(V.rolling), V.s3k_audio_charge.set(V.spin_charge), V.s3k_audio_rings.set(V.rings),
            V.s3k_audio_stomp.set(V.stomp_active & ~V.s3k_shield_action.eq(7)),
        ])

    def _effects_scripts(self):
        air = self.air
        return [
            receive('s3k_effects_init', 'game_init', [
                hide(), volume(V.sfx_volume), V.s3k_audio_deaths.set(0), V.s3k_audio_invulnerability.set(0),
                V.s3k_audio_roll.set(0), V.s3k_audio_charge.set(0), V.s3k_audio_rings.set(V.rings),
                V.s3k_audio_stomp.set(0),
            ]),
            receive('s3k_effects_reset', 'stage_load', [
                V.s3k_audio_deaths.set(V.deaths), V.s3k_audio_invulnerability.set(V.invulnerable_ticks),
                V.s3k_audio_roll.set(0), V.s3k_audio_charge.set(0), V.s3k_audio_rings.set(V.rings),
                V.s3k_audio_stomp.set(0),
            ]),
            receive('s3k_effects_update', 'audio_update', [
                call('s3k_effects_watch'), when(live(), [volume(V.sfx_volume)], else_=[volume(0)]),
            ]),
            # no receiver sets the volume before it plays: the block yields, so the same cue a step later would restart
            # the receiver before its sound (s3k_effects_update sets the sprite's volume every frame)
            *(receive('s3k_audio_' + event, event, [when(live(), [play(name)])])
              for event, name in {**WATCHED_EFFECTS, **self.air_watched, **self.all_effects,
                                  **(AIR_EFFECTS if air else {}), **self.char_effects}.items()),
            _footstep_script(),
        ]

    # unleashed's jet roars on while the ground boost holds: its own sprite repeats the looped region and drops to
    # silence the tick the boost ends, so the cut never waits for the playing pass or touches the other effects
    def _boost_loop_sprite(self):
        boost_on = live() & V.boost_active
        return {
            'id': 's3k_audio_boost_loop', 'name': BOOST_LOOP_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar('s3k_boost_loop_on')], 'procedures': [],
            'scripts': [
                receive('s3k_boost_loop_init', 'game_init', [hide(), V.s3k_boost_loop_on.set(0), volume(0)]),
                receive('s3k_boost_loop_update', 'audio_update', [
                    when(boost_on, [
                        when(~V.s3k_boost_loop_on, [V.s3k_boost_loop_on.set(1), broadcast('s3k_boost_loop_worker')]),
                        volume(V.sfx_volume),
                    ], else_=[V.s3k_boost_loop_on.set(0), volume(0)]),
                ]),
                receive('s3k_boost_loop_play', 's3k_boost_loop_worker', [
                    until(~V.s3k_boost_loop_on, [play_until_done(BOOST_LOOP)]),
                ]),
            ],
        }

    # jason griffith's unleashed lines, kept sparing: act start, every other jump, each boost, enemy defeats, hurts, the
    # death, a beaten boss, the act 2 arrival & one results line by total. takes cycle in order (no randomness) & a
    # short cooldown keeps jump & defeat lines apart; hurt & death always speak
    def _voice_sprite(self):
        quiet = V.s3k_voice_cooldown.eq(0)
        # the lines are sonic's, so a characters build speaks only while he is player 1 (a receiver runs after the
        # sidekick's pass has swapped player 1 back in)
        speaks = live() & V.s3k_char.eq(CHAR['sonic']) if characters_live(self.view) else live()
        settle = [
            V.s3k_voice_streak.set(0), V.s3k_voice_streak_tick.set(-999), V.s3k_voice_defeats.set(V.obj_enemy_defeats),
            V.s3k_voice_boss.set(V.obj_boss_defeated), V.s3k_voice_lock.set(V.s3k_transition_lock),
            V.s3k_voice_cooldown.set(0),
        ]
        # a fresh act from the title or a restart arms the opening line; the act switch's load does not
        arm_start = V.s3k_voice_started.set((V.stage_ticks > 9) | ~V.s3k_transition_state.eq(0))
        return {
            'id': 's3k_audio_voice', 'name': VOICE_TARGET, 'properties': {'visible': False, 'volume': 0},
            'declarations': [scalar(id) for id in ['s3k_voice_cooldown', 's3k_voice_jumps', 's3k_voice_boosts',
                                                   's3k_voice_cheers', 's3k_voice_hurts', 's3k_voice_defeats',
                                                   's3k_voice_streak', 's3k_voice_streak_tick', 's3k_voice_boss',
                                                   's3k_voice_lock', 's3k_voice_started']],
            'procedures': [],
            'scripts': [
                receive('s3k_voice_init', 'game_init', [
                    hide(), volume(0), V.s3k_voice_jumps.set(0), V.s3k_voice_boosts.set(0), V.s3k_voice_cheers.set(0),
                    V.s3k_voice_hurts.set(0), V.s3k_voice_started.set(1), *settle,
                ]),
                # a load's stop-all ends the opening's waited half & its thread would go on to "go!", so the load,
                # sent in the same step, stops it first
                receive('s3k_voice_reset', 'stage_load', [stop_workers(), *settle, arm_start]),
                self._voice_update(quiet, speaks),
                *self._voice_lines(quiet, speaks),
            ],
        }

    # every check runs before the volume primitive, which can yield until the next frame restarts this receiver
    def _voice_update(self, quiet, speaks):
        return receive('s3k_voice_update', 'audio_update', [
            when(speaks, [
                _voice_cool_down(self.view),
                # a few ticks into a fresh act, well after its load's stop-all (engine/game.py begin_stage), so the
                # opening line plays whole
                when(~V.s3k_voice_started & (V.stage_ticks > 6), [
                    V.s3k_voice_started.set(1), V.s3k_voice_cooldown.set(90), broadcast('s3k_voice_opening'),
                ]),
                _voice_streak(quiet),
                when(V.obj_boss_defeated & ~V.s3k_voice_boss, _say('boss', 40)),
                coalesce(_call_hook(self.zone, 'voiceExtras', _say), []),
            ]),
            V.s3k_voice_defeats.set(V.obj_enemy_defeats), V.s3k_voice_boss.set(V.obj_boss_defeated),
            V.s3k_voice_lock.set(V.s3k_transition_lock),
            when(live(), [volume(V.voice_volume)], else_=[volume(0)]),
        ])

    def _voice_lines(self, quiet, speaks):
        return [
            receive('s3k_voice_opening_play', 's3k_voice_opening', [when(V.opt_voice, [
                play_until_done('unleashed-voice-here-we'), play('unleashed-voice-go'),
            ])]),
            receive('s3k_voice_jump', 'sfx_jump', [when(speaks, [
                V.s3k_voice_jumps.change(1),
                when((V.s3k_voice_jumps % 2).eq(1) & quiet,
                     _say(join('jump-', floor(V.s3k_voice_jumps / 2) % 2 + 1), 20)),
            ])]),
            # ground boost & air boost alternate their two shouts
            receive('s3k_voice_boost', 'sfx_boost', [when(speaks & quiet, [
                *_say(join('boost-', V.s3k_voice_boosts % 2 + 1), 20), V.s3k_voice_boosts.change(1),
            ])]),
            # every hit sonic lives through says a hurt line: the ring loss & the ringless one
            *(receive(id, event, [when(speaks, [
                *_say(join('hurt-', V.s3k_voice_hurts % 3 + 1), 30), V.s3k_voice_hurts.change(1),
            ])]) for id, event in [('s3k_voice_hurt', 's3k_watch_ring_loss'), ('s3k_voice_hit', 's3k_watch_hit')]),
            *(receive(id, event, [when(speaks, _say('death', 60))]) for id, event in [
                ('s3k_voice_death', 's3k_watch_death'), *([('s3k_voice_drown', 's3k_watch_drown')] if self.air else [])]),
            # unleashed's rank line for the results card's rank (1 S to 4 C), set as the tally empties
            receive('s3k_voice_result', 'sfx_register', [when(speaks, [
                when(V.s3k_results_rank.eq(1), _say('result-beautiful', 60), else_=[
                    when(V.s3k_results_rank.eq(2), _say('result-sweet', 60), else_=[
                        when(V.s3k_results_rank.eq(3), _say('result-not-bad', 60), else_=_say('result-no-problem', 60)),
                    ]),
                ]),
            ])]),
        ]

    # the engine & owned cues are declared even w/o a receiver (an act's cue a single-act build drops), so the
    # simulation can always send them
    def _stage_declarations(self):
        broadcasts = dict.fromkeys([
            's3k_music_worker', 's3k_music_switch', 's3k_boost_loop_worker', 's3k_voice_opening', 'boss_music_fade',
            'boss_music_start', 'music_once', 'sfx_footstep', *self.all_effects, *ENGINE_EFFECTS, *OWNED_EFFECTS,
            *WATCHED_EFFECTS, *self.air_watched, *self.char_effects,
        ])
        return [
            *({'id': id, 'kind': 'broadcast', 'name': id} for id in broadcasts),
            # the simulation names an override track or a one-shot jingle; '' means none
            *({'id': id, 'kind': 'variable', 'name': id, 'initialValue': ''}
              for id in ['s3k_music_override', 's3k_music_once_name']),
        ]

    # a sound joins the build only when a track or cue of its acts plays it; the 1-up is both a jingle & an owned effect,
    # both on the music sprite's one record
    def _media_assignments(self):
        effect_sounds = {*self.all_effects.values(), *WATCHED_EFFECTS.values(),
                         *(AIR_EFFECTS.values() if self.air else []), *self.air_watched.values(),
                         *self.char_effects.values()}

        def targets_of(name):
            return [*([MUSIC_TARGET] if name in self.music_names else []), *([EFFECTS_TARGET] if name in effect_sounds else [])]

        voice_names = [sound['name'] for sound in self.sounds if sound['name'].startswith('unleashed-voice-')]
        return [
            *(_media_assignment(target_name, sound['name']) for sound in self.sounds
              for target_name in targets_of(sound['name'])),
            _media_assignment(BOOST_LOOP_TARGET, BOOST_LOOP),
            *(_media_assignment(EFFECTS_TARGET, name) for name in STEP_NAMES),
            *(_media_assignment(VOICE_TARGET, name) for name in voice_names),
        ]

    def _streamed(self, name):
        sound = self.by_name[name]
        return _track(sound, loop=coalesce(sound.get('loop'), False))

    def _mapping(self):
        boss_music = self.boss_music
        return {
            'music': _track(self.music, 'sampleRate', 'sampleCount'),
            'bossMusic': None if boss_music is None else _track(boss_music),
            'invincibilityMusic': _track(self.invincibility_music),
            'act2Music': [self._streamed(name) for name in self.live_music],
            'jingles': JINGLES,
            'effects': self.all_effects,
            **MAPPING_NOTES,
        }


# a build's audio for the zone's descriptor
def create_audio(*, zone: AudioDescriptor, sounds, acts, view):
    return _AudioBuilder(zone, sounds, acts, view).build()
