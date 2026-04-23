from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .config import AppConfig
from .utils.paths import ensure_dir


def localize_table_headers(df: pd.DataFrame, config: AppConfig) -> pd.DataFrame:
    aliases = config.output_column_aliases
    out = df.copy()
    out.columns = [aliases.get(str(col), str(col)) for col in out.columns]
    return out


def write_user_table(df: pd.DataFrame, path: Path | str, config: AppConfig, localize: bool = True) -> Path:
    out_path = Path(path)
    ensure_dir(out_path.parent)
    data = localize_table_headers(df, config) if localize else df
    data.to_csv(out_path, index=False, encoding="utf-8-sig")
    return out_path


def write_text_report(text: str, path: Path | str) -> Path:
    out_path = Path(path)
    ensure_dir(out_path.parent)
    out_path.write_text(str(text) + "\n", encoding="utf-8-sig")
    return out_path


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return to_jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.DataFrame):
        return value.replace({np.nan: None}).to_dict(orient="records")
    if isinstance(value, pd.Series):
        return value.replace({np.nan: None}).to_dict()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def save_json_state(payload: dict[str, Any], path: Path | str) -> Path:
    out_path = Path(path)
    ensure_dir(out_path.parent)
    out_path.write_text(
        json.dumps(to_jsonable(payload), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out_path


def load_json_state(path: Path | str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
