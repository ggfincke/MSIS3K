# engine/session/progress.py
# carry a run across acts & zones: lives, score lives, emeralds, game & time over, and the hand-off code

from functools import reduce
import math

from engine.core.blocks import L, V, add, block, broadcast, call, eq, floor, join, list_, mul, or_, procedure, repeat, when
from engine.core.maps import BY_ID, zone_maps

# the game's zone order (sonic's route); a code names its issuer by index, so entries are never reordered once codes ship
ZONE_ORDER = [
    ('angel-island', 'ANGEL ISLAND'), ('hydrocity', 'HYDROCITY'), ('marble-garden', 'MARBLE GARDEN'),
    ('carnival-night', 'CARNIVAL NIGHT'), ('icecap', 'ICECAP'), ('launch-base', 'LAUNCH BASE'),
    ('mushroom-hill', 'MUSHROOM HILL'), ('flying-battery', 'FLYING BATTERY'), ('sandopolis', 'SANDOPOLIS'),
    ('lava-reef', 'LAVA REEF'), ('hidden-palace', 'HIDDEN PALACE'), ('sky-sanctuary', 'SKY SANCTUARY'),
    ('death-egg', 'DEATH EGG'), ('doomsday', 'DOOMSDAY'),
]


# a zone's place in ZONE_ORDER, or -1 for a zone outside it
def _zone_index(zone_id):
    return BY_ID[zone_id]['issuer'] if zone_id in BY_ID else -1


if list(BY_ID) != [zone_id for zone_id, _ in ZONE_ORDER]:
    raise ValueError('Campaign issuers must match the published code order')


def _entry_modes(zone_id, available_maps=None):
    return sorted({mode for entry in zone_maps(zone_id) if entry['shown'] == 1
                   and (available_maps is None or f"{zone_id}/{entry['act']}" in available_maps)
                   for mode in entry['modes']})


# SaveGame (loc_C464..loc_C498): check the selected title mode & the run's emeralds at the destination
def route_allowed(zone_id, character, emeralds, *, modes=None):
    allowed = reduce(or_, (eq(character, mode) for mode in (_entry_modes(zone_id) if modes is None else modes)))
    required = BY_ID[zone_id].get('requiredEmeralds')
    return allowed if required is None else allowed & eq(emeralds, required)


# a build takes a code (ENTER CODE on the title, the decode & the code screen) when it is not standalone and a zone it
# holds can follow a code's issuer: the zone isn't ZONE_ORDER's first, or the multi-zone project (multi,
# create_progress's) holds a zone after it, whose issuer's code the decode maps there; the first zone alone takes none
def takes_code_for(id, standalone=False, multi=None):
    own = _zone_index(id)
    if standalone:
        return False
    return own > 0 or (multi is not None and any(_zone_index(zone) > own for zone in multi['zones']))


# the GAME / TIME OVER words slide in 16 px a tick from 48 px past the view's edge
def over_slide_ticks(view):
    return math.ceil((view['halfWidth'] + 48) / 16)


# the code's 32 characters (no O, 0, I or 1); character i (1..32) is glyph costume hydro-glyph-i
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
# a code's characters, each one base-32 digit (an ALPHABET index) of its 40 bits
CODE_LENGTH = 8
BASE = len(ALPHABET)
# the code's layout version, and the points one unit of its 10-bit score field stands for
CODE_VERSION, CODE_SCORE_UNIT = 2, 10000


# character i (1..32) of the code alphabet
def _letter(index):
    return block('operator_letter_of', {'LETTER': index, 'STRING': ALPHABET})


# a sum keeps a value a number where a literal or a comparison would be text, as a tape's preset is
def _number(n):
    return add(n, 0)


def _clear_code():
    return [V.s3k_code.set(''), L.s3k_code_out.clear()]


# 40 bits msb first, packing version, issuer, lives, emeralds & score in 10,000s w/ an 8-bit checksum
# * every step stays an integer below 2^40, exact in doubles (layout: engine/NOTES.md#create_progress)
def _encode(zone_id):
    successor = BY_ID[zone_id]['successor']
    if successor is None:
        return _clear_code()
    header = CODE_VERSION * 32 + _zone_index(zone_id)
    packed = ((mul(header, 128) + V.s3k_code_l) * 128 + V.s3k_emeralds) * 1024 + V.s3k_code_s
    issue = [
        V.s3k_code_l.set(V.lives),
        when(V.s3k_code_l > 99, [V.s3k_code_l.set(99)]), when(V.s3k_code_l < 1, [V.s3k_code_l.set(1)]),
        V.s3k_code_s.set(floor(V.score / CODE_SCORE_UNIT)), when(V.s3k_code_s > 1023, [V.s3k_code_s.set(1023)]),
        V.s3k_code_n.set(packed),
        V.s3k_code_n.set(V.s3k_code_n * 256 + V.s3k_code_n % 251),
        repeat(CODE_LENGTH, [
            V.s3k_code_d.set(V.s3k_code_n % BASE + 1), V.s3k_code_n.set(floor(V.s3k_code_n / BASE)),
            L.s3k_code_out.insert(1, V.s3k_code_d), V.s3k_code.set(join(_letter(V.s3k_code_d), V.s3k_code)),
        ]),
    ]
    if BY_ID[zone_id]['terminalModes']:
        issue = [when(route_allowed(successor, V.s3k_character, V.s3k_emeralds), issue)]
    return [*_clear_code(), *issue]


