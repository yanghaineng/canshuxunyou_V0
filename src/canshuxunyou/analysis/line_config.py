from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..config import AppConfig
from ..models import ModuleSpec
from ..utils.paths import sanitize_filename
from ..utils.text import parse_bool, parse_float, split_reference_lines


LINE_COLUMNS = [
    "LineId",
    "Element",
    "LineCenter",
    "PeakLeft",
    "PeakRight",
    "BgLeft1",
    "BgRight1",
    "BgLeft2",
    "BgRight2",
    "UseForOptimization",
    "Weight",
    "IsOptional",
    "Notes",
]


def default_line_config(module_spec: ModuleSpec | None = None) -> pd.DataFrame:
    centers = np.array([393.366, 396.847, 404.581, 518.360], dtype=float)
    rows = []
    for line_id, element, center, peak_half, bg_inner, bg_outer in zip(
        ["Ca_393", "Ca_397", "Fe_405", "Mg_518"],
        ["Ca", "Ca", "Fe", "Mg"],
        centers,
        [0.18, 0.18, 0.20, 0.25],
        [0.45, 0.45, 0.50, 0.55],
        [0.80, 0.80, 0.90, 1.00],
        strict=True,
    ):
        rows.append(
            {
                "LineId": line_id,
                "Element": element,
                "LineCenter": center,
                "PeakLeft": center - peak_half,
                "PeakRight": center + peak_half,
                "BgLeft1": center - bg_outer,
                "BgRight1": center - bg_inner,
                "BgLeft2": center + bg_inner,
                "BgRight2": center + bg_outer,
                "UseForOptimization": True,
                "Weight": 1.0,
                "IsOptional": True,
                "Notes": "内置示例窗，仅用于占位；需按实际仪器与元素线修正。",
            }
        )
    return pd.DataFrame(rows, columns=LINE_COLUMNS)


def read_line_config(file_path: Path | str) -> pd.DataFrame:
    path = Path(file_path)
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xls"}:
        try:
            df = pd.read_excel(path, sheet_name="手动填写区")
        except ValueError:
            df = pd.read_excel(path)
    else:
        df = pd.read_csv(path)
    missing = [col for col in LINE_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"谱线配置缺少列：{', '.join(missing)}")
    out = df[LINE_COLUMNS].copy()
    for col in ["LineCenter", "PeakLeft", "PeakRight", "BgLeft1", "BgRight1", "BgLeft2", "BgRight2", "Weight"]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out["UseForOptimization"] = out["UseForOptimization"].map(parse_bool)
    out["IsOptional"] = out["IsOptional"].map(parse_bool)
    out["LineId"] = out["LineId"].astype(str)
    out["Element"] = out["Element"].astype(str)
    out["Notes"] = out["Notes"].fillna("").astype(str)
    return validate_line_config(out)


def reference_library(config: AppConfig) -> pd.DataFrame:
    path = config.reference_line_library_csv
    if not path.exists():
        return pd.DataFrame(columns=["元素", "名称", "波长", "默认谱线"])
    df = pd.read_csv(path, encoding="utf-8-sig")
    if "波长" in df.columns:
        df["波长"] = pd.to_numeric(df["波长"], errors="coerce")
    return df


def recommended_reference_rows(config: AppConfig, mean_preview: dict[str, np.ndarray], max_rows: int | None = None) -> pd.DataFrame:
    library = reference_library(config)
    if library.empty or "波长" not in library.columns:
        return pd.DataFrame()
    w = np.asarray(mean_preview["Wavelength"], dtype=float)
    lo, hi = float(np.nanmin(w)), float(np.nanmax(w))
    candidates = library[(library["波长"] >= lo) & (library["波长"] <= hi)].copy()
    candidates = candidates.sort_values(["元素", "波长"], kind="stable").reset_index(drop=True)
    if max_rows is not None:
        candidates = candidates.head(max_rows)
    return candidates


def parse_reference_text(text: str) -> list[dict[str, object]]:
    rows = []
    for idx, parts in enumerate(split_reference_lines(text), start=1):
        if len(parts) < 2:
            raise ValueError(f"参考波长谱线第 {idx} 行格式错误。至少需要：元素,参考波长nm。")
        rows.append(
            {
                "Use": True,
                "Element": parts[0],
                "ReferenceWavelength": parse_float(parts[1]),
                "MatchHalfWidth": parse_float(parts[2], 0.30) if len(parts) > 2 else 0.30,
                "PeakHalfWidth": parse_float(parts[3], 0.20) if len(parts) > 3 else 0.20,
                "BgInner": parse_float(parts[4], 0.45) if len(parts) > 4 else 0.45,
                "BgOuter": parse_float(parts[5], 0.85) if len(parts) > 5 else 0.85,
                "Weight": parse_float(parts[6], 1.00) if len(parts) > 6 else 1.00,
            }
        )
    return rows


