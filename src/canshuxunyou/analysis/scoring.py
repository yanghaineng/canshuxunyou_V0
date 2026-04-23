from __future__ import annotations

import numpy as np
import pandas as pd

from ..config import AppConfig
from ..models import ModuleSpec
from .metrics import robust_normalize


def _score_frame(summary: pd.DataFrame, module_spec: ModuleSpec, config: AppConfig) -> pd.Series:
    weights = config.score_weights[module_spec.module_id]
    score = np.zeros(len(summary), dtype=float)
    score += weights["NetPeak"] * robust_normalize(summary["MeanNetPeak"], "positive")
    score += weights["SBR"] * robust_normalize(summary["MeanSBR"], "positive")
    score += weights["SNR"] * robust_normalize(summary["MeanSNR"], "positive")
    score += weights["RSD"] * robust_normalize(summary["RSDPercent"], "negative")
    score += weights["Background"] * robust_normalize(summary["MeanBackground"], "negative")
    return pd.Series(np.clip(score, 0.0, 1.0) * 100.0, index=summary.index)


def score_sample_summary(summary: pd.DataFrame, module_spec: ModuleSpec, config: AppConfig) -> pd.DataFrame:
    out = summary.copy()
    if out.empty:
        return out
    out["Score"] = _score_frame(out, module_spec, config)
    return out


def score_candidates(
    parameter_summary: pd.DataFrame,
    line_metrics: pd.DataFrame,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> pd.DataFrame:
    out = parameter_summary.copy()
    out["Score"] = _score_frame(out, module_spec, config)
    penalties = []
    for _, row in out.iterrows():
        mask = (line_metrics["ParameterValue"] == row["ParameterValue"]) & line_metrics["DiagnosticWarning"].fillna("").astype(str).ne("")
        penalties.append(min(0.20, 0.04 * int(mask.sum())) * 100.0)
    out["Score"] = np.clip(out["Score"] - penalties, 0.0, 100.0)
    out = out.sort_values("Score", ascending=False).reset_index(drop=True)
    out["Rank"] = np.arange(1, len(out) + 1)
    return out


def build_decision_aid_summary(
    parameter_summary: pd.DataFrame,
    line_metrics: pd.DataFrame,
    module_spec: ModuleSpec,
    config: AppConfig,
) -> dict[str, object]:
    if parameter_summary.empty:
        raise ValueError("综合汇总表为空，无法生成人工判读辅助表。")
    tbl = parameter_summary.sort_values("ParameterValue").copy()
    max_net = tbl["MeanNetPeak"].max(skipna=True)
    min_bg = tbl["MeanBackground"].min(skipna=True)
    best_sbr = tbl["MeanSBR"].max(skipna=True)
    best_snr = tbl["MeanSNR"].max(skipna=True)
    median_rsd = tbl["RSDPercent"].median(skipna=True)
    hints = []
    for _, row in tbl.iterrows():
        row_hints: list[str] = []
        if np.isfinite(max_net) and max_net > 0 and row["MeanNetPeak"] < 0.50 * max_net:
            row_hints.append("净峰强度明显衰减")
        if np.isfinite(min_bg) and row["MeanBackground"] <= min_bg * 1.20:
            row_hints.append("背景处于较低水平")
        if np.isfinite(best_sbr) and best_sbr > 0 and row["MeanSBR"] >= 0.90 * best_sbr:
            row_hints.append("SBR 接近高值平台")
        if np.isfinite(best_snr) and best_snr > 0 and row["MeanSNR"] >= 0.90 * best_snr:
            row_hints.append("SNR 接近高值平台")
        if np.isfinite(median_rsd) and row["RSDPercent"] > max(15.0, 1.5 * median_rsd):
            row_hints.append("RSD 偏高，重复性需谨慎")
        if str(row.get("DiagnosticWarning", "")):
            row_hints.append("存在谱线诊断提示")
        if not row_hints:
            row_hints.append("指标无明显异常，请结合趋势图人工判断")
        hints.append("；".join(dict.fromkeys(row_hints)))
    tbl["DecisionHint"] = hints
    tbl = tbl.sort_values("Rank").reset_index(drop=True)
    wanted = [
        "ModuleId",
        "ChapterNo",
        "ChapterName",
        "ParameterValue",
        "ParameterUnit",
        "MeanNetPeak",
        "MeanBackground",
        "MeanSBR",
        "MeanSNR",
        "RSDPercent",
        "Score",
        "Rank",
        "DiagnosticWarning",
        "DecisionHint",
        "SourceLabel",
        "SourceSlug",
        "RepresentativePath",
    ]
    aid = tbl[[col for col in wanted if col in tbl.columns]].copy()
    aid.insert(3, "DecisionRole", "人工判读辅助")
    text = (
        f"{module_spec.chapter_name}：工具仅提供必要指标趋势、综合评分和风险提示，"
        "不自动判定最终最优参数。请结合净峰强度、背景、SBR、SNR、RSD、平均谱叠图和局部谱线窗口进行人工判断。"
    )
    if module_spec.module_id == "delay":
        text += " 延时寻优特别注意：长延时可能让背景降低并抬高 SBR/SNR，但也可能导致特征发射衰减；不要仅因延时更长或评分更高就直接判为最佳。"
    return {"Table": aid, "Text": text, "LineMetricCount": int(len(line_metrics))}
