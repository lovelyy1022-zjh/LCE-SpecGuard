"""Test-only source attestations for post-trial fixes after ae9d244.

The real trial locks must still reject development code. Never use this helper
in a trial, scorer, or manifest generator. Each transition binds both hashes.
"""
from pathlib import Path
from hashlib import sha256

ROOT = Path(__file__).resolve().parents[2]
CHANGES = {
    "09_agent/graph09/score_graph.py": (
        "1cc53cd1aac4046cc3313f668363a14c4319c061f7b2c451d7aa94a7c9860257",
        "6f4be813835c801da226399f3ace8c146877246c7a2c2dd22e2ede5596def849",
    ),
    "09_agent/scale09/review_scale.py": (
        "dec956aee282b094c5950bdc858c07f7d327c65ce064694835ec0712aa283bcf",
        "47e970381dc381f0016e3498f533358804ba9496fc2e1356bc1b5e9897609b27",
    ),
    "09_agent/scale09/split_scale.py": (
        "0345350f1ea31e1e677a42faa4854d75f604f16a2e7b6d3de737f90a59cc8815",
        "ab073c445dd8a062d7af3f09479fb28f21bbcf304620db688118ef681a58ca9c",
    ),
    "src/lce_specguard/review07.py": (
        "3605edd1f35fb407d309ae8ac26245bcec0f892e830cbceafdca82f7b9197ea4",
        "316bf8c401ba532fcace147a9b38287151c3a941ac6768475d4f73937803f504",
    ),
    "src/lce_specguard/review08.py": (
        "c480d7af28736a1319bf88497ffecd6906109d6669927f6c5083a6fedeb43956",
        "861c1cf77000332a74119b681f55130d1c86b0cc5103410e542989b06a605d8d",
    ),
    "src/lce_specguard/review_report08.py": (
        "718e9cfcf1751e91551df9a149bef2573c2745b11b974d505bb314360fc4cee6",
        "3f9c4754d41224d0ae58c9bf2b830f6f0ca58f70a42b021d30666e906f1d2c99",
    ),
    "src/lce_specguard/trusted_report.py": (
        "0919bad0b2d924843f885277c421274ae7f201fb643dc8b765b1b1ce969316f6",
        "aa36a9bf08bdf7615476334b3571f476a096691556511f519adc829c927ca9ce",
    ),
}
ADDED = {
    "src/lce_specguard/operation_result.py": "7d0451def788aee40ae7264462118181e4dcb868ad8b704251e81f9ce3c1aaba",
    "09_agent/scale09/answer_scale.py": "a2e41792d8df04e7ab9e6078e786121805a18faa02f51951ffd973cf91e31a44",
}


def post_trial(frozen):
    """Expected development sources, retaining every unrelated historical digest."""
    expected = frozen.copy()
    for name, (measured, current) in CHANGES.items():
        if name in frozen:
            assert frozen[name] == measured, f"unexpected original digest for {name}"
            expected[name] = current
    for name, digest in ADDED.items():
        content = (ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        assert sha256(content).hexdigest() == digest, f"dependency drift for {name}"
    return expected
