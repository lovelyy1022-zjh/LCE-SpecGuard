# -*- coding: utf-8 -*-
"""测试工程注册表读取器。

`createProject` 要求工程名唯一，因此实际目录名带时间戳（如 `case1_clean_mcu_1796821930`）。
所有脚本一律经本注册表定位工程，不写死路径。
"""

from __future__ import annotations

import json
from pathlib import Path

REGISTRY = Path(__file__).resolve().parent / "projects_registry.json"


def load() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def save(data: dict) -> None:
    REGISTRY.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def case(name: str) -> dict:
    data = load()
    if name not in data["cases"]:
        raise KeyError(f"注册表里没有 {name}；已有: {sorted(data['cases'])}")
    return data["cases"][name]


def project_name(name: str) -> str:
    info = case(name)
    if not info.get("projectName"):
        raise ValueError(f"{name} 尚未构建（projectName 为空）")
    return info["projectName"]


def update(name: str, **fields) -> dict:
    data = load()
    data["cases"][name].update(fields)
    save(data)
    return data["cases"][name]
