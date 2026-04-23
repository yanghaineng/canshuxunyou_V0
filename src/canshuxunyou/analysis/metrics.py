from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import AppConfig
from ..models import ModuleSpec, SpectraGroup
from ..utils.paths import sanitize_filename


def robust_center(values: np.ndarray | pd.Series) -> float:
    x = np.asarray(values, dtype=float).ravel()
    x = x[np.isfinite(x)]
    if x.size == 0:
        return float("nan")
    if x.size <= 2:
        return float(np.nanmedian(x))
    x = np.sort(x)
    k = int(np.floor(0.10 * x.size))
    if k > 0 and x.size - 2 * k >= 1:
        x = x[k:-k]
    return float(np.nanmedian(x))


def robust_std(values: np.ndarray, axis: int = 0) -> np.ndarray:
    x = np.asarray(values, dtype=float)
    med = np.nanmedian(x, axis=axis, keepdims=True)
    abs_dev = np.abs(x - med)
    mad = 1.4826 * np.nanmedian(abs_dev, axis=axis)
    fallback = np.nanstd(x, axis=axis, ddof=0)
    result = np.asarray(mad, dtype=float)
    bad = ~np.isfinite(result) | (result <= np.finfo(float).eps)
    result = np.where(bad, fallback, result)
    result = np.where(~np.isfinite(result) | (result <= np.finfo(float).eps), np.finfo(float).eps, result)
    return result


def robust_rsd(values: np.ndarray | pd.Series) -> float:
    x = np.asarray(values, dtype=float).ravel()
    x = x[np.isfinite(x)]
    if x.size < 2:
        return float("nan")
    center = robust_center(x)
    std = float(np.ravel(robust_std(x, axis=0))[0])
    return abs(std / max(abs(center), np.finfo(float).eps)) * 100.0


def weighted_robust_center(values: np.ndarray | pd.Series, weights: np.ndarray | pd.Series) -> float:
    x = np.asarray(values, dtype=float).ravel()
    w = np.asarray(weights, dtype=float).ravel()
    mask = np.isfinite(x) & np.isfinite(w) & (w > 0)
    x = x[mask]
    w = w[mask]
    if x.size == 0:
        return float("nan")
    order = np.argsort(x)
    x = x[order]
    w = w[order] / np.sum(w)
    idx = int(np.searchsorted(np.cumsum(w), 0.5, side="left"))
    return float(x[min(idx, x.size - 1)])


def robust_normalize(values: np.ndarray | pd.Series, direction: str) -> np.ndarray:
    x = np.asarray(values, dtype=float).ravel()
    finite = np.isfinite(x)
    if not np.any(finite):
        return np.full_like(x, 0.5, dtype=float)
    fill = float(np.nanmedian(x[finite]))
    x = x.copy()
    x[~finite] = fill
    if np.unique(x).size <= 1:
        y = np.full_like(x, 0.5, dtype=float)
    else:
        lo, hi = np.nanquantile(x, [0.10, 0.90])
        if hi <= lo:
            lo, hi = np.nanmin(x), np.nanmax(x)
        clipped = np.clip(x, lo, hi)
        y = (clipped - np.nanmin(clipped)) / max(np.finfo(float).eps, float(np.nanmax(clipped) - np.nanmin(clipped)))
    if direction == "negative":
        y = 1.0 - y
    return np.clip(y, 0.0, 1.0)


def _count_local_maxima(y: np.ndarray, threshold: float) -> int:
    count = 0
    for idx in range(1, len(y) - 1):
        if y[idx] > y[idx - 1] and y[idx] >= y[idx + 1] and y[idx] > threshold:
            count += 1
    return count


