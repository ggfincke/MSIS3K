# zones/carnival-night/events/act2_story.py
# act 2's story objects as an object family: water level objects, buttons, knuckles' rows & the balloons' bubbles

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import V, call, list_, procedure, when
from engine.objects.bubbler import balloon_bubbles, bubble_pool_rows, bubble_pool_spawn, bubble_spawn, bubble_tick
from engine.player.characters import characters_live
from engine.objects.cutscene_knuckles import knuckles_script, knuckles_state
from engine.objects.rows import all_, get, put
from engine.world.shake import SCREEN_SHAKE_ARRAY
from engine.world.water import water_target
from zones.carnival_night.events.story import (BUTTON, KNUX, KNUX_2A, KNUX_2B, WATER_BUTTON, button_presses, cork_water,
                                        knuckles_buttons, layout_2b, story_reset, story_rows, story_scripts,
                                        water_button_contact)

# every story id is ported here (objects.py merges this into NOT_PORTED)
NOT_PORTED = {}
# a story row's marker (its range column): a water level cork floor (Obj_CNZWaterLevelCorkFloor) & the rows this
# family adds after knuckles (2A's wall, 2B's tubes)
STORY = 1
# the effect states of sub_317AE's bubbles by subtype (byte_3185A), objects.py's draw stateKinds; past
# the animals' 12-14, as 0-11 are the shots', the engine's, the puff's, the bumper score's & act 1's end sign's (10, 11)
BUBBLE_STATES = {0: 15, 1: 16, 3: 17}
# a bubble's ticks at most: the source's $88/256 rise crosses a 224 px screen in about 420 (engine/objects/bubbler.py)
BUBBLE_LIFE = 420
# the bubbles' own slots: two four-balloon clusters' worth, 4 bubbles a balloon (engine/objects/bubbler.py bubble_pool_rows)
BUBBLE_SLOTS = 32


def _act2(c):
    return 2 in c['acts']


def _rows(c):
    return story_rows(c['rows']) if _act2(c) else {}


# the flagged cork floors' row numbers (Obj_CNZWaterLevelCorkFloor)
def _water_corks(c):
    return [n for n, row in enumerate(c['rows'], 1) if row['kind'] == 'cork-floor' and row['range'] == STORY]


# Obj_CutsceneButton & Obj_CNZWaterLevelButton (ObjDat_CutsceneButton) sit 4 px under their placement (addq.w #4);
# the water button is SolidObjectFull $1B (d1, width + $B), 4 & 5; knuckles is unflipped (row flip -1, as the hops'
# bset & the landing's bclr write) & 136's cork floor is Obj_CorkFloor subtype 1 w/ the water flag
def _init_row(row, o, act=None, **_):
    if o['id'] in (131, 137):
        row['y'] = row['origin_y'] = -(o['y'] + 4)
    if o['id'] == 137:
        row.update(width=0x10, top=4)
    if o['id'] == 130:
        row['flip'] = -1
    if o['id'] == 136:
        row['range'] = STORY


# 2A's wall child (ChildObjDat_66560, loc_62458): SolidObjectFull2 at knuckles + (-$20, -$6C), width_pixels 8, $100
# high, alive w/ him; 2B's two Obj_CNZVacuumTube loc_65CAC allocates at the press, rows reserved inactive here
def _child_rows(row, o, act, *, rows, **_):
    if o['id'] != 130:
        return
    base = {**row, 'flip': 1, 'flip_y': 1, 'active': 0, 'visible': 0, 'frame': 0, 'range': STORY, 'parent': 0}
    if o.get('subtype') == KNUX_2A:
        x, y = o['x'] - 0x20, -(o['y'] - 0x6C)
        rows.append({**base, 'kind': 'invisible-block', 'x': x, 'y': y, 'origin_x': x, 'origin_y': y, 'subtype': 0,
                     'width': 8, 'top': 0x100})
    if o.get('subtype') == KNUX_2B:
        for y, subtype in read_table('zones/carnival-night/assets/tables/events-act2_story.json', 'KNUX_2B_TUBES', list, 2):
            rows.append({**base, 'kind': 'vacuum-tube', 'x': 0x4740, 'y': -y, 'origin_x': 0x4740, 'origin_y': -y,
                         'subtype': subtype, 'width': 16, 'top': 8})


# the knuckles rows, their buttons & the rows they add keep their state when the window leaves them
def _retained(row, rows):
    return row['kind'] in (KNUX, BUTTON) or (row['kind'] in ('invisible-block', 'vacuum-tube') and row['range'] == STORY)


def _declarations(c):
    if not _act2(c):
        return []
    return [*knuckles_state['declarations'], list_('s3k_shake_array', SCREEN_SHAKE_ARRAY)]


