# engine/presentation/raster.py
# the image code the presentation draws with: the bitmap font, rgba canvases, png encode & decode, the hud panel fit and the effect art

from engine.core.tables import read_table
import math
import struct
import zlib

from engine.core.js_compat import js_lcg_next, js_mod, js_round, js_truthy

# * math's sin, cos, atan2 & hypot (glibc) round a last bit apart from v8's on a few percent of inputs; at every
# argument the engine really draws w/ the pixels come out the same, so nothing here reproduces v8's versions

# 2, 5 & 8 are drawn apart from Z, S & B (a hooked 2 on a flat base, a flag-topped 5, an 8 pinched above its waist), since
# players copy a code by hand
GLYPHS = read_table('assets/tables/engine-presentation-raster.json', 'GLYPHS', dict, 47)
WHITE = (255, 255, 255)
# the default 1 px drop shadow under styled type
TYPE_SHADOW = (4, 8, 28)
# an outline draws the glyphs once per neighbour, one glyph pixel out
OUTLINE_OFFSETS = [(-1, -1), (0, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]
PNG_SIGNATURE = bytes([137, 80, 78, 71, 13, 10, 26, 10])
# Math.SQRT2 is the correctly rounded root, which math.sqrt gives
SQRT2 = math.sqrt(2)


# a character's glyph; anything the font lacks draws as a space
def _glyph(ch):
    return GLYPHS.get(ch, GLYPHS[' '])


# a channel as a Uint8Array write stores it: truncated, wrapped to 0..255, NaN & infinities as 0
def _uint8(value):
    if isinstance(value, float) and (value != value or value in (math.inf, -math.inf)):
        return 0
    return int(value) % 256


# a colour as the 4 bytes a pixel holds; alpha defaults to opaque
def _rgba(color):
    alpha = color[3] if len(color) > 3 and color[3] is not None else 255
    return bytes([_uint8(color[0]), _uint8(color[1]), _uint8(color[2]), _uint8(alpha)])


# a pixel coordinate as an int; a whole float (-0.0 out of js_round, a halved even width) is the same pixel
# ! a fractional coordinate raises: js writes those to no pixel or a shifted one, & no call site passes one
def _whole(n):
    if isinstance(n, int):
        return n
    if n.is_integer():
        return int(n)
    raise ValueError(f'raster.py draws at whole pixels only, not {n}')


# _uint8(js_round(q)) for a float q in one step: halves round up, then the byte wraps (NaN & infinities store 0)
def _round_byte(q):
    if not math.isfinite(q):
        return 0
    whole = math.floor(q)
    return (whole + (q - whole >= 0.5)) % 256


# the 4 bytes a source-over blend of (r, g, b, a) leaves on a pixel whose bytes were old
def _over(r, g, b, a, old):
    sa = a / 255
    da = old[3] / 255 * (1 - sa)
    out = sa + da
    return bytes([_round_byte((r * sa + old[0] * da) / out), _round_byte((g * sa + old[1] * da) / out),
                  _round_byte((b * sa + old[2] * da) / out), _round_byte(out * 255)])


# _over for a colour as a tuple (alpha a already read from it), memoized in blends; the table is cleared once it grows
# large, as it does blending over a photo, where few old values repeat
def _memo_over(tint, a, old, blends):
    key = (tint, old)
    new = blends.get(key)
    if new is None:
        if len(blends) >= 65536:
            blends.clear()
        new = blends[key] = _over(tint[0], tint[1], tint[2], a, old)
    return new


# the first column in [left, right] whose centre isn't left of crossing (columns before it all are); x + 0.5 < crossing
# is fill's exact test, so the guess from ceil is only nudged until that test agrees (NaN & -inf land on left, inf on
# right)
def _first_column_not_left(crossing, left, right):
    if not left + 0.5 < crossing:
        return left
    if right - 1 + 0.5 < crossing:
        return right
    column = min(max(math.ceil(crossing - 0.5), left + 1), right - 1)
    while not column - 1 + 0.5 < crossing:
        column -= 1
    while column + 0.5 < crossing:
        column += 1
    return column


# the [start, end) column spans of [left, right) w/ an odd number of crossings right of their centres, left to right:
# the count falls by one at each crossing's first column not left of it
def _inside_spans(crossings, left, right):
    if left >= right:
        return []
    cuts = sorted(_first_column_not_left(crossing, left, right) for crossing in crossings)
    edges = [left, *cuts, right]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)
            if (len(cuts) - i) % 2 and edges[i] < edges[i + 1]]


