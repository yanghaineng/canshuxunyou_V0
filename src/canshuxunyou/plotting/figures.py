from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from ..analysis.metrics import robust_normalize
from ..config import AppConfig
from ..models import ChapterPaths, ModuleSpec, SpectraGroup
from ..state import write_user_table
from ..utils.paths import ensure_dir, sanitize_filename


plt.rcParams["axes.unicode_minus"] = False
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]

LINE_METRIC_COLUMNS = (
    ("MeanNetPeak", "平均净峰强度", "强度 (a.u.)"),
    ("MeanBackground", "平均背景强度", "强度 (a.u.)"),
    ("MeanSBR", "平均信背比", "信背比"),
    ("MeanSNR", "平均信噪比", "信噪比"),
    ("RSDPercent", "光谱强度相对标准偏差", "相对标准偏差 (%)"),
    ("Score", "综合评分", "评分"),
)


def _metric_values(df: pd.DataFrame, metric_id: str) -> pd.Series:
    mapping = {
        "NetPeak": "MeanNetPeak",
        "Background": "MeanBackground",
        "SBR": "MeanSBR",
        "SNR": "MeanSNR",
        "RSD": "RSDPercent",
        "Score": "Score",
    }
    col = mapping.get(metric_id)
    if col and col in df.columns:
        return df[col]
    return pd.Series(np.nan, index=df.index)


def _metric_label(spec: dict[str, str]) -> str:
    return f"{spec['MetricName']} ({spec['Unit']})" if spec.get("Unit") else spec["MetricName"]


def _save_figure_pair(fig: plt.Figure, png_path: Path, pdf_path: Path) -> None:
    ensure_dir(png_path.parent)
    fig.savefig(png_path, dpi=300, bbox_inches="tight")
    fig.savefig(pdf_path, bbox_inches="tight")
    plt.close(fig)


def _source_from_summary(df: pd.DataFrame) -> dict[str, str]:
    if df.empty or "SourceLabel" not in df.columns:
        return {"SourceLabel": "", "SourceSlug": "", "RepresentativePath": ""}
    labels = "；".join(dict.fromkeys(df["SourceLabel"].astype(str)))
    slugs = "_".join(dict.fromkeys(df["SourceSlug"].astype(str))) if "SourceSlug" in df.columns else labels
    rep = str(df["RepresentativePath"].iloc[0]) if "RepresentativePath" in df.columns else ""
    return {"SourceLabel": labels, "SourceSlug": sanitize_filename(slugs), "RepresentativePath": rep}


def _append_source(title: str, source: dict[str, str]) -> str:
    label = source.get("SourceLabel", "")
    return f"{title} | 源数据：{label}" if label else title


def _chapter_file_name(module_spec: ModuleSpec, suffix: str) -> str:
    return sanitize_filename(f"第{module_spec.chapter_no}章_{module_spec.chapter_name}_{suffix}")


def _mark_best(ax: plt.Axes, summary: pd.DataFrame) -> None:
    if "Rank" not in summary.columns or "ParameterValue" not in summary.columns:
        return
    best = summary[summary["Rank"] == 1]
    if best.empty:
        return
    x = float(best["ParameterValue"].iloc[0])
    if np.isfinite(x):
        ax.axvline(x, color="#7a1f1f", linestyle=":", linewidth=0.9)
        ax.text(x, 0.98, "评分第1", transform=ax.get_xaxis_transform(), rotation=0, va="top", ha="right", fontsize=8)


def _score_summary(summary: pd.DataFrame, module_spec: ModuleSpec, config: AppConfig) -> pd.Series:
    weights = config.score_weights[module_spec.module_id]
    score = np.zeros(len(summary), dtype=float)
    score += weights["NetPeak"] * robust_normalize(summary.get("MeanNetPeak", np.nan), "positive")
    score += weights["SBR"] * robust_normalize(summary.get("MeanSBR", np.nan), "positive")
    score += weights["SNR"] * robust_normalize(summary.get("MeanSNR", np.nan), "positive")
    score += weights["RSD"] * robust_normalize(summary.get("RSDPercent", np.nan), "negative")
    score += weights["Background"] * robust_normalize(summary.get("MeanBackground", np.nan), "negative")
    return pd.Series(np.clip(score, 0.0, 1.0) * 100.0, index=summary.index)