# a valid issuer names the preceding campaign zone, even if this archive starts halfway through the campaign
# * only the accepted handoff writes the pick, in the held project's 1-based order
def _destinations(held, local, available_maps=None):
    choices = []
    for position, zone_id in enumerate(held, 1):
        destination = _zone_index(zone_id)
        if destination <= 0:
            continue
        accept = [V.s3k_code_ok.set(_number(1))] if zone_id == local else [
            V.s3k_code_ok.set(2), V.s3k_zone_pick.set(_number(position)),
        ]
        modes = _entry_modes(zone_id, available_maps)
        if not modes:
            raise ValueError(f'No code entry map for {zone_id}')
        if modes != [0, 1, 2, 3] or 'requiredEmeralds' in BY_ID[zone_id]:
            allowed = route_allowed(zone_id, V.s3k_character, V.s3k_code_e, modes=modes)
            accept = [when(allowed, accept, else_=[V.s3k_code_ok.set(0)])]
        choices.append(when((V.s3k_code_n % 32).eq(destination - 1), accept))
    return choices


# s3k_code_ok: 1 local, 2 handoff, -1 another issuer, 0 invalid payload or route
def _decode(held, local, available_maps=None):
    glyph = V.s3k_code_d
    valid_glyph = (glyph > 0) & (glyph < BASE + 1) & glyph.eq(floor(glyph))
    valid = V.s3k_code_ok.eq(1) & floor(V.s3k_code_n / 32).eq(CODE_VERSION)
    check_mode = []
    # all &k campaigns have the character picker. older single-character archives have no mode variable
    if any(_zone_index(zone) >= _zone_index('mushroom-hill') for zone in held):
        selected = reduce(or_, (V.s3k_character.eq(mode) for mode in range(4)))
        check_mode = [when(~selected, [V.s3k_code_ok.set(0)])]
    return [
        V.s3k_code_n.set(0), V.s3k_code_typed.set(''), V.s3k_code_k.set(1),
        V.s3k_code_ok.set(_number(L.s3k_code_entry.length.eq(CODE_LENGTH))),
        repeat(CODE_LENGTH, [
            glyph.set(L.s3k_code_entry[V.s3k_code_k]),
            when(~valid_glyph, [V.s3k_code_ok.set(0)]),
            V.s3k_code_n.set(V.s3k_code_n * BASE + (glyph - 1)),
            V.s3k_code_typed.set(join(V.s3k_code_typed, _letter(glyph))),
            V.s3k_code_k.change(1),
        ]),
        V.s3k_code_d.set(V.s3k_code_n % 256), V.s3k_code_n.set(floor(V.s3k_code_n / 256)),
        when(~V.s3k_code_d.eq(V.s3k_code_n % 251), [V.s3k_code_ok.set(0)]),
        V.s3k_code_s.set(V.s3k_code_n % 1024), V.s3k_code_n.set(floor(V.s3k_code_n / 1024)),
        V.s3k_code_e.set(V.s3k_code_n % 128), V.s3k_code_n.set(floor(V.s3k_code_n / 128)),
        V.s3k_code_l.set(V.s3k_code_n % 128), V.s3k_code_n.set(floor(V.s3k_code_n / 128)),
        when((V.s3k_code_l < 1) | (V.s3k_code_l > 99), [V.s3k_code_ok.set(0)]),
        *check_mode,
        when(valid, [V.s3k_code_ok.set(-1), *_destinations(held, local, available_maps)],
             else_=[V.s3k_code_ok.set(_number(0))]),
    ]


