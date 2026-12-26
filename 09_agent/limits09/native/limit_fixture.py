"""Disposable official examples. All outputs are under a dedicated local trial root."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"arbiter09"/"native"))
from arb_fixture import (fixture,native,load,save,directory,checked,read_copy,need,sha,
                         clone,editor,COMMON)

EXAMPLES={
    "precision":(3,"C3","R7","160k ±1%","R2","1"),
    "rating":(3,"R11","C7","1nF/50V","R3","2"),
    "ribbon":(1,"U2",None,None,None,None),
}


@contextmanager
def limits():
    original=native.OUT
    native.OUT=native.ROOT/"artifacts"/"limits-native"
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
    with limits():
        for item in args.cases:
            fixture.inject(args.prefix+"_"+item,item)
