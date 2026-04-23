from __future__ import annotations

import re
from pathlib import Path


def package_root() -> Path:
    return Path(__file__).resolve().parents[1]


def repository_root() -> Path:
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "pyproject.toml").exists() or (parent / "main.py").exists():
            return parent
    return current.parents[3]


def ensure_dir(path: Path | str) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def ensure_dirs(paths: list[Path] | tuple[Path, ...]) -> None:
    for path in paths:
        ensure_dir(path)


def sanitize_filename(value: object, fallback: str = "未命名") -> str:
    text = str(value).strip()
    text = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", text)
    text = re.sub(r"\s+", "_", text)
    text = re.sub(r"_+", "_", text).strip("_")
    return text or fallback


def last_path_part(path_value: Path | str) -> str:
    return Path(path_value).name


def normalize_for_compare(path: Path | str) -> str:
    return str(Path(path)).replace("\\", "/").rstrip("/").lower()


def is_under_any_path(path: Path | str, roots: list[Path] | tuple[Path, ...]) -> bool:
    normalized = normalize_for_compare(path)
    for root in roots:
        root_norm = normalize_for_compare(root)
        if normalized == root_norm or normalized.startswith(root_norm + "/"):
            return True
    return False
