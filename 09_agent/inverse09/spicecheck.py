"""Bounded synthetic two-terminal experiments. No board text enters SPICE."""
from functools import lru_cache
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from threading import Lock


RANGE = {"R": (.01, 1e9), "C": (1e-14, .01)}
ROLES = {"R": ("pullup", "pulldown", "series", "divider", "led", "diagnostic"),
         "C": ("decoupling", "bulk", "filter", "coupling", "timing", "diagnostic")}
V = 3.3
_LOCKS = tuple(Lock() for _ in range(64))


# Fixed test limits, independent of the supplied nominal range.
# DC series current or forward voltage can bound the resistance in reverse.
def _led_r(i):
    return (V - 2 * 8.617333262e-5 * 300.15 * math.log1p(i / 1e-18)) / i - 12


def _led_i(r):
    a, b = 0., .3
    for _ in range(75):
        m = (a + b) / 2
        if _led_r(m) > r:
            a = m
        else:
            b = m
    return (a + b) / 2


def _experiment(kind, role, x):
    """Return SPICE circuit, forward prediction, metric limits and inverse per metric."""
    circuit = ["Local passive test", ".options reltol=1e-6 abstol=1e-16 gmin=1e-16 tnom=27", ".temp 27"]
    tests = {}
    duration = 1e-6

    def check(key, what, expected, lower, upper, inverse):
        tests[key] = (what, expected, lower, upper, inverse)

    if kind == "R":
        circuit += ["V1 0 src -3.3", f"R1 src load {x:.17g}"]
        if role == "divider":
            circuit += ["R2 load 0 10k"]
            check("output_v", "find v(load)", V * 1e4 / (1e4 + x), .1, 3.2,
                  lambda v: 1e4 * (V / v - 1))
        elif role == "led":
            circuit += ["D1 load 0 indicator", ".model indicator D(IS=1e-18 N=2 RS=12)"]
            check("led_a", "find i(V1)", _led_i(x), .00015, .012, _led_r)
        else:
            circuit[-1] = f"R1 src 0 {x:.17g}"
            max_i = {"series": .1, "pullup": .005, "pulldown": .005, "diagnostic": None}
            check("drive_a", "find i(V1)", V / x, None, max_i[role], lambda i: V / i)
            if role != "diagnostic":
                # Independent transient copy; static current above is from a separate source.
                down = role == "pulldown"
                c = 20e-12 if role == "series" else 100e-12
                factor = -math.log(.3) * c
                duration = x * factor
                circuit += ["V2 rail 0 3.3", f"R2 {'0' if down else 'rail'} out {x:.17g}",
                            f"C1 out 0 {c:.17g} IC={V if down else 0}"]
                check("edge_s", "when v(out)=" + ("0.99 fall=1" if down else "2.31 rise=1"),
                      duration, None, 1e-6 if role == "series" else 15e-6, lambda t: t / factor)
    elif role in ("decoupling", "bulk", "diagnostic"):
        # Isolated rail: measure time to lose 100 mV under a constant current.
        circuit += ["I1 out 0 20m", f"C1 out 0 {x:.17g} IC=3.3"]
        duration = .1 * x / .02
        check("hold_s", "when v(out)=3.2 fall=1", duration,
              {"decoupling": 1e-7, "bulk": 1e-5, "diagnostic": None}[role],
              None, lambda t: t * .02 / .1)
    else:
        r, slow, fast = {"filter": (1000, 1e-9, .1), "timing": (10000, 1e-6, 10.),
                         "coupling": (10000, 1e-7, 1.)}[role]
        duration = r * x
        circuit += ["V1 src 0 1"]
        if role == "coupling":
            circuit += [f"C1 src out {x:.17g} IC=0", f"R1 out 0 {r}"]
            crossing = "0.3678794411714423 fall=1"
        else:
            circuit += [f"R1 src out {r}", f"C1 out 0 {x:.17g} IC=0"]
            crossing = "0.6321205588285577 rise=1"
        check("tau_s", "when v(out)=" + crossing, duration, slow, fast, lambda t: t / r)
    circuit += [f".tran {duration / 160:.16e} {duration * 2:.16e} uic"]
    for key, (what, *_) in tests.items():
        suffix = f" at={duration:.16e}" if what.startswith("find") else ""
        circuit += [f".meas tran {key} {what}{suffix}"]
    return ("\n".join(circuit + [".end", ""])).encode("ascii"), tests


@lru_cache(maxsize=1)
def _backend():
    # An explicit executable path can select a standalone, locally verified build.
    exe = os.environ.get("INVERSE_NGSPICE") or shutil.which("ngspice")
    cmd = ("wsl.exe", "--exec", exe or "ngspice") if (
        os.name == "nt" and (not exe or exe.startswith("/"))) else (exe or "ngspice",)
    if cmd[0] == "wsl.exe" and exe and exe.endswith("/usr/bin/ngspice"):
        usr = exe[:-len("/bin/ngspice")]
        cmd = ("wsl.exe", "--exec", "env", "LD_LIBRARY_PATH=" + usr + "/lib/x86_64-linux-gnu",
               "SPICE_LIB_DIR=" + usr + "/share/ngspice", "OMP_NUM_THREADS=1", exe)
    p = subprocess.run([*cmd, "-n", "-v"], capture_output=True, check=True, timeout=45)
    version = re.search(rb"ngspice-[\d.]+", p.stdout + p.stderr, flags=re.I)
    if not version:
        raise ValueError("ngspice version")
    return cmd, version[0].decode("ascii")


