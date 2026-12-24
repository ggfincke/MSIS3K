# scratch_edition/actors/audio/s3k_sfx.py
# the s3k sfx sprite: declarations, media & scripts

from scratch_edition import actor_data
from scratch_edition.actor import Sprite
from scratch_edition.blocks import (
    and_, arg, broadcast, call, contains, elif_, else_, eq, gt, hide, if_, item, lt, menu, not_, Note, num, or_,
    play_sound, set_, set_volume, var,
)

actor = Sprite('S3K SFX', layer=42, visible=False, volume=32)
actor.variables = {
    's3k_audio_deaths': 0,
    's3k_audio_invulnerability': 0,
    's3k_audio_roll': 0,
    's3k_audio_charge': 0,
    's3k_audio_rings': 0,
    's3k_audio_stomp': 0,
    's3k_audio_step': 0,
}
actor.lists = actor_data.lists('audio.s3k_sfx')
actor.costumes = actor_data.costumes('audio.s3k_sfx')
actor.sounds = actor_data.sounds('audio.s3k_sfx')


@actor.when_received('media initialize', at=(0, 720))
def on_media_initialize():
    hide()
    set_volume(var('sfx_volume'))
    set_('s3k_audio_deaths', num(0))
    set_('s3k_audio_invulnerability', num(0))
    set_('s3k_audio_roll', num(0))
    set_('s3k_audio_charge', num(0))
    set_('s3k_audio_rings', var('rings'))
    set_('s3k_audio_stomp', num(0))


@actor.when_received('media fresh stage', at=(0, 810))
def on_media_fresh_stage():
    set_('s3k_audio_deaths', var('deaths'))
    set_('s3k_audio_invulnerability', var('invulnerable_ticks'))
    set_('s3k_audio_roll', num(0))
    set_('s3k_audio_charge', num(0))
    set_('s3k_audio_rings', var('rings'))
    set_('s3k_audio_stomp', num(0))


@actor.when_received('audio_update', at=(0, 880))
def on_audio_update():
    with if_(eq(var('mode'), 'play')):
        with if_(gt(var('deaths'), var('s3k_audio_deaths'))):
            with if_(
                and_(
                    eq(var('s3k_death_cause'), 'drown'),
                    contains('zones with drowning sound', var('campaign zone')),
                ),
            ):
                broadcast('s3k_watch_drown')
            with elif_(contains('effect zone numbers', var('campaign zone'))):
                broadcast('s3k_watch_death')
        with elif_(
            and_(gt(var('invulnerable_ticks'), var('s3k_audio_invulnerability')), gt(var('invulnerable_ticks'), 60)),
        ):
            with if_(lt(var('rings'), var('s3k_audio_rings'))):
                broadcast('s3k_watch_ring_loss')
            with else_():
                broadcast('s3k_watch_hit')
        with if_(
            and_(
                and_(eq(var('grounded'), num(1)), eq(var('rolling'), num(1))),
                and_(not_(eq(var('s3k_audio_roll'), num(1))), eq(var('spin_charge'), num(0))),
            ),
        ):
            broadcast('s3k_watch_roll')
        with if_(gt(var('spin_charge'), var('s3k_audio_charge'))):
            broadcast('s3k_watch_spindash')
        with if_(eq(var('stomp_active'), num(1))):
            with if_(not_(or_(eq(var('s3k_audio_stomp'), num(1)), eq(var('s3k_shield_action'), num(7))))):
                broadcast('s3k_watch_stomp')
        with elif_(and_(eq(var('s3k_audio_stomp'), num(1)), eq(var('grounded'), num(1)))):
            broadcast('s3k_watch_stomp_land')
    set_('s3k_audio_deaths', var('deaths'))
    set_('s3k_audio_invulnerability', var('invulnerable_ticks'))
    set_('s3k_audio_roll', var('rolling'))
    set_('s3k_audio_charge', var('spin_charge'))
    set_('s3k_audio_rings', var('rings'))
    set_('s3k_audio_stomp', and_(eq(var('stomp_active'), num(1)), not_(eq(var('s3k_shield_action'), num(7)))))
    with if_(eq(var('mode'), 'play')):
        set_volume(var('sfx_volume'))
    with else_():
        set_volume(0)


