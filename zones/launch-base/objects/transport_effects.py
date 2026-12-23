# zones/launch-base/objects/transport_effects.py
# animate independent launcher pulses, tunnel smoke and pipe water

from engine.core.blocks import L, V, block, call, floor, list_, procedure, repeat, scalar, when
from engine.core.fence import stamper
from engine.objects.rows import all_, get
from engine.world.terrain import art_list


class _Children:
    """Keep each live child's fields together across Scratch lists."""

    def __init__(self, kind, fields):
        self.prefix = 'lbz_' + kind + '_'
        self.index = V[self.prefix + 'index']
        self.columns = {key: L[self.prefix + key] for key in fields.split()}
        self.count = next(iter(self.columns.values())).length

    def __getitem__(self, key):
        return self.columns[key][self.index]

    def put(self, key, value):
        return self.columns[key].replace(self.index, value)

    def append(self, **values):
        return [column.append(values[key]) for key, column in self.columns.items()]

    def remove(self):
        return [column.remove(self.index) for column in self.columns.values()]

    def walk(self, body):
        # traverse newest first so removal keeps every unvisited index stable
        return [self.index.set(self.count), repeat(self.count, [body, self.index.change(-1)])]

    def declarations(self):
        return [scalar(self.prefix + 'index'), *(list_(column.id, []) for column in self.columns.values())]

    def clear(self):
        return [column.clear() for column in self.columns.values()]


arms = _Children('arm', 'launcher pose')
jets = _Children('jet', 'kind x y vx vy age')
drops = _Children('drop', 'kind x y vx vy age facing seen')
collections = (arms, jets, drops)
SMOKE = 'smoke'
OUTLET = 'outlet spray'
INLET = 'pipe flow'
ARM_POSES = 24


def declarations():
    return [item for children in collections for item in children.declarations()]


def reset(_c):
    return [item for children in collections for item in children.clear()]


def _in_loader(x):
    # the sprite loader compares unsigned 128-pixel columns against Camera_X_pos_coarse_back
    back = floor((V.camera_native_x - 160 - 128) / 128)
    return ((floor(x / 128) - back) % 512) < 6


def _arm_offset():
    return (arms['pose'] - 1 + ARM_POSES * (get('flip', arms['launcher']) < 0)) * 5


def _step_arm():
    tip = get('x', arms['launcher']) + L.lbz_arm_x_offsets[_arm_offset() + 5]
    return procedure('lbz_step_arm', [
        arms.put('pose', arms['pose'] + 1),
        when((arms['pose'] > ARM_POSES) | ~_in_loader(tip), arms.remove()),
    ], label='advance launcher arm')


def _start_jet(kind, x, y, vx, vy):
    return [*jets.append(kind=kind, x=x, y=y, vx=vx, vy=vy, age=0),
            jets.index.set(jets.count), call('lbz_step_jet')]


def start_outlet(x, y):
    """Copy the final waypoint and rider speed before the outlet's extra move."""
    # all four act 2 routes end going down, selecting the frame-1, native +$400 spray in word_29992
    return when(V.s3k_act.eq(1), _start_jet(SMOKE, x, y, V.vx, V.vy),
                else_=_start_jet(OUTLET, x, y, 0, -4))


def start_pipe_exhaust(plug_row):
    """Start the continuous waterfall on the winning break of a nonzero Act 2 plug."""
    return _start_jet(INLET, get('origin_x', plug_row), get('origin_y', plug_row) + 32, 0, -4)


def _step_jet():
    # level frames advance before Process_Sprites, stage_ticks after the object and rider passes
    level_frame = V.stage_ticks + 1
    clock = jets['kind'].eq(OUTLET)
    emit = (clock & (jets['age'] % 4).eq(0)) | (~clock & (level_frame % 4).eq(0))
    return procedure('lbz_step_jet', [
        when(emit, [
            *drops.append(kind=jets['kind'], x=jets['x'], y=jets['y'], vx=jets['vx'], vy=jets['vy'],
                          age=0, facing=1, seen=1),
            drops.index.set(drops.count), call('lbz_step_drop'),
        ]),
        jets.put('age', jets['age'] + 1),
        when((~jets['kind'].eq(INLET) & (jets['age'] > 60)) | ~_in_loader(jets['x']), jets.remove()),
    ], label='emit tunnel exhaust',
        comment='Outlet spray starts immediately. Smoke and broken pipes follow the level clock.')


def _step_drop():
    smoke, inlet = drops['kind'].eq(SMOKE), drops['kind'].eq(INLET)
    x = floor(drops['x']) - floor(V.camera_native_x)
    y = floor(0 - drops['y']) - floor(0 - V.camera_native_y)
    seen = all_(~(x < -176), x < 176, ~(y < -128), y < 128)
    end_water = (~drops['seen'] & (inlet | ~(drops['vy'] > -12))) | ~_in_loader(drops['x'])
    return procedure('lbz_step_drop', [
        drops.put('age', drops['age'] + 1),
        drops.put('x', drops['x'] + drops['vx']), drops.put('y', drops['y'] + drops['vy']),
        when(smoke, [when(drops['age'] > 15, drops.remove())], else_=[
            drops.put('vy', drops['vy'] - 56 / 256),
            when(((V.stage_ticks + 1) % 2).eq(0), [drops.put('facing', 0 - drops['facing'])]),
            when(end_water | (inlet & (drops['age'] > 11)), drops.remove(),
                 else_=[drops.put('seen', 1 * seen)]),
        ]),
    ], label='move exhaust particle',
        comment='Smoke keeps the exit speed. Water moves before gravity and checks its previous visibility.')