# the code screen & act progress (opt-ins, hand-offs & returned fragments: engine/NOTES.md#create_progress)
# engine/game.py's _GameBuilder calls it w/ these keywords, so the signature stays flat (noqa PLR0913)
def create_progress(*, view, acts, manifest, both, to_title, input_, multi=None, standalone=False,  # noqa: PLR0913
                    checkpoint_act=False, star_post_hit=False):
    local = manifest['id']
    held = multi['zones'] if multi is not None else [local]
    # the menus' keys w/ their gamepad stand-ins (engine/game.py runs the poll & declares its values)
    edge, menu_key = input_['edge'], input_['menuKey']
    if _zone_index(local) < 0:
        raise ValueError('The zone ' + local + ' is not in ZONE_ORDER')
    if multi is not None and (not 1 <= multi['index'] <= len(held) or held[multi['index'] - 1] != local):
        raise ValueError('Held zone position does not match ' + local)
    # a build that takes no code (takes_code_for) has no ENTER CODE row (engine/presentation/menus.py title_rows_for), decode or code
    # screen
    takes_code = takes_code_for(local, standalone, multi)
    # s3k_code_n, _d, _k, _l, _e & _s are the encode's & decode's working values; s3k_code_hold counts the ticks up or
    # down has been held since its press on the code screen
    initial = {
        's3k_next_life': 50000, 's3k_emeralds': 0, 's3k_emerald_count': 0, 's3k_zone_emerald': 0, 's3k_code': '',
        's3k_code_slot': 1, 's3k_code_shake': 0, 's3k_code_ok': 0, 's3k_code_typed': '',
        's3k_code_n': 0, 's3k_code_d': 0, 's3k_code_k': 0, 's3k_code_l': 0, 's3k_code_e': 0, 's3k_code_s': 0,
        's3k_code_hold': 0,
    }
    declarations = [
        *({'id': id, 'kind': 'variable', 'name': id, 'initialValue': value} for id, value in initial.items()),
        # the issued code's glyph indices & the picker's 8 slots
        list_('s3k_code_out', []),
        list_('s3k_code_entry', [1] * CODE_LENGTH),
    ]
    procedures = []

    def proc(id, body):
        procedures.append(procedure(id, body))

    # a retry, checkpoint or map reload never runs these resets, so taken rings stay taken
    new_game = [
        *_clear_code(), V.s3k_ddz_entry.set(0) if 'doomsday' in held else [],
        V.score.set(0), V.lives.set(3), V.s3k_emeralds.set(0), V.s3k_emerald_count.set(0), V.s3k_zone_emerald.set(0),
        L.s3k_special_got.clear(), V.s3k_next_life.set(50000),
        V.s3k_star_post_hit.set(0) if star_post_hit else [],
    ]

    # HUD_AddToScore: the score stops at 999,999 (9,999,990 shown) and each 50,000 points gives a life; GiveRing: rings
    # stop at 999, and the 100th & 200th ring each give one (Extra_life_flags bits 1 & 2, values 2 & 4); one ring call
    # gives at most one, so the 200 test waits on the 100 bit
    def lacks(bit):
        return V.s3k_life_flags % (bit * 2) < bit

    proc('s3k_progress_tick', [
        when(V.score > 9999990, [V.score.set(9999990)]),
        when(~(V.score < V.s3k_next_life), [V.s3k_next_life.change(50000), call('s3k_extra_life')]),
        when(V.rings > 999, [V.rings.set(999)]),
        when(~(V.rings < 100), [
            when(lacks(2), [V.s3k_life_flags.change(2), call('s3k_extra_life')], else_=[
                when(~(V.rings < 200) & lacks(4), [V.s3k_life_flags.change(4), call('s3k_extra_life')]),
            ]),
        ]),
    ])
    # Monitor_Give_1up & GiveRing's loc_1A5D8: a life (capped at 99) & mus_ExtraLife; during an act clear the jingle
    # plays as an effect so act-complete keeps playing
    proc('s3k_extra_life', [
        V.lives.change(1), when(V.lives > 99, [V.lives.set(99)]),
        when(V.s3k_transition_state > 0, [broadcast('sfx_one_up')],
             else_=[V.s3k_music_once_name.set('1-up'), broadcast('music_once')]),
    ])

    # the panel starts w/ s3k_over already 1 (GAME) or 2 (TIME); s3 plays mus_GameOver for both
    proc('s3k_over_start', [V.s3k_over_ticks.set(0), V.s3k_music_once_name.set('game-over'), broadcast('music_once')])
    # once both words have slid in, a confirm, x or enter press or 480 more ticks ends the panel: GAME OVER returns to
    # the title, TIME OVER restarts from the checkpoint at 0:00; loc_2D680 clears Saved_timer, so under checkpoint_act
    # the record's clock goes too, or a checkpoint in the other act would reload it (s3k_checkpoint_load)
    # * the slide's length is shared w/ engine/presentation/stage.py through over_slide_ticks
    slide = over_slide_ticks(view)
    ends = (V.confirm_edge.eq(1) | edge('x', 'menu_x_prev') | edge('enter', 'enter_prev')
            | ~(V.s3k_over_ticks < slide + 480))
    proc('s3k_over_tick', [
        V.s3k_over_ticks.change(1),
        when((V.s3k_over_ticks > slide) & ends, [
            when(V.s3k_over.eq(1), [*to_title, V.s3k_over.set(0), V.s3k_dead.set(0)], else_=[
                V.s3k_checkpoint_timer.set(0),
                V.s3k_saved_timer.set(0) if checkpoint_act else [],
                V.s3k_time_over.set(0), V.s3k_over.set(0), call('s3k_dead_respawn'),
            ]),
        ]),
    ])

    if not standalone:
        proc('s3k_code_encode', _encode(local))
    if takes_code:
        proc('s3k_code_decode', _decode(held, local, view.get('codeEntryMaps')))

    # an accepted code starts a new game w/ its lives, emeralds & score, at the first act this build holds
    code_state = [
        *new_game, V.lives.set(V.s3k_code_l), V.s3k_emeralds.set(V.s3k_code_e),
        # the emerald count is the set's popcount
        V.s3k_code_k.set(V.s3k_code_e),
        repeat(7, [V.s3k_emerald_count.change(V.s3k_code_k % 2), V.s3k_code_k.set(floor(V.s3k_code_k / 2))]),
        V.score.set(V.s3k_code_s * CODE_SCORE_UNIT),
        V.s3k_next_life.set((floor(V.score / 50000) + 1) * 50000),
    ]
    if 'doomsday' in held:
        issued_by_dez = (V.s3k_code_n % 32).eq(_zone_index('death-egg'))
        code_state.append(when(issued_by_dez, [V.s3k_ddz_entry.set(1)]))
    begin = [
        V.s3k_act.set(_number(acts[0])),
        V.s3k_act_request.set(_number(acts[0])) if both or multi is not None else [],
        call('begin_stage'),
    ]
    if multi is not None:
        handoff = [
            V.s3k_zone_index.set(V.s3k_zone_pick), V.s3k_zone_act.set(_number(1)),
            V.s3k_zone_carry.set(1), broadcast('s3k_zone_enter'),
        ]
        begin = [when(V.s3k_code_ok.eq(1), begin, else_=handoff)]
    # the code screen: left & right pick a slot, up & down step its character (wrapping 1..32) on the press and, held
    # past 20 ticks, every 4th tick after; z or space tries the code (a bad one shakes for 20 ticks & keeps the slots),
    # x or q goes back to the title
    entry = L.s3k_code_entry[V.s3k_code_slot]
    repeating = (V.s3k_code_hold > 20) & (V.s3k_code_hold % 4).eq(1)
    if takes_code:
        proc('s3k_code_tick', [
            when(V.s3k_code_shake > 0, [V.s3k_code_shake.change(-1)]),
            when(edge('left arrow', 'menu_left_prev'), [
                V.s3k_code_slot.change(-1), when(V.s3k_code_slot < 1, [V.s3k_code_slot.set(CODE_LENGTH)]),
            ]),
            when(edge('right arrow', 'menu_right_prev'), [
                V.s3k_code_slot.change(1), when(V.s3k_code_slot > CODE_LENGTH, [V.s3k_code_slot.set(1)]),
            ]),
            # the hold starts at a press & counts while up or down stays held
            when(edge('up arrow', 'menu_up_prev') | edge('down arrow', 'menu_down_prev'), [V.s3k_code_hold.set(1)], else_=[
                when((V.s3k_code_hold > 0) & (menu_key('up arrow') | menu_key('down arrow')),
                     [V.s3k_code_hold.change(1)], else_=[V.s3k_code_hold.set(0)]),
            ]),
            when(edge('up arrow', 'menu_up_prev') | (menu_key('up arrow') & repeating), [
                L.s3k_code_entry.replace(V.s3k_code_slot, entry % BASE + 1),
            ]),
            when(edge('down arrow', 'menu_down_prev') | (menu_key('down arrow') & repeating), [
                L.s3k_code_entry.replace(V.s3k_code_slot, (entry + (BASE - 2)) % BASE + 1),
            ]),
            when(V.confirm_edge.eq(1), [
                call('s3k_code_decode'),
                when(V.s3k_code_ok > 0, [*code_state, *begin], else_=[V.s3k_code_shake.set(20)]),
            ]),
            when(V.mode.eq('code') & (edge('x', 'menu_x_prev') | edge('q', 'menu_q_prev')), [V.mode.set('title')]),
        ])
    return {
        'declarations': declarations,
        'procedures': procedures,
        'fragments': {
            'newGame': new_game,
            'codeMode': when(V.mode_at_tick.eq('code'), [call('s3k_code_tick')]) if takes_code else [],
            'overTick': when(V.s3k_over > 0, [call('s3k_over_tick')]),
        },
    }
