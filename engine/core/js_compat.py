# engine/core/js_compat.py
# the toolkit's javascript behaviours (scratch_agent.js_compat) plus the lcg the art seeds w/

import math

from scratch_agent.js_compat import (
    coalesce,
    flatten_truthy,
    int32,
    js_and,
    js_dumps,
    js_entries,
    js_loads,
    js_mod,
    js_number_text,
    js_round,
    js_shr,
    js_string,
    js_truthy,
    keyed,
    node_path_join,
    node_resolve,
    ordered_unique,
    uint32,
)

__all__ = [
    'coalesce', 'flatten_truthy', 'int32', 'js_and', 'js_dumps', 'js_entries', 'js_lcg_next', 'js_loads', 'js_mod',
    'js_number_text', 'js_round', 'js_shr', 'js_string', 'js_truthy', 'keyed', 'node_path_join', 'node_resolve',
    'ordered_unique', 'uint32',
]


# one step of the c-rand-style lcg the art seeds w/, seed = (seed * 1103515245 + 12345) % 2^31, in js doubles: the
# product passes 2^53 & rounds there, where python's exact ints would not, so the step runs in floats in js's order
def js_lcg_next(seed):
    return math.fmod(float(seed) * 1103515245 + 12345, 2147483648)