def optional_diagnostics(
    wavelength: np.ndarray,
    avg_spectrum: np.ndarray,
    line: pd.Series,
    config: AppConfig,
) -> tuple[float, float, float, str]:
    area = float("nan")
    fwhm = float("nan")
    symmetry = float("nan")
    warning = ""
    try:
        w = np.asarray(wavelength, dtype=float)
        y_avg = np.asarray(avg_spectrum, dtype=float)
        peak = (w >= float(line["PeakLeft"])) & (w <= float(line["PeakRight"]))
        bg = ((w >= float(line["BgLeft1"])) & (w <= float(line["BgRight1"]))) | (
            (w >= float(line["BgLeft2"])) & (w <= float(line["BgRight2"]))
        )
        x = w[peak]
        y = y_avg[peak]
        bg_level = float(np.nanmedian(y_avg[bg]))
        y_net = y - bg_level
        area = float(np.trapezoid(y_net, x))
        max_idx = int(np.nanargmax(y_net))
        max_val = float(y_net[max_idx])
        if np.isfinite(max_val) and max_val > 0:
            half = max_val / 2.0
            left_candidates = np.where(y_net[: max_idx + 1] <= half)[0]
            right_candidates = np.where(y_net[max_idx:] <= half)[0]
            if left_candidates.size and right_candidates.size:
                left_idx = int(left_candidates[-1])
                right_idx = int(max_idx + right_candidates[0])
                fwhm = float(x[right_idx] - x[left_idx])
                left_width = float(x[max_idx] - x[left_idx])
                right_width = float(x[right_idx] - x[max_idx])
                symmetry = right_width / max(left_width, np.finfo(float).eps)
            top_flat = int(np.sum(y_net > max_val * 0.98))
            finite_avg = y_avg[np.isfinite(y_avg)]
            sat_level = float(np.nanquantile(finite_avg, config.saturation_quantile)) if finite_avg.size else float("nan")
            local_max = _count_local_maxima(y_net, max_val * 0.30)
            warnings: list[str] = []
            if top_flat >= 3 or (np.isfinite(sat_level) and float(np.nanmax(y)) >= sat_level):
                warnings.append("峰顶疑似饱和或扁平")
            if local_max >= 2:
                warnings.append("峰形疑似双峰/自反转")
            if np.isfinite(symmetry) and (symmetry < 0.5 or symmetry > 2.0):
                warnings.append("峰形不对称")
            warning = "；".join(warnings)
    except Exception as exc:  # pragma: no cover - diagnostic failures are non-fatal by design
        warning = f"可选诊断跳过：{exc}"
    return area, fwhm, symmetry, warning


