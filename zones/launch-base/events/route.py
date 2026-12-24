# zones/launch-base/events/route.py
# adjust launch base's decoded placements before the object rows read them

# the scaffold places every decoded object as is; a wave unit that needs a route repair returns its edited rows here
def route_placements(placements, act):
    return placements
