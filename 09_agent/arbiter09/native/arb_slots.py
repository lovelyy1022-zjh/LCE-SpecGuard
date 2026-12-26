"""Offline geometric hypotheses, never an authority for values or editing."""
from collections import Counter
from itertools import combinations,product
from math import dist

from arb_gate import project
from present_only import wire_contacts,board_contacts


def aligned(a,b):
    return a!=b and (abs(a[0]-b[0])<0.01 or abs(a[1]-b[1])<0.01)


def midpoint(a,b):
    return tuple((x+y)/2 for x,y in zip(a,b))


def holes(view):
    """Match two orphan symbol leads to dangling copper with identical per-tip nets.
    Only endpoints and net names participate. A footprint library is unnecessary.
    """
    degree=Counter(tuple(t[k]) for t in view["tracks"] for k in ("a","b"))
    free=board_contacts(view)
    found=[]
    for (left,p),(right,q) in combinations(wire_contacts(view),2):
        if not left or not right or left==right or not aligned(p,q):
            continue
        for a,b in product(sorted(free[left]),sorted(free[right])):
            if degree[a]!=1 or degree[b]!=1 or not aligned(a,b):
                continue
            found.append(dict(nets=(left,right),sch=midpoint(p,q),pcb=midpoint(a,b),
                              schPitch=dist(p,q),pcbPitch=dist(a,b)))
    return found


def alternatives(candidate,view):
    """Count different known land/nominal hypotheses with the same two pitches."""
    matched=[t for t in view["templates"] if
             abs(dist(*t["land"]["offsets"])-candidate["pcbPitch"])<=.2 and
             abs(dist(*t["symbol"]["offsets"])-candidate["schPitch"])<=.01]
    return dict(footprints=len({p["footprint"] for p in matched}),
                markings=len({p["value"] for p in matched}))


def diagonal_check(state,base,ref):
    from dual_grade import tagged,own
    view=project(state)
    observed=holes(view)
    outcome=dict(count=len(observed),uniqueAndMatches=False)
    if len(observed)!=1:
        return outcome
    one,=observed
    outcome.update(alternatives(one,view))
    # These data are only used to score the already generated coordinates.
    sch=tagged(base["sch"]["components"],ref)
    body=tagged(base["pcb"]["components"],ref)
    pads=own(base["pcb"],body)
    outcome.update(uniqueAndMatches=bool(
        dist(one["sch"],(sch["x"],sch["y"]))<=.01 and
        dist(one["pcb"],(body["x"],body["y"]))<=.2 and
        sorted(one["nets"])==sorted(p["net"] for p in pads)))
    return outcome