def _line_metric_summary(line_metrics: pd.DataFrame, line_id: object, module_spec: ModuleSpec, config: AppConfig) -> pd.DataFrame:
    if line_metrics.empty or "LineId" not in line_metrics.columns:
        return pd.DataFrame()
    sub = line_metrics[line_metrics["LineId"].astype(str) == str(line_id)].copy()
    if sub.empty:
        return sub
    agg_map = {
        "MeanNetPeak": "median",
        "MeanBackground": "median",
        "MeanSBR": "median",
        "MeanSNR": "median",
        "RSDPercent": "median",
        "ParameterUnit": "first",
        "SourceLabel": "first",
    }
    summary = sub.groupby("ParameterValue", sort=True, dropna=False).agg({k: v for k, v in agg_map.items() if k in sub.columns}).reset_index()
    summary["Score"] = _score_summary(summary, module_spec, config)
    return summary.sort_values("ParameterValue").reset_index(drop=True)


def _line_label(line: pd.Series) -> str:
    center = float(line.get("LineCenter", np.nan))
    if np.isfinite(center):
        return f"{line.get('Element', '未知元素')} {center:.2f} nm"
    return str(line.get("Element", "未知元素"))


def _line_stem(module_spec: ModuleSpec, line: pd.Series, suffix: str) -> str:
    center = float(line.get("LineCenter", np.nan))
    center_text = f"{center:.2f}nm" if np.isfinite(center) else "未知波长"
    return _chapter_file_name(module_spec, f"谱线_{line.get('Element', '未知元素')}_{center_text}_{suffix}")


def _plot_local_window_axis(ax: plt.Axes, spectra_groups: list[SpectraGroup], line: pd.Series, module_spec: ModuleSpec) -> None:
    left = float(line.get("BgLeft1", line.get("PeakLeft", np.nan)))
    right = float(line.get("BgRight2", line.get("PeakRight", np.nan)))
    peak_left = float(line.get("PeakLeft", np.nan))
    peak_right = float(line.get("PeakRight", np.nan))
    center = float(line.get("LineCenter", np.nan))
    if not np.isfinite(left) or not np.isfinite(right) or left >= right:
        half_width = float(line.get("MatchHalfWidth", 0.4))
        left, right = center - half_width, center + half_width
    groups = sorted(spectra_groups, key=lambda item: item.parameter_value)
    for group in groups:
        y = np.nanmedian(group.spectra, axis=1)
        mask = (group.wavelength >= left) & (group.wavelength <= right)
        if int(np.sum(mask)) < 2:
            continue
        ax.plot(group.wavelength[mask], y[mask], linewidth=1.25, label=f"{group.parameter_value:.6g} {group.parameter_unit}")
    if np.isfinite(peak_left) and np.isfinite(peak_right):
        ax.axvspan(peak_left, peak_right, color="#f59e0b", alpha=0.12, label="峰区")
        ax.axvline(peak_left, linestyle="--", linewidth=0.85, color="#555555")
        ax.axvline(peak_right, linestyle="--", linewidth=0.85, color="#555555")
    if np.isfinite(center):
        ax.axvline(center, linestyle="-.", linewidth=1.35, color="#d7191c", label="参考峰位置")
    ax.set_xlabel("波长 (nm)")
    ax.set_ylabel("强度 (a.u.)")
    ax.set_title(f"{_line_label(line)} 局部窗口叠图")
    ax.grid(True, alpha=0.25)
    ax.legend(loc="best", fontsize=8)
    try:
        ax.set_box_aspect(1.5)
    except Exception:
        pass