def match_reference_wavelength(
    mean_preview: dict[str, np.ndarray],
    reference_wavelength: float,
    match_half_width: float,
) -> tuple[float, str]:
    w = np.asarray(mean_preview["Wavelength"], dtype=float)
    y = np.asarray(mean_preview["Intensity"], dtype=float)
    mask = (w >= reference_wavelength - match_half_width) & (w <= reference_wavelength + match_half_width) & np.isfinite(y)
    if int(np.sum(mask)) < 3:
        return reference_wavelength, f"参考波长 {reference_wavelength:.6g} nm 附近点数不足，直接使用参考波长。"
    x_local = w[mask]
    y_local = y[mask]
    center = float(x_local[int(np.nanargmax(y_local))])
    note = f"参考波长 {reference_wavelength:.6g} nm，匹配半宽 {match_half_width:.3g} nm，自动匹配峰位 {center:.6g} nm。"
    return center, note


def build_line_config_from_reference_rows(
    rows: list[dict[str, object]],
    mean_preview: dict[str, np.ndarray],
) -> pd.DataFrame:
    out_rows: list[dict[str, object]] = []
    for idx, row in enumerate(rows, start=1):
        if not parse_bool(row.get("Use", True)):
            continue
        element = str(row.get("Element", "Line")).strip() or "Line"
        ref = parse_float(row.get("ReferenceWavelength"))
        if not np.isfinite(ref):
            raise ValueError(f"参考波长谱线配置第 {idx} 行参考波长无效。")
        match_half = parse_float(row.get("MatchHalfWidth"), 0.30)
        peak_half = parse_float(row.get("PeakHalfWidth"), 0.20)
        bg_inner = parse_float(row.get("BgInner"), 0.45)
        bg_outer = parse_float(row.get("BgOuter"), 0.85)
        weight = parse_float(row.get("Weight"), 1.00)
        if not np.isfinite(match_half) or match_half <= 0:
            match_half = 0.30
        if not np.isfinite(peak_half) or peak_half <= 0:
            peak_half = 0.20
        if not np.isfinite(bg_inner) or bg_inner <= peak_half:
            bg_inner = max(peak_half * 2.0, 0.45)
        if not np.isfinite(bg_outer) or bg_outer <= bg_inner:
            bg_outer = bg_inner + max(peak_half * 2.0, 0.35)
        if not np.isfinite(weight) or weight <= 0:
            weight = 1.00
        center, note = match_reference_wavelength(mean_preview, ref, match_half)
        out_rows.append(
            {
                "LineId": sanitize_filename(f"{element}_{ref:.4f}"),
                "Element": element,
                "LineCenter": center,
                "PeakLeft": center - peak_half,
                "PeakRight": center + peak_half,
                "BgLeft1": center - bg_outer,
                "BgRight1": center - bg_inner,
                "BgLeft2": center + bg_inner,
                "BgRight2": center + bg_outer,
                "UseForOptimization": True,
                "Weight": weight,
                "IsOptional": False,
                "Notes": note,
            }
        )
    if not out_rows:
        raise ValueError("未选择任何参考波长谱线。请至少填写一条参考波长。")
    return validate_line_config(pd.DataFrame(out_rows, columns=LINE_COLUMNS))


def validate_line_config(line_config: pd.DataFrame) -> pd.DataFrame:
    missing = [col for col in LINE_COLUMNS if col not in line_config.columns]
    if missing:
        raise ValueError(f"谱线配置缺少列：{', '.join(missing)}")
    out = line_config[LINE_COLUMNS].copy()
    out["UseForOptimization"] = out["UseForOptimization"].map(parse_bool)
    out["IsOptional"] = out["IsOptional"].map(parse_bool)
    out = out[out["UseForOptimization"] | out["IsOptional"]].reset_index(drop=True)
    if out.empty:
        raise ValueError("谱线配置为空。")
    numeric_cols = ["LineCenter", "PeakLeft", "PeakRight", "BgLeft1", "BgRight1", "BgLeft2", "BgRight2", "Weight"]
    for col in numeric_cols:
        out[col] = pd.to_numeric(out[col], errors="coerce")
        if out[col].isna().any():
            raise ValueError(f"谱线配置列 {col} 存在非数值或空值。")
    if (out["PeakLeft"] >= out["PeakRight"]).any():
        raise ValueError("谱线配置中存在 PeakLeft >= PeakRight。")
    if (out["Weight"] <= 0).any():
        raise ValueError("谱线配置中 Weight 必须为正数。")
    out["LineId"] = out["LineId"].astype(str).map(sanitize_filename)
    out["Element"] = out["Element"].astype(str)
    out["Notes"] = out["Notes"].fillna("").astype(str)
    return out
