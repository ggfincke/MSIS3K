# scratch_edition/sk/__init__.py
# stock scratch lock-on map order and hard storage limits

from engine.core.maps import ZONES as CAMPAIGN_ZONES

CAMPAIGN = 'sk'
ZONE = 'mushroom-hill'
ZONES = tuple(zone['id'] for zone in CAMPAIGN_ZONES if zone['issuer'] >= 6)
ACTS = tuple(f"{zone['id']}/{entry['act']}" for zone in CAMPAIGN_ZONES if zone['id'] in ZONES
             for entry in zone['maps'])
PROTOTYPE_ACTS = (*ACTS[:4], 'sky-sanctuary/2')
SIMULATION_NAME = 'Campaign Simulation'

SAVE_LIMIT = 5_000_000
ASSET_LIMIT = 10_000_000
LIST_LIMIT = 200_000
COMPILER_LIST_LIMIT = 150_000
MAX_RECORD_BYTES = 199_999