# a reload keeps the wall & the tubes out until the cutscenes bring them
def _home_resets(c):
    if not _act2(c):
        return []
    added = c['rowIs']('invisible-block', 'vacuum-tube') & get('range').eq(STORY)
    return [when(added, [put('active', 0)])]


# objects_reset (a stage's start, a restart): knuckles idle & the 2B layout bytes back
def _reset_tail(c):
    if not _act2(c):
        return []
    return [*knuckles_state['reset'], when(V.cnz_knux_layout, layout_2b(undo=True))]


# a death reloads the level in the rom: the cutscenes' own respawn (bounds, music) & both start over at idle w/
# knuckles home, the water target back to StartingWaterHeights' $A90 (the line from the post's saved level drains to
# it), the lights lit, the wall & tubes out & the story's flags clear (zones/carnival-night/docs/NOTES.md#story)
def _respawn_tail(c):
    if not _act2(c):
        return []
    rows = _rows(c)
    knux = [rows[key] for key in ('knux2a', 'knux2b') if key in rows]
    home = [[put(name, get('home_' + name, n), n) for name in ('x', 'y', 'flip')] for n in knux]
    added = [rows['wall'], *rows['tubes']] if 'wall' in rows and 'tubes' in rows else []
    return [
        call('s3k_cutscene_respawn'), V.s3k_cutscene.set(0), V.s3k_cutscene_ticks.set(0), V.s3k_ctrl_locked.set(0),
        *home, *([put('active', 1, n), put('vx', 0, n), put('vy', 0, n)] for n in knux),
        *(put('active', 0, n) for n in added),
        *([put('frame', 0, n) for key in ('button2a', 'button2b') if key in rows for n in [rows[key]]]),
        # * the flagged floors stand again w/ their flag clear, else cork_water would raise the target on the next tick
        *([V.obj_i.set(n), call('s3k_object_home')] for n in _water_corks(c)),
        water_target(0xA90), *story_reset(),
    ]


# the drain button's press, then sub_317AE's bubbles: a subtype bit 7 balloon's first pop (the bouncers' contact just
# set its state 1 & timer 0) w/ act 2's Water_flag
def _machinery_contact(c):
    if not _act2(c):
        return []
    popped = all_(get('state').eq(1), get('timer').eq(0), get('subtype') > 127)
    return [
        water_button_contact(c['onKind']),
        c['onKind']('balloon', [when(popped, balloon_bubbles(BUBBLE_STATES, pool=True))]),
    ]


def _after_contacts(c):
    if not _act2(c):
        return []
    return for_act(c['acts'], 2, cork_water(_water_corks(c)))


# both cutscenes (s3k_cutscene_tick & _respawn) & their buttons, which story.py's play tail calls, w/ a playable
# knuckles' buttons where the build has him
def _procedures(c):
    if not _act2(c):
        return []
    rows = _rows(c)
    knuckles = [procedure('cnz_knux_buttons', knuckles_buttons(rows))] if characters_live(c['view']) else []
    return [*knuckles_script({'view': c['view']}, story_scripts(rows, c['view']['halfWidth'])),
            procedure('cnz_story_press', button_presses(rows)), *knuckles]


# s3k_spawn_bubble: the bubbles take the zone's own slots, so a cluster never fills the 16 every effect shares
def _bubble_spawner(c):
    if not _act2(c):
        return []
    return [bubble_pool_spawn(c, [bubble_spawn(state, k, life=BUBBLE_LIFE) for k, state in BUBBLE_STATES.items()])]


# act 2's tail rows (objects.py tailRows): the bubble slots
def bubble_rows(c=None):
    return bubble_pool_rows(BUBBLE_SLOTS)


def _projectile_head(c):
    return [bubble_tick(state, k, life=BUBBLE_LIFE) for k, state in BUBBLE_STATES.items()] if _act2(c) else []


# the object family (engine/objects/runtime.py join_families); objects.py FAMILIES joins it after the miniboss. the cutscene
# knuckles rows draw on their own sprite (presentation.py), the wall & tubes are engine & bouncer kinds
story = {
    'kinds': {130: KNUX, 131: BUTTON, 136: 'cork-floor', 137: WATER_BUTTON},
    'invisible': [KNUX],
    'solidKinds': [WATER_BUTTON],
    'initRow': _init_row,
    'childRows': _child_rows,
    'retained': _retained,
    'declarationsAfterSprings': _declarations,
    'homeResets': _home_resets,
    'resetTail': _reset_tail,
    'respawnTail': _respawn_tail,
    'machineryContact': _machinery_contact,
    'afterContacts': _after_contacts,
    'proceduresAfterContacts': _procedures,
    'proceduresAfterEffects': _bubble_spawner,
    'projectileHead': _projectile_head,
}
