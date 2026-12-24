# engine/objects/rows.py
# read & write the obj_* object table, combine object conditions and the zone-neutral contact shorthands

from engine.core.blocks import V, abs_, and_, call, or_, replace, when
from engine.core.blocks import item as list_item


# a row read or write defaults to the row obj_i names
def item(id, index=None):
    return list_item(id, V.obj_i if index is None else index)


def get(name, index=None):
    return item('obj_' + name, index)


def put(name, value, index=None):
    return replace('obj_' + name, V.obj_i if index is None else index, value)


# conditions fold as a balanced tree: each half combines on its own, then the halves join
# * an empty list has no condition to combine, so it raises; a caller w/ an optional test leaves the test out
def _combine(operation, conditions):
    if not conditions:
        raise ValueError('any() and all() need at least one condition')
    if len(conditions) == 1:
        return conditions[0]
    half = len(conditions) // 2
    return operation(_combine(operation, conditions[:half]), _combine(operation, conditions[half:]))


def any_(*conditions):
    return _combine(or_, conditions)


def all_(*conditions):
    return _combine(and_, conditions)


def near(x, y):
    return all_(abs_(V.obj_player_dx) < x, abs_(V.obj_player_dy) < y)


# a touch box of half size (w, h) around a row against sonic's 8 px half width & collision_radius 11
def touch(w, h):
    return near(w + 8, h + 11)


# sonic takes a hit from x (the row's own by default)
def damage(x=None):
    return [V.damage_source_x.set(get('x') if x is None else x), call('physics_damage')]


# carry grounded riders on live rows only; inactive rows can retain their last motion delta
# engine/player/sidekick.py runs this inside the swap w/o counting sonic's platform ticks
def standing_carry(count=True):
    standing = V.obj_standing
    still_on = all_(
        V.grounded, get('active', standing) > 0,
        abs_(V.player_x - get('x', standing)) < get('width', standing) + 12,
    )
    return when(standing > 0, [
        when(still_on, [
            V.player_x.change(get('dx', standing)), V.player_y.change(get('dy', standing)),
            V.obj_platform_ticks.change(1) if count else [],
        ], else_=[standing.set(0)]),
    ])


# homing (or a zone's scripted hit) names row obj_i
def hit_request():
    return V.hit_request.eq(V.obj_i)


# render_flags bit 7: a row's mx by my half extents meet the view; c['wdy'] folds the y difference across a wrapping
# act's seam (engine/objects/runtime.py)
def on_screen(c, mx, my, row=None):
    view, wdy = c['view'], c['wdy']
    row = V.obj_i if row is None else row
    return all_(
        abs_(get('x', row) - V.camera_x) < view['halfWidth'] + mx,
        abs_(wdy(get('y', row) - V.camera_y)) < view['height'] / 2 + my,
    )


# each(row, row_number) returns that row's blocks: a list joins the result, anything else is one entry (flatMap)
def _unroll(rows, act_range, each):
    if act_range is None:
        return []
    start = act_range['start']
    unrolled = []
    for offset, row in enumerate(rows[start - 1:start - 1 + act_range['count']]):
        blocks = each(row, start + offset)
        if isinstance(blocks, (list, tuple)):
            unrolled.extend(blocks)
        else:
            unrolled.append(blocks)
    return unrolled


# build-time per-row unrolls cover only the live act's row range; a single-act build has one range and needs no act test
def by_act(rows, ranges, each):
    one, two = _unroll(rows, ranges.get('act1'), each), _unroll(rows, ranges.get('act2'), each)
    if ranges.get('act1') is None or ranges.get('act2') is None:
        return one + two
    return when(V.s3k_act.eq(1), one, else_=two or None)
