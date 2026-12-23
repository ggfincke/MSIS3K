# zones/angel-island/objects/native_oneup.py
# player 1's 1-up face in the native draw: the tails & knuckles twins of the 1-up poses' art & the swap to them

from engine.core.blocks import V, index_of, item, list_, scalar, set_, when
from engine.player.characters import CHAR, characters_live
from zones.angel_island.manifest import manifest

# the swap's lists & slot scalar take the characters' s3k_char prefix, which the gate's characters pattern leaves out
PREFIX = 's3k_char_oneup'
CHARACTERS = ['tails', 'knuckles']
OBJECTS_PAGE = 'S3K objects'


def _id(name):
    return PREFIX + '_' + name


# the catalog's twins (tools/media/prepare-oneup-assets.py aiz_twins) w/ their page & costumes: they follow the last objects
# page's own images (after the blank), a characters build only; None w/o them
def oneup_twins(*, catalog, library, view, ceiling):
    oneup = (catalog.get('polish') or {}).get('oneUp') or {}
    twins = (oneup.get('twins') or {}).get(manifest['id'])
    if not characters_live(view) or not twins:
        return None
    page = [page for page in library['pages'] if page['target'] == OBJECTS_PAGE][-1]
    slots = [*twins['images'], *twins['patches']]
    names = list(dict.fromkeys(slot[name]['name'] for slot in slots for name in CHARACTERS if slot[name]))
    if len(page['images']) + len(names) + library['reservationsPerPage'] > ceiling:
        raise ValueError('AIZ 1-up twins overflow ' + page['name'])
    images = {image['name']: image for image in oneup['images']}
    return {'page': page['id'], 'entries': [images[name] for name in names],
            'costume': {name: len(page['images']) + 2 + i for i, name in enumerate(names)}, **twins}


class OneupSwap:
    """The 1-up swap's lists over one build's native tables (native_draw.py _Tables) & the blocks that read them.

    A slot is a 1-up pose's dry base or full-screen wet image, found by its component, or one cut's patch, found by its
    place in the patch list (one sonic patch serves cuts whose twins differ). Per character & slot, code is the twin's
    component number past the tables' own (0 where it draws nothing), and its page, costume & source offset follow.
    """

    def __init__(self, twins, tables, library):
        pages = {page['id']: page['images'] for page in library['pages']}
        self.base = len(tables.components) - 1
        by_image = {slot['image']: slot for slot in twins['images']}
        comps = [(k, by_image.get(pages[record[0]][record[1] - 2])) for k, record in enumerate(tables.components) if k]
        comps = [(k, slot) for k, slot in comps if slot is not None]
        patches = {}
        for slot in twins['patches']:
            pose_id = tables.pose_ids.get(slot['pose'])
            if pose_id is None:
                continue
            water = tables.waters[tables.water_id(tables.pose_list[pose_id], 'normal')]
            if patches.setdefault(water['patchStart'] + slot['patch'] + 1, slot) is not slot:
                raise ValueError('AIZ 1-up patch ' + slot['pose'] + ' ' + str(slot['patch']) + ' shares its place')
        slots = [slot for _, slot in comps] + list(patches.values())
        self.count, self.first_patch = len(slots), len(comps)
        twin_of = [slot[name] for name in CHARACTERS for slot in slots]
        self.lists = {
            'comp': [k for k, _ in comps], 'patch': list(patches),
            'code': [0 if twin is None else self.base + t for t, twin in enumerate(twin_of, 1)],
            'page': [twins['page'] if twin else 0 for twin in twin_of],
            'costume': [twins['costume'][twin['name']] if twin else 0 for twin in twin_of],
            'dx': [twin['offset']['x'] if twin else 0 for twin in twin_of],
            'dy': [twin['offset']['y'] if twin else 0 for twin in twin_of],
        }

    def declarations(self):
        return [*[list_(_id(name), values) for name, values in self.lists.items()], scalar(_id('slot'))]

    # while player 1 is tails or knuckles, a keyed slot's component (the comp scalar) becomes his twin's
    def _swap(self, keys, key, first, comp):
        slot = V[_id('slot')]
        return when(V.s3k_char > 0, [slot.set(index_of(_id(keys), key)), when(slot > 0, [
            set_(comp, item(_id('code'), (V.s3k_char - CHAR['tails']) * self.count + first + slot)),
        ])])

    def base_swap(self, comp):
        return self._swap('comp', V[comp], 0, comp) if self.lists['comp'] else []

    def patch_swap(self, at, comp):
        return self._swap('patch', at, self.first_patch, comp) if self.lists['patch'] else []

    # a component record's field into dest: a twin (past the tables' own) reads the swap's lists, unflipped
    def field(self, dest, field, normal, comp):
        value = 1 if field == 'dir' else item(_id(field), V[comp] - self.base)
        return when(V[comp] > self.base, [set_(dest, value)], else_=[normal])
