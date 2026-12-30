# engine/objects/monitor.py
# let each broken monitor's screen rise independently of its explosion

from pathlib import Path

from engine.core.blocks import L, V, call, costume, declare, join, list_, procedure, receive, repeat, stamp, when
from engine.objects.rows import get
from engine.player.characters import by_char
from engine.presentation.raster import read_png
from engine.world.terrain import active

ROOT = Path(__file__).resolve().parents[2]
RISE_TICKS, HOLD_TICKS = 32, 30
ICON_TARGET = 'S3K Monitor Icons'


def declarations():
    return [
        {**list_('obj_monitor_rows', []), 'name': 'broken monitor rows'},
        {**list_('obj_monitor_y', []), 'name': 'monitor icon y'},
        {**list_('obj_monitor_age', []), 'name': 'monitor icon age'},
        declare('obj_monitor_slot'),
    ]


def clear_icons():
    return [L.obj_monitor_rows.clear(), L.obj_monitor_y.clear(), L.obj_monitor_age.clear()]


# the inactive row keeps its x & face. take the break height now, even for a still-rising hidden monitor
def release_icon():
    return [L.obj_monitor_rows.append(V.obj_i), L.obj_monitor_y.append(get('y')), L.obj_monitor_age.append(0)]


def rise_icons(*, inverts=False):
    slot = V.obj_monitor_slot
    age = L.obj_monitor_age[slot]
    # sub_1D820 follows the broken monitor's render flag even after the player changes gravity
    step = 3 - age * (3 / RISE_TICKS)
    if inverts:
        step = step * get('flip_y', L.obj_monitor_rows[slot])
    return procedure('s3k_raise_monitor_icons', [
        slot.set(L.obj_monitor_rows.length),
        repeat(slot, [
            when(age < RISE_TICKS, [
                L.obj_monitor_y.replace(slot, L.obj_monitor_y[slot] + step),
            ]),
            L.obj_monitor_age.replace(slot, age + 1),
            when(age.eq(RISE_TICKS + HOLD_TICKS), [
                L.obj_monitor_rows.remove(slot), L.obj_monitor_y.remove(slot), L.obj_monitor_age.remove(slot),
            ]),
            slot.change(-1),
        ]),
    ], label='raise monitor icons', comment=(
        'The break already paid the reward. Each icon slows to a stop over 32 ticks, then stays for half a second. '
        'Work backwards so removing an icon keeps the other slots in order.'))


# the same 16 x 16 screen & pivot as angel island's monitor-content poses, cut from the whole monitor
def _screen(entry, inverted=False):
    image = read_png((ROOT / entry['path']).read_bytes())
    left, top = int(entry['pivot']['x']) - 8, int(entry['pivot']['y']) - 13
    stride = image['width'] * 4
    rows = range(top, top + 16)
    pixels = b''.join(image['data'][y * stride + left * 4:y * stride + (left + 16) * 4]
                      for y in (reversed(rows) if inverted else rows))
    return {'width': 16, 'height': 16, 'data': pixels}


def icon_art(catalog, zone, chars, emit):
    records = {entry['name']: entry for entry in catalog['objects'] if entry.get('kind') == 'monitor'}
    if not records:
        return []
    suffixes = ('', '-wet') if 'monitor-2-wet' in records else ('',)
    faces = {str(frame): f'monitor-{frame}' for frame in range(2, 10)}
    if chars:
        oneup = catalog['polish']['oneUp']
        records.update({entry['name']: entry for entry in oneup['images']})
        faces.update({character: names[0] for character, names in oneup['zones'][zone].items()})
    icons = [
        emit('monitor-icon-' + face + suffix, _screen(records[name + suffix]), {'x': 8, 'y': 13})
        for face, name in faces.items() for suffix in suffixes
    ]
    if zone == 'death-egg':
        icons.extend(emit('monitor-icon-' + face + '-flip-y', _screen(records[name], inverted=True), {'x': 8, 'y': 3})
                     for face, name in faces.items())
    return icons


# recover the last upward step while the camera is interpolated. the stored position stays on the simulation tick
def icon_y(slot, interpolated, *, inverts=False):
    y = L.obj_monitor_y[slot]
    if not interpolated:
        return y
    age = L.obj_monitor_age[slot]
    rising = V.hfr_swapped & (age > 0) & ~(age > RISE_TICKS)
    step = 3 - (age - 1) * (3 / RISE_TICKS)
    if inverts:
        step = step * get('flip_y', L.obj_monitor_rows[slot])
    return y - step * (1 - V.hfr_alpha) * rising


# the high object band sits above foreground terrain and behind a high-priority player
def icon_target(*, chars, place, wdy, wet, interpolated, inverts=False):
    slot, face = V.monitor_icon_index, V.monitor_icon_face
    row, y = L.obj_monitor_rows[slot], icon_y(slot, interpolated, inverts=inverts)
    draw = procedure('s3k_draw_monitor_icons', [
        slot.set(1), repeat(L.obj_monitor_rows.length, [
            face.set(get('frame', row)),
            when(face.eq(2), [by_char([], [face.set('tails')], [face.set('knuckles')])]) if chars else [],
            when(get('flip_y', row).eq(-1), [face.set(join(face, '-flip-y'))]) if inverts else [],
            when(y < V.s3k_water_visual_y, [face.set(join(face, '-wet'))]) if wet else [],
            costume(join('monitor-icon-', face)), place(get('x', row) - V.camera_x, wdy(y - V.camera_y)), stamp(),
            slot.change(1),
        ]),
    ], label='draw monitor icons', comment=(
        'Read the screen frame from the broken row. The icon has its own height as it rises through the water line.'))
    return {
        'id': 's3k_monitor_icons', 'name': ICON_TARGET,
        'declarations': [declare('monitor_icon_index'), declare('monitor_icon_face')],
        'properties': {'visible': False, 'size': 200, 'rotationStyle': "don't rotate"},
        'scripts': [receive('s3k_monitor_icons_render', 'monitor_icons_render', [
            when(active() & (L.obj_monitor_rows.length > 0), [call('s3k_draw_monitor_icons')]),
        ])],
        'procedures': [draw],
    }
