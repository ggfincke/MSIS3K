# engine/core/animate.py
# expand raw animation scripts at build time, map native camera offsets to the view's centre, & shared boss motion routines

from pathlib import Path
from types import SimpleNamespace

from engine.core.blocks import L, V, add, call, floor, list_, mul, procedure, scalar, when
from engine.objects.rows import get, put


# signed 8.8 swing for generated motion tables, holding the old velocity on the reversal tick
def signed_swing(speed: int, down: int, cap: int, acceleration: int) -> tuple[int, int, bool]:
    next_speed = speed + (acceleration if down else -acceleration)
    turned = next_speed >= cap if down else next_speed <= -cap
    if turned:
        return speed, 1 - down, True
    return next_speed, down, False


# native camera left/top -> this view's centre (left + $A0, top + $70, y flipped)
def cx(n):
    return n + 0xa0


# * js negation turns a zero sum into -0, which the exact snapshot keeps
def cy(n):
    top = n + 0x70
    return -float(top) if top == 0 else -top


# a script read past its end: the js reads undefined there, which never matches a command, so raw, multi-delay &
# faster loops run out their 1024 ticks and throw; this throws the same error at once
def _read(script, index):
    if index >= len(script):
        raise ValueError('Raw animation never ends')
    return script[index]


# script[index] as js reads it, None (undefined) past the end
def _at(script, index):
    return script[index] if index < len(script) else None


# a >= b where either side may be undefined (None), which js compares as false
def _at_least(a, b):
    return a is not None and b is not None and a >= b


# build-time expansions of the source's raw animation scripts into one frame per tick; frames[0] is the frame at
# creation and `end` is the tick whose script command runs the object's callback
# Animate_Raw: [delay, initial, frames..., $FC restart | $F4 callback]
def animate_raw(script, initial):
    frames = [initial]
    af, timer, frame = 0, 0, initial
    for t in range(1, 1024):
        timer -= 1
        if timer < 0:
            af += 1
            d = _read(script, af + 1)
            if d == 0xf4:
                return {'frames': frames, 'end': t}
            if d == 0xfc:
                frame, af = script[1], 0
            else:
                frame = d
            timer = script[0]
        frames.append(frame)
    raise ValueError('Raw animation never ends')


# Animate_RawMultiDelay: (frame, delay) pairs after an initial pair; `steps` keeps each tick's anim_frame before it advances
def animate_multi_delay(script, initial):
    frames, steps = [initial], [0]
    af, timer, frame = 0, 0, initial
    for t in range(1, 1024):
        steps.append(af)
        timer -= 1
        if timer < 0:
            af += 2
            if _read(script, af) == 0xf4:
                return {'frames': frames, 'steps': steps, 'end': t}
            frame, timer = script[af], _read(script, af + 1)
        frames.append(frame)
    raise ValueError('Raw animation never ends')


# Animate_RawGetFaster: [start delay, loops, frames..., $FC]; each pass is one tick faster, then `loops` passes at full speed
def animate_faster(script, initial):
    frames = [initial]
    af, timer, frame, delay, count = 0, 0, initial, _at(script, 0), 0
    for t in range(1, 1024):
        timer -= 1
        if timer < 0:
            next, speed = af + 1, delay
            d = _read(script, next + 2)
            if d >= 0x80:
                next, d = 0, script[2]
                if speed == 0:
                    frames.append(d)
                    count += 1
                    if count >= script[1]:
                        return {'frames': frames, 'end': t}
                    af, frame, timer = 0, d, 0
                    continue
                speed -= 1
                delay = speed
            af, frame, timer = next, d, speed
        frames.append(frame)
    raise ValueError('Raw animation never ends')


# Animate_RawGetSlower: [max delay, frames..., $FC]; each pass is one tick slower until the delay reaches the max
# * a read past the end is undefined (None) here, not a throw: a short script can still return through the pass count
def animate_slower(script, initial):
    frames = [initial]
    af, timer, frame, delay, count = 0, 0, initial, 0, 0
    for t in range(1, 1024):
        timer -= 1
        if timer < 0:
            next, speed = af + 1, delay
            d = _at(script, next + 1)
            if _at_least(d, 0x80):
                next, d = 0, _at(script, 1)
                speed += 1
            af, frame, timer = next, d, speed
            # the source compares the pass count against the script's first frame byte
            if _at_least(speed, _at(script, 0)):
                count += 1
                if _at_least(count, _at(script, 1)):
                    frames.append(frame)
                    return {'frames': frames, 'end': t}
            else:
                delay = speed
        frames.append(frame)
    raise ValueError('Raw animation never ends')


# row(n).g reads a column of row n, row(n).p writes it
def row(n):
    return SimpleNamespace(g=lambda name: get(name, n), p=lambda name, value: put(name, value, n))


# Swing_Setup1 & Swing_UpAndDown on row accessor r's vy w/ its range column as the direction bit: the bob runs between
# +-0.75 px a tick at $10/256 a tick & holds one tick at each turn (`turned` runs on that tick)
def swing_setup(r):
    return [r.p('vy', -0.75), r.p('range', 0)]


def swing(r, turned=()):
    return when(r.g('range').eq(0), [
        when(r.g('vy') + 1 / 16 < 0.75, [r.p('vy', r.g('vy') + 1 / 16)], else_=[r.p('range', 1), *turned]),
    ], else_=[
        when(r.g('vy') - 1 / 16 > -0.75, [r.p('vy', r.g('vy') - 1 / 16)], else_=[r.p('range', 0), *turned]),
    ])


