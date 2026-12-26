"""Dedicated editor sessions for verified local JLCEDA demo archives."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OUT = ROOT / "artifacts" / "reblind-native"
sys.path.insert(0, str(ROOT / "src"))
from lce_specguard import LcedaCli, js_ops

PINNED = {
    0: "cbeb5b47def529cbd41313b8a63541e706eb9acd927d256591ecd0ed4084c175",
    1: "94de59b3f287ba09639a407f84959dcae219e8b64735a1fd16462379b518c49f",
    2: "c512a03f36b35e3e8b78c839cc402027432de4a88108fab44f91438404e3d864",
    3: "f478a9e3f881c381978b3e1fdb601815a79075cae4c66fdb5c5a11f56ef62520",
}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def isolate(path):
    need(path == path.resolve() and OUT in path.parents, "untrusted path")
    return path


def directory(name):
    need(re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]{0,29}", name), "run name")
    return isolate(OUT / name)


def save(path, value):
    with isolate(path).open("x", encoding="utf-8") as fp:
        json.dump(value, fp, ensure_ascii=False, allow_nan=False)


def load(path):
    return json.loads(isolate(path).read_bytes())


def source(cli, index):
    need(index in PINNED, "unapproved sample")
    archive = cli.exe.parent / "resources/app/assets/db/example-projects.zip"
    with zipfile.ZipFile(archive) as z:
        entry = z.infolist()[index]
        need(entry.file_size < 30000000 and entry.filename.endswith(".eprj2"), "archive member")
        data = z.read(entry)
        need(sha(data) == PINNED[index], "different sample")
    return data, sha(archive.read_bytes())


def clone(job, data):
    label = "SpecGuard-Copy-" + uuid.uuid4().hex[:12]
    folder = isolate(job / label)
    folder.mkdir()
    path = isolate(folder / (label + ".eprj2"))
    with path.open("xb") as fp:
        fp.write(data)
    return path


def sessions(cli, owned=None):
    result = cli.run(["session", "list"])
    need(result.get("ok") is True and type(result.get("value")) is list, "session query")
    active = [s for s in result["value"] if s.get("status") != "closed"]
    if owned is None:
        need(not active, "editor busy")
    else:
        need(len(active) == 1 and active[0]["sessionId"] == owned.session_id
             and active[0]["headless"] is True, "foreign session")


@contextmanager
def editor(cli, path):
    isolate(path)
    need(path.stem == path.parent.name and path.suffix == ".eprj2"
         and re.fullmatch("SpecGuard-Copy-[a-f0-9]{12}", path.stem), "not a trial file")
    sessions(cli)
    handle = cli.open(path, headless=True)
    try:
        need(handle.headless and Path(handle.project_path).resolve() == path, "wrong session file")

        def invoke(label, body, **kw):
            sessions(cli, handle)
            return cli.invoke(handle, label, js_ops.op(BOOT + body),
                              dict(copyName=path.stem, **kw), timeout_ms=240000)

        yield invoke
    finally:
        need(cli.close(handle).get("ok"), "failed to close")
        sessions(cli)


def active_board(code):
    """Reuse the just-opened PCB tab, keeping normal write barriers and readiness."""
    marker = "await openDoc(A.pcbUuid);"
    need(code.count(marker) == 1, "unexpected editor API snippet")
    return code.replace(marker, "await onBoard();")


BOOT = r"""
const deadline=Date.now()+75000;
let project,pcbs=[],schemas=[];
while(Date.now()<deadline){
  try {
    project=await eda.dmt_Project.getCurrentProjectInfo();
    pcbs=(await eda.dmt_Pcb.getAllPcbsInfo())||[];
    schemas=(await eda.dmt_Schematic.getAllSchematicsInfo())||[];
    if(project?.uuid && pcbs.length) break;
  }catch{}
  await new Promise(r=>setTimeout(r,250));
}
const guard=async()=>{
  const p=await eda.dmt_Project.getCurrentProjectInfo();
  if(!p?.uuid||p.uuid!==project.uuid||!/^SpecGuard-Copy-[a-f0-9]{12}$/.test(A.copyName)
     ||p.name.replace(/^\//,"")!==A.copyName)throw Error("copy mismatch");
};
await guard();
if(!pcbs.length)throw Error("no PCB");
A.projectId=project.uuid;
let current=null;
const onBoard=async()=>{
  if(current!==A.pcbUuid){
    const ready=await openDoc(A.pcbUuid);
    if(!ready.consistent)throw Error("board not ready");
    current=A.pcbUuid;
  }
  await guard();
};
const persist=async()=>{
  await guard();
  if(!await eda.pcb_Document.save())throw Error("pcb save");
  const ok=await barriers(A.projectId);
  if(!ok.persist?.ok||!ok.consistent?.ok)throw Error("save barrier");
};
""" + "\n".join(f"const {k}=async()=>{{\n{v}\n}};" for k,v in {
    "board":active_board(js_ops.PCB_READ), "drc":active_board(js_ops.DRC),
}.items()) + "\n"


SURVEY = r"""
const result=[];
for(const doc of pcbs){
  A.pcbUuid=doc.uuid;
  const pcb=await board();
  await guard();
  result.push({uuid:doc.uuid,pcb,pours:(await eda.pcb_PrimitivePour.getAll()).map(
     v=>({net:v.net,layer:v.layer,primitiveId:v.primitiveId})),drc:await drc()});
}
return {schematics:schemas.length,boards:result};
"""


def survey(index, name):
    job = directory(name)
    job.mkdir(parents=True)
    cli = LcedaCli(tmp=job / "cli")
    data, original = source(cli, index)
    path = clone(job, data)
    print("survey", index, flush=True)
    with editor(cli, path) as visit:
        current = visit("survey", SURVEY)
    save(job / "survey.json", current)
    need(source(cli, index)[1] == original, "archive changed")
    for x in current["boards"]:
        print(index, current["schematics"], x["pcb"]["counts"],
              sum(bool(l["net"]) for l in x["pcb"]["lines"]),
              x["drc"].get("detailed", {}).get("totalCount"), flush=True)


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("name")
    p.add_argument("index", nargs="+", type=int, choices=(0, 2))
    args = p.parse_args()
    for i in args.index:
        survey(i, args.name + str(i))
