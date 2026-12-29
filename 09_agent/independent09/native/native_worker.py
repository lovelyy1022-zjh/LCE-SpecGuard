"""Native copy isolation and binding."""
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"intentpair09"/"native"))
from pair_base import native,directory,need

OUT=native.ROOT/"artifacts"/"independent09"/"native"
