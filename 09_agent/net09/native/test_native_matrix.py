from pathlib import Path
import runpy
import pytest

check = runpy.run_path(str(Path(__file__).with_name("grade_matrix.py")))
drift = check["drift"]


def line(i, a, b, width=10):
    return dict(primitiveId=i, startX=a, startY=0, endX=b, endY=0,
                lineWidth=width, layer=1, net="A")


def test_window_and_unselected_copper():
    base=[line("a",0,100),line("b",200,300)]
    good=[line("1",0,30),line("2",30,70),line("3",70,100),line("b",200,300)]
    drift(base, good, [base[0]])
    for bad in (good[:-1],
                good[:-2]+[line("3",69,100),good[-1]],
                good[:-1]+[line("b",200,301)],
                [line("1",0,30,5)]+good[1:],
                good+[line("4",25,40)]):
        with pytest.raises(ValueError):
            drift(base,bad,[base[0]])


def test_polyline_sequence_is_significant():
    assert check["canon"]([0,3,5,4]) != check["canon"]([3,0,4,5])


def test_merge_is_visible_even_at_equal_copper():
    left=line("l",0,20)
    right=line("r",20,40)
    merged=line("new",0,40)
    assert check["drift"]([left,right],[merged],[left]) == 1
    with pytest.raises(ValueError):
        check["drift"]([left,right],[line("new",0,39)],[left])
    with pytest.raises(ValueError):
        check["drift"]([left,right],[line("new",0,40,5)],[left])


def capture():
    original=dict(drc=dict(detailed=dict(totalCount=0,violations=[])))
    case=dict(mode="single",targets=[line("x",0,100)],
              solutions=[dict(net="A",layer=1,lineWidth=10,ends=[[30,0],[70,0]])],
              report=dict(detailed=dict(totalCount=1,violations=[dict(errorType="No Connection")])),
              post=original["drc"])
    return dict(initial=original,baseline=original,final=original,prefill=[],cases=[case])


@pytest.mark.parametrize("key",["baseline","final","initial","cases","prefill"])
def test_incomplete_run(key):
    run=capture()
    del run[key]
    with pytest.raises(ValueError):
        check["checked_cases"](run)


def test_injection_must_be_observable():
    run=capture()
    assert len(check["checked_cases"](run))==1
    run["cases"][0]["report"]["detailed"]["violations"]=[dict(errorType="Safe Spacing")]
    with pytest.raises(ValueError):
        check["checked_cases"](run)
    run["cases"][0]["report"]=run["initial"]["drc"]
    with pytest.raises(ValueError):
        check["checked_cases"](run)
    run["cases"]=[]
    with pytest.raises(ValueError):
        check["checked_cases"](run)
