from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from ..analysis.detection import find_spectra_files, resolve_source_info
from ..config import AppConfig
from ..models import SpectraGroup
from ..state import write_user_table
from ..utils.paths import ensure_dir, sanitize_filename

LayoutCallback = Callable[[np.ndarray, Path], dict[str, object]]


def _drop_empty_numeric_rows_cols(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=float)
    if matrix.ndim != 2:
        raise ValueError("光谱文件没有形成二维数值矩阵。")
    matrix = matrix[~np.all(~np.isfinite(matrix), axis=1), :]
    matrix = matrix[:, ~np.all(~np.isfinite(matrix), axis=0)]
    return matrix


def read_numeric_matrix(file_path: Path | str) -> np.ndarray:
    path = Path(file_path)
    attempts = (
        {"sep": None, "engine": "python", "header": None, "comment": "#"},
        {"sep": r"\s+", "engine": "python", "header": None, "comment": "#"},
        {"sep": ",", "engine": "python", "header": None, "comment": "#"},
        {"sep": "\t", "engine": "python", "header": None, "comment": "#"},
    )
    last_error: Exception | None = None
    for kwargs in attempts:
        try:
            df = pd.read_csv(path, **kwargs)
            numeric = df.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
            numeric = _drop_empty_numeric_rows_cols(numeric)
            if numeric.size:
                return numeric
        except Exception as exc:  # pragma: no cover - exercised by fallback attempts
            last_error = exc
    if last_error is not None:
        raise ValueError(f"读取光谱文件失败：{path}。原因：{last_error}") from last_error
    raise ValueError(f"光谱文件没有可用数值数据：{path}")


def is_likely_wavelength(values: np.ndarray) -> bool:
    v = np.asarray(values, dtype=float).ravel()
    v = v[np.isfinite(v)]
    if v.size < 10:
        return False
    dv = np.diff(v)
    mono_frac = max(float(np.mean(dv > 0)), float(np.mean(dv < 0)))
    range_v = float(np.max(v) - np.min(v))
    median_step = float(np.nanmedian(np.abs(dv)))
    return mono_frac > 0.90 and range_v > 5 and median_step > 0


def normalize_spectra_layout(
    raw: np.ndarray,
    file_path: Path | str,
    read_spec: dict[str, object] | None = None,
    layout_callback: LayoutCallback | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, object]]:
    path = Path(file_path)
    matrix = _drop_empty_numeric_rows_cols(raw)
    if matrix.shape[0] < 3 or matrix.shape[1] < 2:
        raise ValueError(f"文件数值矩阵尺寸过小，无法识别波长和强度列：{path}")
    spec = dict(read_spec or {"Mode": "auto", "WavelengthColumn": None})
    first_col = matrix[:, 0]
    first_row = matrix[0, :]
    col_likely = is_likely_wavelength(first_col)
    row_likely = is_likely_wavelength(first_row)

    mode = str(spec.get("Mode", "auto"))
    if mode == "firstColumn" and spec.get("WavelengthColumn") is not None:
        idx = int(spec["WavelengthColumn"])
        wavelength = matrix[:, idx]
        spectra = np.delete(matrix, idx, axis=1)
    elif mode == "firstRow":
        wavelength = matrix[0, :]
        spectra = matrix[1:, :].T
    elif col_likely and not row_likely:
        wavelength = first_col
        spectra = matrix[:, 1:]
        spec = {"Mode": "firstColumn", "WavelengthColumn": 0}
    elif row_likely and not col_likely:
        wavelength = first_row
        spectra = matrix[1:, :].T
        spec = {"Mode": "firstRow", "WavelengthColumn": None}
    else:
        if layout_callback is None:
            wavelength = first_col
            spectra = matrix[:, 1:]
            spec = {"Mode": "firstColumn", "WavelengthColumn": 0, "Note": "布局不确定，非交互模式默认第一列为波长。"}
        else:
            chosen = layout_callback(matrix, path)
            chosen_mode = str(chosen.get("Mode", "firstColumn"))
            if chosen_mode == "firstRow":
                wavelength = matrix[0, :]
                spectra = matrix[1:, :].T
                spec = {"Mode": "firstRow", "WavelengthColumn": None}
            else:
                idx = int(chosen.get("WavelengthColumn", 0))
                wavelength = matrix[:, idx]
                spectra = np.delete(matrix, idx, axis=1)
                spec = {"Mode": "firstColumn", "WavelengthColumn": idx}

    wavelength = np.asarray(wavelength, dtype=float).ravel()
    spectra = np.asarray(spectra, dtype=float)
    order = np.argsort(wavelength)
    wavelength = wavelength[order]
    spectra = spectra[order, :]
    valid_rows = np.isfinite(wavelength)
    wavelength = wavelength[valid_rows]
    spectra = spectra[valid_rows, :]
    keep_cols = ~np.all(~np.isfinite(spectra), axis=0)
    spectra = spectra[:, keep_cols]
    if wavelength.size == 0 or spectra.size == 0:
        raise ValueError(f"布局归一化后没有有效光谱：{path}")
    return wavelength, spectra, spec


