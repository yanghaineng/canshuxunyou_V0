from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .analysis.detection import detect_optimization_plan, discover_groups
from .analysis.line_config import build_line_config_from_reference_rows
from .analysis.metrics import aggregate_metrics, compute_line_metrics
from .analysis.scoring import build_decision_aid_summary, score_candidates, score_sample_summary
from .config import AppConfig, build_default_config
from .gui.dashboard import create_dashboard_html, open_dashboard
from .gui import dialogs
from .gui.result_viewer import show_result_viewer
from .io.spectra_reader import build_mean_preview_spectrum, load_all_spectra_groups
from .models import ChapterPaths, ModuleSpec, OutputOptions, SessionPaths
from .plotting.figures import plot_line_review_figures, plot_overlay_spectra, plot_sample_comparison, plot_trend_metrics
from .state import save_json_state, write_text_report, write_user_table
from .utils.paths import ensure_dir, ensure_dirs, repository_root, sanitize_filename


def _now_id(prefix: str = "LIBSOPT") -> str:
    return f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def create_session_paths(output_base: Path, config: AppConfig, session_id: str) -> SessionPaths:
    output_root = output_base / f"{config.output_session_prefix}_{session_id}"
    paths = SessionPaths(
        output_root=output_root,
        template_root=output_root / "00_模板",
        session_root=output_root / "01_会话级输出",
        group_root=output_root / "02_分组级输出",
        state_root=output_root / "99_状态",
    )
    ensure_dirs(paths.all_dirs())
    return paths


def prepare_chapter_paths(session_paths: SessionPaths, module_spec: ModuleSpec, run_label: str) -> ChapterPaths:
    chapter_folder = sanitize_filename(f"第{module_spec.chapter_no}章_{module_spec.chapter_name}_{run_label}")
    root = session_paths.output_root / chapter_folder
    paths = ChapterPaths(
        chapter_root=root,
        tables=root / "00_表格",
        figures=root / "01_图像",
        plot_data=root / "02_绘图数据包",
        group_outputs=root / "03_分组级输出",
        logs=root / "04_日志",
        state=root / "99_状态",
    )
    ensure_dirs(paths.all_dirs())
    return paths


def _chapter_file_name(module_spec: ModuleSpec, suffix: str) -> str:
    return sanitize_filename(f"第{module_spec.chapter_no}章_{module_spec.chapter_name}_{suffix}")


def _write_session_summary(
    session_id: str,
    input_root: Path,
    session_paths: SessionPaths,
    config: AppConfig,
) -> None:
    summary = pd.DataFrame(
        [
            {
                "SessionId": session_id,
                "CreatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "InputRoot": str(input_root),
                "OutputRoot": str(session_paths.output_root),
            }
        ]
    )
    write_user_table(summary, session_paths.session_root / "会话摘要.csv", config)


