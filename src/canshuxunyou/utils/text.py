from __future__ import annotations

import re


def parse_float(value: object, default: float = float("nan")) -> float:
    if value is None:
        return default
    try:
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return default
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    return text in {"true", "1", "yes", "y", "是", "参与", "运行", "使用"}


def split_reference_lines(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for raw_line in re.split(r"\r\n|\n|\r", text):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        rows.append([part.strip() for part in re.split(r"[,，;；\t]", line)])
    return rows
