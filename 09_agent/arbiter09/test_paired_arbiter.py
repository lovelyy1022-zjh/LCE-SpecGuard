from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from paired_arbiter import paired


def test_board_cluster():
    p=paired([("a",False,True),("a",True,False),("b",True,True),
              ("c",True,False),("d",False,True),("d",False,True)])
    assert p["boards"]==4 and p["n"]==6
    assert p["gained"]==3 and p["lost"]==2
    assert p["old"]==3 and p["new"]==4
    assert p["boardsUp"]==p["boardsDown"]==1
    assert p["deltaByBoard"]["d"]==2