# the menus' italic lean: at 1x a whole-pixel shift breaks the strokes, so it leans half
def _slope(scale, lean):
    return lean / 2 if scale == 1 else lean


# an rgba canvas & the drawing calls over it, which pixels() hands out as the js object's keys
class _Canvas:
    def __init__(self, width, height):
        self.width, self.height = _whole(width), _whole(height)
        self.data = bytearray(self.width * self.height * 4)

    def rect(self, x, y, w, h, color):
        x, y, w, h = _whole(x), _whole(y), _whole(w), _whole(h)
        left, right = max(0, x), min(self.width, x + w)
        if left >= right:
            return
        # one slice write per row
        run = _rgba(color) * (right - left)
        for py in range(max(0, y), min(self.height, y + h)):
            offset = (py * self.width + left) * 4
            self.data[offset:offset + len(run)] = run

    # scale times each glyph's width plus a pixel's gap, less the last gap
    # * summed one by one from -scale, as the js reduce does (python's sum would compensate float scales)
    def text_width(self, text, scale=1):
        total = -scale
        for ch in text.upper():
            total += (len(_glyph(ch)[0]) + 1) * scale
        return total

    def text(self, value, x, y, scale=1, color=WHITE):
        for ch in value.upper():
            glyph = _glyph(ch)
            for py, row in enumerate(glyph):
                for px, on in enumerate(row):
                    if on == '1':
                        self.rect(x + px * scale, y + py * scale, scale, scale, color)
            x += (len(glyph[0]) + 1) * scale

    def center_text(self, value, y, scale=1, color=WHITE):
        self.text(value, js_round((self.width - self.text_width(value, scale)) / 2), y, scale, color)

    # the menu art layers translucent shapes, so these blend source-over instead of replacing
    def blend(self, x, y, color):
        # a missing alpha is opaque; a None one (js null) is falsy & draws nothing
        r, g, b = color[0], color[1], color[2]
        a = color[3] if len(color) > 3 else 255
        if x < 0 or y < 0 or x >= self.width or y >= self.height or not js_truthy(a):
            return
        offset = (y * self.width + x) * 4
        self.data[offset:offset + 4] = _over(r, g, b, a, self.data[offset:offset + 4])

    # blend over the on-canvas pixels [left, right) of row y, as blend would one by one; a run of identical old pixels
    # blends once, and blends memoizes (colour, old bytes) -> new bytes, since one colour over one old value always
    # blends alike
    def blend_run(self, left, right, y, color, blends):
        a = color[3] if len(color) > 3 else 255
        if not js_truthy(a):
            return
        data = self.data
        tint, start, end = tuple(color), (y * self.width + left) * 4, (y * self.width + right) * 4
        old = bytes(data[start:end])
        if old == old[:4] * (right - left):
            data[start:end] = _memo_over(tint, a, old[:4], blends) * (right - left)
            return
        for offset in range(0, end - start, 4):
            data[start + offset:start + offset + 4] = _memo_over(tint, a, old[offset:offset + 4], blends)

    # paint is a colour or (x, y) -> colour; a pixel is inside when its centre is
    # * _inside_polygon's test, w/ each row's edge crossings worked out once (the same floats in the same order): a
    # centre is inside when an odd number of crossings lie to its right, so each row is spans between crossings
    def fill(self, points, paint):
        xs, ys = [point[0] for point in points], [point[1] for point in points]
        edges = [(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]
        blends = {}
        for y in range(max(0, math.floor(min(ys))), min(self.height, math.ceil(max(ys)))):
            cy = y + 0.5
            crossings = [(bx - ax) * (cy - ay) / (by - ay) + ax for (ax, ay), (bx, by) in edges if (ay > cy) != (by > cy)]
            left, right = max(0, math.floor(min(xs))), min(self.width, math.ceil(max(xs)))
            for start, end in _inside_spans(crossings, left, right):
                self._paint_span(start, end, y, paint, blends)

    # one inside span [start, end) of row y painted in a colour, or in paint(x, y)'s colours
    def _paint_span(self, start, end, y, paint, blends):
        if not callable(paint):
            self.blend_run(start, end, y, paint, blends)
            return
        # a paint never reads the canvas or changes a colour it returned, so the span's colours can all be asked first,
        # then each run of equal ones (a down() row is one) blended together
        colors = [paint(x, y) for x in range(start, end)]
        run = 0
        for i in range(1, len(colors) + 1):
            if i == len(colors) or colors[i] != colors[run]:
                self.blend_run(start + run, start + i, y, colors[run], blends)
                run = i

    # a parallelogram leaning right by lean x its height
    def slant(self, x, y, w, h, lean, paint):
        self.fill([[x + h * lean, y], [x + w + h * lean, y], [x + w, y + h], [x, y + h]], paint)

    def disc(self, cx, cy, r, color):
        self.fill([[cx + r * math.cos(i * math.pi / 24), cy + r * math.sin(i * math.pi / 24)] for i in range(48)], color)

    # an rgba image drawn at an integer scale
    def blit(self, image, x, y, scale=1):
        x, y = _whole(x), _whole(y)
        source, blends = image['data'], {}
        for sy in range(image['height']):
            for sx in range(image['width']):
                offset = (sy * image['width'] + sx) * 4
                color = source[offset:offset + 4]
                if not color[3]:
                    continue
                # the source pixel's scale x scale block, clipped to the canvas (blocks never overlap, so order is free)
                left, right = max(0, x + sx * scale), min(self.width, x + sx * scale + scale)
                if left < right:
                    for py in range(max(0, y + sy * scale), min(self.height, y + sy * scale + scale)):
                        self.blend_run(left, right, py, color, blends)

    def styled_width(self, value, scale=1, lean=0):
        return self.text_width(value, scale) + js_round(_slope(scale, lean) * 7 * scale)

    # the menus' italic: each glyph pixel row shifts right by lean x its height above the baseline, under an optional
    # one-glyph-pixel outline or else a 1 px drop shadow (None for dark text on light chips); align is 'left', 'center'
    # or 'right' of x
    # * exposed as canvas['type'] w/ the callers' keyword calls, so its parameter list stays whole
    def type_(self, value, x, y, *, scale=1, color=WHITE, lean=0, outline=None, shadow=TYPE_SHADOW, align='left'):  # noqa: PLR0913
        full = self.styled_width(value, scale, lean)
        lean = _slope(scale, lean)
        if align == 'center':
            x = js_round(x - full / 2)
        elif align == 'right':
            x = x - full
        if js_truthy(outline):
            for ox, oy in OUTLINE_OFFSETS:
                self._ink(value, x + ox * scale, y + oy * scale, scale, lean, outline)
        elif js_truthy(shadow):
            self._ink(value, x + 1, y + 1, scale, lean, shadow)
        self._ink(value, x, y, scale, lean, color)
        return full

    # one pass of type_'s glyphs in a tone, starting at (at, y)
    def _ink(self, value, at, y, scale, lean, tone):
        for ch in value.upper():
            glyph = _glyph(ch)
            for py, row in enumerate(glyph):
                for px, on in enumerate(row):
                    if on != '1':
                        continue
                    for sy in range(scale):
                        line = py * scale + sy
                        self.rect(at + px * scale + js_round(lean * (7 * scale - 1 - line)), y + line, scale, 1, tone)
            at += (len(glyph[0]) + 1) * scale


# use an original tiny bitmap font so ui art remains reproducible without system fonts
# * the canvas is the js object: its keys in js order, the drawing functions bound to a _Canvas
def pixels(width, height):
    canvas = _Canvas(width, height)
    return {
        'width': canvas.width, 'height': canvas.height, 'data': canvas.data, 'rect': canvas.rect, 'text': canvas.text,
        'centerText': canvas.center_text, 'textWidth': canvas.text_width, 'blend': canvas.blend, 'fill': canvas.fill,
        'slant': canvas.slant, 'disc': canvas.disc, 'blit': canvas.blit, 'styledWidth': canvas.styled_width,
        'type': canvas.type_,
    }


# a png chunk: length, type, body & the crc of type & body (zlib.crc32 is the same reflected crc-32, polynomial
# 0xedb88320, the js computes bit by bit)
def _chunk(kind, body):
    return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))


