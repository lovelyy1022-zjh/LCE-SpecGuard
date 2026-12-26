"""Read-only ideal DC logic for driven nets and three specific input functions.

The graph contains explicit logical levels, not physical supply voltages. A caller
must establish power, interface compatibility and the operating point separately.
TLC555 samples here are for a common TRIG/THRES node, in integer millivolts.
"""
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Inverter:
    ref: str
    channel: int
    source: str
    output: str


def _name(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def _unknown(reason, checks):
    return dict(status="unknown", answer=None, reason=reason, checks=checks)


class LogicGraph:
    """Trace a single input back to a known level, preserving branch evidence."""

    def __init__(self, rails: Mapping[str, int | None], gates: Iterable[Inverter]):
        self._rails = dict(rails)
        for net, level in self._rails.items():
            if not _name(net) or (level is not None and
                                  (type(level) is not int or level not in (0, 1))):
                raise ValueError("invalid logic level declaration")
        self._drivers = defaultdict(list)
        self._channels = Counter()
        self._devices = set()
        for g in gates:
            if (not isinstance(g, Inverter) or not _name(g.ref)
                    or type(g.channel) is not int or g.channel < 1
                    or not _name(g.output) or not isinstance(g.source, str)):
                raise ValueError("invalid inverter declaration")
            self._devices.add(g.ref)
            self._channels[g.ref, g.channel] += 1
            self._drivers[g.output].append(g)

    def _trace(self, net):
        # Walk only the consumer's dependency chain. A cycle on an unrelated
        # branch has no bearing on this result. Unwind in signal-flow order.
        path, seen = [], set()
        level, reason = None, None
        while True:
            drivers = self._drivers.get(net, ())
            if not net:
                reason = "unconnected"
            elif net in seen:
                reason = "feedback"
            elif len(drivers) + (net in self._rails) > 1:
                reason = "multiple_drivers"
            elif net in self._rails:
                level = self._rails[net]
                if level is None:
                    reason = "unknown_source"
            elif not drivers:
                reason = "floating"
            elif self._channels[drivers[0].ref, drivers[0].channel] != 1:
                reason = "duplicate_channel"
            else:
                seen.add(net)
                path.append(drivers[0])
                net = drivers[0].source
                continue
            break

        start = dict(kind="rail" if reason is None else "unresolved", net=net, level=level)
        if reason:
            start.update(reason=reason, drivers=[f"{g.ref}.{g.channel}Y" for g in drivers],
                         declaredRail=net in self._rails)
        checks = [start]
        for g in reversed(path):
            output = 1 - level if level is not None else None
            checks.append(dict(kind="not", ref=g.ref, channel=g.channel,
                               inputNet=g.source, inputLevel=level, net=g.output, level=output))
            level = output
        return level, reason, checks

    def evaluate(self, part: str, net: str, *, ref: str, i2c=False,
                 node_mv: int | None = None, control_mv: int | None = None) -> dict:
        """Resolve a selected device input. Always return JSON-compatible evidence."""
        if not _name(part) or not _name(ref) or not isinstance(net, str):
            return _unknown("invalid_query", [dict(kind="query", valid=False)])
        pin = {"BME280": "SDO", "TP4056": "CE", "TLC555": "RESET"}.get(part)
        target = dict(kind="input", ref=ref, part=part, pin=pin, net=net)
        if pin is None:
            return _unknown("unsupported_part", [target])
        if ref in self._devices:
            return _unknown("conflicting_part_identity", [target])
        level, reason, checks = self._trace(net)
        target["level"] = level
        checks.append(target)
        if reason:
            return _unknown(reason, checks)

        if part == "BME280":
            target["i2c"] = i2c is True
            if i2c is not True:
                return _unknown("i2c_mode_unconfirmed", checks)
            target["rule"] = "SDO sets bit 0 of the seven-bit address"
            answer = hex(0x76 | level)
        elif part == "TP4056":
            target["rule"] = "active-high charge enable"
            answer = "允许" if level else "禁止"
        elif level == 0:
            target["rule"] = "RESET low overrides both comparators"
            answer = "低"
        else:
            if (type(node_mv) is not int or type(control_mv) is not int
                    or node_mv < 0 or control_mv <= 0):
                return _unknown("missing_or_invalid_sample", checks)
            target.update(node_mV=node_mv, control_mV=control_mv)
            if 2 * node_mv < control_mv:
                target["rule"] = "2 * TRIG < CONT"
                answer = "高"
            elif node_mv > control_mv:
                target["rule"] = "THRES > CONT"
                answer = "低"
            else:
                target["rule"] = "threshold boundary or latch memory"
                return _unknown("previous_state_required", checks)
        target["answer"] = answer
        return dict(status="resolved", answer=answer, checks=checks)
