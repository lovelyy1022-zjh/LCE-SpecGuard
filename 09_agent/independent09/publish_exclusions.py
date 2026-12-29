"""Next holdout must also exclude independently sourced assembly and native projects."""
import json
from pathlib import Path

import fresh_independent as main
from supply.supply_scan import read_asset

HERE=Path(__file__).resolve().parent
CHECKED=("OpenAgricultureFoundation/openag-electrical","WATonomous/interfacing-mono",
         "OskaOsinski/path_follower_ws")


def exclusions():
    used=main.exclusions()
    indexed={}
    inventory={}
    for label,board in read_asset("sources")["boards"].items():
        repo="drspangle/infidel-sensor" if label=="filament" else "PolySync/oscc"
        main.check(repo.split("/")[0]==board["owner"],"assembly source drift")
        indexed[repo]=board["revision"]
        folder=inventory.setdefault(repo.casefold(),{})
        for ext in ("sch","brd"):
            item=board["files"][ext]
            folder[item["path"]]=item["sha256"]
    for repo in CHECKED:
        indexed.setdefault(repo,None)
        inventory.setdefault(repo.casefold(),{})
    for row in json.loads((HERE/"native"/"sources.json").read_bytes()):
        repo=row["repo"]
        indexed[repo]=row["pin"]
        inventory[repo.casefold()]={}
        used["files"].add(row["sha256"])
        used["aliases"].update(main.aliases(Path(row["path"]).stem))
    rows=[dict(repo=repo,commit=rev) for repo,rev in indexed.items()]
    return main.extra.extend(used,rows,inventory)


def layouts():
    prior=main.layouts()
    for row in main.projects():
        prior[row["files"]["brd"]["sha256"]]=row["patterns"]
    return prior


if __name__=="__main__":
    history=exclusions()
    print("repositories",len(history["repositories"]),"owners",len(main.historical_owners(history)),
          "signatures",len(layouts()),"file digests",len(history["files"]))