# an 8-bit rgba png, every scanline unfiltered (filter 0)
# * python's deflate may pick other bytes than node's; only the decoded pixels have to match
def png(canvas):
    width, height, data = canvas['width'], canvas['height'], canvas['data']
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    stride = width * 4
    scanlines = b''.join(b'\0' + data[y * stride:(y + 1) * stride] for y in range(height))
    return PNG_SIGNATURE + _chunk(b'IHDR', header) + _chunk(b'IDAT', zlib.compress(scanlines)) + _chunk(b'IEND', b'')


# decode the 8-bit rgba pngs this file writes and the preserved hud panel uses, and the engine's 8-bit indexed art
def read_png(data):
    data = bytes(data)
    width, height = struct.unpack_from('>II', data, 16)
    indexed = data[25] == 3
    if data[24] != 8 or (data[25] != 6 and not indexed) or data[28] != 0:
        raise ValueError('Only 8-bit non-interlaced rgba or indexed pngs are supported')
    chunks, palette, alpha = [], None, b''
    at = 8
    while at < len(data):
        (length,) = struct.unpack_from('>I', data, at)
        kind, body = data[at + 4:at + 8], data[at + 8:at + 8 + length]
        if kind == b'IDAT':
            chunks.append(body)
        if kind == b'PLTE':
            palette = body
        if kind == b'tRNS':
            alpha = body
        at += length + 12
    step = 1 if indexed else 4
    raw, stride = zlib.decompress(b''.join(chunks)), width * step
    samples = bytearray(stride * height)
    for y in range(height):
        start = y * (stride + 1)
        # a row past a short stream has no filter byte (js reads undefined), which decodes like an unknown filter
        kind = raw[start] if start < len(raw) else None
        _unfilter(kind, raw[start + 1:start + 1 + stride], samples, y, stride, step)
    if not indexed:
        return {'width': width, 'height': height, 'data': samples}
    # an indexed pixel takes its palette colour, opaque unless tRNS lists its index (a colour cut short by the palette's
    # end copies what is there & leaves the rest 0, & one starting past it throws, as Buffer.copy does)
    rgba = bytearray(width * height * 4)
    for i, index in enumerate(samples):
        if index * 3 > len(palette):
            raise ValueError(f'palette index {index} is past the {len(palette) // 3} colour palette')
        rgba[i * 4:i * 4 + 3] = palette[index * 3:index * 3 + 3].ljust(3, b'\0')
        rgba[i * 4 + 3] = alpha[index] if index < len(alpha) else 255
    return {'width': width, 'height': height, 'data': rgba}


