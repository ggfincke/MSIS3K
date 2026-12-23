# engine/core/campaign.py
# share the campaign merge contract without importing sprites or gameplay tables

from engine.presentation.menus import OPTION_ROWS

# the multi-zone project's own messages, sent & received across zones (every zone's other messages are keyed to it):
# a zone entry, the clear that hides every sprite & drops its clones before the entered zone starts, & the zone pick's draw
MULTI_MESSAGES = ['s3k_zone_enter', 's3k_zone_clear', 's3k_zone_select_render']
# & its own scalars, w/ their initial values: the live zone, the picked zone (the act select's, or an accepted code's) &
# act, whether the pick drew last frame, whether the entry carries the run (an act 2 clear or a code) or starts a new
# game, & whether the stage started w/ a zone entry, whose title card (Obj_TitleCard at Level's start) it then shows
MULTI_SCALARS = {'s3k_zone_index': 1, 's3k_zone_pick': 1, 's3k_zone_act': 1, 's3k_zone_shown': 0, 's3k_zone_carry': 0,
                 's3k_zone_card': 0}
# & what the live zone sends itself to start its clock at the flag & at a zone entry, keyed per zone by the merge
# * turbowarp compiles all a script can reach when it starts, so both hats only check who is live & send these on
ZONE_STARTS = ['s3k_clock_start', 's3k_zone_start']
# the web player sets these on the display-rate build. opening the archive directly keeps the native menus & defaults
HFR_OPTIONS = {'hfr_web_menu': 0, 'hfr_lead_frames': 16, 'hfr_fall_frames': 6, 'hfr_hud': 1, 'hfr_boost_trails': 1,
               'hfr_allow_boost': 1}
# what a zone entry keeps (tools/build/multi_zone.py zone_procedures' s3k_zone_reset leaves these alone): the run, as Level
# keeps Life_count, Score, Next_extra_life_score & the emeralds through StartNewLevel's restart, & the session's options
ZONE_CARRIED = ['lives', 'score', 's3k_next_life', 's3k_emeralds', 's3k_emerald_count', *OPTION_ROWS, 'opt_music_last',
                's3k_character', *HFR_OPTIONS]
# the sprites a later zone of the multi-zone project numbers by the costumes the earlier zones hold (multi.held)
HELD_COSTUME_TARGETS = ['sonic', 'characters']
