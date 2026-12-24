# hydrocity code notes

detail moved out of comments in zones/hydrocity, one section per symbol the code points at.

## _turbo_spiker_motion

`zones/hydrocity/objects/registry.py`

Obj_TurboSpiker waits off screen (state 0), then loc_87BEC heads it toward sonic at $80 (Set_VelocityXTrackSonic) and patrols (state 4, loc_87C48); a y-flipped one hides undrawn (state 3, loc_87CFA) until sonic is within $60 either side, then climbs out for 20 ticks (state 6, loc_87D20 & loc_87D3C) w/ its splash. the patrol turns once its timer runs out, after a 16-tick still pause (state 5, loc_87CAE); sonic within $60 in front makes loc_87C8E turn it to flee at $200, hold 16 ticks (state 1) & fire its shell back at him (loc_87CD6), then run (state 2, loc_87CEC). adaptation: the stage clock drives the frames, and a run turns at no ledge (ObjHitFloor2_DoRoutine)

the shell (ChildObjDat_87EE6, loc_87D4C, mapping frame 3) is a `spiker-shell` row `_init_row` pushes ahead of each spiker, so the body, a later row, draws over the shell's foot as the source's earlier slot does. it has no motion of its own: the spiker's writes its x (4 px behind by facing, Refresh_ChildPositionAdjusted), y, flip & visible every tick, & its active, 0 once the run (state 2) has fired it, so the shot `_spawn_projectile` puts at the same spot replaces it on that tick (the draw skips an inactive row already listed). a spiker reloaded at home puts it back; one destroyed before it fires takes it along (`_badnik_contact`). the shell's $9E touch (Touch_Sizes $1E) is not tested: that box lies inside the body's $1A, the body's slot comes first & Touch_Process stops at its first touch, so the riding shell is never the frame's touch

## _mega_chopper_motion

`zones/hydrocity/objects/registry.py`

Obj_MegaChopper's states: 0 swims after sonic, 1 leaps at the surface, 3 is flung (harmless, enemy 0, gone out of view), and two attached states, since loc_8813A keeps the bitten player in $44: 2 on sonic & 4 on the cpu sidekick. a bite is taken in the contact pass of the player it meets (`_badnik_contact`, `enemyContact` & `enemyContactP2`), only from state 0 or 1, so an attached chopper never changes player.

- state 2 runs here, in sonic's pass (`_chopper_attached` on the live player): it rides him 12 px behind & 4 px up, counts his direction changes (`obj_shakes`) & takes a ring every 60th tick, killing him at none. rolling, a jump press, six shakes, a hit (`hurt_active`), its flashing (`invulnerable_ticks`) or his death fling it first, so no drain tick meets a hurt player (s3air's fn0881fe adds the last two to loc_88062's routine 4 test).
- state 4 runs in the sidekick's contact pass (`_enemy_contact_p2`), inside the swap, where the live player is tails: the same ride & drain on his record, w/ the shared ring count, and `physics_respawn` there is the sidekick's kill (he flies back in). rolling or a hit shakes it off; the cpu pad has no shake count. each tick that pass holds the chopper it stamps the stage tick in the row's `range`.
- here, in sonic's pass, state 4 only shows the bite frames & reads that stamp: a chopper the sidekick's pass did not reach on the tick before (tails in his fly-in or parked, his contacts shut by a carry lock or a giant ring's hold, or the row outside `obj_nearby`, the rows near sonic that pass walks) has no player any more & is flung.

a respawn puts both attached states back to 0 (`_respawn_head`), & homing skips state 3 (`_target_exclusions`).

## FRONT_STILL_FRAMES

`zones/hydrocity/objects/registry.py`

the rows the source draws in front of sonic & the high plane: a priority word under sonic's $100 w/ the art_tile high bit. four of Obj_StillSprite's word_2B968 waterfalls and act 2's tube bends & crossover (0, high; the other waterfall & the bridge post sit at $300 low), and the end boss's platform, whirlpool & charge splash ($80) and ripples (0), all on ArtTile_HCZEndBoss's high bit (s3.asm word_49B80, word_49B88, word_49B94 & word_49B8E)

## _draw_passes

`zones/hydrocity/objects/registry.py`

rear bubbles (pass 1, moving left) precede the boss; front bubbles (pass 2) follow sonic, as do the front rows (obj_front, _front); the freed animals draw in pass 1 & their score in pass 2 (engine/objects/animals.py animal_pass); big shaker's engine & propeller column (UNDER_BODY_KINDS) draw in pass 3 right after pass 1; every other row draws in pass 0. the column (loc_6A51E) & the engine (Obj_HCZMiniboss_Engine) share the body's $280 but run after it (AllocateObjectAfterCurrent), the column made at the load before the engine, so front to back they go body, column, engine; pass 0's obj_slots order (last on top) would put both over the body, while pass 3 walks the same rows in order (engine, then column) under it & over the $300 rear bubbles

## _exit_motion

`zones/hydrocity/bosses/screw_mobile.py`

the exit after the act 2 results (s3.asm loc_48F68 to loc_496E4), hcz_boss2_end 1 from game.py's results end:
- loc_495C6 queues the geyser art & loc_495DC waits for it (taken as one tick), then loc_495FE waits $5F+1 ticks, w/ sfx_Rumble2 on every 8th frame; its Screen_shake_flag shakes nothing, as HCZ2BGE_Normal never calls ShakeScreen_Setup
- loc_4961C: the geyser (Map_HCZWaterWall frame 1) at sonic's x & Camera_Y_pos + $130 w/ sfx_Geyser & sub_49AF4's debris $80 above it, then (loc_49674, the same tick on) it rises 6 px a tick until its y less $60 passes sonic's, who takes object_control $81 & anim $1A (the hurt pose; step 3)
- loc_496B8: both rise 6 px a tick for $5F+1 ticks, then StartNewLevel($200), marble garden act 1
- loc_2E9AA: a piece turns its frame every 3 ticks under $38 gravity until it passes Water_level, where it stops its y speed & quarters its x (asr twice) and sinks (loc_2EA38) under 8, turning every $A ticks, until it leaves the screen

adaptation: AnPal_HCZ1 (the act 1 waterfall cycle the geyser runs on act 2's palette) and the splash a piece leaves at the water line (ArtTile_HCZGeyser + $30, art act 2 never loads) are left out, as is tails' geyser. the carry runs ahead of the spawn & the spawn ahead of the rise, so a step entered this tick starts next tick, but the spawn's tick already rises as loc_4961C falls through into loc_49674

## WATER

`zones/hydrocity/game.py`

the water lines' levels as engine/world/water.py rules (manifest.json water, its hook names swapped for the hooks in the manifest's key order), native y-down depths:
- act 1's snaps to a level once the camera's left edge passes its fromLeft (word_6E8C; the later level wins, and the second one also starts the drawn line) & to the last level under the boss lock, whose camera centre is holdCentre
- act 2's never leaves top..bottom: it sits at top through the act switch, eases to its first level (word_6EBA) and lowers to its last once the camera's left edge passes that one's fromLeft, its target held from the miniboss's defeat (loc_6A22A) until the current takes sonic (loc_6A7C4)