# bind each slot per handler; actor.when_received stores bodies and runs them at emit time
def _register_cue(message, at, slot):
    @actor.when_received(message, at=at)
    def on_cue():
        call('cue %s', slot)


def _register_cues(rows):
    for message, at, slot in rows:
        _register_cue(message, at, slot)


# ordered (message, position, slot) cue hats emitted before on_sfx_footstep
_CUES_BEFORE_FOOTSTEP = (
    ('s3k_watch_death', (0, 940), 2),
    ('s3k_watch_ring_loss', (0, 990), 34),
    ('s3k_watch_hit', (0, 1040), 2),
    ('s3k_watch_roll', (1540, 1090), 5),
    ('s3k_watch_spindash', (0, 1140), 28),
    ('s3k_watch_stomp', (0, 1190), 43),
    ('s3k_watch_stomp_land', (0, 1240), 44),
    ('s3k_watch_drown', (0, 1290), -234),
    ('sfx_ring', (0, 1440), 1),
    ('sfx_hit', (0, 1490), 6),
    ('sfx_spring', (0, 1540), 30),
    ('sfx_checkpoint', (0, 1590), 25),
    ('sfx_jump', (0, 1640), 40),
    ('sfx_boost', (0, 1690), 42),
    ('sfx_homing', (0, 1740), 41),
    ('sfx_dash', (0, 1790), 32),
    ('sfx_brake', (0, 1840), 3),
    ('sfx_splash', (0, 1890), 4),
    ('sfx_projectile', (0, 1940), 17),
    ('sfx_switch', (0, 1990), 24),
    ('sfx_water_skid', (0, 2040), 37),
    ('sfx_fire_shield', (0, 2090), 7),
    ('sfx_bubble_shield', (0, 2140), 8),
    ('sfx_lightning_shield', (0, 2190), 9),
    ('sfx_fire_attack', (0, 2240), 10),
    ('sfx_bubble_attack', (0, 2290), 11),
    ('sfx_electric_attack', (0, 2340), 12),
    ('sfx_register', (0, 2390), 29),
    ('sfx_big_ring', (0, 2440), 31),
    ('sfx_spike_move', (0, 2490), 38),
    ('sfx_blast', (0, 2540), -240),
    ('sfx_grab', (0, 2610), -28),
    ('sfx_waterfall_splash', (0, 2700), -247),
    ('sfx_boss_explosion', (0, 2770), 19),
    ('sfx_flamethrower', (0, 2820), -261),
    ('sfx_missile_throw', (0, 2890), -216),
    ('sfx_flip_bridge', (0, 2980), 0),
    ('sfx_collapse', (0, 3050), 23),
    ('sfx_boss_hit', (0, 3100), 26),
    ('sfx_bridge_collapse', (0, 3150), -7),
    ('sfx_signpost', (0, 3220), 33),
    ('sfx_large_ship', (0, 3270), -14),
    ('sfx_robotnik_siren', (0, 3340), -21),
    ('sfx_roll', (0, 3410), -44),
    ('sfx_glide_land', (0, 3520), -254),
    ('sfx_missile_explode', (0, 3590), -56),
    ('sfx_ground_slide', (0, 3680), -222),
    ('sfx_air_ding', (0, 3850), -228),
)
_register_cues(_CUES_BEFORE_FOOTSTEP)


@actor.when_received('sfx_footstep', at=(0, 4000))
def on_sfx_footstep():
    with if_(and_(eq(var('mode'), 'play'), not_(eq(var('in_water'), num(1))))):
        set_('s3k_audio_step', var('s3k_audio_step') % 5 + 1)
        with if_(eq(var('s3k_water_running'), num(1))):
            play_sound(61 + var('s3k_audio_step'))
        with else_():
            play_sound(51 + 5 * gt(var('obj_standing'), 0) + var('s3k_audio_step'))


