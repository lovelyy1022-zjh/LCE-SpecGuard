"""Constrained whole-board grid planner. Outer traces, uninterrupted inner GND and VDD."""
from heapq import heappush,heappop
import json
from math import dist,log,sqrt
from random import Random
from pathlib import Path
import sys


def impedance(width,h=.18,thickness=.035,er=4.2):
    # Analog Devices MT-094, Eq. 3. All lengths in mm. Only surface microstrip.
    if min(width,h,thickness,er)<=0:
        raise ValueError("stack")
    return 87/sqrt(er+1.41)*log(5.98*h/(.8*width+thickness))


def width_for(target):
    options=[w/100 for w in range(12,46)]
    w=min(options,key=lambda x:abs(impedance(x)-target))
    if abs(impedance(w)-target)>.05*target:
        raise ValueError("width out of range")
    return w


def neighbors(board,node):
    x,y,z=node
    for u,v in ((x+1,y),(x-1,y),(x,y-1),(x,y+1)):
        if 0<u<board["width"] and 0<v<board["height"]:
            yield (u,v,z),1
    if any(dist((x,y),c)<=board["returnRadius"] for c in board["bypass"]):
        yield (x,y,5-z),8


def halo(nodes):
    return {(x+dx,y+dy,z) for x,y,z in nodes for dx in (-1,0,1) for dy in (-1,0,1)}


def search(board,start,end,blocked):
    if start in blocked or end in blocked:
        return None
    cost={start:0}
    prev={}
    todo=[(0,0,start)]
    while todo:
        _,g,node=heappop(todo)
        if node==end:
            path=[node]
            while path[-1]!=start:
                path.append(prev[path[-1]])
            return list(reversed(path))
        if g!=cost[node]:
            continue
        for nxt,step in neighbors(board,node):
            if nxt in blocked:
                continue
            ng=g+step
            if ng<cost.get(nxt,float("inf")):
                cost[nxt]=ng
                prev[nxt]=node
                h=abs(end[0]-nxt[0])+abs(end[1]-nxt[1])+(8 if end[2]!=nxt[2] else 0)
                heappush(todo,(ng+h,ng,nxt))
    return None


def fixed(board):
    return set(map(tuple,board["keepouts"]))|{(x,y,z) for pts in board["planes"].values()
                                            for x,y in pts for z in (1,4)}


def verify(board,plan):
    """Independent path, plane, adjacency, clearance and return checks after JSON reload."""
    if set(plan["paths"])!=set(board["signals"]) or plan["planes"]!=board["planes"]:
        return False
    occupied=set(fixed(board))
    for label,path in plan["paths"].items():
        if not path or [list(path[0]),list(path[-1])]!=[list(pt) for pt in board["signals"][label]]:
            return False
        seen=set()
        for x,y,z in path:
            if not (0<x<board["width"] and 0<y<board["height"] and z in (1,4)):
                return False
            if any((x+i,y+j,z) in occupied for i in (-1,0,1) for j in (-1,0,1)):
                return False
            if (x,y,z) in seen:
                return False
            seen.add((x,y,z))
        for a,b in zip(path,path[1:]):
            if a[2]==b[2]:
                if sum(abs(q-p) for p,q in zip(a,b))!=1:
                    return False
            elif a[:2]!=b[:2] or not any(dist(a[:2],c)<=board["returnRadius"] for c in board["bypass"]):
                return False
        occupied.update(seen)
    return abs(impedance(plan["widthMM"])-board["target"])<=.05*board["target"]


def route(board):
    nets=board["signals"]
    width=width_for(board["target"])
    # Plane pins are preassigned plated through-holes. Each bypass spans both planes.
    if set(board["planes"])!={"2-GND","3-VDD"}:
        raise ValueError("stack")
    for x,y in board["bypass"]:
        if [x-1,y] not in board["planes"]["2-GND"] or [x+1,y] not in board["planes"]["3-VDD"]:
            raise ValueError("unanchored bypass")
    best=None
    order=sorted(nets)
    rng=Random(537)
    for _ in range(6):
        placed={}
        busy=fixed(board)
        for k in order:
            reserved={tuple(pt) for other in nets if k!=other for pt in nets[other]}
            path=search(board,*map(tuple,nets[k]),halo(busy|reserved))
            if path is None:
                break
            placed[k]=path
            busy.update(path)
        if len(placed)==len(nets):
            vias=sum(a[2]!=b[2] for path in placed.values() for a,b in zip(path,path[1:]))
            length=sum(len(t)-1 for t in placed.values())-vias
            result=dict(paths=placed,widthMM=width,planes=board["planes"],vias=vias,lengthCells=length)
            if verify(board,json.loads(json.dumps(result))) and (not best or
                    (vias,length)<(best["vias"],best["lengthCells"])):
                best=result
        rng.shuffle(order)
    return best


def fixture(i):
    rng=Random(72000+i)
    ys=[4,9,14,19,24,29]
    target=ys[:]
    rng.shuffle(target)
    bypass=[[x,y] for x in (10,23,36) for y in (7,17,27)]
    return dict(width=46,height=34,target=50,returnRadius=6,bypass=bypass,
        planes={"2-GND":[[x-1,y] for x,y in bypass],"3-VDD":[[x+1,y] for x,y in bypass]},
        keepouts=[[23,y,1] for y in range(1,34) if y not in (4,5,6)],
        signals={f"S{j}":[[2,a,1],[44,b,1]] for j,(a,b) in enumerate(zip(ys,target))})


if __name__=="__main__":
    out=Path(sys.argv[1])
    out.mkdir()
    results=[]
    for i in range(12):
        board=fixture(i)
        plan=route(board)
        f=out/f"route{i}.json"
        f.write_text(json.dumps(dict(board=board,plan=plan)))
        copy=json.loads(f.read_bytes())
        success=plan is not None and verify(copy["board"],copy["plan"])
        results.append(dict(complete=success,vias=plan["vias"] if success else None))
    print(json.dumps(dict(complete=sum(r["complete"] for r in results),n=len(results),signals=6,
        estimatedOhms=round(impedance(width_for(50)),3),widthMM=width_for(50),runs=results),indent=2))