def _parse(raw, keys):
    text = raw.decode("ascii", "replace")
    # Relocated Debian builds can warn about optional, unused XSPICE .cm modules.
    text = re.sub(r"(?m)^Error: Library /[\w./-]+\.cm couldn't be loaded!\s*$", "", text)
    if re.search(r"aborted|failed|fatal|timestep too small|singular matrix|error:", text, re.I):
        raise ValueError("simulation failed")
    out = {}
    for key in keys:
        hits = re.findall(r"^" + key + r"\s*=\s*([^\s]+)", text, flags=re.M | re.I)
        if len(hits) != 1 or not math.isfinite(float(hits[0])) or float(hits[0]) <= 0:
            raise ValueError("missing or invalid measurement")
        out[key] = float(hits[0])
    return out


def _measure(folder, deck, tests, result, row):
    cmd, version = _backend()
    result["simulator"] = version
    key = sha256(version.encode() + b"\n" + deck).hexdigest()
    row["deck"] = sha256(deck).hexdigest()
    target = folder / (key + ".json")
    # Avoid duplicate cold runs from simultaneous workers sharing one process.
    with _LOCKS[int(key[:2], 16) % len(_LOCKS)]:
        return _cached(target, key, cmd, deck, tests, result, row)


def _cached(target, key, cmd, deck, tests, result, row):
    folder = target.parent
    if target.is_file():
        item = json.loads(target.read_bytes())
        if item["key"] != key:
            raise ValueError("cache key mismatch")
        raw = bytes.fromhex(item["output"])
        if sha256(raw).hexdigest() != item["digest"]:
            raise ValueError("cache digest mismatch")
        row["cached"] = True
        result["cacheHits"] += 1
        return _parse(raw, tests)
    row["cached"] = False
    result["runs"] += 1
    process = subprocess.run([*cmd, "-n", "-b"], input=deck, capture_output=True,
                             timeout=30, check=True)
    raw = process.stdout + process.stderr
    out = _parse(raw, tests)
    # Atomic publication permits sharing one cache between requests.
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode="w", encoding="ascii") as f:
        json.dump(dict(key=key, digest=sha256(raw).hexdigest(), output=raw.hex()), f)
    os.replace(f.name, target)
    return out


def _limits(kind, tests):
    lo, hi = RANGE[kind]
    for key, (_, _, lower, upper, inverse) in tests.items():
        # Driver/LED current and divider output decrease with resistance.
        if key in ("drive_a", "led_a", "output_v"):
            lower, upper = upper, lower
        if lower is not None:
            lo = max(lo, inverse(lower))
        if upper is not None:
            hi = min(hi, inverse(upper))
    return [lo, hi]


def _inside(num, low, high, tol=1e-12):
    return ((low is None or low * (1 - tol) <= num)
            and (high is None or high * (1 + tol) >= num))


def _number(x):
    return type(x) in (int, float) and 0 <= x <= 1e99


def evaluate(kind: str, values: list[float], role: str, lo: float, hi: float, folder: Path) -> dict:
    """Return every compatible nominal value. A singleton is not proof of identity."""
    report = dict(allowed=[], runs=0, cacheHits=0, results=[], diagnosticOnly=role == "diagnostic",
                  complete=False)
    if (type(kind) is not str or kind not in ROLES or role not in ROLES[kind]
            or not _number(lo) or not _number(hi) or lo > hi or hi <= 0
            or type(values) is not list or not 1 <= len(values) <= 12
            or not all(_number(v) for v in values)):
        report["error"] = "invalid_input"
        return report
    report.update(role=role, kind=kind, bounds=[lo, hi])
    for v in dict.fromkeys(map(float, values)):
        row = dict(value=v, passed=False)
        report["results"].append(row)
        if not RANGE[kind][0] <= v <= RANGE[kind][1]:
            row["reason"] = "outside_simulator_range"
            continue
        deck, tests = _experiment(kind, role, v)
        report["inverse"] = limits = _limits(kind, tests)
        row["analytic"] = {k: x[1] for k, x in tests.items()}
        row["targets"] = {k: [x[2], x[3]] for k, x in tests.items()}
        try:
            measured = row["measured"] = _measure(Path(folder), deck, tests, report, row)
            analytic_ok = all(_inside(expected, a, b) for _, expected, a, b, _ in tests.values())
            if (analytic_ok != _inside(v, *limits)
                    or not all(math.isclose(measured[k], expected, rel_tol=.001)
                               for k, (_, expected, *_) in tests.items())):
                raise ValueError("inconsistent evidence")
            if not _inside(v, lo, hi):
                row["reason"] = "outside_supplied_bounds"
            elif not analytic_ok:
                row["reason"] = "fixture_limit"
            elif not all(_inside(measured[k], a, b, .001) for k, (_, _, a, b, _) in tests.items()):
                row["reason"] = "measurement_limit"
            else:
                row.update(passed=True, reason="diagnostic_only" if report["diagnosticOnly"] else "pass")
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            row["reason"] = report["error"] = "verification_failed_" + type(error).__name__
            return report
    report.update(complete=True, allowed=[r["value"] for r in report["results"] if r["passed"]])
    return report
