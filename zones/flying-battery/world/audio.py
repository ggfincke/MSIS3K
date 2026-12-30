# zones/flying-battery/world/audio.py
# route both map recordings and the laser encounter through the shared lock-on music player

from engine.presentation.audio import create_sk_audio


def create_fbz_audio(*, sounds, acts, view):
    return create_sk_audio(zone_id='flying-battery', sounds=sounds, acts=acts, view=view)
