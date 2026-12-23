# zones/launch-base/world/water_render.py
# stamp native background lines and recolour both terrain priorities at the live water surface

from engine.core.blocks import L, V, call, clipping, declare, floor, list_, procedure, repeat, until, when
from engine.core.fence import stamper
from zones.launch_base.world import water
from zones.launch_base.world.water_palette import ATLAS_HEIGHT, RANK


def _native_depth():
    return floor(0 - V.s3k_water_visual_y) - floor(0 - V.camera_native_y - 112)


def palette_cache_key():
    depth = _native_depth()
    # fully wet and an untruncated interrupt each share one terrain row selection across their camera range
    return 21 * V.lbz_water_full + ((depth > 200) | ~(depth > 0)) * 1


def _cap(value):
    depth = _native_depth()
    return [value.set(20), when(depth > 200, [value.set(220 - depth), when(value < 0, [value.set(0)])]),
            when(~(depth > 0), [value.set(0)]), when(V.lbz_water_full, [value.set(21)])]


def _level_at(world_y, cap, rank):
    # one three-colour transfer per scanline, starting at the line's first pixel
    return [rank.set(floor(V.s3k_water_visual_y - world_y) + 1),
            when(rank < 0, [rank.set(0)]), when((rank > cap) | cap.eq(21), [rank.set(cap)])]


def terrain_scene(top, put):
    depth = _native_depth()
    # all twenty groups are wet nineteen lines below the surface, unless the interrupt runs out of visible time
    return put('scene', 1 * (V.lbz_water_full | ((depth > 0) & (depth < 201) & ~(top > V.s3k_water_visual_y - 19))))


def stamp_cell(draw, x, y, costume, priority):
    prefix = f'lbz_water_fg{priority}_'
    return [draw(x, y, costume), when(
        (V[prefix + 'cap'] > 0) & (V[prefix + 'cap'] < 21)
        & (y + V.camera_y - 16 < V.s3k_water_visual_y)
        & ((V[prefix + 'cap'] < 20) | (y + V.camera_y + 16 > V.s3k_water_visual_y - 19)), [
            V[prefix + 'x'].set(x - 16), V[prefix + 'y'].set(y + 16),
            V[prefix + 'first'].set(L[prefix + 'first_row'][costume]),
            when(V[prefix + 'first'] > 0, [call(prefix + 'draw')]),
        ])]


def _foreground_pass(target, media, section, view, priority):
    data = section['waterForeground']
    prefix = f'lbz_water_fg{priority}_'
    def v(name):
        return V[prefix + name]
    fields = 'cap x y first row rank pattern span packed style'.split()
    target['declarations'] += [declare(prefix + n) for n in fields]
    # the same dry costume can be kept under another act's name; the cell pivot is part of its identity
    def identity(e):
        return (e.get('rgbaSha256'), e.get('width'), e.get('height'), e['pivot']['x'], e['pivot']['y'])
    slots = {identity(e): i for i, e in enumerate(media['entries'], 1) if 'rgbaSha256' in e}
    firsts, held, row_sets = [0] * len(media['entries']), {}, []
    for e in section['terrain']:
        if e['name'] in data['cells'] and (slot := slots.get(identity(e))):
            rows = tuple(data['cells'][e['name']])
            if rows not in held:
                held[rows] = len(row_sets) + 1
                row_sets.extend(rows)
            if firsts[slot - 1] not in (0, held[rows]):
                raise ValueError('Merged dry cell costumes disagree on their native wet colours')
            firsts[slot - 1] = held[rows]
    records = {e['name']: e for e in section['background'] if e.get('layer') == 'water-run'}
    styles = []
    for colour, width in data['styles']:
        e = records[f'l2-water-run-{colour}-{width}']
        key = identity(e)
        if key not in slots:
            media['entries'].append(e)
            slots[key] = len(media['entries'])
        styles.append(slots[key])
    target['declarations'] += [list_(prefix + 'first_row', firsts), list_(prefix + 'rows', row_sets),
                               list_(prefix + 'costumes', styles)]
    draw = stamper(view)
    # wet runs overlay the dry cell in place, including each animated patch in its ordinary stamp order
    spans = [v('pattern').set(L[prefix + 'rows'][v('first') + v('row')]), v('span').set(L.lbz_fg_starts[v('pattern')]),
             until(~(v('span') < L.lbz_fg_starts[v('pattern') + 1]), [
                 v('packed').set(L.lbz_fg_runs[v('span')]), v('style').set(floor(v('packed') / 32) + 1),
                 when(~(L.lbz_fg_ranks[v('style')] > v('rank')), [
                     draw(v('x') + v('packed') % 32, v('y') - v('row'), L[prefix + 'costumes'][v('style')]),
                 ]), v('span').change(1),
             ])]
    target['procedures'].append(procedure(prefix + 'draw', [v('row').set(0), repeat(32, [
        *_level_at(v('y') - v('row') + V.camera_y, v('cap'), v('rank')),
        when(v('rank') > 0, spans), v('row').change(1),
    ])], label='colour terrain at the surface'))
    warp = next(p for p in target['procedures'] if p['id'].startswith('lbz2_terrain_') and p['id'].endswith('_warp'))
    warp['file']['body']['blocks'][:0] = _cap(v('cap'))