def align_spectra_to_base(
    wavelength: np.ndarray,
    spectra: np.ndarray,
    base_wavelength: np.ndarray,
    config: AppConfig,
) -> tuple[np.ndarray, str]:
    w = np.asarray(wavelength, dtype=float).ravel()
    base = np.asarray(base_wavelength, dtype=float).ravel()
    if w.size == base.size and np.nanmax(np.abs(w - base)) < 1e-9:
        return spectra, ""
    lo = max(float(np.nanmin(w)), float(np.nanmin(base)))
    hi = min(float(np.nanmax(w)), float(np.nanmax(base)))
    overlap = max(0.0, hi - lo) / max(np.finfo(float).eps, float(np.nanmax(base) - np.nanmin(base)))
    if overlap < config.interp_overlap_min_fraction:
        raise ValueError(f"波长轴重叠不足，无法合并。重叠比例 {overlap:.2f}。")
    aligned = np.empty((base.size, spectra.shape[1]), dtype=float)
    for idx in range(spectra.shape[1]):
        aligned[:, idx] = np.interp(base, w, spectra[:, idx])
    return aligned, f"波长轴已插值到基准轴，重叠比例 {overlap:.2f}。"


def empty_invalid_report() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "GroupId",
            "GroupPath",
            "SampleGroupName",
            "ParameterValue",
            "ParameterUnit",
            "SpectrumIndex",
            "ReplacementIndex",
            "Status",
            "Message",
        ]
    )


def replace_invalid_spectra(spectra: np.ndarray) -> tuple[np.ndarray, pd.DataFrame]:
    data = np.asarray(spectra, dtype=float).copy()
    bad = np.any(~np.isfinite(data), axis=0)
    if not np.any(bad):
        return data, empty_invalid_report()
    if np.all(bad):
        raise ValueError("某参数组全部光谱含 NaN/Inf，无法找到替换参考。")
    rows: list[dict[str, object]] = []
    good_indices = np.where(~bad)[0]
    for col in np.where(bad)[0]:
        previous = good_indices[good_indices < col]
        ref = int(previous[-1] if previous.size else good_indices[0])
        data[:, col] = data[:, ref]
        rows.append(
            {
                "SpectrumIndex": int(col + 1),
                "ReplacementIndex": int(ref + 1),
                "Status": "replaced",
                "Message": "该光谱包含 NaN/Inf，已用邻近有效光谱整列替换。",
            }
        )
    return data, pd.DataFrame(rows)


def _empty_read_status() -> pd.DataFrame:
    return pd.DataFrame(columns=["GroupId", "GroupPath", "Status", "Message"])


