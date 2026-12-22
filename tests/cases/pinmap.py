# -*- coding: utf-8 -*-
"""严格器件引脚映射（任务书 01：禁止猜测引脚）。

规则
----
- 只能按**引脚名**（pinName）或**引脚号 + 期望引脚名**定位引脚。
- 引脚缺失、重名（同一名字多于一个且未用引脚号区分）、引脚号与引脚名
  不符——立即抛 :class:`PinMapError` 停止构建，绝不退回首脚/末脚，
  绝不按 ``pins`` 数组位置推断功能。
- 所有期望值来自器件手册/编辑器引脚信息（如 STM32F103C8 的
  PB6=I2C1_SCL、PB7=I2C1_SDA，BME280 的 SDI/SCK/CSB/SDO），
  并在 :mod:`build_case1` 的连接表里逐项写死以便审计。
"""

from __future__ import annotations


class PinMapError(RuntimeError):
    """引脚映射不满足显式期望（缺失 / 重名 / 角色不符）。"""


def strict_pin(placed: dict, designator: str, pin_name: str,
               pin_number: str | int | None = None) -> dict:
    """按引脚名（唯一）或引脚号+引脚名定位单个引脚，找不到即报错。

    ``placed`` 是 ``CaseBuilder.placed``（位号 -> 放置结果，含 pins 与
    每个引脚的 pinNumber/pinName，来自编辑器 getGeometry）。
    """
    if designator not in placed:
        raise PinMapError(f"器件 {designator} 未放置，无法定位引脚 {pin_name!r}")
    pins = placed[designator].get("pins") or []
    if not pins:
        raise PinMapError(f"器件 {designator} 无引脚信息（getGeometry 为空），无法定位 {pin_name!r}")
    by_name = [p for p in pins if str(p.get("pinName")) == str(pin_name)]
    if pin_number is not None:
        by_number = [p for p in pins if str(p.get("pinNumber")) == str(pin_number)]
        if not by_number:
            raise PinMapError(
                f"{designator} 不存在引脚号 {pin_number}（期望对应 {pin_name!r}）；"
                f"实际引脚号: {[p.get('pinNumber') for p in pins]}")
        pin = by_number[0]
        if str(pin.get("pinName")) != str(pin_name):
            raise PinMapError(
                f"{designator}.{pin_number} 引脚名不符：期望 {pin_name!r}，"
                f"实际 {pin.get('pinName')!r}（角色不符，停止构建）")
        if len(by_number) > 1:
            raise PinMapError(f"{designator} 引脚号 {pin_number} 重复出现 {len(by_number)} 次")
        return pin
    if not by_name:
        raise PinMapError(
            f"{designator} 找不到引脚名 {pin_name!r}（禁止按数组位置猜测）；"
            f"实际引脚名: {[p.get('pinName') for p in pins]}")
    if len(by_name) > 1:
        raise PinMapError(
            f"{designator} 引脚名 {pin_name!r} 出现 {len(by_name)} 次"
            f"（{[p.get('pinNumber') for p in by_name]}），"
            "必须在连接表里用引脚号显式区分，禁止任选其一")
    return by_name[0]


def strict_pin_number(placed: dict, designator: str, pin_name: str,
                      pin_number: str | int | None = None) -> str:
    return str(strict_pin(placed, designator, pin_name, pin_number)["pinNumber"])


def require_absent(placed: dict, designator: str, why: str) -> None:
    """注入型缺陷要求某器件不存在；存在即构建逻辑矛盾，立即报错。"""
    if designator in placed:
        raise PinMapError(f"{why}：器件 {designator} 不应被放置，但构建流程已放置它")
