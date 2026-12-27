"""Job-scoped XML reuse inside dedicated solver processes. Abort on any mutation."""
from contextlib import contextmanager
import hashlib
from pathlib import Path
import pickle
import sys
import release_inputs


def signature(obj):
    return hashlib.sha256(pickle.dumps(obj, protocol=5)).digest()


@contextmanager
def read_only_job():
    # Only run inside our private, one-task-at-a-time worker processes.
    original=release_inputs.analyze
    pool={}
    def cached(data):
        key=data["sch"],data["brd"]
        if key not in pool:
            if len(pool)>=10:
                return original(data)
            item=original(data)
            pool[key]=item,signature(item)
        return pool[key][0]
    modules=[]
    for module in list(sys.modules.values()):
        if module is None or getattr(module,"__dict__",{}).get("analyze") is not original:
            continue
        path=getattr(module,"__file__",None)
        if path and Path(path).resolve().is_relative_to(release_inputs.HERE.parent):
            modules.append(module)
    try:
        for module in modules:
            module.analyze=cached
        yield
        for item,start in pool.values():
            if signature(item)!=start:
                raise RuntimeError("analysis mutation detected, discard this attempt")
    finally:
        for module in modules:
            module.analyze=original