def run_chapter(
    input_root: Path,
    session_paths: SessionPaths,
    module_spec: ModuleSpec,
    output_options: OutputOptions,
    config: AppConfig,
    run_label: str,
    root: Any = None,
    interactive: bool = False,
    line_reference_rows: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    run_config = replace(
        config,
        output_profile=output_options.output_profile,
        export_plot_bundles=output_options.export_plot_bundles,
    )
    paths = prepare_chapter_paths(session_paths, module_spec, run_label)
    state: dict[str, object] = {
        "module_spec": module_spec,
        "paths": paths,
        "input_root": str(input_root),
        "run_label": run_label,
        "status": "started",
        "output_options": output_options.to_dict(),
    }
    save_json_state({"Status": "started", "ModuleSpec": module_spec.to_dict(), "InputRoot": str(input_root)}, paths.state / "章节状态.json")

    groups = discover_groups(input_root, module_spec, run_config)
    groups = groups.sort_values(["ParameterValue", "FolderName"], na_position="last").reset_index(drop=True)
    write_user_table(groups, paths.tables / f"{_chapter_file_name(module_spec, '参数组识别表')}.csv", config)
    state["groups_auto"] = groups

    if interactive:
        mapping = dialogs.edit_parameter_mapping(root, groups, module_spec, paths.tables, config)
        selected_samples = dialogs.choose_sample_groups(root, mapping)
        mapping = mapping[mapping["SampleGroupName"].astype(str).isin(selected_samples)].copy()
    else:
        mapping = groups[groups["ParameterValue"].notna()].copy()
        selected_samples = list(dict.fromkeys(mapping["SampleGroupName"].astype(str)))
    if mapping.empty:
        raise ValueError("样品组筛选后没有可分析的参数组。")
    mapping = mapping.sort_values(["ParameterValue", "SampleGroupName"], na_position="last").reset_index(drop=True)
    write_user_table(mapping, paths.tables / f"{_chapter_file_name(module_spec, '参数映射最终表')}.csv", config)
    state["parameter_mapping"] = mapping
    state["selected_sample_groups"] = selected_samples
    save_json_state({"Status": "mapping_confirmed", "SelectedSampleGroups": selected_samples}, paths.state / "章节状态.json")

    spectra_groups, invalid_report, read_status = load_all_spectra_groups(mapping, paths.group_outputs, run_config)
    write_user_table(read_status, paths.tables / f"{_chapter_file_name(module_spec, '批处理状态表')}.csv", config)
    write_user_table(invalid_report, paths.tables / f"{_chapter_file_name(module_spec, '异常替换报告')}.csv", config)
    if not spectra_groups:
        failed = read_status[read_status["Status"] == "failed"].head(8)
        raise ValueError("没有成功读取任何光谱组。请检查输入文件。详情：" + failed.to_string(index=False))
    state["spectra_groups"] = spectra_groups
    state["read_status"] = read_status
    state["invalid_report"] = invalid_report

    mean_preview = build_mean_preview_spectrum(spectra_groups)
    if interactive:
        line_config = dialogs.configure_lines(root, mean_preview, module_spec, run_config)
    else:
        if line_reference_rows is None:
            line_reference_rows = [
                {"Use": True, "Element": "Ca", "ReferenceWavelength": 393.366, "MatchHalfWidth": 0.35, "PeakHalfWidth": 0.10, "BgInner": 0.18, "BgOuter": 0.36, "Weight": 1.0},
                {"Use": True, "Element": "Ca", "ReferenceWavelength": 396.847, "MatchHalfWidth": 0.35, "PeakHalfWidth": 0.10, "BgInner": 0.18, "BgOuter": 0.36, "Weight": 1.0},
            ]
        line_config = build_line_config_from_reference_rows(line_reference_rows, mean_preview)
    write_user_table(line_config, paths.tables / f"{_chapter_file_name(module_spec, '谱线配置表')}.csv", config)
    state["line_config"] = line_config
    save_json_state({"Status": "line_config_ready", "LineConfig": line_config}, paths.state / "章节状态.json")

    line_metrics, diagnostic_log = compute_line_metrics(spectra_groups, line_config, module_spec, run_config)
    if line_metrics.empty:
        raise ValueError("谱线指标表为空。请检查谱线窗口是否落在波长范围内。")
    write_user_table(line_metrics, paths.tables / f"{_chapter_file_name(module_spec, '每条线指标明细表')}.csv", config)
    write_user_table(diagnostic_log, paths.logs / f"{_chapter_file_name(module_spec, '诊断日志')}.csv", config)
    state["line_metrics"] = line_metrics
    state["diagnostic_log"] = diagnostic_log

    sample_summary, parameter_summary = aggregate_metrics(line_metrics, module_spec, run_config)
    sample_summary = score_sample_summary(sample_summary, module_spec, run_config)
    parameter_summary = score_candidates(parameter_summary, line_metrics, module_spec, run_config)
    decision_aid = build_decision_aid_summary(parameter_summary, line_metrics, module_spec, run_config)
    write_user_table(sample_summary, paths.tables / f"{_chapter_file_name(module_spec, '每样品组指标汇总表')}.csv", config)
    write_user_table(parameter_summary, paths.tables / f"{_chapter_file_name(module_spec, '每参数组综合汇总表')}.csv", config)
    write_user_table(decision_aid["Table"], paths.tables / f"{_chapter_file_name(module_spec, '人工判读辅助表')}.csv", config)
    write_text_report(str(decision_aid["Text"]), paths.tables / f"{_chapter_file_name(module_spec, '人工判读说明')}.txt")
    state["sample_summary"] = sample_summary
    state["parameter_summary"] = parameter_summary
    state["decision_aid"] = decision_aid

    figures: list[Path] = []
    if output_options.trend_plots:
        figures.extend(plot_trend_metrics(parameter_summary, sample_summary, paths, module_spec, run_config))
    if output_options.overlay_spectra:
        figures.append(plot_overlay_spectra(spectra_groups, paths, module_spec, run_config))
    if output_options.local_windows:
        figures.extend(plot_line_review_figures(spectra_groups, line_config, line_metrics, paths, module_spec, run_config))
    if output_options.sample_comparison or sample_summary["SampleGroupName"].nunique() > 1:
        sample_fig = plot_sample_comparison(sample_summary, paths, module_spec, run_config)
        if sample_fig is not None:
            figures.append(sample_fig)
    state["figures"] = [str(path) for path in figures]
    state["status"] = "completed"
    state["completed_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    save_json_state(
        {
            "Status": "completed",
            "CompletedAt": state["completed_at"],
            "ModuleSpec": module_spec.to_dict(),
            "Paths": paths.as_dict(),
            "ParameterSummary": parameter_summary,
            "DecisionAid": decision_aid,
        },
        paths.state / "章节状态.json",
    )
    return state


def run_plan(
    input_root: Path,
    output_base: Path,
    module_plan: pd.DataFrame,
    output_options: OutputOptions,
    config: AppConfig | None = None,
    root: Any = None,
    interactive: bool = False,
    session_id: str | None = None,
) -> dict[str, object]:
    cfg = config or build_default_config()
    sid = session_id or _now_id()
    session_paths = create_session_paths(output_base, cfg, sid)
    _write_session_summary(sid, input_root, session_paths, cfg)
    chapters: list[dict[str, object]] = []
    for _, row in module_plan.iterrows():
        if not bool(row.get("Run", False)):
            continue
        module_id = str(row["ModuleId"])
        if module_id == "skip":
            continue
        module_spec = cfg.module_specs[module_id]
        state = run_chapter(
            input_root=Path(str(row["InputRoot"])),
            session_paths=session_paths,
            module_spec=module_spec,
            output_options=output_options,
            config=cfg,
            run_label=str(row.get("DisplayName", row.get("FolderName", module_spec.chapter_name))),
            root=root,
            interactive=interactive,
        )
        chapters.append(state)
    if not chapters:
        raise RuntimeError("没有任何寻优任务被选中，终止流程。")
    dashboard_path = create_dashboard_html(session_paths.output_root, chapters, cfg)
    session_state = {
        "SessionId": sid,
        "InputRoot": str(input_root),
        "OutputRoot": str(session_paths.output_root),
        "Paths": session_paths.as_dict(),
        "SelectedModules": [state["module_spec"].module_id for state in chapters],
        "Dashboard": str(dashboard_path),
        "OutputOptions": output_options.to_dict(),
        "ChapterStates": [
            {
                "ModuleSpec": state["module_spec"].to_dict(),
                "Paths": state["paths"].as_dict(),
                "Status": state["status"],
                "CompletedAt": state["completed_at"],
            }
            for state in chapters
        ],
    }
    save_json_state(session_state, session_paths.state_root / "会话状态.json")
    return {"session": session_state, "chapters": chapters, "dashboard": dashboard_path, "output_options": output_options.to_dict()}


def run_interactive() -> dict[str, object]:
    cfg = build_default_config()
    root = dialogs.make_root()
    try:
        input_root, output_base = dialogs.select_input_output(root, cfg.project_root)
        plan = detect_optimization_plan(input_root, cfg)
        plan = dialogs.confirm_optimization_plan(root, plan, cfg)
        options = dialogs.confirm_output_options(root)
        result = run_plan(input_root, output_base, plan, options, cfg, root=root, interactive=True)
        show_result_viewer(result, cfg)
        return result
    except Exception as exc:
        dialogs.show_error(root, "参数寻优失败", str(exc))
        raise
    finally:
        root.destroy()


def create_synthetic_dataset(input_root: Path) -> None:
    w = np.arange(392.0, 398.0001, 0.02)
    params = [50, 60, 70]
    rng = np.random.default_rng(42)
    for param in params:
        folder = ensure_dir(input_root / f"{param}mJ")
        amp = param / 50.0
        for file_idx in range(1, 3):
            spectra = np.zeros((w.size, 4), dtype=float)
            for rep in range(4):
                drift = 1.0 + 0.015 * (rep + 1) + 0.01 * file_idx
                y = 90 + 0.4 * (w - np.min(w))
                y += amp * drift * 450 * np.exp(-((w - 393.366) / 0.055) ** 2)
                y += amp * drift * 360 * np.exp(-((w - 396.847) / 0.060) ** 2)
                y += 4 * np.sin(w * (0.8 + 0.05 * rep))
                y += rng.normal(0, 1.2, size=w.size)
                spectra[:, rep] = y
            np.savetxt(folder / f"synthetic_{file_idx:02d}.csv", np.column_stack([w, spectra]), delimiter=",", fmt="%.8g")


def run_self_test(work_root: Path | None = None, headless: bool = True) -> dict[str, object]:
    cfg = build_default_config()
    root = work_root or ensure_dir(repository_root() / "_selftest_runs" / _now_id("run"))
    input_root = ensure_dir(root / "input_energy")
    output_base = ensure_dir(root / "output")
    create_synthetic_dataset(input_root)
    plan = detect_optimization_plan(input_root, cfg)
    plan["ModuleId"] = "energy"
    plan["ModuleName"] = cfg.module_specs["energy"].chapter_name
    plan["Run"] = True
    options = OutputOptions.full_diagnostic()
    result = run_plan(input_root, output_base, plan, options, cfg, interactive=False, session_id=_now_id("LIBSOPT_SELFTEST"))
    dashboard = result["dashboard"]
    if not headless:
        open_dashboard(dashboard, headless=False)
    chapters = result["chapters"]
    first = chapters[0]
    figures = list(first["paths"].figures.glob("*.png"))  # type: ignore[union-attr]
    tables = list(first["paths"].tables.glob("*.csv"))  # type: ignore[union-attr]
    return {
        "Passed": True,
        "WorkRoot": str(root),
        "InputRoot": str(input_root),
        "OutputRoot": result["session"]["OutputRoot"],
        "Dashboard": str(dashboard),
        "DetectedModule": str(plan["ModuleId"].iloc[0]),
        "GroupCount": int(len(first["groups_auto"])),
        "LineMetricCount": int(len(first["line_metrics"])),
        "ParameterSummaryRows": int(len(first["parameter_summary"])),
        "FigureCount": len(figures),
        "TableCount": len(tables),
        "DashboardReady": Path(dashboard).exists(),
    }