def load_spectra_group(
    mapping_row: pd.Series,
    group_output_root: Path,
    config: AppConfig,
    layout_callback: LayoutCallback | None = None,
) -> SpectraGroup:
    group_path = Path(str(mapping_row["GroupPath"]))
    if not group_path.is_dir():
        raise FileNotFoundError(f"分组目录不存在：{group_path}")
    files = find_spectra_files(group_path, config.csv_extensions, True, (), config)
    if not files:
        raise FileNotFoundError(f"分组目录内未找到 CSV/TXT/DAT 光谱文件：{group_path}")

    base_wavelength: np.ndarray | None = None
    spectra_all: list[np.ndarray] = []
    file_rows: list[dict[str, object]] = []
    read_spec: dict[str, object] | None = None
    interpolation_messages: list[str] = []
    for file_path in files:
        raw = read_numeric_matrix(file_path)
        wavelength, spectra, read_spec = normalize_spectra_layout(raw, file_path, read_spec, layout_callback)
        if base_wavelength is None:
            base_wavelength = wavelength
        else:
            spectra, message = align_spectra_to_base(wavelength, spectra, base_wavelength, config)
            if message:
                interpolation_messages.append(f"{file_path} | {message}")
        spectra_all.append(spectra)
        for spec_idx in range(spectra.shape[1]):
            file_rows.append({"FilePath": str(file_path), "SpectrumIndexInFile": spec_idx + 1})

    assert base_wavelength is not None
    spectra_joined = np.hstack(spectra_all)
    spectra_fixed, invalid_report = replace_invalid_spectra(spectra_joined)
    invalid_report = invalid_report.copy()
    if not invalid_report.empty:
        invalid_report["GroupId"] = str(mapping_row["GroupId"])
        invalid_report["GroupPath"] = str(mapping_row["GroupPath"])
        invalid_report["SampleGroupName"] = str(mapping_row["SampleGroupName"])
        invalid_report["ParameterValue"] = float(mapping_row["ParameterValue"])
        invalid_report["ParameterUnit"] = str(mapping_row["ParameterUnit"])
        invalid_report = invalid_report[empty_invalid_report().columns]

    source = resolve_source_info(files, mapping_row["GroupId"])
    file_table = pd.DataFrame(file_rows)
    group_out = ensure_dir(group_output_root / sanitize_filename(f"{mapping_row['SampleGroupName']}_{mapping_row['GroupId']}"))
    write_user_table(file_table, group_out / "来源文件清单.csv", config)
    return SpectraGroup(
        group_id=str(mapping_row["GroupId"]),
        group_path=group_path,
        folder_name=str(mapping_row["FolderName"]),
        sample_group_name=str(mapping_row["SampleGroupName"]),
        parameter_value=float(mapping_row["ParameterValue"]),
        parameter_unit=str(mapping_row["ParameterUnit"]),
        wavelength=base_wavelength,
        spectra=spectra_fixed,
        source_info=source,
        file_table=file_table,
        invalid_report=invalid_report,
        interpolation_messages=interpolation_messages,
    )


def load_all_spectra_groups(
    mapping: pd.DataFrame,
    group_output_root: Path,
    config: AppConfig,
    layout_callback: LayoutCallback | None = None,
) -> tuple[list[SpectraGroup], pd.DataFrame, pd.DataFrame]:
    groups: list[SpectraGroup] = []
    invalid_reports: list[pd.DataFrame] = []
    read_rows: list[dict[str, object]] = []
    for _, row in mapping.iterrows():
        try:
            group = load_spectra_group(row, group_output_root, config, layout_callback)
            groups.append(group)
            if not group.invalid_report.empty:
                invalid_reports.append(group.invalid_report)
            read_rows.append({"GroupId": row["GroupId"], "GroupPath": row["GroupPath"], "Status": "completed", "Message": ""})
        except Exception as exc:
            read_rows.append({"GroupId": row["GroupId"], "GroupPath": row["GroupPath"], "Status": "failed", "Message": str(exc)})
    invalid_report = pd.concat(invalid_reports, ignore_index=True) if invalid_reports else empty_invalid_report()
    read_status = pd.DataFrame(read_rows) if read_rows else _empty_read_status()
    return groups, invalid_report, read_status


def build_mean_preview_spectrum(groups: list[SpectraGroup]) -> dict[str, np.ndarray]:
    if not groups:
        raise ValueError("没有可用于平均谱预览的光谱组。")
    base = groups[0].wavelength
    means = []
    for group in groups:
        y = np.nanmedian(group.spectra, axis=1)
        if group.wavelength.size != base.size or np.nanmax(np.abs(group.wavelength - base)) > 1e-9:
            y = np.interp(base, group.wavelength, y)
        means.append(y)
    return {"Wavelength": base, "Intensity": np.nanmedian(np.vstack(means), axis=0)}
