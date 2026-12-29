"""Recheck nominal09 EAGLE sources, historic exclusions and the pre-existing code decoder."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "513d11018462bb89f42aabbba37720e06b52db584e37f0f38f1cf5c2ca2fce6e"
root = HERE.parent / "arbscan09"
spec = spec_from_file_location("nominal_history", root / "fresh_arbscan.py")
base = module_from_spec(spec)
spec.loader.exec_module(base)
extra, last, check, digest = base.extra, base.last, base.check, base.digest
prev, KINDS, LICENSES = base.prev, base.KINDS, base.LICENSES
aliases, raw_file, classes = base.aliases, base.raw_file, base.classes
historical_owners, license_id = base.historical_owners, base.license_id
manufacturer_info, patterns = base.manufacturer_info, base.patterns
structure = base.structure

RANK = ("templateFree", "orderEligible", "passiveMPN", "orderAny", "noPeer",
        "strictPeer", "noClass", "freeThrough", "through", "mpnRefs")


EXTRA = {
    "Arcus-3d/cosv": {
        "commit": "1e64c22ab797954605fb15e0e7d5eb12a41b4d0b",
        "inventory": {
            "pcb/VISP-PCB/VISP-I2C-MUX-BMP388/visp-i2c-mux-bmp388-eagle-962.brd": "9c61733db64f730ba84767f618c7c2e5aac6764b9a5458789eaa3f589f4838ab",
            "pcb/VISP-PCB/VISP-I2C-MUX-BMP388/visp-i2c-mux-bmp388-eagle-962.sch": "68f6f0753988b8b9d42694435c223829d123c0721565f20de7129c60c050abbc"
        },
        "patterns": {
            "layout": "54fb7d02d5e55c1523301c3e8b821c5bb0df4c61c7f85d0e353d4516b34fcea8",
            "wiring": "117aab3381b7cd9e47ae1e318aef49ca9051ce91f8b8651b416458118bdff138"
        },
        "repo": "Arcus-3d/cosv"
    },
    "GaloisInc/BESSPIN-Demonstrator": {
        "commit": "f825dba97d8588508a9b7859b413fe714b9422bd",
        "inventory": {
            "hardware/Speedometer/DIY Arduino - REV 1.brd": "b13804a6e52c8fc5b14b35d37d80857f4b5f8d415ba6ce20f68ab98c8e215138",
            "hardware/Speedometer/DIY Arduino - REV 1.sch": "f09a15bbef39a3785dc590e8397ec63237655a828554d685f9264bed3a4eb3c4"
        },
        "patterns": {
            "layout": "a5147fed5daae4159ac3ea722ec18c14a17e0b69cbb0982437cc6fdb5aa5ddee",
            "wiring": "c83fe841ab7bb3a8c15e5fc51b09bad349e7e02a2fb5954a344a5063de936ba0"
        },
        "repo": "GaloisInc/BESSPIN-Demonstrator"
    },
    "dragonmux/OPLSniffer": {
        "commit": "bccaa296af66270e224c50f6d84c4e33594dc89a",
        "inventory": {
            "hardware/OPLSniffer.brd": "f9c86bdf3e530d34fe406b2758d93abb6f00834c601d89dac25eb8d7b012b995",
            "hardware/OPLSniffer.sch": "ef988225d2a6dd5ab191b09f2646c36b9eb788aeb0df03e53f449f96c12b38e2"
        },
        "patterns": {
            "layout": "965e5c5bc72cf34b8a089fd4171bde26628fa68c1f65fb9773bbb66a9cc86060",
            "wiring": "f48fb420db2314a36ca6952677ea18d92f05b279e20e320c66e0686a70545608"
        },
        "repo": "dragonmux/OPLSniffer"
    },
    "juchong/iSensor-Expansion-Boards": {
        "commit": "5e670bd7394c405d8b37b538bfe311eb344d2ccb",
        "inventory": {
            "iSensor Arduino Shield/ADIS Arduino Breakout RevA.brd": "262089c9fbc0a6f6c66ce37651e36a6510ee73298bcbdbfb4c3556c48a1449d7",
            "iSensor Arduino Shield/ADIS Arduino Breakout RevA.sch": "85805547a44741c445a6ada21d1a48808f65b437d3afb3a3be87ec44fb9cd3ef"
        },
        "patterns": {
            "layout": "19131a8c4f0aaa2f797ab841a0a4d85b44219708d2570adae528841624c240b7",
            "wiring": "76bf465775a8a6c6164b8fb3fdd7abfd665e0409b2c99d90d03df4657adb2536"
        },
        "repo": "juchong/iSensor-Expansion-Boards"
    },
    "mbovero/ECE5780_2-Axis_Gimbal": {
        "commit": "6cae44bf0ad03a563548c433ecd75ce614eaaf52",
        "inventory": {
            "Custom_Motor_Driver_PCB/TMC2209_Circuit_v30.brd": "4bd7d0bd3ce1a87934fdb29355cbfe8fec1ed2f0215320fbefd0a5e86b4128a1"
        },
        "patterns": {
            "layout": "5685e0027337046e19028f69460daa1d93b509549f99211442bbf63aeda5ea1e",
            "wiring": "fbc634ad794d38e377bff25dac08c6ce7eb840b91bd8ca2e76883a0c5378fbeb"
        },
        "repo": "mbovero/ECE5780_2-Axis_Gimbal"
    },
    "neurogears/peripheral.licksensor": {
        "commit": "93e15086c199c382c4c2870834f72373ef674c69",
        "inventory": {
            "Hardware/PCB/Lick Sensor module v1.0.brd": "619b8c5ef13cb7bfaf22de4a7148857273ee6ee5eed0b0d3a349c2fd75caecdc",
            "Hardware/PCB/Lick Sensor module v1.0.sch": "2f4826ea7870960c5e9e744b100af11079ec0f7a25911e81c161a9e9ed284d6e"
        },
        "patterns": {
            "layout": "b81cd7f07862b7eaf43433f2ecbef7402d1ef362a22105bb1ff292aacfb0d2ed",
            "wiring": "5c6784f6c405c7032194287ebc1e5eb57fedfafbb5b70f57f3fbf25a5e5b58cd"
        },
        "repo": "neurogears/peripheral.licksensor"
    },
    "openretroMGB/OpenRetroMGB": {
        "commit": "0bff5e51eb6fd8a3bd68997c3d438323ded3ea37",
        "inventory": {
            "eagle/carts/Atmega32U4/Atmega32U4.brd": "145c19d76020fbd002f82f928600c7f814abd22001d82646f82ab16699d59ff3",
            "eagle/carts/Atmega32U4/Atmega32U4.sch": "f339d3c411b68d6a75def4185a54c5ed5e56f54050b20edbc8c6b4ac0b964ccb"
        },
        "patterns": {
            "layout": "0e2ceff520e3437c8efd3db6d778b82b40362ec1c9ad29942e739056f3394695",
            "wiring": "1b38a607aea97a3a46c32f12b336533dfa6dffaf2030d9c89c2cc59d7046fdea"
        },
        "repo": "openretroMGB/OpenRetroMGB"
    }
}


def history():
    prior = base.exclusions()
    used = extra.checked(root / "evidence/projects.json",
                         "949513947369e22fb102ac99a1e968c1a72de1a25cb0a771af1af50af0d99ab1")
    for row in used:
        record = EXTRA[row["repo"]]
        check(record["commit"] == row["commit"] and record["patterns"] == row["patterns"],
              "previous evidence revision")
        for key in KINDS:
            info = row["files"][key]
            check(record["inventory"][info["path"]] == info["sha256"], "evidence source")
    inventory = {k.casefold(): r["inventory"] for k, r in EXTRA.items()}
    return extra.extend(prior, list(EXTRA.values()), inventory)


def rebuild_layouts():
    """Recompute the cached signatures from the previous pinned sources."""
    past = base.layouts()
    previous = extra.checked(base.MANIFEST, base.PIN)
    for row in previous["projects"]:
        past[row["files"]["brd"]["sha256"]] = row["patterns"]
    for row in EXTRA.values():
        board, = [h for file, h in row["inventory"].items() if file.endswith(".brd")]
        past[board] = row["patterns"]
    return past


def layouts():
    # Old layouts were computed once from the pinned archive chain during selection.
    source = extra.checked(MANIFEST, PIN)
    past = source["history"]["patterns"].copy()
    check(extra.canonical(past) == "b9a14f3713d6e81f5614a39009bc3ae307627803df88b2568f933b652032bafd", "prior layout mismatch")
    return past


def order(row):
    return (-int(bool(row.get("assembly"))),) + tuple(-min(row[k], 4) for k in RANK) + (
        row.get("eligible", 0),
        digest(("nominal09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = historical_owners(used)
    known = layouts()
    rows = []
    for r in sorted((item for item in candidates if not item.get("reason")), key=order):
        owner = r["repo"].split("/")[0].lower()
        marks = aliases(r["repo"]) | aliases(r["stem"])
        if owner in owners or marks & used["aliases"]:
            continue
        if any(x[k] == r["patterns"][k] for x in known.values() for k in ("layout", "wiring")):
            continue
        try:
            prev.exclude(used, r)
        except ValueError:
            continue
        owners.add(owner)
        used["aliases"].update(marks)
        known[r["files"]["brd"]["sha256"]] = r["patterns"]
        rows.append(r)
        if len(rows) == 12:
            break
    check(len(rows) == 12, "not enough independent projects")
    return rows


def exclusions():
    """For later cohorts, include all attempted archives, even unsuccessful ones."""
    data = extra.checked(MANIFEST, PIN)
    screen = data["selection"]
    used = extra.extend(history(), screen["candidates"], screen["inventory"])
    check(extra.stamp(used) == screen["exclusionSHA256"], "cumulative exclusion drift")
    return used


def projects():
    source = extra.checked(MANIFEST, PIN)
    used = history()
    check(extra.stamp(used) == source["history"]["exclusionSHA256"], "prior exclusion drift")
    screen = source["selection"]
    check(extra.canonical(screen) == source["selectionSHA256"], "selection drift")
    pool = screen["candidates"]
    check(len({entry["repo"].lower() for entry in pool}) == len(pool) == screen["checked"],
          "missing or duplicate archives")
    owners = historical_owners(used)
    check(all(r["repo"].lower().split("/")[0] not in owners for r in pool), "historical owner")
    check(screen["method"] == "nominal09-v1", "selection method")
    check(not {r["repo"].casefold() for r in pool}.intersection(used["repositories"]),
          "prior repository")
    selected = select(used, pool)
    rows = source["projects"]
    for i, (row, item) in enumerate(zip(rows, selected, strict=True), 1):
        check(all(row[k] == item[k] for k in ("repo", "commit", "stem", "files", "patterns")),
              "wrong selection")
        check(all(item[k] == row["structure"][k] for k in RANK + ("eligible",)), "changed priority")
        check(item.get("assembly") == row.get("assembly"), "wrong assembly information")
        if row.get("assembly"):
            ref = row["assembly"]
            path = ref["path"]
            check(path in {"PCB/BOM.csv", "hardware/BOM.csv"}
                  and ref["url"] == f"https://raw.githubusercontent.com/{row['repo']}/{row['commit']}/{path}"
                  and re.fullmatch("[0-9a-f]{64}", ref["sha256"]), "invalid BOM reference")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "invalid project ID")
        check(re.fullmatch(r"[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] in LICENSES, "invalid license")
        check(set(row["files"]) == set(KINDS), "missing EAGLE file")
        for k in ("readme", "notice", *KINDS):
            info = row["files"][k] if k in KINDS else row["license"][k]
            url = prev.reference(row["repo"], row["commit"], info["path"], b"")["url"]
            check(url == info["url"] and re.fullmatch(r"[a-f0-9]{64}", info["sha256"]), "bad URL")
            if k in KINDS:
                check(info["path"] == row["stem"] + "." + k, "wrong EAGLE stem")
                check(screen["inventory"][row["repo"].lower()][info["path"]] == info["sha256"],
                      "file inventory drift")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in KINDS), "changed EAGLE file")
    check(patterns(pair["brd"]) == row["patterns"], "physical signature changed")
    check(structure(pair) == row["structure"], "structure changed")


def read_pairs(folder):
    result = {}
    for row in projects():
        target = Path(folder) / row["id"]
        pair = {k: (target / ("board." + k)).read_bytes() for k in KINDS}
        verify(row, pair)
        result[row["id"]] = pair
    return result


def read_assembly(folder, row):
    """Private to the separate original-assembly comparison. Never used in read_pairs."""
    path = Path(folder) / row["id"] / "assembly.csv"
    raw = path.read_bytes()
    check(digest(raw) == row["assembly"]["sha256"], "changed production file")
    return raw


def fetch(folder):
    for row in projects():
        def read(ref):
            raw = raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(raw) == ref["sha256"], "changed upstream file")
            return raw
        lic = row["license"]
        check(license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license changed")
        pair = {k: read(row["files"][k]) for k in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
        if row.get("assembly"):
            path = Path(folder) / row["id"] / "assembly.csv"
            with path.open("xb") as output:
                output.write(read(row["assembly"]))
            read_assembly(folder, row)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    p = ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("folder", type=Path)
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--verify-history", action="store_true")
    args = p.parse_args()
    if args.verify_history:
        check(rebuild_layouts() == layouts(), "historical layouts changed")
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
