"""Optional offline replay. Reads only the archived af2abc8 cohort after publication."""
from collections import Counter
from pathlib import Path
from trial_inputs import read,obj,b,analyze,check
from single_run import origin
import release_flow
from publish_sites import part
import independent_scan as audit
import new_geometry as geom


def replay(root):
    release_flow.confirm(root)
    records=obj(root/"release-report.json")["rows"]
    replies=release_flow.observations(root,"mask")
    tally=Counter()
    for row in records:
        if row["group"]!="main":
            continue
        key=row["id"]
        data=read(root/"inbox"/key)
        if row["C"]["written"]:
            target=read(root/"loop-verdicts"/key/"C")
            prior=origin(data,replies[key])
            inventory=audit.census(target,audit.estimates(prior["wide"]))
            good=row["C"]["ok"]
            tally["previousCorrect" if good else "previousWrong"]+=1
            if inventory["alerts"]:
                tally["vetoGood" if good else "vetoWrong"]+=1
        if row["kind"]=="lost" and row["templateFree"]:
            tally["strictSingle"]+=1
            pair,evidence=geom.propose(data)
            if not pair:
                continue
            check(geom.verified(data,pair),"inverse drift")
            source=obj(root/"truth/manifest.json")["cases"][key]["origin"]
            good=read(root/"truth/originals"/source)
            record=part(analyze(good)[2],b._parse(pair),row["truth"][0][5:])
            tally["geometryAndNominal"]+=int(record["both"])
            tally["conditional"]+=int(not evidence["prescribed"])
    release_flow.confirm(root)
    print(dict(tally))


if __name__=="__main__":
    import argparse
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive",type=Path)
    replay(cli.parse_args().archive)