def procedures(_c):
    start_arm = procedure('lbz_start_launcher_arm', [
        *arms.append(launcher=V.obj_i, pose=0), arms.index.set(arms.count), call('lbz_step_arm'),
    ], label='start launcher arm')
    return [start_arm, _step_arm(), _step_jet(), _step_drop(), procedure('lbz_step_transport_effects', [
        *drops.walk(call('lbz_step_drop')), *jets.walk(call('lbz_step_jet')), *arms.walk(call('lbz_step_arm')),
    ], label='update transport effects')]


def _face(direction):
    return [block('motion_setrotationstyle', {}, {'STYLE': 'left-right'}),
            block('motion_pointindirection', {'DIRECTION': 90 * direction})]


def _arm_art(acts, records, number):
    prefix = '' if 1 in acts else 'h2-'
    poses = records[prefix + 'player-launcher-1']['armOffsetsNative']
    offsets = [point for direction in ('right', 'left') for pose in poses[direction] for point in pose]
    dry = number('player-launcher-1') if 1 in acts else 0
    two = [number('h2-player-launcher-1' + suffix) for suffix in ('', '-wet')] if 2 in acts else [0, 0]
    return [list_('lbz_arm_x_offsets', [x for x, _ in offsets]), list_('lbz_arm_y_offsets', [y for _, y in offsets]),
            list_('lbz_arm_costumes', [dry, *two])]


def _draw_arms(draw):
    launcher = arms['launcher']
    index = V.lbz_arm_piece
    x = get('x', launcher) + L.lbz_arm_x_offsets[index]
    y = get('y', launcher) - L.lbz_arm_y_offsets[index]
    costume = 1 + V.s3k_act.eq(2) * (1 + (y < V.s3k_water_visual_y))
    return procedure('lbz_draw_arms', arms.walk([
        *_face(get('flip', launcher)), index.set(_arm_offset() + 1),
        repeat(5, [draw(x - V.camera_x, y - V.camera_y, L.lbz_arm_costumes[costume]), index.change(1)]),
    ]), label='stamp launcher arms',
        comment='Stamp four links and the tip for each pulse. Each rider can start a new pulse while earlier arms return.')


def _draw_drops(draw, acts, records, number):
    names = [f'explosion-{frame}' for frame in range(1, 5)]
    smoke = [number(name) for name in names] if 1 in acts else [0] * 4
    tower = [number(records[name].get('paletteVariants', {}).get('tower', name)) for name in names] if 1 in acts else []
    water = [number('h2-tunnel-exhaust-1' + suffix) for suffix in ('', '-wet')] if 2 in acts else [0, 0]
    # the first update decrements the smoke timer immediately, so frame one lasts three visible updates
    frame = 1 + floor(drops['age'] / 4)
    if tower:
        frame = frame + 6 * V.lbz_knux_palette
    slot = V.lbz_exhaust_slot
    x, y = floor(drops['x']), 0 - floor(0 - drops['y'])
    proc = procedure('lbz_draw_exhaust', drops.walk([
        *_face(drops['facing']),
        when(drops['kind'].eq(SMOKE), [slot.set(frame)], else_=[slot.set(5 + (y < V.s3k_water_visual_y))]),
        draw(x - V.camera_x, y - V.camera_y, L.lbz_exhaust_costumes[slot]),
    ]), label='stamp tunnel exhaust')
    return list_('lbz_exhaust_costumes', smoke + water + tower), proc


def attach_stamps(objects, *, catalog, acts, view):
    """Attach both draw calls to the scaffold's existing objects sprite before returning create_objects' result."""
    target = next(target for target in objects['targets'] if target['id'] == 's3k_objects')
    kept = objects['media']['entries']
    kinds = {'player-launcher', 'tunnel-exhaust', 'explosion'}
    records = {entry['name']: entry for group in (catalog, catalog['act2']) for entry in group['objects']
               if entry.get('kind') in kinds}
    # art_list maps duplicate images to the costume the sprite actually kept, including wet and act aliases
    names = {entry['name'] for entry in kept}
    merged = art_list([*kept, *(entry for name, entry in records.items() if name not in names)])

    def number(name):
        slot = merged['number'](name)
        if slot > len(kept):
            raise ValueError(f'Transport costume {name} is missing from the objects sprite')
        return slot

    objects['declarations'].extend(_arm_art(acts, records, number))
    draw = stamper(view)
    costumes, exhaust = _draw_drops(draw, acts, records, number)
    target['declarations'].extend([scalar('lbz_arm_piece'), scalar('lbz_exhaust_slot'), costumes])
    target['procedures'].extend([exhaust, _draw_arms(draw)])
    scripts = {script['id']: script['file']['root']['body']['blocks'] for script in target['scripts']}
    rear = scripts['lbz_objects_rear']
    if 2 in acts:
        rear.insert(0, when(V.mode_active.eq(1) & V.s3k_act.eq(2), [call('lbz_draw_exhaust')]))
    if 1 in acts:
        rear.append(when(V.mode_active.eq(1) & V.s3k_act.eq(1), [call('lbz_draw_exhaust')]))
    scripts['s3k_objects_render'].insert(0, when(V.mode_active.eq(1), [call('lbz_draw_arms')]))
    return objects
