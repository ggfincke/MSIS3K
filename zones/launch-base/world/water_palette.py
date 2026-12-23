# zones/launch-base/world/water_palette.py
# map a palette index to its three-colour horizontal interrupt transfer

from engine.core.tables import read_table

ATLAS_HEIGHT = 64

PALETTE_OFFSETS = read_table('zones/launch-base/assets/tables/world-water_palette.json', 'PALETTE_OFFSETS', tuple, 20)
# the four transparent/background entries change only on a full-screen palette load
RANK = [21] * 64
for rank, offset in enumerate(PALETTE_OFFSETS, 1):
    RANK[offset // 2:offset // 2 + 3] = [rank] * 3
