"""Tiny explicit non-array integration fixture. Never included in holdout rates."""
import sys
from pathlib import Path
import tempfile

from functional import review, models, check
from bench import parse_pair, serial, remove, fingerprint, read_pair


def fixture():
    # Separate bias, bus pull-up and pull-down. Only the middle device has a fixed library value.
    def device(name):
        return f"""<deviceset name="{name}" prefix="R"><gates><gate name="G" symbol="R"/></gates>
        <devices><device name="A" package="0603"><connects>
        <connect gate="G" pin="1" pad="1"/><connect gate="G" pin="2" pad="2"/>
        </connects></device></devices></deviceset>"""
    data = [("R1","GEN","10000","VCC","GND"),("R2","4.7KOHM","4.7k","VCC","SDA"),
            ("R3","GEN","100000","SDA","GND")]
    parts, instances, elements = [], [], []
    nets, signals = {}, {}
    for i,(ref,ds,value,a,b) in enumerate(data):
        y = 10 + i*20
        parts.append(f'<part library="L" deviceset="{ds}" device="A" name="{ref}" value="{value}"/>')
        instances.append(f'<instance gate="G" part="{ref}" x="30" y="{y}"/>')
        elements.append(f'<element library="L" package="0603" name="{ref}" value="{value}" x="15" y="{y}"/>')
        for j,net in enumerate([a,b]):
            x = 25+10*j
            u = 14+2*j
            side = 1 if j else -1
            nets.setdefault(net,[]).append(f"""<segment><pinref part="{ref}" pin="{j+1}" gate="G"/>
                <wire x1="{x}" y1="{y}" x2="{x+side*3}" y2="{y}"/>
                <label x="{x+side*3}" y="{y}"/></segment>""")
            signals.setdefault(net,[]).append(f"""<contactref element="{ref}" pad="{j+1}"/>
                <wire layer="1" width="0.2" x1="{u}" y1="{y}" x2="{u+side*4}" y2="{y}"/>""")
    def container(tag, groups):
        return "".join(f'<{tag} name="{key}">{"".join(items)}</{tag}>' for key,items in groups.items())
    sch = f"""<eagle><schematic><libraries><library name="L"><symbols><symbol name="R">
        <pin name="1" x="-5" y="0"/><pin name="2" x="5" y="0"/></symbol></symbols>
        <devicesets>{device("GEN")}{device("4.7KOHM")}</devicesets></library></libraries>
        <parts>{"".join(parts)}</parts><sheets><sheet><instances>{"".join(instances)}</instances>
        <nets>{container("net",nets)}</nets></sheet></sheets></schematic></eagle>"""
    brd = f"""<eagle><board><libraries><library name="L"><packages><package name="0603">
        <smd name="1" layer="1" x="-1" y="0"/><smd name="2" layer="1" x="1" y="0"/>
        </package></packages></library></libraries><elements>{"".join(elements)}</elements>
        <signals>{container("signal",signals)}</signals></board></eagle>"""
    return dict(sch=sch.encode(), brd=brd.encode())


def ordered_attributes(data):
    doc = parse_pair(data)
    for tree in doc.values():
        for x in tree.iter():
            x.attrib = dict(sorted(x.attrib.items()))
    return fingerprint(serial(doc))


def exercise(cards):
    original = fixture()
    doc = parse_pair(original)
    remove(doc, "R2")
    doc["brd"].find(".//element[@name='R3']").set("value","330")
    vcc = doc["brd"].find(".//signal[@name='VCC']")
    vcc.remove(vcc.find("contactref"))
    damaged = serial(doc)
    with tempfile.TemporaryDirectory() as d:
        dest = Path(d)/"out"
        check(not review(original, cards, dest)["findings"] and not dest.exists(), "false alarm")
        limited = review(damaged, cards, dest, limit=2)
        check(limited.get("stop") == "limit" and not dest.exists(), "partial write")
        result = review(damaged, cards, dest)
        check(result["written"] and len(result["steps"]) == 3, "three steps expected")
        saved = read_pair(dest)
        print("strict fingerprint", fingerprint(saved) == fingerprint(original))
        check(ordered_attributes(saved) == ordered_attributes(original), "semantic round trip")
        check(not review(damaged, cards)["written"], "read-only")
        print([s["site"] for s in result["steps"]], result["slots"][0]["test"])


if __name__ == "__main__":
    exercise(models(Path(sys.argv[1])))