# undo one scanline's png filter into row y of samples; filter 0 (what png writes) is a plain copy
# * a byte missing from a short line, or any byte under an unknown filter, is js undefined in the sum, & NaN & 255 stores 0
def _unfilter(kind, line, samples, y, stride, step):
    row = y * stride
    if kind == 0:
        samples[row:row + stride] = line.ljust(stride, b'\0')
        return
    # the decoded row, its bytes past a short line (or all of it, under an unknown filter) left 0
    out = bytearray(stride)
    count = min(len(line), stride)
    up = samples[row - stride:row] if y else bytes(stride)
    if kind == 2:
        out[:count] = bytes((byte + above) & 255 for byte, above in zip(line[:count], up))
    elif kind in (1, 3, 4):
        for x in range(count):
            left = out[x - step] if x >= step else 0
            if kind == 1:
                predictor = left
            elif kind == 3:
                predictor = (left + up[x]) >> 1
            else:
                corner = up[x - step] if x >= step else 0
                p = left + up[x] - corner
                pa, pb, pc = abs(p - left), abs(p - up[x]), abs(p - corner)
                predictor = left if pa <= pb and pa <= pc else up[x] if pb <= pc else corner
            out[x] = (line[x] + predictor) & 255
    samples[row:row + stride] = out


# keep the jump highlight narrow so the advance animation stays readable inside it
def jump_highlight(frame):
    canvas, center = pixels(38, 38), 18.5
    for y in range(38):
        for x in range(38):
            dx, dy = x - center, y - center
            r = math.hypot(dx, dy)
            phase = math.atan2(dy, dx) - frame * math.pi / 2
            arc = (math.sin(phase * 2) + 1) / 2
            # later bands draw over earlier ones where they overlap
            color = None
            if 14 <= r < 17:
                color = [34, 128, 255, js_round(35 + (17 - r) * 20)]
            if 12.5 <= r < 14.5:
                color = [53, 188, 255, js_round(110 + arc * 65)]
            if 11.5 <= r < 12.8 and arc > 0.5:
                color = [170, 244, 255, 195]
            if 8.5 <= r < 10 and arc > 0.9:
                color = [98, 220, 255, 130]
            if color:
                canvas['rect'](x, y, 1, 1, color)
    return canvas


