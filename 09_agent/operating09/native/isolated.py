"""Editor harness, kept separate from the pure solver process."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]/"inverse09"/"native"))
from dual_fixture import native, start, directory, load, save, read_copy, checked, need, sha


@contextmanager
def workspace():
    prior = native.OUT
    native.OUT = native.ROOT/"artifacts"/"operating-native"
    try:
        yield
    finally:
        native.OUT = prior


def challenge(name, refs):
    with workspace():
        start(name, refs)
        job = directory(name)
        # Only the damaged snapshot and an opaque file handle are exported.
        handle = load(job/"fixture.json")["input"]
        read_copy(job,handle)
        save(job/"input.json",handle)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("targets",nargs="+")
    a=p.parse_args()
    challenge(a.job,a.targets)