# a boss explosion's pseudo-random offset within +-32 of row accessor r from seed, on the effect s3k_spawn_effect just
# placed in obj_projectile_slot
# * mul is explicit: a literal seed must still emit the block
def jitter(r, seed):
    return [
        put('x', r.g('x') + (mul(seed, 37) % 64 - 32), V.obj_projectile_slot),
        put('y', r.g('y') + (mul(seed, 23) % 64 - 32), V.obj_projectile_slot),
    ]


# a one-tick alternation of a counter that steps once a tick (0 or 1, as ticks % 2), as the player sees it: a profile
# drawing every 2nd tick meets one parity at every draw, so it alternates per drawn frame instead
# detail: engine/NOTES.md#flicker
def flicker(view, ticks):
    per_frame = view['ticksPerFrame']
    return ticks % 2 if per_frame == 1 else floor(ticks / per_frame) % 2


# the 16-bit linear congruence Random_Number stands in for, on the seed variable: deterministic, so tapes replay
def random_step(seed):
    return V[seed].set((V[seed] * 75 + 74) % 65537)


# sonic3k.asm Random_Number on the game-wide RNG_seed (engine/game.py's s3k_random_number): a seed whose low
# word is 0 restarts at $2A6D365B, then seed * 41 mod 2^32 = H:L becomes (L + H mod $10000):L, & s3k_rng_word keeps the
# new high word, the word a caller reads back from RNG_seed (sub_87638's move.w)
# * exact in scratch's doubles: seed * 41 stays under 2^38, and mod, the divide by 2^16 & floor are exact under 2^53;
# s3k_rng_word holds the product & s3k_rng_seed the low word in between, so no other scalar is needed
RANDOM_RESEED = 0x2a6d365b


def random_number():
    return [
        when((V.s3k_rng_seed % 65536).eq(0), [V.s3k_rng_seed.set(RANDOM_RESEED)]),
        V.s3k_rng_word.set(V.s3k_rng_seed * 41 % 4294967296),
        V.s3k_rng_seed.set(V.s3k_rng_word % 65536),
        V.s3k_rng_word.set((V.s3k_rng_seed + floor(V.s3k_rng_word / 65536)) % 65536),
        V.s3k_rng_seed.set(V.s3k_rng_word * 65536 + V.s3k_rng_seed),
    ]


# ObjCheckCeilingDist w/ y_radius radius: hit is 1 once the point radius px above row obj_i's centre is in a ceiling (a
# solid tile w/ its bottom solidity bit), read on plane A; saved keeps the player's plane meanwhile
def ceiling_hit(*, radius, saved, hit):
    return [
        V[saved].set(V.s3k_collision_plane), V.s3k_collision_plane.set(0),
        V.s3k_probe_x.set(get('x')), V.s3k_probe_y.set(get('y') + radius), call('s3k_tile_point'),
        V.s3k_collision_plane.set(V[saved]),
        V[hit].set(add(0, V.s3k_probe_solid & (floor(V.s3k_probe_solidity / 2) % 2).eq(1))),
    ]


# sonic3k.asm GetArcTan's ArcTanTable (Levels/Misc/arctan.bin): the byte angle of y/x for x >= y >= 0 by 256 * y / x,
# 257 entries (the file's last byte is padding); ENGINE_TABLES is the tracked copies the build's input closure hashes
ENGINE_TABLES = ['reference/s3k/tables/arctan.bin']
ARCTAN_TABLE = Path(__file__).resolve().parents[2] / ENGINE_TABLES[0]


def arctan_table():
    return list(ARCTAN_TABLE.read_bytes()[:257])


# GetArcTan at build time: the angle word (256 a turn, 0 along +x, $40 along +y) of the source-coordinate vector (x, y),
# y down & both integer words; $40 for (0, 0). a caller that stores it in a byte takes it mod 256
def get_arc_tan(x, y):
    if x == 0 and y == 0:
        return 0x40
    table, ax, ay = arctan_table(), abs(x), abs(y)
    angle = table[(ay << 8) // ax] if ay < ax else (0x40 - table[(ax << 8) // ay]) & 0xff
    if x < 0:
        angle = 0x80 - angle
    if y < 0:
        angle = 0x100 - angle
    return angle


# GetArcTan in the game, opt-in for zone object code (carnival night's bumpers): set s3k_arctan_x & _y to the source
# vector (y down; pass the negated port y difference), call s3k_arctan & read s3k_arctan, as get_arc_tan returns. a zone
# opts in by adding arctan_declarations() & arctan_procedure() to its declarations & procedures
def arctan_declarations():
    return [*(scalar(id) for id in ['s3k_arctan', 's3k_arctan_x', 's3k_arctan_y', 's3k_arctan_ax', 's3k_arctan_ay']),
            list_('s3k_arctan_table', arctan_table())]


def arctan_procedure():
    x, y, ax, ay, angle = V.s3k_arctan_x, V.s3k_arctan_y, V.s3k_arctan_ax, V.s3k_arctan_ay, V.s3k_arctan
    return procedure('s3k_arctan', [
        when(x.eq(0) & y.eq(0), [angle.set(0x40)], else_=[
            ax.set(x), when(x < 0, [ax.set(0 - x)]), ay.set(y), when(y < 0, [ay.set(0 - y)]),
            # the divu quotient indexes the table from 1; |y| >= |x| reads arctan(x/y) & mirrors it about $40
            when(ay < ax, [angle.set(L.s3k_arctan_table[floor(ay * 256 / ax) + 1])],
                 else_=[angle.set(0x40 - L.s3k_arctan_table[floor(ax * 256 / ay) + 1])]),
            when(x < 0, [angle.set(0x80 - angle)]),
            when(y < 0, [angle.set(0x100 - angle)]),
        ]),
    ])
