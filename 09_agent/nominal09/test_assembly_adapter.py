"""No live network, blind designs, vendor lookups or original boards are required."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest


spec = spec_from_file_location("independent_assembly_csv", Path(__file__).with_name("assembly_adapter.py"))
adapter = module_from_spec(spec)
spec.loader.exec_module(adapter)

HEAD = "Component Type,Value,Designator,Footprint,Part Details\r\n"
ALT = "Qty,Value,Digikey,Device,Package,Parts,Description,\r\n"


def parse(*entries, header=HEAD):
    return adapter.load((header + "\r\n".join(entries)).encode("utf-8-sig"))


def test_assembly_resistance_and_capacitance():
    rows = parse("SMT Resistor,5.1K,R7 R15,M0805,RC0805FR-075K1L",
                 "SMT Capacitor,10µF,C99,C0805,GRM21BR61C106KE15K",
                 "SMT Resistor,Zero Ohm,R5,R1210,RMCF1210ZT0R00",
                 "Connector,USB,J1,FOO,1234",
                 "SMT Capacitor,10nF,C8,C0805,",
                 "SMT Capacitor,100nF,X3 C12,C0805,GRM123")
    assert set(rows) == {"R7", "R15", "C99", "R5"}
    assert rows["R7"] == rows["R15"] == {"q": 5100.0, "mpn": "RC0805FR-075K1L"}
    assert rows["R7"] is not rows["R15"]
    assert rows["R5"]["q"] == 0.0
    assert rows["C99"]["q"] == 10_000_000.0


def test_exact_distributor_identifiers():
    rows = parse('2,0.1uF,276-CL10B104KB8NNNLCT-ND,MLCC,603,"C11, C72",Capacitor,',
                 '1,10K,RMCF0805JG10K0CT-ND,R-US,R0805,R54,"RESISTOR, symbol",',
                 '1,10K,RMCF0805JG10K0XX-ND,R-US,R0805,R511,Resistor,', header=ALT)
    assert set(rows) == {"C11", "C72", "R54"}
    assert rows["C11"] == rows["C72"] == {"q": 100_000.0, "mpn": "CL10B104KB8NNNL"}
    assert rows["R54"] == {"q": 10_000.0, "mpn": "RMCF0805JG10K0"}


@pytest.mark.parametrize("bad", ["10", "10m", "0.5uF", "1k/2k", "NaN", "5.1KiΩ", "-10Ω",
                                 "DNP", "10K DNP", "4K7", "1E6", "∞"])
def test_not_a_single_resistance(bad):
    assert not parse(f"SMT Resistor,{bad},R1,M0805,XY123")


@pytest.mark.parametrize("bad", ["1", "1U", "0pF", "10K", "100nf/1uf", "10MF", "DNI"])
def test_bad_capacitor_units(bad):
    assert not parse(f"SMT Capacitor,{bad},C12,C0603,XYZ123")


@pytest.mark.parametrize("bad", ["DNP", "NOT_FITTED", "DNF", "X01/Y01", "=XX12", "X01 Y02"])
def test_ambiguous_part(bad):
    assert not parse(f"SMT Resistor,1K,R1,M0805,{bad}")


def test_ambiguous_refs():
    for alternate in ("SMT Resistor,2K,R1,M0805,XY999",
                      "SMT Resistor,1K,R1,M0805,XY123",
                      "SMT Resistor,1K,R1,M0805,DNP"):
        assert parse("SMT Resistor,1K,R1 R2,M0805,XY123", alternate) == {
            "R2": {"q": 1000.0, "mpn": "XY123"}
        }
    assert not parse("SMT Resistor,1K,R1 R1,M0805,XY123")
    assert not parse("SMT Resistor,1K,R1 C1,M0805,XY123")
    assert not parse("SMT Capacitor,10K,R1,M0805,XY123")


@pytest.mark.parametrize("input_row", [
    '2,10K,RMCF0805JG10K0CT-ND,R-US,R0805,R54,Resistor,',
    '1,20K,RMCF0805JG10K0CT-ND,R-US,R0805,R54,Resistor,',
    '1,10K,RMCF0805JG10K0CT-ND,R-US,R0603,R54,Resistor,',
    '1,10K,RMCF0805JG10K0CT-ND,R-US,R0805,R54,Do not populate,',
])
def test_quantity_nominal_package_and_installation(input_row):
    assert not parse(input_row, header=ALT)


@pytest.mark.parametrize("raw", [b"", b"bad header", b"\xff", b"\x00", HEAD.encode()+b"bad,columns",
                                HEAD.encode()+b"SMT Resistor,1K,R1-R4,R0805,XY123"])
def test_bad_file(raw):
    with pytest.raises(ValueError):
        adapter.load(raw)