def _plot_line_metric_axis(ax: plt.Axes, summary: pd.DataFrame, module_spec: ModuleSpec, column: str, title: str, ylabel: str) -> None:
    if summary.empty or "ParameterValue" not in summary.columns or column not in summary.columns:
        ax.text(0.5, 0.5, "暂无指标数据", ha="center", va="center", transform=ax.transAxes)
        ax.set_title(title)
        return
    data = summary.sort_values("ParameterValue")
    x = pd.to_numeric(data["ParameterValue"], errors="coerce")
    y = pd.to_numeric(data[column], errors="coerce")
    ax.plot(x, y, "-o", linewidth=1.7, markersize=4)
    if "Score" in data.columns:
        score = pd.to_numeric(data["Score"], errors="coerce")
        if score.notna().any():
            best_idx = int(score.idxmax())
            best_x = float(data.loc[best_idx, "ParameterValue"])
            if np.isfinite(best_x):
                ax.axvline(best_x, color="#7a1f1f", linestyle=":", linewidth=0.9)
                ax.text(best_x, 0.98, "评分最高", transform=ax.get_xaxis_transform(), va="top", ha="right", fontsize=8)
    ax.set_xlabel(module_spec.x_axis_label)
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(True, alpha=0.25)


def _export_manifest(out_dir: Path, stem: str, fields: dict[str, object], config: AppConfig, xy: pd.DataFrame | None = None) -> None:
    ensure_dir(out_dir)
    rows = []
    npz_payload = {}
    for name, value in fields.items():
        if isinstance(value, pd.DataFrame):
            rows.append({"FieldName": name, "FieldClass": "DataFrame", "FieldSize": f"{len(value)}x{len(value.columns)}"})
            value.to_csv(out_dir / f"{stem}_{sanitize_filename(name)}.csv", index=False, encoding="utf-8-sig")
        elif isinstance(value, np.ndarray):
            rows.append({"FieldName": name, "FieldClass": "ndarray", "FieldSize": "x".join(map(str, value.shape))})
            npz_payload[name] = value
        else:
            rows.append({"FieldName": name, "FieldClass": type(value).__name__, "FieldSize": "1x1"})
    if npz_payload:
        np.savez_compressed(out_dir / f"{stem}.npz", **npz_payload)
    write_user_table(pd.DataFrame(rows), out_dir / f"{stem}_manifest.csv", config)
    if xy is not None and not xy.empty:
        write_user_table(xy, out_dir / f"{stem}_XY.csv", config)


