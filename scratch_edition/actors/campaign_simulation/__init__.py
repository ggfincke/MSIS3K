# scratch_edition/actors/campaign_simulation/__init__.py
# the campaign simulation sprite; importing each family module registers its scripts on the actor

from scratch_edition.actors.campaign_simulation.declarations import actor
from scratch_edition.actors.campaign_simulation import (  # noqa: F401
    events, campaign, stored_code, level_data, angel_island, hydrocity, marble_garden, carnival_night, icecap,
    launch_base, drowning, camera, player, objects,
)

__all__ = ['actor']
