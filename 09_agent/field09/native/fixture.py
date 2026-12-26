"""Isolated JLCEDA demo sessions. All writable files belong to one fresh trial."""
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts" / "field-native"
sys.path.insert(0, str(ROOT / "src"))
from lce_specguard import LcedaCli, js_ops

# Only these exact bundled example projects have been reviewed for this harness.
FIXTURES = {
    1: "94de59b3f287ba09639a407f84959dcae219e8b64735a1fd16462379b518c49f",
    3: "f478a9e3f881c381978b3e1fdb601815a79075cae4c66fdb5c5a11f56ef62520",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    with path.open("x", encoding="utf8") as fp:
        json.dump(data, fp, ensure_ascii=False, allow_nan=False)


def read(path):
    def unique(pairs):
        v = dict(pairs)
        require(len(v) == len(pairs), "duplicate object key")
        return v
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def safe(path):
    require(path.resolve() == path and OUT in path.parents, "unexpected path")
    return path


def named(parent, name):
    require(re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,39}", name), "invalid run name")
    return safe(parent / name)


def clone(parent, data):
    label = "SpecGuard-Copy-" + uuid.uuid4().hex[:10]
    folder = safe(parent / label)
    folder.mkdir()
    path = folder / (label + ".eprj2")
    with path.open("xb") as f:
        f.write(data)
    return path


def stock(cli, sample):
    archive = cli.exe.parent / "resources/app/assets/db/example-projects.zip"
    with zipfile.ZipFile(archive) as bundle:
        entry = bundle.infolist()[sample]
        require(entry.filename.endswith(".eprj2") and entry.file_size < 10000000, "not a sample")
        data = bundle.read(entry)
        require(digest(data) == FIXTURES[sample], "different example version")
    return archive, data


def program():
    methods = dict(boot=js_ops.BOOT, sch=js_ops.SCH_READ, pcb=js_ops.PCB_READ,
                   drc=js_ops.DRC, erc=js_ops.ERC)
    pre = "".join(f"const {k}=async()=>{{\n{v}\n}};\n" for k,v in methods.items())
    return js_ops.op(pre + r"""
const env=await boot();
if(env.pcbs.length!==1||env.schematics.length!==1||env.schematics[0].pages.length!==1)
  throw Error("unsupported documents");
const page=env.schematics[0].pages[0];
Object.assign(A,{projectId:env.project.uuid,pageUuid:page.uuid,pcbUuid:env.pcbs[0].uuid,
                 pageName:page.name,schematicName:env.schematics[0].name});
const guard=async()=>{
  const p=await eda.dmt_Project.getCurrentProjectInfo();
  if(!p.uuid||p.uuid!==A.projectId||p.name.replace(/^\//,'')!==A.copyName||
      !/^SpecGuard-Copy-[a-f0-9]{10}$/.test(A.copyName))throw Error("identity");
};
const state=async()=>{
  await guard();
  const s=await sch(), b=await pcb();
  const pours=(await eda.pcb_PrimitivePour.getAll()).map(
      p=>({net:p.net,layer:p.layer,primitiveId:p.primitiveId}));
  return {sch:s,pcb:b,pours,erc:await erc(),drc:await drc()};
};
const fill=async()=>{
  await openDoc(A.pcbUuid);
  await guard();
  const copper=await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  if(!await eda.pcb_Document.save())throw Error("save");
  if(!Object.values(await barriers(A.projectId)).every(x=>x.ok))throw Error("persist");
  return copper.length;
};
const add=async(l,a,b)=>{
  await guard();
  const o=await eda.pcb_PrimitiveLine.create(l.net,l.layer,...a,...b,l.lineWidth);
  if(!o?.primitiveId)throw Error("line");
};
if(A.phase==="inspect")return await state();
if(A.phase==="challenge"){
  const fills=await fill(), baseline=await state();
  const lines=baseline.pcb.lines;
  const len=l=>Math.hypot(l.startX-l.endX,l.startY-l.endY);
  const candidates=lines.filter(l=>l.net&&!/^(GND|VSS)$/i.test(l.net)&&[1,2].includes(l.layer)&&
    len(l)>=80&&(l.startX===l.endX||l.startY===l.endY))
    .sort((x,y)=>len(y)-len(x));
  const choice=[];
  for(const l of candidates){
    if(choice.some(t=>t.net===l.net))continue;
    const axis=l.startX===l.endX?"X":"Y";
    if(lines.some(r=>r!==l&&r.net===l.net&&r.layer===l.layer&&r.lineWidth===l.lineWidth&&
       r["start"+axis]===l["start"+axis]&&r["end"+axis]===l["start"+axis]))continue;
    choice.push(l);
    if(choice.length===2)break;
  }
  if(choice.length!==2)throw Error("no distinct test lines");
  await openDoc(A.pcbUuid);
  const ids=choice.map(l=>l.primitiveId);
  const owned=(await eda.pcb_PrimitiveLine.getAll()).filter(l=>ids.includes(l.primitiveId));
  if(owned.length!==2||owned.some(l=>l.getState_PrimitiveLock()))throw Error("locked");
  await guard();
  if(!await eda.pcb_PrimitiveLine.delete(ids))throw Error("inject");
  for(const l of choice){
    const pos=f=>[l.startX+(l.endX-l.startX)*f,l.startY+(l.endY-l.startY)*f];
    await add(l,pos(0),pos(.36));await add(l,pos(.64),pos(1));
  }
  const cutFills=await fill();
  return {baseline,choice,fills,cutFills,broken:await state()};
}
if(A.phase!=="bridge"||!A.bridges.length)throw Error("bad phase");
await openDoc(A.pcbUuid);
const b=await pcb();
for(const sol of A.bridges){
  for(const anchor of sol.anchors){
    const current=b.lines.find(l=>l.primitiveId===anchor.primitiveId);
    if(!current||!Object.keys(anchor).every(k=>current[k]===anchor[k]))throw Error("anchor drift");
  }
}
for(const sol of A.bridges)await add(sol,...sol.ends);
const fills=await fill();
return {fills,repaired:await state()};
""")


def sessions(cli, owned=None):
    result = cli.run(["session", "list"])
    require(result.get("ok") is True and isinstance(result.get("value"), list), "session query")
    active = [s for s in result["value"] if s.get("status") != "closed"]
    if owned is None:
        require(not active, "editor busy")
    else:
        require(len(active) == 1 and active[0]["sessionId"] == owned.session_id
                and active[0]["headless"] is True, "session changed")


def visit(cli, path, phase, bridges=None, planner=None):
    safe(path)
    require(path.stem == path.parent.name and path.suffix == ".eprj2"
            and re.fullmatch("SpecGuard-Copy-[a-f0-9]{10}", path.stem), "not an isolated file")
    sessions(cli)
    session = cli.open(path, headless=True)
    try:
        require(session.headless and Path(session.project_path).resolve() == path, "session identity")
        def invoke(mode, plan=None):
            sessions(cli, session)
            return cli.invoke(session, "native_" + mode, program(),
                              dict(phase=mode, copyName=path.stem, bridges=plan), timeout_ms=180000)
        if phase == "bridge":
            bridges = planner(invoke("inspect"))
            require(bridges, "no selected operation")
        return invoke(phase, bridges)
    finally:
        require(cli.close(session).get("ok"), "close failed")
        sessions(cli)


def challenge(job, sample):
    job.mkdir(parents=True)
    cli = LcedaCli(tmp=job / "cli")
    archive, data = stock(cli, sample)
    before = digest(archive.read_bytes())
    path = clone(job, data)
    print(job.name, "challenge", flush=True)
    observation = visit(cli, path, "challenge")
    save(job / "challenge.json", observation)
    print(job.name, "reopening", flush=True)
    broken = visit(cli, path, "inspect")
    save(job / "broken.json", broken)
    require(before == digest(archive.read_bytes()), "archive drift")
    save(job / "fixture.json", dict(sample=sample, file=path.parent.name, source=before,
                                   sha=digest(path.read_bytes()), closed=True))
    print(job.name, "ready", flush=True)