# the homing impact & sparkles are smooth art drawn at twice the stage resolution, like sonic's own costumes
FX_RESOLUTION = 2


# every sample of a _smooth pixel lies within 0.375 * sqrt(2) of a pixel's width from its centre (0.266 stage px at
# FX_RESOLUTION 2); the 0.03 more is room for rounding
SAMPLE_REACH = 0.375 * SQRT2 / FX_RESOLUTION + 0.03


# paint(x, y) gives straight rgba (alpha 0-1) at a point in stage px from the canvas centre, 4x4 samples per pixel;
# optional uniform(x, y) returns the colour all of a pixel's samples would paint (None when unsure), skipping its 16
# paints while still summing that colour 16 times in order, so the pixel comes out exactly as if sampled
def _smooth(width, height, paint, uniform=None):
    px, py = width * FX_RESOLUTION, height * FX_RESOLUTION
    canvas = pixels(px, py)
    # each pixel column's & row's 4 sample offsets, & its centre
    sample_xs = [[(x + (sx + 0.5) / 4) / FX_RESOLUTION - width / 2 for sx in range(4)] for x in range(px)]
    sample_ys = [[(y + (sy + 0.5) / 4) / FX_RESOLUTION - height / 2 for sy in range(4)] for y in range(py)]
    center_xs = [(x + 0.5) / FX_RESOLUTION - width / 2 for x in range(px)]
    center_ys = [(y + 0.5) / FX_RESOLUTION - height / 2 for y in range(py)]
    uniform_pixels = {}

    def accumulate(colors):
        r = g = b = a = 0
        for cr, cg, cb, ca in colors:
            r += cr * ca
            g += cg * ca
            b += cb * ca
            a += ca
        return _rgba([js_round(r / a), js_round(g / a), js_round(b / a), js_round(a / 16 * 255)]) if a > 0 else None

    for y in range(py):
        for x in range(px):
            color = uniform(center_xs[x], center_ys[y]) if uniform else None
            if color is not None:
                key = tuple(color)
                if key not in uniform_pixels:
                    uniform_pixels[key] = accumulate([color] * 16)
                rgba = uniform_pixels[key]
            else:
                rgba = accumulate([paint(sample_x, sample_y) for sample_y in sample_ys[y] for sample_x in sample_xs[x]])
            if rgba is not None:
                offset = (y * px + x) * 4
                canvas['data'][offset:offset + 4] = rgba
    return canvas