# ordered (message, position, slot) cue hats emitted after on_sfx_footstep
_CUES_AFTER_FOOTSTEP = (
    ('sfx_fan_latch', (0, 4220), -80),
    ('sfx_fan_large', (0, 4310), -37),
    ('sfx_fan_small', (0, 4380), -102),
    ('sfx_rumble_2', (0, 4450), -205),
    ('sfx_crash', (0, 4560), -210),
    ('sfx_fan_big', (0, 4690), -37),
    ('sfx_geyser', (0, 4760), -116),
    ('sfx_air_bubble', (0, 4850), -90),
    ('sfx_boss_roll', (0, 4940), -48),
    ('sfx_boss_close', (0, 5010), -82),
    ('sfx_boss_rise', (0, 5080), -63),
    ('sfx_boss_zoom', (0, 5150), -94),
    ('sfx_boss_hit_floor', (0, 5220), -107),
    ('sfx_big_rumble', (0, 5290), -132),
    ('sfx_pulley_grab', (0, 5380), -120),
    ('sfx_small_bumpers', (0, 5450), -71),
    ('sfx_level_projectile', (0, 5540), -75),
    ('sfx_spike_balls', (0, 5630), -138),
    ('sfx_chain_tick', (0, 5700), -145),
    ('sfx_flying', (0, 5770), -128),
    ('sfx_lightning', (0, 5860), -175),
    ('sfx_cannon_turn', (0, 5930), -192),
    ('sfx_wave_hover', (0, 6000), -188),
    ('sfx_bumper', (0, 6070), -171),
    ('sfx_balloon', (0, 6140), -157),
    ('sfx_balloon_platform', (0, 6210), -179),
    ('sfx_trap_door', (0, 6280), -153),
    ('sfx_hoverpad', (0, 6350), -165),
    ('sfx_tunnel_booster', (0, 6440), -183),
    ('sfx_transporter', (0, 6530), -161),
    ('sfx_cnz_tails_jump', (0, 6600), -141),
    ('sfx_floor_thump', (0, 6670), -200),
    ('sfx_gravity_machine', (0, 6760), -196),
    ('sfx_break', (0, 6830), -31),
    ('sfx_frost_puff', (0, 6920), -58),
    ('sfx_mecha_land', (0, 6990), -110),
    ('sfx_ice_spikes', (0, 7080), -97),
    ('sfx_slide_skid_quiet', (0, 7150), -148),
    ('sfx_boss_rotate', (0, 7220), -123),
    ('sfx_sand_splash', (0, 7290), -8),
    ('sfx_alarm', (0, 7360), -241),
    ('sfx_laser', (0, 7430), -248),
    ('sfx_lbz_elevator_break', (0, 7500), -84),
    ('sfx_lbz_tube_spin', (0, 7570), -39),
    ('sfx_tube_launcher', (0, 7640), -255),
    ('sfx_energy_zap', (0, 7710), -15),
    ('sfx_boss_activate', (0, 7780), -262),
    ('sfx_lbz_rising', (0, 7850), -22),
    ('sfx_lbz_thump', (0, 7920), -65),
    ('sfx_egg_rise_loud', (0, 7990), -1),
    ('sfx_lbz_laser', (0, 8060), -50),
    ('sfx_lbz_slam', (0, 8130), -104),
)
_register_cues(_CUES_AFTER_FOOTSTEP)


@actor.when_received('media play effect', at=(0, 20))
def on_media_play_effect():
    play_sound(var('media effect key'))


@actor.define(
    'cue %s',
    'slot',
    at=(2400, 1090),
    note=Note(
        'Positive slot plays sound index slot in all zones; non-positive slot plays overlapped 6-zone row (empty '
        'entry is silent).',
        at=(2400, 940),
        size=(260, 96),
        minimized=True,
    ),
)
def cue():
    with if_(eq(var('mode'), 'play')):
        with if_(gt(arg('slot'), 0)):
            play_sound(arg('slot'))
        with elif_(contains('effect zone numbers', var('campaign zone'))):
            play_sound(item('effect sound by cue and zone', var('campaign zone') - arg('slot')))


@actor.when_received('pause switch', at=(2400, 80))
def on_pause_switch():
    play_sound(menu('switch'))
