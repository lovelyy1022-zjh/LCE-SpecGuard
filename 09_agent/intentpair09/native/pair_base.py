"""Helpers for disposable, isolated native replay. Public sources stay read-only."""
from contextlib import contextmanager
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"loop09"/"native"))
from loop_inject import (native,directory,read_copy,sha,checked,need,clone,load,
                         save,editor,fixture)
from limit_pin import PIN_COMMON as COMMON

READ=COMMON+"return await state();"


@contextmanager
def paired():
    previous=native.OUT
    native.OUT=native.ROOT/"artifacts"/"pair-native"
    try:
        yield
    finally:
        native.OUT=previous
