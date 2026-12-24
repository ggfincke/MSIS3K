# engine/core/view.py
# share each build profile's view, clock and camera policy across authoring and playback

# the simulation always ticks at 60 hz; a 30 fps runtime runs two ticks per rendered frame
# * an interpolated profile steps once per display refresh (turbowarp's framerate 0), runs 0 to maxFrameTicks ticks
# from its own clock and draws blended between the last two ticks; its per-tick render constants stay at one tick
# * every width is even & every fixed frame rate divides 60, so the js divisions are exact ints here
def _profile(*, name, runtime, width, frame_rate, fencing, interpolated=False):
    ticks_per_frame = 1 if interpolated else 60 // frame_rate
    settings = {'width': width, 'height': 360, 'framerate': frame_rate, 'runtimeOptions': {'fencing': fencing}}
    # turbowarp's hq setting draws the pen layer, where the world is stamped, at the canvas resolution live sprites draw at
    if runtime == 'turbowarp':
        settings['hq'] = True
    return {
        'name': name,
        'width': width,
        'height': 360,
        'halfWidth': width // 2,
        'hudHeight': 32,
        'tickRate': 60,
        'frameRate': frame_rate,
        'ticksPerFrame': ticks_per_frame,
        'interpolated': interpolated,
        'maxFrameTicks': 4 if interpolated else 60 // frame_rate,
        # vanilla scratch keeps every sprite partly on stage, so world sprites move through an oversized costume
        'fencing': fencing,
        # only turbowarp loads the gamepad extension; scratch reads the keyboard alone
        'gamepad': runtime == 'turbowarp',
        'cameraLeadFrames': 16,
        'cameraLeadMax': 112,
        'cameraLeadEase': 0.1,
        # the most the drawn camera's x lead or fall lead moves in a tick (engine/game.py camera_tick)
        'cameraLeadStep': 2,
        # the most the drawn camera's offset from sonic moves in a tick, so a released lock pans back
        'cameraShownStep': 8,
        'cameraDeadZone': 48,
        'cameraFallLeadMax': 64,
        'cameraGroundOffset': 55,
        'runtimeTarget': {'schemaVersion': 1, 'runtime': runtime, 'scheduler': 'deterministic', 'tickRate': 60 if interpolated else frame_rate},
        'settings': settings,
    }


# the profiles by the names manifests use; treat them as read-only (the js freezes them)
PROFILES = {
    'turbowarp': _profile(name='turbowarp', runtime='turbowarp', width=640, frame_rate=60, fencing=False),
    'turbowarpHfr': _profile(name='turbowarp-hfr', runtime='turbowarp', width=640, frame_rate=0, fencing=False, interpolated=True),
    # the display-rate build at 4:3: the scratch profile's 480-wide view w/ turbowarp's unfenced sprites
    'turbowarpHfr43': _profile(name='turbowarp-hfr-4x3', runtime='turbowarp', width=480, frame_rate=0, fencing=False, interpolated=True),
    # the display-rate build at 21:9: 840 px wide, possible since the stamp renderer removed the clone ceiling
    'turbowarpHfr219': _profile(name='turbowarp-hfr-21x9', runtime='turbowarp', width=840, frame_rate=0, fencing=False, interpolated=True),
    'scratch': _profile(name='scratch', runtime='scratch-official', width=480, frame_rate=30, fencing=True),
}

# play, observe & certify drive the turbowarp build
VIEW = PROFILES['turbowarp']
PROJECT_SETTINGS = VIEW['settings']
# turbowarp reads an archive's settings from the stage comment line that ends in this marker
SETTINGS_MARKER = ' // _twconfig_'
