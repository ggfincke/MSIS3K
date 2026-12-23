# zones/angel-island/objects/object_render.py
# resolve one native object slot to the source art it stamps, in stamp order

from engine.core.js_compat import js_string, js_truthy


def _bank_frame(bank, tick):
    # * python's % w/ a positive period is the js positive mod
    phase = tick % bank['periodTicks']
    for index, ticks in enumerate(bank['durationsTicks']):
        if phase < ticks:
            return index
        phase -= ticks
    raise ValueError('Invalid native palette bank timing ' + js_string(bank['bank']))


def _is_integer(n):
    return isinstance(n, int) or (isinstance(n, float) and n.is_integer())


def pose_key(slot):
    return js_string(slot['act']) + ':' + js_string(slot['kind']) + ':' + js_string(slot['frame'])


# a pose's refs for one slot in stamp order (the dry base, each palette bank's frame at the slot's tick, the water patch
# at its cut, or the full-screen wet art) at its source position; native_draw.py builds its stamp tables & replays
# them against these, for a pose it already holds
def resolve_pose(pose, key, slot):
    dry_states = pose['dry']
    state = slot.get('paletteState')
    state = 'normal' if state is None else state
    scene = slot.get('scene') if state == 'normal' else state
    scene = 'normal' if scene is None else scene
    source_normal = js_truthy(dry_states.get('source-normal'))
    # a pose w/ its own palette (no source-normal scene) draws its normal art in every world scene & in a palette state it
    # has no art for (the end boss has no boss-post-hit words)
    own_palette = not source_normal and (state == 'normal' or not js_truthy(dry_states.get(state)))
    # a world-palette pose drawn on the other act's map (an act fallback) draws its normal art in a scene its act lacks:
    # the act 2 states only rewrite lines 2-4 (Pal_AIZBoss & the ship's), never the line 0 such fallbacks draw on
    foreign = state == 'normal' and source_normal and not js_truthy(dry_states.get(scene))
    orientation = 'flipped' if js_truthy(slot.get('flipY')) else 'normal'
    dry = (dry_states.get(scene) or {}).get(orientation)
    if dry is None and (own_palette or foreign):
        dry = (dry_states.get('normal') or {}).get(orientation)
    if not js_truthy(dry):
        raise ValueError(f'AIZ native pose {key} has no {scene}/{orientation} source state')
    wet = slot.get('water') or {}
    water = (pose['water']['orientations'].get(state) or {}).get(orientation)
    wet_enabled = js_truthy(wet.get('enabled'))
    if wet_enabled and not js_truthy(water):
        raise ValueError('Source-dry-only AIZ native pose cannot enter water: ' + key)
    refs = []
    if wet_enabled and js_truthy(wet.get('fullScreenWet')):
        refs.append(('full-screen-wet', water.get('fullScreenWet')))
    else:
        refs.append(('dry-static', dry.get('base')))
        tick = slot.get('tick')
        for bank in dry['banks']:
            frames = bank['frames']
            frame = _bank_frame(bank, 0 if tick is None else tick)
            refs.append(('dry-palette:' + js_string(bank['bank']), frames[frame] if frame < len(frames) else None))
        if wet_enabled:
            pivot_y = pose['height'] - pose['pivot']['y'] if js_truthy(slot.get('flipY')) else pose['pivot']['y']
            cut = wet['level'] - slot['sourceY'] + pivot_y
            if not _is_integer(cut):
                raise ValueError('AIZ source water cut must be an integer: ' + key)
            if cut < pose['height']:
                patches = water['patches']
                at = int(max(water['firstCut'], cut) - water['firstCut'])
                refs.append(('water-patch', patches[at] if at < len(patches) else None))
    flip_x = js_truthy(slot.get('flipX'))
    sign = -1 if flip_x else 1
    return [{
        **ref, 'role': role, 'pose': key,
        'sourceX': slot['sourceX'] + ref['sourceLocalOffset']['x'] * sign,
        'sourceY': slot['sourceY'] + ref['sourceLocalOffset']['y'],
        # js's strict !== : a missing or non-boolean stampFlipX never equals Boolean(flipX)
        'direction': 90 if ref.get('stampFlipX') is flip_x else -90,
    } for role, ref in refs if js_truthy(ref)]
