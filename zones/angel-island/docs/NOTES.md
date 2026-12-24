# angel island code notes

detail moved out of comments in zones/angel-island, one section per symbol the code points at.

## ADVANCE_SONIC

`zones/angel-island/intake/intake_objects.py`

Obj_AIZPlaneIntro's sonic in advance art: Map_Sonic $BA (standing on the plane) as the advance 3 standing idle, the ball's $96-$9A as advance 3's four closed-body spin phases (the spin dash's), and Map_SuperSonic $21/$22 as the genuine advance 3 super flight frames A1 & A2. sub_679B8's line 1 colours 2-4 (PalCycle_SuperSonic rows 6-8, pale, mid & deep) go on the advance super body ramp (highlight, main, shade), the same rule the knockout's revert puts on the blue body (intake/prepare-polish-assets.py). frames: 0 stand, 1-4 ball, 5 + 2 * row + pose (pose 0 A1, 1 A2). each pose's origin is the source mapping's: $BA's feet 20 px below it, $96 centred on it, $21's box centred 3 px left of & 1 px above it

## PLANE_TAILS

`zones/angel-island/intake/intake_objects.py`

the plane's tails in advance 3 art: Map - Intro Plane.asm frame 0 bakes the genesis tails into the body's pieces, so his box (all tails pixels above the cockpit rim) is cleared and the advance 3 seated tails, mirrored to face the plane's way, is copied in pixel for pixel: only its head & shoulders and only into pixels the cleared body leaves empty, so the rim, windshield & strut stay in front. both sheets are 1x art. the boxes are PLANE_TAILS, a private input. frame 0's palette is Intro.bin w/ the advance colours from entry 16 on

## ADVANCE_KNUCKLES

`zones/angel-island/intake/intake_objects.py`

CutsceneKnux_AIZ1 (the opening) & CutsceneKnux_AIZ2 (act 2's bridge) in advance 3 art, in place of the native Map_CutsceneKnux art: each native frame number keeps its role w/ an advance 3 crop, so the scripts' bytes stay the source's. the sheet faces left; the native spin, run & walk face right, so those mirror, & the stand & laugh face left as the native ones do. S3K's closed ball & its open spin frames alternate every 2 ticks, which the advance 3 spin pair keeps as its two phases. the laugh has no advance 3 equivalent: the cutscene talk bank's fist-in-palm & open-mouth head-back poses stand in. frame 1 (the run's read into byte_666AF, never shown in the original) is a run stride. pivots: the ball its cell's centre, the run & walk x the cell's middle, the stand & laugh x the middle of the feet (the lowest 3 rows, so the pose holds still), and every ground pose its bottom row y_radius ($13) below y, where ObjCheckFloorDist lands it

## JUNGLE_COLUMN

`zones/angel-island/intake/intake_world.py`

