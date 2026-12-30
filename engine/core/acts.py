# engine/core/acts.py
# pick act-branched blocks for the acts one build holds

from engine.core.blocks import V, when
from engine.core.js_compat import js_truthy, node_path_join


# an act's names from its number: key, its key in the per-act maps & its directory under a zone's decoded root (act_dir);
# layout, its layout list; art, the prefix of its object art names (act 2's intake draws under h2-); suffix, what its
# zone prefix & sprite names add (none for act 1); menuShot, its menu picture under the zone folder
def act_names(act):
    key = f'act{act}'
    return {
        'key': key,
        'layout': key + '_layout',
        'art': '' if act == 1 else f'h{act}-',
        'suffix': '' if act == 1 else str(act),
        'menuShot': 'assets/menu/' + key + '.png',
    }


# an act's decoded directory under a zone's decoded root (its manifest's decoded): it holds the act's layout, chunks,
# level.json, the collision index it names & the placements, and act 1's the tables every act shares
def act_dir(decoded, act):
    return node_path_join(decoded, act_names(act)['key'])


# a build holding both acts tests s3k_act (or the variable variable_id names) at run time; a single-act build keeps only
# the blocks of the act it holds
def for_act(acts, act, yes, no=None, variable_id='s3k_act'):
    if len(acts) > 1:
        return when(V[variable_id].eq(act), yes, else_=no)
    if acts[0] == act:
        return yes
    return [] if no is None else no


# build only the held maps, keeping the single-map path free of runtime branches
def dispatch_act(acts, build, variable_id='s3k_act'):
    result = build(acts[-1])
    for act in reversed(acts[:-1]):
        result = [when(V[variable_id].eq(act), build(act), else_=result)]
    return result


# the variable that holds the act the player is shown (Apparent_act): a zone w/ apparentAct keeps it in s3k_act_shown,
# which stays behind the loaded act where the zone holds it (AIZ from the fire to the miniboss's results); otherwise it
# is the loaded act, s3k_act
def act_shown(apparent=None):
    return 's3k_act_shown' if js_truthy(apparent) else 's3k_act'
