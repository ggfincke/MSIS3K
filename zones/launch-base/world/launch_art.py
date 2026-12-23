# zones/launch-base/world/launch_art.py
# stamp the launch frames on each player's normal layer and the splashes at their release positions

from engine.core.blocks import V, floor, join, receive, when
from engine.player.characters import P1, P2, by_char, characters_live
from engine.core.fence import stamper
from engine.world.terrain import active, sprite
from zones.launch_base.events.launch_intro import DUST_TICKS, GROUND, POSE_TICKS

NAME = 'Launch from the ground'


def _pose(rec):
    return V.lbz_intro_partner_pose if rec.prefix else V.lbz_intro_pose


def body_replaced(rec):
    # both players start on blank frame zero; the launch animation runs through the release
    return (V.lbz_intro > 0) | (_pose(rec) > 0)


def _body(c, rec):
    timer = _pose(rec)
    place = stamper(c['view'])
    x, y = rec.player_x - V.camera_x, rec.player_y - V.camera_y

    def actor(name, frame):
        prefix = join('lbz-launch-' + name + '-', frame)
        return [when(rec.facing < 0, place(x, y, join(prefix, '-left')), else_=place(x, y, join(prefix, '-right')))]

    tails_frame = 0x8B + floor((POSE_TICKS - timer - timer.eq(1)) / 4) % 2
    if rec.prefix:
        draw = actor('tails', tails_frame)
    elif characters_live(c['view']):
        draw = [by_char(actor('sonic', 0x8E), actor('tails', tails_frame), actor('knuckles', 0x8E))]
    else:
        draw = actor('sonic', 0x8E)
    visible = active() & (timer > 0) & rec.s3k_dead.eq(0) & rec.s3k_ring_hold.eq(0)
    blink = (rec.invulnerable_ticks > 0) & (rec.invulnerable_ticks % 8 < 4) & ~rec.hurt_active
    return [when(visible & ~blink, draw)]


def _dust(c):
    place = stamper(c['view'])
    frame = 0x16 + floor((DUST_TICKS - V.lbz_intro_dust - V.lbz_intro_dust.eq(1)) / 6)
    y = -GROUND - V.camera_y

    def splash(x):
        return place(x - V.camera_x, y, join('lbz-launch-dust-', frame))

    first = splash(V.lbz_intro_dust_x)
    if characters_live(c['view']):
        first = [first, when(V.s3k_sidekick > 0, splash(V.lbz_intro_dust_p2_x))]
    return [when(active() & (V.lbz_intro_dust > 0), first)]


def story(c):
    scripts = [receive('lbz_launch_lead', 'sonic_render', _body(c, P1)),
               receive('lbz_launch_splashes', 'dust_render', _dust(c))]
    if characters_live(c['view']):
        scripts.append(receive('lbz_launch_partner', 'sidekick_render', _body(c, P2)))
    media = {'targetName': NAME, 'entries': c['polish']['launchIntro'], 'bitmapResolution': 2}
    return {'story': [sprite('lbz_launch_art', NAME, [], scripts, [], {'size': 200})], 'media': [media]}
