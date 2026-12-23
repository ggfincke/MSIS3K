# zones/launch-base/world/water.py
# set launch base's water depth and resolve the normal background's water band

from engine.core.tables import read_table
from engine.core.acts import for_act
from engine.core.blocks import L, V, call, floor, when
from engine.player.characters import MODE, characters_live
from engine.world.water import water_state, water_target
from zones.launch_base.manifest import manifest


def stage_state(context):
    if not context['has'](2):
        return {}
    return {'lbz_pipe_open': 0, 'lbz_water_speed': 1, 'lbz_super_form': 0, 'lbz_deform_lock': 0,
            'lbz_water_full': 0, 'lbz_saved_full': 0, 'lbz_saved_mean': -0x65E, 'lbz_water_post': 0,
            'lbz_water_dy': 0, 'lbz_water_bank': 65}


def load_extra(_context, act):
    # the scaffold has already set the target and mean with engine.water.water_load
    return [V.lbz_pipe_open.set(0), V.lbz_water_speed.set(1), V.lbz_saved_mean.set(-0x65E),
            V.lbz_saved_full.set(0), V.lbz_water_full.set(0), V.lbz_water_post.set(0), V.lbz_water_dy.set(0),
            V.lbz_super_form.set(0), V.lbz_deform_lock.set(0),
            V.lbz_water_bank.set(65)] if act == 2 else []


def _snap(depth):
    return [water_target(depth), V.s3k_water_y.set(-depth)]


def act2_water_tick(view, dynamics_enabled):
    """Generate the wet act's tick with the caller's live-player and deform-lock guard."""
    line, target, speed = V.s3k_water_y, V.s3k_water_target, V.lbz_water_speed
    shifts = []
    if characters_live(view):
        left = floor(V.camera_native_x - 0xA0)
        top = floor(0 - V.camera_native_y - 0x70)
        # word_6F12: the depth up to a camera x, then the depth past it
        low, edge, raised = read_table('zones/launch-base/assets/tables/world-water.json', 'KNUCKLES_WATER', tuple, 3)
        shifts = when(V.s3k_character.eq(MODE['knuckles']), [
            when(V.lbz_pipe_open, [
                when(~(top < 0 - line), [line.set(-0x660)]),
            ], else_=[when(left > edge, _snap(raised), else_=_snap(low))]),
        ])
    return [
        V.s3k_water_shifted.set(0),
        when(dynamics_enabled, [
            shifts,
            when(line < target, [line.change(speed)], else_=[
                when(line > target, [line.change(0 - speed)]),
            ]),
        ]),
        L.water_surface.replace(1, line), V.s3k_water_visual_y.set(line),
        V.lbz_water_full.set(1 * ~(floor(0 - V.camera_native_y - 112) < 0 - line)),
    ]


# LBZ_WaterWaveArray's preceding words continue this 64-word pattern for backward reads
WAVE = read_table('zones/launch-base/assets/tables/world-water.json', 'WAVE', tuple, 64)


def water_band(camera_left, offset, frame, scroll_data):
    """Resolve the 224 horizontal scroll words in LBZ2_BGDeformArray's $80E0 band."""
    rows = [0] * 224
    x = camera_left
    if offset:
        ramp = [x * (512 - 7 * i) // 512 for i in range(64)]
        if offset <= -64:
            rows[:64] = ramp
        else:
            rows[64:128] = reversed(ramp)
            if offset < 64:
                start = (64 - abs(offset)) * 64
                for i in range(abs(offset)):
                    dest = 63 - i if offset < 0 else 64 + i
                    rows[dest] = rows[64 + scroll_data[start + i]]

    # loc_54726 fills from the bottom up, after storing the two entries beyond this band
    bottom = 224
    for sixteenths, count in read_table('zones/launch-base/assets/tables/world-water.json', 'WATER_BOTTOM_BANDS', tuple, 5):
        rows[bottom - count:bottom] = [x * sixteenths // 16] * count
        bottom -= count
    count = max(0, min(64, 64 - offset))
    rows[128 - count:128] = [x // 16] * count
    count = max(0, min(64, 64 + offset))
    split = min(48, count)
    rows[:split] = [3 * x // 32] * split
    rows[split:count] = [x // 8] * (count - split)

    # loc_547D2 walks backwards from the end with a predecrement on both tables
    if offset < 64:
        phase = (frame >> 2) & 63
        for i in range(min(224, 160 - offset)):
            rows[223 - i] += WAVE[(phase - i - 1) % 64]
    return rows


EFFECTS = {}


def restore_checkpoint():
    """Restore the saved mean and reload the unsaved target, speed and plug latch."""
    return [V.lbz_pipe_open.set(0), V.lbz_water_speed.set(1), water_target(0x65E), V.lbz_water_dy.set(0),
            V.lbz_super_form.set(0), V.lbz_deform_lock.set(0), V.lbz_water_bank.set(65),
            V.s3k_water_y.set(V.lbz_saved_mean),
            V.lbz_water_full.set(V.lbz_saved_full), L.water_surface.replace(1, V.lbz_saved_mean),
            V.s3k_water_visual_y.set(V.lbz_saved_mean), *_bank_tick()]


def after_players(c):
    if not c['has'](2):
        return []
    return [for_act(c['acts'], 2, [
        call('lbz_resolve_plugs'),
        when(~V.obj_checkpoint_number.eq(V.lbz_water_post), [
            V.lbz_water_post.set(V.obj_checkpoint_number), V.lbz_saved_mean.set(V.s3k_water_y),
            V.lbz_saved_full.set(V.lbz_water_full),
        ]),
    ])]


def _bank_tick():
    distance = floor(0 - V.camera_y - 112) - 0x5F0
    offset = floor(27 * distance / 64) - distance
    bank = V.lbz_water_bank
    return [when((offset > -65) & (offset < 65), [bank.set(offset)], else_=[
        when(bank.eq(65), [bank.set(64 - 128 * (offset < 0))]),
    ])]


def scenery_tick(c):
    """Apply the two scenery scroll deltas to the target once after the scenery advances."""
    if not c['has'](2):
        return []
    target = V.s3k_water_target
    return [for_act(c['acts'], 2, [when(V.lbz2_bg_mode.eq(0), _bank_tick()), when((V.lbz2_bg_mode > 0) & ~V.lbz_water_dy.eq(0), [
        target.set(0 - ((V.lbz_water_dy - target) % 65536)),
        when(~(target > -0xF00), [water_target(0xF80)]),
    ]), when(V.lbz2_bg_mode > 15, _disable())])]


def _disable():
    return [V.s3k_water_shifted.set(0), V.s3k_water_visual_y.set(-100000), L.water_surface.replace(1, -100000),
            V.lbz_water_full.set(0)]


def _tick(c):
    dry = [V.s3k_water_shifted.set(0), V.s3k_water_visual_y.set(V.s3k_water_y)]
    wet = when(V.lbz2_bg_mode < 16, act2_water_tick(c['view'], V.s3k_dead.eq(0) & ~V.lbz_deform_lock),
               else_=_disable()) if c['has'](2) else []
    return [for_act(c['acts'], 2, wet, dry)]


def _seed_seam(_c):
    return [V.lbz_water_bank.set(64), when((0 - V.camera_native_y - 112) > 0x53F, [V.lbz_water_bank.set(-64)])]


game = {
    'cameraReset': lambda c: [for_act(c['acts'], 2, _bank_tick())],
    'stageState': stage_state, 'loadExtra': load_extra, 'waterTick': _tick, 'afterSwap': _seed_seam,
    'waterState': lambda c: water_state(c, manifest['water']),
}