# composite [rgb, alpha] layers back to front
def _layered(layers):
    r = g = b = a = 0
    for color, alpha in layers:
        if not alpha > 0:
            continue
        out = alpha + a * (1 - alpha)
        r, g, b, a = ((color[0] * alpha + r * a * (1 - alpha)) / out, (color[1] * alpha + g * a * (1 - alpha)) / out,
                      (color[2] * alpha + b * a * (1 - alpha)) / out, out)
    return [r, g, b, a]


# even-odd: a point is inside when a ray to its right crosses the polygon's edges an odd number of times
def _inside_polygon(points, x, y):
    inside = False
    for i, (ax, ay) in enumerate(points):
        bx, by = points[(i + 1) % len(points)]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside


# the distance from a point to the polygon's nearest edge
def _edge_distance(points, x, y):
    distances = []
    for i, (ax, ay) in enumerate(points):
        bx, by = points[(i + 1) % len(points)]
        dx, dy = bx - ax, by - ay
        t = max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy)))
        distances.append(math.hypot(x - ax - t * dx, y - ay - t * dy))
    return min(distances)


def _ease_out(k):
    return 1 - (1 - min(max(k, 0), 1)) ** 3


HOMING_CYAN, HOMING_INK = (90, 220, 255), (8, 24, 52)
# the reticle & beam are advance-style pixel art at stage resolution: hard edges, a few flat colours, ordered-dither fades
BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def _dithered(x, y, amount):
    return amount > (BAYER[y % 4][x % 4] + 0.5) / 16


# paint(x, y, px, py) gets a pixel's centre in px from the canvas centre & the pixel itself, and returns an rgba
# (alpha 0-255) or None
def _pixel_art(width, height, paint):
    canvas = pixels(width, height)
    for y in range(height):
        for x in range(width):
            color = paint(x + 0.5 - width / 2, y + 0.5 - height / 2, x, y)
            if color:
                canvas['rect'](x, y, 1, 1, color)
    return canvas


# the pixel lock-on ring of one radius: lit top-left & shaded bottom-right between ink outlines, a white inner sight ring
# and four inward pointers on the diagonals, turned by turn radians and pushed out bob px; flash 0..3 adds the dithered
# white lock ring
def homing_reticle(*, radius=15, turn=0, bob=0, flash=None):
    pointers = []
    for i in range(4):
        a = math.pi / 4 + i * math.pi / 2 + turn
        c, s = math.cos(a), math.sin(a)
        corners = [(0, -radius + 1 - bob), (-4, -radius - 6 - bob), (4, -radius - 6 - bob)]
        pointers.append([[x * c - y * s, x * s + y * c] for x, y in corners])
    flash_radius = 0 if flash is None else 15 + 3 * (flash + 1)

    def paint(x, y, px, py):
        d = math.hypot(x, y)
        for points in pointers:
            if _inside_polygon(points, x, y):
                return [*(HOMING_INK if _edge_distance(points, x, y) < 1 else HOMING_CYAN), 255]
        if flash is not None and abs(d - flash_radius) < 0.6 and _dithered(px, py, 1 - flash / 4):
            return [255, 255, 255, 255]
        if abs(d - radius) < 1:
            lit = -(x + y) / (d * SQRT2)
            return [*((176, 240, 255) if lit > 0.55 else (40, 144, 232) if lit < -0.45 else HOMING_CYAN), 255]
        if abs(d - radius) < 2:
            return [*HOMING_INK, 217]
        if abs(d - 6) < 0.5:
            return [255, 255, 255, 255]
        if abs(d - 6) < 1.5:
            return [*HOMING_INK, 217]
        return None

    return _pixel_art(80, 80, paint)


# the pixel homing beam of one length & half-width, head (sonic's centre) at its pivot near the right end: a flat indigo
# band w/ a navy rim, broken lavender speed streaks, a round cap glowing cyan to white at the head, and a dithered tail
BEAM_STREAKS = [(-10, 0), (-5, 2.1), (0, 4.4), (5, 1.3), (10, 3.6)]