def _median_spectra_table(spectra_groups: list[SpectraGroup], mask_line: pd.Series | None = None) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for group in sorted(spectra_groups, key=lambda item: item.parameter_value):
        wavelength = np.asarray(group.wavelength, dtype=float)
        intensity = np.asarray(np.nanmedian(group.spectra, axis=1), dtype=float)
        if mask_line is not None:
            left = float(mask_line.get("BgLeft1", mask_line.get("PeakLeft", np.nan)))
            right = float(mask_line.get("BgRight2", mask_line.get("PeakRight", np.nan)))
            if np.isfinite(left) and np.isfinite(right) and left < right:
                mask = (wavelength >= left) & (wavelength <= right)
                wavelength = wavelength[mask]
                intensity = intensity[mask]
        frames.append(
            pd.DataFrame(
                {
                    "GroupId": group.group_id,
                    "SampleGroupName": group.sample_group_name,
                    "ParameterValue": group.parameter_value,
                    "ParameterUnit": group.parameter_unit,
                    "Wavelength": wavelength,
                    "MedianIntensity": intensity,
                    "SourceLabel": group.source_info.source_label,
                    "RepresentativePath": group.source_info.representative_path,
                }
            )
        )
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def plot_trend_metrics(
    parameter_summary: pd.DataFrame,
    sample_summary: pd.DataFrame,
    chapter_paths: ChapterPaths,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> list[Path]:
    outputs: list[Path] = []
    summary = parameter_summary.sort_values("ParameterValue").reset_index(drop=True)
    source = _source_from_summary(summary)
    fig, axes = plt.subplots(2, 3, figsize=(13, 7.2), constrained_layout=True)
    for ax, metric in zip(axes.ravel(), config.metric_specs, strict=True):
        y = _metric_values(summary, metric["MetricId"])
        ax.plot(summary["ParameterValue"], y, "-o", linewidth=1.8, markersize=4)
        _mark_best(ax, summary)
        ax.set_xlabel(module_spec.x_axis_label)
        ax.set_ylabel(_metric_label(metric))
        ax.set_title(metric["MetricName"])
        ax.grid(True, alpha=0.25)
    fig.suptitle(_append_source(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：必要指标趋势总览图", source))
    stem = _chapter_file_name(module_spec, "必要指标趋势总览图")
    png = chapter_paths.figures / f"{stem}.png"
    _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
    outputs.append(png)
    _export_manifest(chapter_paths.plot_data, stem, {"ParameterSummary": summary, "SampleSummary": sample_summary}, config)

    if config.output_profile == "full_diagnostic":
        for metric in config.metric_specs:
            fig, ax = plt.subplots(figsize=(7.5, 4.8), constrained_layout=True)
            y = _metric_values(summary, metric["MetricId"])
            ax.plot(summary["ParameterValue"], y, "-o", linewidth=1.8, markersize=4)
            _mark_best(ax, summary)
            ax.set_xlabel(module_spec.x_axis_label)
            ax.set_ylabel(_metric_label(metric))
            ax.set_title(_append_source(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：{metric['MetricName']}", source))
            ax.grid(True, alpha=0.25)
            stem = _chapter_file_name(module_spec, f"{metric['MetricName']}_趋势图")
            png = chapter_paths.figures / f"{stem}.png"
            _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
            outputs.append(png)
            xy = pd.DataFrame({"X": summary["ParameterValue"], "Y": y})
            _export_manifest(chapter_paths.plot_data, stem, {"X": xy["X"].to_numpy(), "Y": xy["Y"].to_numpy()}, config, xy)
    return outputs


def plot_sample_comparison(
    sample_summary: pd.DataFrame,
    chapter_paths: ChapterPaths,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> Path | None:
    if sample_summary.empty:
        return None
    source = _source_from_summary(sample_summary)
    fig, ax = plt.subplots(figsize=(9.5, 5.6), constrained_layout=True)
    for name, sub in sample_summary.sort_values("ParameterValue").groupby("SampleGroupName", sort=False):
        ax.plot(sub["ParameterValue"], sub["MeanSNR"], "-o", linewidth=1.6, markersize=4, label=str(name))
    ax.set_xlabel(module_spec.x_axis_label)
    ax.set_ylabel("平均 SNR")
    ax.set_title(_append_source(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：样品组间对比图", source))
    ax.grid(True, alpha=0.25)
    ax.legend(loc="best")
    stem = _chapter_file_name(module_spec, "样品组间对比图")
    png = chapter_paths.figures / f"{stem}.png"
    _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
    _export_manifest(chapter_paths.plot_data, stem, {"SampleSummary": sample_summary}, config)
    return png


def plot_overlay_spectra(
    spectra_groups: list[SpectraGroup],
    chapter_paths: ChapterPaths,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> Path:
    fig, ax = plt.subplots(figsize=(10.5, 5.8), constrained_layout=True)
    for group in spectra_groups:
        y = np.nanmedian(group.spectra, axis=1)
        label = f"{module_spec.parameter_name} {group.parameter_value:.6g} {group.parameter_unit} | {group.sample_group_name}"
        ax.plot(group.wavelength, y, linewidth=1.3, label=label)
    ax.set_xlabel("波长")
    ax.set_ylabel("强度")
    ax.set_title(_append_source(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：不同{module_spec.parameter_name}下的平均谱叠图", spectra_groups[0].source_info.to_dict()))
    ax.grid(True, alpha=0.25)
    ax.legend(loc="best", fontsize=8)
    stem = _chapter_file_name(module_spec, "平均谱叠图")
    png = chapter_paths.figures / f"{stem}.png"
    _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
    _export_manifest(chapter_paths.plot_data, stem, {"OverlaySpectra": _median_spectra_table(spectra_groups)}, config)
    return png


def plot_line_review_figures(
    spectra_groups: list[SpectraGroup],
    line_config: pd.DataFrame,
    line_metrics: pd.DataFrame,
    chapter_paths: ChapterPaths,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> list[Path]:
    usable = line_config[line_config["UseForOptimization"].astype(bool)].reset_index(drop=True)
    if usable.empty:
        return []
    outputs: list[Path] = []
    for _, line in usable.iterrows():
        label = _line_label(line)

        fig, ax = plt.subplots(figsize=(6.0, 9.0), constrained_layout=True)
        _plot_local_window_axis(ax, spectra_groups, line, module_spec)
        fig.suptitle(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：{label}")
        stem = _line_stem(module_spec, line, "局部窗口叠图")
        png = chapter_paths.figures / f"{stem}.png"
        _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
        outputs.append(png)
        _export_manifest(
            chapter_paths.plot_data,
            stem,
            {
                "LineConfig": pd.DataFrame([line.to_dict()]),
                "LocalWindowSpectra": _median_spectra_table(spectra_groups, line),
            },
            config,
        )

        summary = _line_metric_summary(line_metrics, line.get("LineId", ""), module_spec, config)
        fig, axes = plt.subplots(2, 3, figsize=(13.0, 7.4), constrained_layout=True)
        for ax_metric, (column, title, ylabel) in zip(axes.ravel(), LINE_METRIC_COLUMNS, strict=True):
            _plot_line_metric_axis(ax_metric, summary, module_spec, column, title, ylabel)
        fig.suptitle(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：{label} 核心指标趋势图")
        stem = _line_stem(module_spec, line, "核心指标趋势图")
        png = chapter_paths.figures / f"{stem}.png"
        _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
        outputs.append(png)
        _export_manifest(chapter_paths.plot_data, stem, {"LineMetrics": summary}, config)
    return outputs


def plot_local_windows(
    spectra_groups: list[SpectraGroup],
    line_config: pd.DataFrame,
    chapter_paths: ChapterPaths,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> list[Path]:
    usable = line_config[line_config["UseForOptimization"].astype(bool)].reset_index(drop=True)
    if usable.empty:
        return []
    outputs: list[Path] = []
    page_size = config.max_lines_per_local_window_figure
    for page_idx, start in enumerate(range(0, len(usable), page_size), start=1):
        sub_lines = usable.iloc[start : start + page_size]
        fig, axes = plt.subplots(len(sub_lines), 1, figsize=(6.0, max(9.0, 7.2 * len(sub_lines))), constrained_layout=True)
        if len(sub_lines) == 1:
            axes = [axes]
        for ax, (_, line) in zip(axes, sub_lines.iterrows(), strict=True):
            _plot_local_window_axis(ax, spectra_groups, line, module_spec)
        axes[0].legend(loc="best", fontsize=8)
        fig.suptitle(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：代表谱线局部窗口图 第{page_idx}页")
        stem = _chapter_file_name(module_spec, f"代表谱线局部窗口图_页_{page_idx:02d}")
        png = chapter_paths.figures / f"{stem}.png"
        _save_figure_pair(fig, png, chapter_paths.figures / f"{stem}.pdf")
        outputs.append(png)
        _export_manifest(
            chapter_paths.plot_data,
            stem,
            {
                "LineConfig": sub_lines,
                "LocalWindowSpectra": pd.concat([_median_spectra_table(spectra_groups, line) for _, line in sub_lines.iterrows()], ignore_index=True),
            },
            config,
        )
    return outputs
