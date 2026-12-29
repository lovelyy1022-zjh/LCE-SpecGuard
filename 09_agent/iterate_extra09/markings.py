"""Identity checks on untouched passive markings. Never infer an editable value."""
from decimal import Decimal, InvalidOperation
import re

_NUMBER = r"[0-9]{1,6}(?:\.[0-9]{1,6})?"
_KR = re.compile(rf"({_NUMBER})[kK]R(?: (?:±)?({_NUMBER})%)?")
_CERAMIC = re.compile(rf"({_NUMBER})([pnu])F ({_NUMBER})V (?:C[0O]G(?:/NP0)?|NP0)")
_SERIES = re.compile(r"([A-Z]{1,2}[0-9]{3,4})[A-Z]([1-9][0-9]{2})[JKM]([0-9]{3})[A-Z]{2,4}[0-9]{3}")


def _one(nodes, name):
    result, = (node for node in nodes if node.get("name") == name)
    return result


def _agrees(value, expected):
    return value is None or (expected is not None and Decimal(str(value)) == expected)


def _mark(kind, label, item, family, library):
    if kind == "R" and (match := _KR.fullmatch(label)):
        value = Decimal(match[1]) * 1000
        tol = Decimal(match[2]) if match[2] else None
        if value <= 0 or tol is not None and not 0 < tol <= 100:
            return False
        voltage = None
    elif kind == "C" and (match := _CERAMIC.fullmatch(label)):
        value = Decimal(match[1]) * {"p": 1, "n": 1000, "u": 1000000}[match[2]]
        voltage, tol = Decimal(match[3]), None
        if value <= 0 or not 0 < voltage <= 100000:
            return False
    elif kind == "C" and (match := _SERIES.fullmatch(label)):
        # Bind a structured order code to the independent family field. Do not
        # turn its digits into capacitance or imply a verified vendor rating.
        return (family == item["device"] == match[1] and
                family in re.split(r"[-_ .]", library) and int(match[3]) > 0 and
                item.get("mpn", "") in ("", label) and
                all(item.get(field) is None for field in ("q", "voltage", "tolerance")))
    else:
        return False
    return (not item.get("mpn") and _agrees(item["q"], value) and
            _agrees(item.get("voltage"), voltage) and _agrees(item.get("tolerance"), tol))


def unchanged(doc, ref, item) -> bool:
    """Caller checks no edit, trusted BOM binding, contacts, footprints and other blockers."""
    try:
        if (not re.fullmatch(r"[RC][0-9]+[A-Za-z]?", ref) or item["role"] != "passive" or
                item["dnp"] is not False or item["conflicts"] != [] or item.get("attrs")):
            return False
        label = item["label"]
        if not isinstance(label, str) or not 1 <= len(label) <= 64:
            return False
        sch = doc["sch"]
        part = _one(sch.findall(".//parts/part"), ref)
        element = _one(doc["brd"].findall(".//elements/element"), ref)
        library, family = part.attrib["library"], part.attrib["deviceset"]
        selector = part.get("device", "")
        if (not library or not family or library != element.get("library") or
                part.get("library_urn") != element.get("library_urn") or
                part.get("technology") or item["device"] != family + selector or
                part.get("value") != label or element.get("value") != label or
                not item["package"] or item["package"] != element.get("package")):
            return False
        lib = _one(sch.findall(".//schematic/libraries/library"), library)
        if part.get("library_urn") and lib.get("urn") != part.get("library_urn"):
            return False
        ds = _one(lib.findall("devicesets/deviceset"), family)
        device = _one(ds.findall("devices/device"), selector)
        if (ds.get("prefix") != ref[0] or ds.get("uservalue") != "yes" or
                device.get("package") != item["package"]):
            return False
        for node in (part, element, device):
            if node.get("populate", "yes") != "yes" or node.findall(".//variant"):
                return False
            for attr in node.findall(".//attribute"):
                if attr.get("value") and attr.get("name", "").upper() not in {"NAME", "VALUE"}:
                    return False
                if attr.get("name", "").upper() == "VALUE" and attr.get("value", label) != label:
                    return False
        return _mark(ref[0], label, item, family, library)
    except (AttributeError, KeyError, ValueError, TypeError, InvalidOperation):
        return False