def compute_one_line_metrics(
    group: SpectraGroup,
    line: pd.Series,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> tuple[dict[str, object], dict[str, str]]:
    w = group.wavelength
    spectra = group.spectra
    avg_spectrum = np.nanmedian(spectra, axis=1)
    peak = (w >= float(line["PeakLeft"])) & (w <= float(line["PeakRight"]))
    bg1 = (w >= float(line["BgLeft1"])) & (w <= float(line["BgRight1"]))
    bg2 = (w >= float(line["BgLeft2"])) & (w <= float(line["BgRight2"]))
    bg = bg1 | bg2
    if int(np.sum(peak)) < 2:
        raise ValueError("峰区窗口越界或点数不足。")
    if int(np.sum(bg)) < 3:
        raise ValueError("背景窗口越界或点数不足。")
    peak_vals = spectra[peak, :]
    bg_vals = spectra[bg, :]
    peak_top = np.nanmax(peak_vals, axis=0)
    bg_level = np.nanmedian(bg_vals, axis=0)
    sigma_bg = robust_std(bg_vals, axis=0)
    sigma_bg = np.where(~np.isfinite(sigma_bg) | (sigma_bg <= np.finfo(float).eps), np.finfo(float).eps, sigma_bg)
    net = peak_top - bg_level
    sbr = net / np.maximum(np.abs(bg_level), np.finfo(float).eps)
    snr = net / sigma_bg
    area, fwhm, symmetry, diag_warning = optional_diagnostics(w, avg_spectrum, line, config)
    metric = {
        "ModuleId": module_spec.module_id,
        "ChapterNo": module_spec.chapter_no,
        "ChapterName": module_spec.chapter_name,
        "GroupId": group.group_id,
        "SampleGroupName": group.sample_group_name,
        "ParameterValue": group.parameter_value,
        "ParameterUnit": group.parameter_unit,
        "SourceLabel": group.source_info.source_label,
        "SourceSlug": group.source_info.source_slug,
        "RepresentativePath": group.source_info.representative_path,
        "LineId": str(line["LineId"]),
        "Element": str(line["Element"]),
        "LineCenter": float(line["LineCenter"]),
        "UseForOptimization": bool(line["UseForOptimization"]),
        "Weight": float(line["Weight"]),
        "SpectrumCount": group.spectrum_count,
        "MeanNetPeak": robust_center(net),
        "MeanBackground": robust_center(bg_level),
        "MeanSBR": robust_center(sbr),
        "MeanSNR": robust_center(snr),
        "RSDPercent": robust_rsd(net),
        "PeakArea": area,
        "FWHM": fwhm,
        "Symmetry": symmetry,
        "DiagnosticWarning": diag_warning,
        "Notes": str(line.get("Notes", "")),
    }
    return metric, {"Status": "ok", "Message": diag_warning}


def compute_line_metrics(
    groups: list[SpectraGroup],
    line_config: pd.DataFrame,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    metrics: list[dict[str, object]] = []
    logs: list[dict[str, object]] = []
    for group in groups:
        for _, line in line_config.iterrows():
            try:
                metric, diag = compute_one_line_metrics(group, line, module_spec, config)
                metrics.append(metric)
                if diag["Message"]:
                    logs.append(
                        {
                            "GroupId": group.group_id,
                            "SampleGroupName": group.sample_group_name,
                            "ParameterValue": group.parameter_value,
                            "ParameterUnit": group.parameter_unit,
                            "LineId": line["LineId"],
                            "Status": diag["Status"],
                            "Message": diag["Message"],
                        }
                    )
            except Exception as exc:
                if bool(line["IsOptional"]):
                    logs.append(
                        {
                            "GroupId": group.group_id,
                            "SampleGroupName": group.sample_group_name,
                            "ParameterValue": group.parameter_value,
                            "ParameterUnit": group.parameter_unit,
                            "LineId": line["LineId"],
                            "Status": "skipped",
                            "Message": str(exc),
                        }
                    )
                else:
                    raise ValueError(f"必选谱线 {line['LineId']} 在分组 {group.group_id} 计算失败：{exc}") from exc
    metric_df = pd.DataFrame(metrics)
    log_df = pd.DataFrame(
        logs,
        columns=["GroupId", "SampleGroupName", "ParameterValue", "ParameterUnit", "LineId", "Status", "Message"],
    )
    return metric_df, log_df


AGGREGATE_COLUMNS = [
    "ModuleId",
    "ChapterNo",
    "ChapterName",
    "GroupId",
    "SampleGroupName",
    "ParameterValue",
    "ParameterUnit",
    "SourceLabel",
    "SourceSlug",
    "RepresentativePath",
    "SpectrumCount",
    "MeanNetPeak",
    "MeanBackground",
    "MeanSBR",
    "MeanSNR",
    "RSDPercent",
    "PeakArea",
    "FWHM",
    "Symmetry",
    "DiagnosticWarning",
]


def _build_aggregate_row(sub: pd.DataFrame, module_spec: ModuleSpec, sample_name: str) -> dict[str, object]:
    weights = sub["Weight"].to_numpy(dtype=float)
    warnings = [str(x) for x in sub["DiagnosticWarning"].dropna() if str(x)]
    return {
        "ModuleId": module_spec.module_id,
        "ChapterNo": module_spec.chapter_no,
        "ChapterName": module_spec.chapter_name,
        "GroupId": ";".join(dict.fromkeys(sub["GroupId"].astype(str))),
        "SampleGroupName": sample_name,
        "ParameterValue": float(sub["ParameterValue"].iloc[0]),
        "ParameterUnit": str(sub["ParameterUnit"].iloc[0]),
        "SourceLabel": "；".join(dict.fromkeys(sub["SourceLabel"].astype(str))),
        "SourceSlug": sanitize_filename("_".join(dict.fromkeys(sub["SourceSlug"].astype(str)))),
        "RepresentativePath": str(sub["RepresentativePath"].iloc[0]),
        "SpectrumCount": int(sub["SpectrumCount"].sum()),
        "MeanNetPeak": weighted_robust_center(sub["MeanNetPeak"], weights),
        "MeanBackground": weighted_robust_center(sub["MeanBackground"], weights),
        "MeanSBR": weighted_robust_center(sub["MeanSBR"], weights),
        "MeanSNR": weighted_robust_center(sub["MeanSNR"], weights),
        "RSDPercent": weighted_robust_center(sub["RSDPercent"], weights),
        "PeakArea": weighted_robust_center(sub["PeakArea"], weights),
        "FWHM": weighted_robust_center(sub["FWHM"], weights),
        "Symmetry": weighted_robust_center(sub["Symmetry"], weights),
        "DiagnosticWarning": "；".join(dict.fromkeys(warnings)),
    }


def aggregate_metrics(
    line_metrics: pd.DataFrame,
    module_spec: ModuleSpec,
    config: AppConfig | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    usable = line_metrics[line_metrics["UseForOptimization"].astype(bool)].copy()
    if usable.empty:
        raise ValueError("没有参与寻优的谱线指标。")
    sample_rows: list[dict[str, object]] = []
    grouped = usable.groupby(["SampleGroupName", "ParameterValue", "ParameterUnit"], sort=False, dropna=False)
    for (sample_name, _, _), sub in grouped:
        sample_rows.append(_build_aggregate_row(sub, module_spec, str(sample_name)))
    sample_summary = pd.DataFrame(sample_rows, columns=AGGREGATE_COLUMNS)
    parameter_rows: list[dict[str, object]] = []
    for value, sub in sample_summary.groupby("ParameterValue", sort=True, dropna=False):
        weights = np.ones(len(sub))
        warnings = [str(x) for x in sub["DiagnosticWarning"].dropna() if str(x)]
        parameter_rows.append(
            {
                "ModuleId": module_spec.module_id,
                "ChapterNo": module_spec.chapter_no,
                "ChapterName": module_spec.chapter_name,
                "GroupId": ";".join(dict.fromkeys(sub["GroupId"].astype(str))),
                "SampleGroupName": "全部样品组",
                "ParameterValue": float(value),
                "ParameterUnit": str(sub["ParameterUnit"].iloc[0]),
                "SourceLabel": "；".join(dict.fromkeys(sub["SourceLabel"].astype(str))),
                "SourceSlug": sanitize_filename("_".join(dict.fromkeys(sub["SourceSlug"].astype(str)))),
                "RepresentativePath": str(sub["RepresentativePath"].iloc[0]),
                "SpectrumCount": int(sub["SpectrumCount"].sum()),
                "MeanNetPeak": weighted_robust_center(sub["MeanNetPeak"], weights),
                "MeanBackground": weighted_robust_center(sub["MeanBackground"], weights),
                "MeanSBR": weighted_robust_center(sub["MeanSBR"], weights),
                "MeanSNR": weighted_robust_center(sub["MeanSNR"], weights),
                "RSDPercent": weighted_robust_center(sub["RSDPercent"], weights),
                "PeakArea": weighted_robust_center(sub["PeakArea"], weights),
                "FWHM": weighted_robust_center(sub["FWHM"], weights),
                "Symmetry": weighted_robust_center(sub["Symmetry"], weights),
                "DiagnosticWarning": "；".join(dict.fromkeys(warnings)),
            }
        )
    parameter_summary = pd.DataFrame(parameter_rows, columns=AGGREGATE_COLUMNS).sort_values("ParameterValue").reset_index(drop=True)
    return sample_summary, parameter_summary