wide-view adaptation: S3K's 320 px screen never shows act 1's foreground left of the main jungle (map column 38, x $1300) once the camera reaches $1308, nor the opening's beach strip (map rows 7 & 8, $380-$47F) past the native screen's lines, so the wider view's margins there continue the map's own art:
- jungle (normal, intro-main-palette): columns left of $1300 repeat the next four (JUNGLE_PERIOD, the jungle's own four-column period), so the forced checkpoint's & the ambush's left margin shows the jungle w/ seams the map already has (repeating column 38 alone would add its waterfall)
- strip (intro, intro-after-1000): the strip's columns continue row 7's first 16 lines above it & row 8's last 16 below it where they are solid (continued_chunks), as the intro background continues its own (intro_continued_y), through continued chunks numbered from 256

## PIECE_STATE

`zones/angel-island/objects/common.py`

the aiz-piece pool's states (objects/registry.py POOL_LAYOUT) & the half box each leaves the screen by: traversal a's collapse & cork fragments (the larger of their arts), traversal b's rock debris & delayed explosions, and the cork floor's own slot as its piece 0 (cork-parent: BreakObjectToPieces sets its priority before the copy, so it alone keeps it while the new pieces get 0); then the fire breath's (zones/angel-island/bosses/fire_breath.py): the encounter's background craft, its arms' bombs on the way up & down, their launch flashes & a landed bomb's explosions, the fight's flames, their explosions & the ground flame, and its debris. the boss pieces w/o a box move & end in bosses/fire_breath.py's own piece pass; then the bombership's bomb explosions (events/act2_ship.py), which animate in place, & the end boss's (bosses/act2_boss.py): its flames, fireballs, their trails, the splashes, the defeat's debris & its flying arms (front & back)

## act2_boss.family

`zones/angel-island/bosses/act2_boss.py`

the end boss family (objects/registry.py FAMILIES): placement 746's body (kind aiz-end-boss) & its tail rows, run once a tick in objects_motion's afterWindow (the body, then its children in the source's slot order) & its touch in afterContacts:
- the body waits for Camera_X_pos $4880 (aiz_boss_lock), inits & then cycles: the emerge flicker, the rise, the swing, the attack (the first cycle's burn inside it), routine 8, the dive & the move to a Random_Number spot, each for its wait in T, a private table; the first move slides the arena (the game's).
- the arms reach & the nozzles aim on the attack bit, each nozzle's flame flickers 40 ticks & drops a fireball that rolls on the floor for 160 ticks w/ a trail every 4th frame; flames, fireballs, trails, splashes & debris are aiz-piece states.
- its art priority bit hides it behind the waterfall's high tiles while low (the dive & move), & its children follow it.
- 8 hits, each w/ sub_69BE2's 32 ticks of word_69C78's flash on line 2 (NATIVE_PALETTE's boss-flash, every end boss pose); the defeat (loc_69C36) stops the clock, sends the arms off, then the ship up & the debris out w/ the drawbridge, & last the capsule's flag (DEFEAT, a private table).
- a death restarts the level, so act 2's respawn (respawnTail) runs the family's reset, homes the body & zeroes obj_boss_hp; traversal_b's respawnTail clears the burn, lower & drop flags & reloads the fire bridge & drawbridge rows, & act2_ship's & act2_events' run their resets. the game's cameraReset already zeroed its half (A2E_INTERFACE), which alone left the body cycling w/ no lock.

## act2_ship.family

`zones/angel-island/events/act2_ship.py`

the bombership family (objects/registry.py FAMILIES): Obj_AIZBattleship's children & successors on the ship's clock (aiz_ship_t), run once a tick in objects_motion's afterWindow, before the pool's motion.
- ship space (Translate_Camera2ObjPosition): the propellers & the hanging bombs sit at their ship-space places less _unkEE98 & _unkEE9C from the native screen's top left, on the centre transform (the ship band & its anchor keep the native screen's place around the view's centre), so they move w/ the band; a dropped bomb keeps its ship-space x & falls in the world until the floor probe meets it 8 px deep.
- a landing starts the timed shake (s3k_shake_timed 16), sfx_MissileExplode & AIZBombExplodeDat's 8 pieces in the aiz-piece pool, whose anim 0 hurts ($8B) on its frames 1-3 & anim 1 never.
- Obj_AIZ2BossSmall & the background trees are screen rows: the small boss's pass takes the view's scale around its centre (the fire breath craft's precedent), the trees the centre transform w/ their spawns brought forward

## badniks.family

`zones/angel-island/objects/badniks.py`

the badniks family of the angel island object descriptor: Bloominator ($8C), Rhinobot ($8D), Monkey Dude ($8E) and Caterkiller Jr. ($8F), read from sonic3k.asm. every body waits off screen (state 0), spends Obj_WaitOffscreen's restore tick (state 1), then inits on the next one, hidden until then. the rows are frozen and tick in source slot order, parent first: a rhinobot is followed by its dust (act 1 only), a monkey dude by its shoulder, three links & hand, and a caterkiller head by its six segments & three puffs. the bloominator's spike ball is projectile state 0 and the coconut state 1, both hurting & reflecting through the engine's state < 2 projectile contact. the monkey dude's sway draws on RANDOM_HOOK

## opening.family

`zones/angel-island/events/opening.py`

the opening family (objects/registry.py FAMILIES): Obj_AIZPlaneIntro from the level's first tick to the release, run on the opening's clock (aiz_opening_t, game.py) once a tick in objects_motion, before sub_67A08's push (game.py playTail's carry), so its triggers read the x before this tick's push, as the source runs the routine first.

- the flight (opening_timeline.py) reads only its own clock until routine $16, so sonic, the plane, its parts and the waves come from build-time tables in view coordinates: the screen-space positions and velocities take the wider view's scale around its centre, w/ native art at its own size. routines $16-$1A step on aiz_sonic_x (Knuckles, the raise & the knockout: TRIGGERS, a private table).
- the knockout (loc_67712) raises aiz_knockout; sonic's sprite still draws that tick (Go_Delete_Sprite) and Player_1 shows from the next in the aizKnockout pose (poses) until the revert ends.
- CutsceneKnux_AIZ1, its rock (loc_61F60, broken into the aiz-piece pool's cork pieces as BreakObjectToPieces does w/ word_2A8B0) and the 7 emeralds (loc_67900) run on MoveSprite & the engine's floor probe, in slot order (Knuckles, then the emeralds); Knuckles' release (loc_61F22, once his 320 px screen box leaves the right edge) raises aiz_release. adaptation: the source deletes Knuckles at the release, mid-screen in the wider view, so he runs on until he leaves it (opening.leave)

## opening.leave

`zones/angel-island/events/opening.py` `_story`

Knuckles' exit after the release (routine 14, the port's own: loc_61F22 deletes him once he is off the source's 320 px screen, which is mid-screen in the wider view):
- it steps once a tick outside the opening's clock gate. the rest of the story steps only when aiz_opening_t changes, & that clock stops when the act track returns after the release (OPENING_END), so a leg still running then froze him on screen in a run frame.
- he runs at the speed loc_61EEC set, & while the drawn camera moves right (sonic released & running) he also takes the camera's step, up to VIEW_STEP a tick (aiz_op_k_cam holds the camera x he last saw). against a still view he clears the right edge 28 ticks after the release; against a following one he clears it in the same time, where his own speed would only match a running sonic & leave him beside the player w/ no floor under his MoveSprite2 run.
- the leg ends once he is half the view plus his width_pixels from its centre on either side, so a view that jumps ahead of him (a step past VIEW_STEP, which he does not take) ends it too.

## act1_story.lock

`zones/angel-island/events/act1_story.py` `encounter`

the encounter's lock (loc_6853A) owns the camera's x bounds from its first tick. the hollow tree's Obj_AIZHollowTree keeps a 60 tick timer after sonic leaves the trunk (traversal_a's hollow-tree machinery motion: the bounds ease 4 px a tick, then snap to $1300 & $4000). the source's run cannot get from the tree to camera $2F10 inside those 60 frames; a boost out of the tree can, & the timer then added 4 a tick to the locked max x & restored it to $4000. so the lock zeroes the tree row's timer (the tree's branch writes nothing w/o one), & a timer still pending once sonic is out of the branch's 800 by 560 reach ends at once w/ the bounds restored (traversal_a's rowEach), where it used to freeze & finish whenever he came back.

## traversal_a.family

`zones/angel-island/objects/traversal_a.py`

the traversal a family of the angel island object descriptor (objects/registry.py joins the families per field).

rows are frozen. childRows follows a ride vine w/ its 4 links, its handle and (subtype bit 7) its broken pulley; a giant vine w/ its subtype & $F links & its handle; a disappearing floor w/ its solid splash. nothing is retained: every kind reloads at home as the source's cleared respawn bit has it, except a broken cork floor (active 0).

row columns beyond the engine's:
- collapsing platform: state 0 idle, 1 latched (timer the 7-tick wait), 2 smashed (timer its solid hold), 3 fallen;
- ride vine: state 0 idle, 1 slide, 2 pulley broke, 3 end spin, 4 settle, 5 sway, 6 gone; vx its angle word, vy its $3A, timer $38, range its travel; link 1's timer & vy are its own $38 & $3A, links 2-4's timers hold the settle's $42, $44 & $2E; every link's vx is its angle; the pulley child's vx/vy/timer its fall & anim clock;
- vine handle: state the grab byte (0, 1, 129 the forced release), timer the vine's $30 (0 hang, 1 spin, 2 settle), origin_x/y its last differing x & y ($42/$44), cooldown the regrab wait;
- disappearing floor: range the period phase $34, timer -1 until its load check, state 0 cycling, 1 loaded late (empty until the period wraps), 2 loaded early (frame 5 until tick 8); its splash's state 1 while live & timer the ticks since it spawned;
- cork floor: vx & vy the pre-physics roll & chain snapshot (subtype != 0) or state 1 & vy the bottom hit & its y speed (subtype 0);
- auto-spin: state 1 vertical, range the half span, timer the side latch (-1 until its load check);
- floating platform: engine/objects/kinds.py zone_kinds['platform']'s.

## KNOCKOUT_RECOIL

`zones/angel-island/intake/prepare-polish-assets.py`

loc_67712's knockout: Player_1 (Map_Sonic, hurt anim $1A) keeps line 1's super gold, which Super_palette_status 2 (SuperHyper_PalCycle_Revert) fades back to blue (PalCycle_SuperSonic rows 5 down to 0, 4 ticks each). the pose is the super sheet's recoil while the gold holds, then the advance 3 hurt tumble (the shared hurt's crops, five ticks a pose) through the revert's rows on its three blues. one entry per tick from the tick before the knockout, whose entry repeats the knockout's: Player_1 first shows the tick after it (his own routine ran before loc_67712) & the pose ends when the revert is done and the engine's hurt holds its last pose, the same curl, to the landing. the crops & ticks are private inputs (KNOCKOUT_RECOIL, KNOCKOUT_TUMBLE & KNOCKOUT_REVERT)

## RENDER_ORDER

`zones/angel-island/game.py`

world/world.py's render events around the engine's: the world prepare & background base before the background, the background water after it, the low terrain's water after it, and the high background & its water before the high terrain w/ its water after (they swap w/ the player group as one band). the native passes hand the frame back: the low sprites behind sonic in the sprite list after the objects, the low sprites ahead of him first in the high band & the high sprites behind him last in it (so both move w/ its swap), and the high sprites ahead of him right after the swap. while he has priority the frame is low front, band, high, player, front; otherwise player, low front, band, high, front (objects/native_draw.py)

## OPENING_STATE

`zones/angel-island/game.py`

the palette clock's lag behind stage_ticks (aiz_pal_shift, INTRO_PAL_SHIFT & NORMAL_PAL_SHIFT): AnPal_AIZ1's intro cycle runs 24 ticks behind it (the level's fade-in delays its first step) & the normal cycle after it 2 behind (the counters carry over), each palette write showing a tick late; one clock serves every bank, so the leaves (line 4, which the world leaves unused through the ambush) run off the source's phase from camera $1000 on

## _resize1

`zones/angel-island/game.py`

AIZ1_Resize runs after the camera's clamp, as Do_ResizeEvents follows DeformBgLayer; each tick runs one routine as Dynamic_resize_routine picks:
- loc_1C46E (routine 0, the opening's): AIZ1_palette_cycle_flag holds the intro's palette cycle (intro) below camera $1000; from it min x follows the camera (intro-after-1000) & from $1308 Pal_AIZ loads & routine 2 follows, whose first run shows the main palette (intro-main-palette), as the load shows a tick later
- loc_1C4D0 (routine 2): min x $1308; at camera $1400 the intro's main art & background switch (_intro_tick) & the forced checkpoint (Saved_timer 0, Last_star_post_hit). s3k saves it again on every pass; here it is taken only once (s3k_star_post_hit), as a respawn re-derives the routine from 2 & a later star post must stand
- word_1C60A (Resize_MaxYFromX, bit 15 on every entry, so Camera_max_Y_pos moves at once): the first entry whose x is at or past the camera
- Normal_palette_line_3+$1E picks the world state from the native camera left, rewritten each frame (normal below $2B00, normal-cave from it, normal-pre-flames from $2D80, where routine 4 moves on w/ min x $2D80); loc_1C5C6 & loc_1C602 then set min x to the camera each frame, so the screen never scrolls back, and from $2E00 the flames' art (AIZ1_8x8_Flames_KosM to tile $500) lands after 7 ticks of Kos time (flames). the hollow tree's release (traversal_a, loc_1F752) writes the min while its timer runs, before this, so the screen may follow sonic back for those ticks, as in s3

## ACT2_STATE

`zones/angel-island/game.py`

AIZ2_Resize for sonic through SonicResize3 (sonic3k.asm AIZ2_Resize, loc_1C660 falling into SonicResize1), then the bombership from routine 8:
- SonicResize1: max y $590 from camera $2E0; on the shown act 2 (Apparent_zone_and_act $0001: after the fight's results, or a direct act 2 start) min x $F50 & on to 6, skipping the fight, else on to 4
- SonicResize2: max y $590, or $2B8 from $ED0; at $F50 min x $F50 & the fight (Obj_AIZMiniboss, bosses/fire_breath.py's, on FIGHT_SPAWN)
- SonicResize3: max y $630 from $1500
- SonicResize4 (routine 8) at $3C00: Queue_Kos of the bombership's blocks & art, PalID_AIZBoss into lines 2-4 (ACT2_STATE's bombership) & Events_fg_5 for the background event; no wait for the Kos queue, which is empty by then
- wide-view adaptation at SonicResize4 (SHIP_ART): the bombership & battleship art states latch from the routine & never go back, & their terrain is packed only from x $3C00 - 640 (intake/intake_world.py state_specs), so the routine also sets min x to that edge plus half the view. the view's left edge then stops on the packed edge, 480 px back from the latch, where a camera further left drew holes. the source sets no left bound there & keeps the level drawn; Sonic 3 A.I.R. loads the art later, at camera $3EC0, which here would need the pre-ship-palette state packed to $3EC0 + 640 (a catalog regeneration, not done)
- SonicResize5 (10): min y $15A from $3F00; SonicResize6 (12): max y $15A from $4000
- SonicResize7 (14): Events_fg_4 from $4160, which starts the ship (the screen event)

act 2's art state outside the fire: AnimateTiles_AIZ2 draws the first tree's tiles below camera $1C0, AnPal_AIZ2 takes AnPal_PalAIZ2_3 & _5 from $3800 (pre-ship-palette), Pal_AIZBoss holds from SonicResize4 (bombership) & Obj_AIZBattleship copies Pal_AIZBattleship in its first run (battleship; the resize runs before the tick's ship step)

## FIRE_START

`zones/angel-island/game.py`

the fire (sonic3k.asm AIZ1_AIZ2_Transition to AIZ2BGE_WaitFire; Lockon S3/Screen Events.asm AIZ1_FireRise & AIZTrans_WavyFlame), on the background event's place after the resize. the ease hands over to the rise, which runs until bg y reaches $190; the act 2 art's Kos time puts the swap 76 ticks later (FIRE_KOS), FireRedraw takes 8 (FIRE_REDRAW), then the re-base & the release follow; the rise & the flame counter stop while sonic is dead. AIZ1_AIZ2_Transition: line 4 colours 1-6 turn to flames (fire-rise), bg y $20.0000 w/ its target $68, & the flames draw from x $1000

## OPENING_TAIL

`zones/angel-island/game.py`

after the player's tick, as Obj_AIZPlaneIntro (slot 2) runs after Player_1 (slot 1):
- sub_67A08: while Events_fg_1 is negative it scrolls by the speed (the intro background's x source), then each tick pushes Player_1's x, which the camera follows
- loc_67712 (the story's aiz_knockout): the push still runs, then Player_1 takes routine 4 (x_vel -$200, y_vel -$400, facing right, no ring loss) w/ Ctrl_1_locked. his own slot already ran hidden this tick, so he first moves & draws in the next: the hold stays through this tick's contacts & render and lets go in the next tick's capture
- loc_61F22 (the story's aiz_release): Ctrl_1_locked clears, Level_started_flag $91 slides the hud in, Timer 0 w/ Update_HUD_timer $80 & Obj_TitleCard, whose elements draw RELEASE_CARD ticks on

## SHIP

`zones/angel-island/game.py`

the ship camera (Obj_AIZBattleshipMain): _unkEE98 falls by a fixed step a tick; while its word is at least the bob's threshold, _unkEE9C is _unkEEA2 plus AIZBattleShip_BobbingMotion's byte at (word >> 2) & $F (world/world.py aiz_ship_bob), then _unkEEA2 plus half of how far the word is under the threshold as the ship rises; once the word falls under its end the battleship turns into the small boss, w/o moving EE9C, & neither moves again. each is the closed form of the ship's tick. the start, step & thresholds are SHIP, a private table

## SHIP_EVENTS

`zones/angel-island/game.py`

AIZ2_ScreenEvent's ship (Events_routine_fg):
- AIZ2SE_Normal on Events_fg_4: Scroll_lock & Special_events_routine 4 (the engine's autoscroll from the next tick); AIZ2SE_ShipRefresh's Draw_PlaneVertBottomUp takes this tick & two more
- its end, the ship's start: _unkEE98's start, _unkEE9C = _unkEEA2 off Camera_Y_pos_copy rounded down to 16, Obj_AIZBattleship (aiz_ship, whose first run is in the next tick's objects), the band (Events_bg+$04 & HInt7) & Water_flag cleared (the engine's waterOff); AIZ2SE_ShipDraw then draws the band
- the battleship's turn into the small boss sets Events_fg_4 again: AIZ2SE_EndRefresh's redraw ends the band two ticks on w/ the loop threshold $46C0

## END

`zones/angel-island/game.py`

the end after the capsule's results (sonic3k.asm loc_694D4 to loc_695A8), its places in END, a private table:
- the results' end (resultsDone): Restore_PlayerControl, Restore_LevelMusic, Ctrl_1_locked & max x growing (Obj_IncLevEndXGradual), & the walk (aiz_end 1; END_INPUT holds right)
- loc_69546 once sonic reaches its stop: Stop_Object; cutscene knuckles comes (the objects', on aiz_end 2) while sonic holds up (END_INPUT)
- Obj_CutsceneButton's press (the objects' aiz_button): Ctrl_1_locked clears & max y grows (Obj_IncLevEndYGradual)
- loc_695A8: sonic's fall past its y (the engine's y 8 px over the source's for the same feet) starts the next level: StartNewLevel, the standalone clear panel w/ hydrocity's code

## FIRE_REQUEST

`zones/angel-island/bosses/fire_breath.py`

the names game.py declares (stageState) & zeroes on a start or respawn: the encounter sets FIRE_REQUEST to 1 at loc_68646 (Events_fg_5), which starts the game's fire (its timer also brings loc_686A2's Restore_LevelMusic, as the swap unloads the encounter), & records T0 (the level frame one before its lock) in ENCOUNTER_T0; the game sets FIGHT_SPAWN to 1 at AIZ2_SonicResize2's $F50, which spawns the fight once. BOSS_FLAG is Boss_flag, which both bodies' inits set (loc_68508, loc_68A46) & the game clears (the swap's AIZ1BGE_Finish, the sign's Obj_EndSignControlDoSign); while it is set AnimateTiles_AIZ1 & _AIZ2 hold the tile animation (game.py aiz_tile_shift)

## INTRO_JUNGLE

`zones/angel-island/world/world.py`

wide-view adaptation (intake/intake_world.py INTRO_JUNGLE, the fixtures' oracle): once the intro's halved x source reaches $610 (camera $C20, where the view's left edge passes the beach strip's last opening), the intro background's rows outside its two layout rows ($380-$47F, only the wider view's) draw its beach & ocean columns 0-14 as its jungle's own repeat, column 19, so the canopy's gaps above & below the jungle show the jungle's trunks, not the beach's sky & sand. its pieces are its 128 px layout columns

## _append_fire_history

`zones/angel-island/world/world.py`

the fire's plane B history: from bg y $190 to WaitFire's re-base nothing redraws plane B, whose 256 px wrap holds act 1's x $1000 rows of chunk 190 (all solid flames repeating every 64 px), and after the re-base Draw_TileRow writes act 2's x $200 rows from y $280 down. one fire table shows both w/o new art: act 1's chunk 190 group every 128 rows above $280, then act 1's chunk 191 group for act 2's own chunk 191 (whose flame tiles at $500 are act 1's flames art, which the swap leaves in vram: act 2's art alone draws it empty; act 2's blocks over those tiles render act 1's pixels exactly) & act 2's groups below it

## NATIVE_PAGE_RUNS

`zones/angel-island/objects/native_draw.py`

a page's slots: a pass opens a run only on a page change, so a page owns at most every other run of a pass. a frame runs each pass once (pass 0 on objects_render resets the slots, pass p on the render the game resumes w/ after pass p - 1's complete) & dispatches only its first NATIVE_RUNS runs (later ones fault), so a page owns at most (NATIVE_RUNS + 4) / 2 dispatched runs. no start or slot hat runs twice a frame: a restarted hat would keep its earlier place in the thread list & wait for the next frame

## ROW_PRIORITY

`zones/angel-island/objects/native_draw.py`

source priority words: Render_Rings writes the layout rings & their sparkle before every Sprite_table_input level, so they sit in front of all objects (-$80 here); the rest are each object's priority(a0) in sonic3k.asm: Obj_Monitor, Obj_Spring & Obj_Spikes, Obj_StarPost, the bouncing ring, Obj_Explosion, ObjDat_BossExplosion1, Obj_EnemyScore, the rock's debris sub_2013A & BreakObjectToPieces' new fragments (0, since it copies only the high byte of the smashed object's word). ROW_PRIORITY & LIBRARY_PRIORITY are private tables

## _pass_replay

`zones/angel-island/objects/native_draw.py`

the pass replay: every (priority word, priority bit) a row or pool state can draw (a pool state w/ either bit, as an effect slot inherits its spawner's), alone & in pairs w/ either slot first, w/o sonic or w/ him low or high, & w/ or w/o a high plane pixel, painted as the frame paints them (pass 0, then the player group & the band of pass 1, the high planes & pass 2 swapped by his priority, then pass 3, by the runtime's bucket arithmetic & PASS_BUCKETS) must show the pixel the VDP shows: the first sprite in the list wins, and a low winner sits under a high plane pixel. one case differs & is counted, never thrown: a low sprite ahead of a high one in the list (sonic included) masks it, as the VDP drops the high sprite's pixel w/ the low winner's; the painter cannot, since low sprite > high sprite > high plane > low sprite is a cycle

## native_stamp

`zones/angel-island/objects/native_draw.py`

the OBJECT stamp field (engine/objects/runtime.py ObjectStamp): stamp(c) -> {declarations, begin, row, end, metadata}. policy is the merged family draw policy (objects/native_draw.py NativeDrawPolicy, _merge_policy).

row (pass 0's walk only, see native_passes) buckets each live row by its source priority word & bit; each pass's end walks its own buckets back to front (within one, later slots first, so the first Draw_Sprite caller sits on top as on the VDP), resolves each row's components into the queue & hands the pass's first page run the baton. build-time checks (replay, pass replay, coverage, pages, giant rings) throw on any mismatch

## EFFECT_PRIORITY

`zones/angel-island/objects/native_draw.py`

Obj_Explosion & a bouncing ring's sparkle take over the object's own slot, art_tile & all (Obj_Explosion keeps its bit w/ andi #high_priority; loc_1A7C2 keeps the bouncing ring's), so the engine's effect slot inherits the spawning row's bit for effect types 3 & 4 (zone.spawnEffectHead, obj_i the spawner) & clears it for every other effect and shot (zone.spawnProjectile); a caterkiller jr's explosion & a bouncing ring's sparkle draw high. loc_1A7C2 also moves a bouncing ring's sparkle to priority $80, so a sparkle spawned by a scattered-ring row overrides its state's word; every other spawn clears the override (-1). a layout ring's sparkle is its own row's (engine/objects/runtime.py _ring_sparkle), at the -$80 & low bit Render_Rings keeps it at, in front of every level

## act2_events.CAPSULE

`zones/angel-island/events/act2_events.py`

the interface: the end boss raises aiz_boss_capsule (_unkFAA8) at the end of its defeat, which spawns the capsule; the game's resultsDone raises aiz_results_done (the results' clr _unkFAA8, which this family applies) & aiz_end (2 once sonic stops: knuckles' spawn); the button writes aiz_button & traversal_b's aiz_drawbridge_drop (_unkFAA9)

## act2_events.family

`zones/angel-island/events/act2_events.py`

the act 2 ending family (objects/registry.py FAMILIES, after the end boss, so the capsule spawns in _unkFAA8's own tick):
- Obj_EggCapsule's flying form (render_flags bit 1, AIZ's routine $A of byte_866A2): flying (routine 8), its button pressed from below opens it (sub_865DE: pieces, animals, explosions), routine $A's 65 ticks then the results once sonic stands (s3k_act_clear; the engine's Set_PlayerEndingPose), & routine $C's swing for the rest of the act
- the 9 animals home on sonic until the results end, then fly left
- CutsceneKnux_AIZ2 on the opening's native knuckles row (events/opening.py) w/ its wall, & Obj_CutsceneButton (placement 749), which knuckles' hop presses: aiz_button & the drawbridge's drop

## character_modes

`zones/angel-island/game.py`, `zones/angel-island/events/act2_events.py`

the zone's share of the playable characters (turbowarp builds only, through engine/player/characters.py characters_live; README.md "Character modes" has the table). From the ROM:
- SpawnLevelMainSprites spawns Obj_AIZPlaneIntro only while Player_mode < 2 (Sonic & Tails, Sonic alone), and loc_1BE5E moves only those modes to the intro's start; Tails alone & Knuckles start at their start locations (both AIZ1's are the forced checkpoint's place) w/ Last_star_post_hit 0 & AIZ1_Resize from routine 0. The port starts them as the aiz_opening_skip preset does (s3k_star_post_hit 1, routine 2, min x $1308, the card), which differs only in that the min x is $1308 from the first frame rather than ratcheting up from the camera's $1300
- Sonic & Tails: Tails_CPU_Control's loc_13A10 in AIZ1 w/o Tails_CPU_star_post_flag runs sub_13ECA (Tails off the map under object_control $81 / $83) & routine $A (locret_13FC0, idle), so the plane's drawn Tails is the only one; AIZ1_Resize's loc_1C4C4 sets Tails_CPU_routine 2 (Tails_Catch_Up_Flying) at camera $1308 in every mode. Here: s3k_sidekick 5 at the opening's start, 2 at the $1308 step; a start or respawn past the forced checkpoint (Tails_Init re-runs, Tails_CPU_star_post_flag -> loc_13AF4, routine 6) sets any sidekick to 1. Value 5 only names the park: hiding & idling the parked tails is the sidekick's own (engine/player/sidekick.py), as is shifting his record w/ the act swap (loc_4FD62 moves Player_2 by the same offset)
- loc_69546 spawns Obj_CutsceneKnuckles subtype 4 (CutsceneKnux_AIZ2) only when Player_1's character_id isn't 2; the ROM's Knuckles branch (loc_6957A / loc_695CE: hold C, then at the apex object_control $83, frame $CB & MoveSprite_NormGravity through his own arena's floor) belongs to his own boss arena, so a Knuckles on Sonic's route presses Obj_CutsceneButton's flag on the stop's tick instead (aiz_button, aiz_drawbridge_drop & the button's frame 1) & falls through the dropped drawbridge into StartNewLevel as Sonic does, w/o the cutscene's music
- left as Sonic's for Knuckles (his own routes, deferred): Adjust_AIZ1Chunks2 & Adjust_AIZ2Layout's layouts, word_4FAE4's palette, Knux_Start_Locations' AIZ2, AIZ2_KnuxResize1-End, DynamicWaterHeight_AIZ2's Knuckles water, AIZBossKnuxDat & the bosses' character_id timings (loc_68A6E, loc_68ADE, loc_693A2, loc_697D8)