def homing_trail(length, half):
    height = 2 * half + 2

    def paint(x, y, px, py):
        u, v = length - px - 0.5, py + 0.5 - height / 2
        if u > length:
            return None
        edge = math.hypot(u, v) if u < 0 else abs(v)
        if edge > half or not _dithered(px, py, 1 - min(max((u / length - 0.45) / 0.55, 0), 1) ** 1.3):
            return None
        glow = math.hypot(max(u, 0) * 0.55, v)
        streak = any(abs(v - at * half / 14) < 0.8 and math.sin(u * 0.11 + phase) > 0.1 for at, phase in BEAM_STREAKS)
        if glow < 5:
            color = (255, 255, 255)
        elif glow < 9:
            color = (150, 235, 255)
        elif edge > half - 2:
            color = (36, 44, 160)
        elif streak:
            color = (160, 180, 255)
        else:
            color = (56, 76, 255)
        return [*color, 235]

    return _pixel_art(length + 16, height, paint)


# the arrival shock: a white ring & eight cyan spokes expanding & fading over k in 0..1
def homing_impact(k):
    e = _ease_out(k)
    radius, spoke = 8 + 26 * e, (10 + 30 * e, 18 + 34 * e)
    ring_reach = 1.5 * (1 - k) + 0.3
    # each spoke's direction, worked out once (the same cos & sin the js takes per sample)
    spokes = [(math.cos(a), math.sin(a)) for a in (i * math.pi / 4 + 0.2 for i in range(8))]
    # a point on a spoke is between its ends' radii (0.01 is far more than rounding can move a distance)
    spoke_near, spoke_far = spoke[0] - 0.01, math.hypot(spoke[1], 1) + 0.01
    # the layered colour by whether the ring covers a point and how many spokes do (they all match), composited once
    composites = {}

    def composite(on_ring, spokes_on):
        if (on_ring, spokes_on) not in composites:
            layers = [[WHITE, 1 - k if on_ring else 0]] + [[(150, 225, 255), 1 - k] for _ in range(spokes_on)]
            composites[on_ring, spokes_on] = _layered(layers)
        return composites[on_ring, spokes_on]

    # the colour at every point within slack of (x, y), or None when they may differ; at slack 0 each "all out" test is
    # the "all in" test's negation, so that is a sample's exact test
    def colour_near(x, y, slack):
        d = math.hypot(x, y)
        gap = abs(d - radius)
        on_ring, off_ring = gap < ring_reach - slack, not gap < ring_reach + slack
        if not on_ring and not off_ring:
            return None
        spokes_on = 0
        if d + slack > spoke_near and d - slack < spoke_far:
            for cos_a, sin_a in spokes:
                along, across = x * cos_a + y * sin_a, abs(-x * sin_a + y * cos_a)
                on_spoke = spoke[0] + slack < along < spoke[1] - slack and across < 1 - slack
                off_spoke = not (spoke[0] - slack < along < spoke[1] + slack and across < 1 + slack)
                if not on_spoke and not off_spoke:
                    return None
                spokes_on += on_spoke
        return composite(on_ring, spokes_on)

    return _smooth(110, 110, lambda x, y: colour_near(x, y, 0), lambda x, y: colour_near(x, y, SAMPLE_REACH))


# a four-point sparkle of radius r
def homing_spark(r):
    points = [[math.cos(i * math.pi / 4) * (r * 0.3 if i % 2 else r), math.sin(i * math.pi / 4) * (r * 0.3 if i % 2 else r)]
              for i in range(8)]
    return _smooth(10, 10, lambda x, y: [220, 245, 255, 1] if _inside_polygon(points, x, y) else [0, 0, 0, 0])


