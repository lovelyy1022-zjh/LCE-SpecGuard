"""Opt-in development replay on fresh copies of a pinned built-in example."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"rescan09"/"native"))
import rescan_fixture as fixture
from rescan_fixture import (native,load,save,directory,checked,read_copy,need,sha,
                            clone,editor,COMMON)

EXAMPLES={
    "pairing":(3,"C3","R3","1k","R9","2"),
    "unmatched":(3,"R11","R1","10k","C4","2"),
    "ground":(3,"R6","C4","10nF","R9","2"),
}


@contextmanager
def native_jobs():
    original=native.OUT
    native.OUT=native.ROOT/"artifacts"/"arbiter-native"
    need(not (fixture.CASES.keys() & EXAMPLES.keys()),"duplicate scenario")
    fixture.CASES.update(EXAMPLES)
    try:
        yield
    finally:
        for key in EXAMPLES:
            del fixture.CASES[key]
        native.OUT=original


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("prefix")
    parser.add_argument("cases",nargs="+",choices=EXAMPLES)
    args=parser.parse_args()
    with native_jobs():
        for item in args.cases:
            fixture.inject(args.prefix+"_"+item,item)
