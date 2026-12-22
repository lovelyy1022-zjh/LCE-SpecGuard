"""Read the port-based input format, leaving all source bytes unchanged."""
import argparse
import tempfile
from pathlib import Path
from root_engine import inspect_board,pack,parse,need,transact,verify
from blind import bind


def review(source,dest=None):
    raw=source.read_bytes()
    ports=parse(raw)
    board=bind(ports)
    if dest is None:
        return inspect_board(board)
    need(not dest.exists(),"destination exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work=Path(tmp)
        normalized=work/"normalized.json"
        normalized.write_bytes(pack(board))
        result=work/"result"
        report=transact(normalized,result)
        path=result/"board.json"
        after=parse(path.read_bytes())
        candidate=dict(ports,parts=after["parts"])
        path.write_bytes(pack(candidate) if report["selected"] else raw)
        verify(board,bind(parse(path.read_bytes())),report)
        need(source.read_bytes()==raw,"source drift")
        result.rename(dest)
    return report


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("--repair-copy",type=Path)
    args=parser.parse_args()
    print(pack(review(args.source,args.repair_copy)).decode())