def attach_terrain(terrain, c, section):
    data = section['waterForeground']
    terrain['declarations'] += [list_('lbz_fg_runs', data['runs']), list_('lbz_fg_starts', data['starts']),
                                list_('lbz_fg_ranks', [RANK[colour] for colour, _ in data['styles']])]
    for priority, (target, media) in enumerate(zip(terrain['targets'], terrain['media'], strict=True)):
        _foreground_pass(target, media, section, c['view'], priority)


def _slope_tables(data):
    # sample at x=512 to encode each source 16.16 scroll coefficient exactly as an integer numerator
    rows = []
    for offset in range(-64, 65):
        sample = water.water_band(512, offset, 0, data['scroll'])
        if offset < 64:
            for i in range(min(224, 160 - offset)):
                sample[223 - i] -= water.WAVE[(-1 - i) % 64]
        rows.extend(sample)
    return rows


class Background:
    """Draw the 512-pixel plane in scrolling scanlines with colour and tile state selected independently."""

    def __init__(self, c, section):
        self.view, self.section = c['view'], section
        self.data = section['waterBackground']
        self.bands = section['backgroundBands']['bands']
        self.last_top = section['backgroundBands']['pieces'][-1]['top']
        self.draw = stamper(self.view)

    @staticmethod
    def v(name):
        return V['lbz_water_bg_' + name]

    def _line(self):
        v = self.v
        y, plane = v('plane_y'), v('plane')
        source, offset = v('source'), v('offset')
        band_row = y - 752
        warp = [
            v('scroll').set(floor(source * L.lbz_bg_slope[(v('slope') + 64) * 224 + band_row + 1] / 512)),
            when((offset < 64) & ~(band_row < 64 + offset), [
                v('scroll').change(L.lbz_bg_wave[(floor(V.stage_ticks / 4) + band_row - 224) % 64 + 1]),
            ]),
            when(y < 880, [plane.set(L.lbz_bg_banks[(V.lbz_water_bank + 64) * 128 + band_row + 1])]),
        ]
        return [
            y.set(v('top') + v('screen')),
            when(y < 0, [y.set(y % 32)]), when(y > 1535, [y.set(self.last_top + (y - self.last_top) % (1536 - self.last_top))]),
            plane.set(L.lbz_bg_plane[v('phase') * 1536 + y + 1]),
            when((y > 751) & (y < 976), warp, else_=[
                v('scroll').set(floor(source * L.lbz_bg_speed[y + 1]
                                      + (V.lbz2_bg_drift - 0xE00 / 65536) * L.lbz_bg_drift[y + 1])),
            ]),
            *_level_at(V.camera_y + self.view['height'] / 2 - v('screen'), v('cap'), v('rank')),
            v('image').set(L.lbz_bg_colours[(plane - 1) * 22 + v('rank') + 1] - 1),
            v('costume').set(L.lbz_bg_pages[floor(v('image') / ATLAS_HEIGHT) + 1]),
            clipping.box(-self.view['halfWidth'], self.view['height'] / 2 - v('screen') - 1,
                         self.view['halfWidth'], self.view['height'] / 2 - v('screen')),
            v('x').set(-self.view['halfWidth'] - (v('scroll') + 160 - self.view['halfWidth']) % 512),
            until(~(v('x') < self.view['halfWidth']), [
                self.draw(v('x'), self.view['height'] / 2 - v('screen') + v('image') % ATLAS_HEIGHT, v('costume')), v('x').change(512),
            ]), v('screen').change(1),
        ]

    def script(self):
        v = self.v
        distance = floor(0 - V.camera_y + V.s3k_shake_y - 112) - 0x5F0
        parallax = floor(distance * 27 / 64)
        normal = [v('source').set(floor(V.camera_x - 160)), v('offset').set(parallax - distance),
                  v('top').set(0x2C0 + parallax - V.s3k_shake_y - (self.view['height'] / 2 - 112)),
                  v('phase').set((floor(v('source') * 7 / 16) - floor(v('source') / 2)) % 16),
                  v('slope').set(v('offset')), when(v('slope') < -64, [v('slope').set(-64)]),
                  when(v('slope') > 64, [v('slope').set(64)]),
                  *_cap(v('cap')), v('screen').set(0), repeat(self.view['height'], [call('lbz_draw_water_line')]),
                  clipping.clear()]
        return normal

    def install(self, target, art):
        pages = [art['number'](name) for name in self.data['pages']]
        vars_ = 'source offset slope top phase screen plane_y plane scroll cap rank image costume x'.split()
        dec = [declare('lbz_water_bg_' + n) for n in vars_]
        arrays = {'plane': self.data['plane'], 'banks': self.data['banks'], 'colours': self.data['colours'], 'pages': pages,
                  'wave': water.WAVE, 'slope': _slope_tables(self.data),
                  'speed': [b['speedNumerator'] / b['speedDenominator'] for b in self.bands for _ in range(b['height'])],
                  'drift': [b['drift'] for b in self.bands for _ in range(b['height'])]}
        dec += [list_('lbz_bg_' + key, list(values)) for key, values in arrays.items()]
        target['declarations'].extend(dec)
        target['procedures'].append(procedure('lbz_draw_water_line', self._line(), label='stamp background scanline'))