# the boost cone's three rings, newest first: a size scale, the ticks each waits after the boost starts & the px a tick it
# drifts back from sonic's heels, so the oldest falls furthest behind and the cone opens out
boost_rings = [{'scale': 1, 'delay': 0, 'drift': 5}, {'scale': 0.82, 'delay': 3, 'drift': 7}, {'scale': 0.66, 'delay': 6, 'drift': 9}]
# each ring opens over 7 drawn frames of 2 ticks: half-width, half-height, band width & dither cover; the young ones keep
# an ink outline
boost_ring_frames = [[3, 10, 3, 1], [5, 16, 3, 1], [7, 21, 2, 1], [9, 25, 2, 0.85], [10, 28, 2, 0.6], [11, 30, 1, 0.4],
                     [12, 32, 1, 0.22]]


# a tall pixel ring seen side on, drawn facing right: white on the leading edge through cyan to deep blue on the trailing one
def boost_ring(scale, frame):
    rx, ry, band, cover = [n * scale if i < 2 else n for i, n in enumerate(boost_ring_frames[frame])]
    outline = frame < 4

    def paint(x, y, px, py):
        e = math.hypot(x / rx, y / ry)
        if not js_truthy(e) or not _dithered(px, py, cover):
            return None
        d = math.hypot(x, y)
        gap, lead = abs((e - 1) * d / e), x / d
        if gap < band / 2:
            color = (255, 255, 255) if lead > 0.6 else (176, 240, 255) if lead > 0.1 else HOMING_CYAN if lead > -0.5 else (40, 144, 232)
            return [*color, 255]
        if outline and gap < band / 2 + 1:
            return [*HOMING_INK, 210]
        return None

    return _pixel_art(2 * math.ceil(12 * scale + 4), 2 * math.ceil(32 * scale + 4), paint)


# the speed lines loop over 12 drawn frames of 2 ticks across the whole view: each streak slides left one or two widths
# of its wrap per loop, white tip & pale behind, hud band & bottom edge clear. they ship as stamps: each maximal run of
# painted columns in a row (streaks in line order) is one 1-px-high stamp, so each painted pixel is covered once
SPEED_LINE_FRAMES = 12
STREAK_TIP, STREAK_TAIL = (255, 255, 255, 255), (176, 240, 255, 255)


# streaks lists the distinct run images; frames[f] lists frame f's stamps as {streak, left, y} in canvas px
def speed_line_stamps(width, height):
    seed = 11

    def random():
        nonlocal seed
        seed = js_lcg_next(seed)
        return seed / 2147483648

    wrap = width + 120

    # a streak's row, its place along the wrap, its length & whether it laps once or twice a loop, drawn in that order
    def streak_line():
        y = math.floor(56 + random() * (height - 96))
        x = random() * wrap
        length = math.floor(12 + random() * 28)
        laps = 1 if random() < 0.5 else 2
        return y, x, length, laps

    lines = [streak_line() for _ in range(js_round(14 * width / 640))]
    streaks, numbers = [], {}

    # a run's streak image, numbered in first-use order
    def streak_of(colors):
        key = tuple(colors)
        if key not in numbers:
            canvas = pixels(len(colors), 1)
            for x, color in enumerate(colors):
                canvas['rect'](x, 0, 1, 1, color)
            numbers[key] = len(streaks)
            streaks.append(canvas)
        return numbers[key]

    def frame_stamps(frame):
        rows = {}
        for y, x, length, laps in lines:
            start = js_mod(js_mod(x - frame * laps * wrap / SPEED_LINE_FRAMES, wrap) + wrap, wrap) - 60
            row = rows.setdefault(y, {})
            for i in range(length):
                row[math.floor(start + i)] = STREAK_TIP if i < length * 0.3 else STREAK_TAIL
        stamps = []
        for y, row in rows.items():
            runs = []
            for x in sorted(row):
                if runs and runs[-1]['left'] + len(runs[-1]['colors']) == x:
                    runs[-1]['colors'].append(row[x])
                else:
                    runs.append({'left': x, 'colors': [row[x]]})
            stamps += [{'streak': streak_of(run['colors']), 'left': run['left'], 'y': y}
                       for run in runs if run['left'] < width and run['left'] + len(run['colors']) > 0]
        return stamps

    frames = [frame_stamps(frame) for frame in range(SPEED_LINE_FRAMES)]
    return {'streaks': streaks, 'frames': frames}
