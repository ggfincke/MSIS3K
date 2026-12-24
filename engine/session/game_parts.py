# engine/session/game_parts.py
# join a zone's game descriptor from parts, each a dict of the hooks one job (an arena, a story, an end boss) answers


# js's [blocks].flat(): a list's entries join, anything else is one entry
def flat(items):
    joined = []
    for entry in items:
        if isinstance(entry, (list, tuple)):
            joined.extend(entry)
        else:
            joined.append(entry)
    return joined


class GameParts:
    """A zone's game parts in merge order, and the hooks that join their answers into one descriptor field.

    A joined field takes every part's blocks in that order, as engine/objects/runtime.py join_families joins the object
    families. zone names the zone in an error.
    """

    def __init__(self, parts, zone):
        self.parts, self.zone = parts, zone

    # a part's answer to a field's hook, or [] where the part leaves the hook out or answers nothing (part.field?.() ?? [])
    @staticmethod
    def part_blocks(part, field, *args):
        hook = part.get(field)
        blocks = None if hook is None else hook(*args)
        return [] if blocks is None else blocks

    # every part's answer to a field's hook, in order
    def each(self, field, *args):
        return [self.part_blocks(part, field, *args) for part in self.parts]

    # a field as one c -> blocks hook, a list per part
    def blocks(self, field):
        return lambda c: self.each(field, c)

    # blocks w/ the parts' lists joined one level, for a field whose entries the engine reads one by one
    def flat_blocks(self, field):
        return lambda c: flat(self.each(field, c))

    # a (c, value) -> value hook as each part's in turn on the one before's value, so each part routes only its own case
    def folded(self, field):
        def hook(c, value):
            for part in self.parts:
                if field in part:
                    value = part[field](c, value)
            return value

        return hook

    # the fields at most one part sets, passed on as that part's own; left out where none does, since the engine reads
    # some by their presence
    def owned(self, fields):
        owned = {}
        for part in self.parts:
            for field in fields:
                if field in part:
                    if field in owned:
                        raise ValueError(f'{self.zone} game parts both set {field}')
                    owned[field] = part[field]
        return owned
