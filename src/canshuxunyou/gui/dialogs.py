from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from tkinter import BOTH, END, LEFT, RIGHT, VERTICAL, BooleanVar, Canvas, Entry, Label, StringVar, Tk, Toplevel, filedialog, messagebox, ttk

import numpy as np
import pandas as pd

from ..analysis.line_config import (
    build_line_config_from_reference_rows,
    default_line_config,
    recommended_reference_rows,
    validate_line_config,
)
from ..config import AppConfig
from ..models import ModuleSpec, OutputOptions
from ..state import write_user_table
from .output_level_dialog import OutputLevelCompareDialog


MODULE_CHOICE_LABELS = {
    "energy": "能量寻优",
    "delay": "延时寻优",
    "defocus": "离焦量寻优",
}

READONLY_CELL_BG = "#f3f4f6"
EDITABLE_CELL_BG = "#fff7cc"
HEADER_CELL_BG = "#e8edf3"

PLAN_STATUS_LABELS = {
    "success": "解析成功",
    "conflict": "类型冲突",
    "no_csv": "未找到表格数据",
    "low_confidence": "置信度较低",
    "unrecognized": "未识别",
}

PARSE_STATUS_LABELS = {
    "ok": "解析成功",
    "failed": "解析失败",
    "gui_edited": "人工修正",
    "gui_confirmed": "人工确认",
}

MAPPING_TEMPLATE_COLUMN_LABELS = {
    "GroupId": "组别编号",
    "GroupPath": "分组路径",
    "FolderName": "来源文件夹",
    "SampleGroupName": "寻优类型",
    "ParameterValue": "修正参数值",
    "ParameterUnit": "单位",
    "Run": "参与优化分析",
    "Notes": "备注",
}

DEFAULT_ENABLED_LINE_SYMBOLS = {"C", "H", "O", "N"}
DEFAULT_ENABLED_LINE_NAMES = {"碳", "氢", "氧", "氮"}


def make_root() -> Tk:
    root = Tk()
    root.title("参数寻优")
    root.withdraw()
    root.update_idletasks()
    return root


def select_input_output(root: Tk, start_dir: Path) -> tuple[Path, Path]:
    result: dict[str, Path] = {}
    finished = BooleanVar(value=False)
    for child in root.winfo_children():
        child.destroy()
    root.title("选择输入与输出目录")
    root.geometry("860x230+160+120")
    root.minsize(760, 220)
    root.deiconify()

    input_var = StringVar(value="")
    output_var = StringVar(value="")

    main = ttk.Frame(root, padding=(14, 12))
    main.pack(fill=BOTH, expand=True)
    main.columnconfigure(1, weight=1)

    ttk.Label(main, text="请在同一窗口内选择寻优数据根目录和结果输出目录。").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

    ttk.Label(main, text="输入目录").grid(row=1, column=0, sticky="w", padx=(0, 8), pady=6)
    ttk.Entry(main, textvariable=input_var).grid(row=1, column=1, sticky="ew", pady=6)

    ttk.Label(main, text="输出目录").grid(row=2, column=0, sticky="w", padx=(0, 8), pady=6)
    ttk.Entry(main, textvariable=output_var).grid(row=2, column=1, sticky="ew", pady=6)

    def browse_input() -> None:
        initial = input_var.get().strip() or str(start_dir)
        selected = filedialog.askdirectory(parent=root, title="请选择寻优数据根目录", initialdir=initial, mustexist=True)
        if selected:
            input_var.set(selected)

    def browse_output() -> None:
        initial = output_var.get().strip() or input_var.get().strip() or str(start_dir)
        selected = filedialog.askdirectory(parent=root, title="请选择参数寻优输出目录", initialdir=initial, mustexist=True)
        if selected:
            output_var.set(selected)

    ttk.Button(main, text="浏览输入目录", command=browse_input).grid(row=1, column=2, sticky="ew", padx=(8, 0), pady=6)
    ttk.Button(main, text="浏览输出目录", command=browse_output).grid(row=2, column=2, sticky="ew", padx=(8, 0), pady=6)

    button_frame = ttk.Frame(main)
    button_frame.grid(row=3, column=0, columnspan=3, sticky="e", pady=(18, 0))

    def confirm() -> None:
        input_path = Path(input_var.get().strip())
        output_path = Path(output_var.get().strip())
        if not input_path.exists() or not input_path.is_dir():
            messagebox.showerror("目录无效", "请选择有效的输入目录。", parent=root)
            return
        if not output_path.exists() or not output_path.is_dir():
            messagebox.showerror("目录无效", "请选择有效的输出目录。", parent=root)
            return
        result["input"] = input_path
        result["output"] = output_path
        finished.set(True)

    def cancel() -> None:
        finished.set(True)

    ttk.Button(button_frame, text="取消", command=cancel, width=12).pack(side=LEFT, padx=(0, 8))
    ttk.Button(button_frame, text="确认并继续", command=confirm, width=14).pack(side=LEFT)

    root.protocol("WM_DELETE_WINDOW", cancel)
    root.lift()
    root.focus_force()
    root.attributes("-topmost", True)
    root.after(500, lambda: root.attributes("-topmost", False))
    root.update_idletasks()
    root.update()
    root.grab_set()
    try:
        root.wait_variable(finished)
    finally:
        try:
            root.grab_release()
        except Exception:
            pass
        root.withdraw()
        for child in root.winfo_children():
            child.destroy()
        root.title("参数寻优")
    if not result:
        raise RuntimeError("用户取消输入/输出目录选择，终止当前流程。")
    return result["input"], result["output"]


def _module_label_to_id() -> dict[str, str]:
    return {label: module_id for module_id, label in MODULE_CHOICE_LABELS.items()}


def _module_choice_label(module_id: object) -> str:
    return MODULE_CHOICE_LABELS.get(str(module_id), "")


def _plan_status_label(status: object) -> str:
    return PLAN_STATUS_LABELS.get(str(status), str(status or ""))


def _parse_status_label(status: object) -> str:
    return PARSE_STATUS_LABELS.get(str(status), str(status or ""))


def confirm_optimization_plan(root: Tk, plan: pd.DataFrame, config: AppConfig) -> pd.DataFrame:
    out = plan.copy()
    for col, default in {
        "RepresentativeCsvPath": "",
        "AutoUsable": False,
        "AutoStatus": "",
        "AutoReason": "",
        "ManualModuleId": "",
        "ApplyMode": "manual",
    }.items():
        if col not in out.columns:
            out[col] = default
    records = out.to_dict(orient="records")
    if not records:
        raise RuntimeError("自动解析没有产生任何可确认的目录。")

    label_to_id = _module_label_to_id()
    result: list[dict[str, object]] = []
    dialog = Toplevel(root)
    dialog.title("寻优目录自动解析与人工干预")
    row_count = max(len(records), 1)
    dialog.geometry(f"1180x{max(420, min(720, 310 + row_count * 54))}")
    dialog.minsize(980, 380)
    dialog.columnconfigure(0, weight=1)
    dialog.rowconfigure(1, weight=1)

    intro = (
        "请逐行确认寻优目录。自动解析失败的行必须在下方手动选择类型；"
        "自动解析成功的行也可以改用手动结果。"
    )
    ttk.Label(dialog, text=intro).grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))

    content_frame = ttk.Frame(dialog)
    content_frame.grid(row=1, column=0, sticky="new", padx=14, pady=(0, 4))
    content_frame.columnconfigure(0, weight=1)

    auto_frame = ttk.LabelFrame(content_frame, text="自动解析应用区", padding=(8, 6))
    auto_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    manual_frame = ttk.LabelFrame(content_frame, text="手动分配应用区", padding=(8, 6))
    manual_frame.grid(row=1, column=0, sticky="ew")

    auto_vars: dict[int, BooleanVar] = {}
    manual_vars: dict[int, BooleanVar] = {}
    manual_choices: dict[int, StringVar] = {}

    headers = ("文件夹名称", "解析类型/状态", "真实表格参考路径", "采用")
    widths = (18, 34, 72, 12)
    for col_idx, (header, width) in enumerate(zip(headers, widths)):
        ttk.Label(auto_frame, text=header).grid(row=0, column=col_idx, sticky="w", padx=6, pady=4)
        auto_frame.columnconfigure(col_idx, weight=1 if col_idx == 2 else 0, minsize=width * 8)
    manual_headers = ("文件夹名称", "手动选择类型", "真实表格参考路径", "采用")
    for col_idx, (header, width) in enumerate(zip(manual_headers, widths)):
        ttk.Label(manual_frame, text=header).grid(row=0, column=col_idx, sticky="w", padx=6, pady=4)
        manual_frame.columnconfigure(col_idx, weight=1 if col_idx == 2 else 0, minsize=width * 8)

    def set_mode(row_idx: int, mode: str) -> None:
        if mode == "auto":
            if not bool(records[row_idx].get("AutoUsable", False)):
                auto_vars[row_idx].set(False)
                manual_vars[row_idx].set(True)
                return
            auto_vars[row_idx].set(True)
            manual_vars[row_idx].set(False)
        else:
            manual_vars[row_idx].set(True)
            auto_vars[row_idx].set(False)

    def shorten_path(value: object, limit: int = 110) -> str:
        text = str(value or "")
        if len(text) <= limit:
            return text
        return "..." + text[-limit:]

    for idx, row in enumerate(records):
        folder_name = str(row.get("FolderName", "未识别目录") or "未识别目录")
        rep_path = shorten_path(row.get("RepresentativeCsvPath", ""))
        suggested = str(row.get("SuggestedModuleId", "skip"))
        auto_label = _module_choice_label(suggested) or "未识别"
        confidence = float(row.get("SuggestedConfidence", 0.0) or 0.0)
        status = _plan_status_label(row.get("AutoStatus", ""))
        reason = str(row.get("AutoReason", ""))
        auto_text = f"{auto_label} | {status} | 置信度 {confidence:.2f}"
        if reason:
            auto_text += f" | {reason}"
        auto_usable = bool(row.get("AutoUsable", False))
        auto_vars[idx] = BooleanVar(value=auto_usable)
        manual_default = _module_choice_label(row.get("ManualModuleId", "")) or _module_choice_label(suggested)
        if not manual_default:
            manual_default = "请手动选择"
        manual_choices[idx] = StringVar(value=manual_default)
        manual_vars[idx] = BooleanVar(value=not auto_usable)

        ttk.Label(auto_frame, text=folder_name).grid(row=idx + 1, column=0, sticky="w", padx=6, pady=3)
        ttk.Label(auto_frame, text=auto_text).grid(row=idx + 1, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(auto_frame, text=rep_path).grid(row=idx + 1, column=2, sticky="w", padx=6, pady=3)
        auto_check = ttk.Checkbutton(
            auto_frame,
            text="采用自动",
            variable=auto_vars[idx],
            command=lambda row_idx=idx: set_mode(row_idx, "auto"),
        )
        auto_check.grid(row=idx + 1, column=3, sticky="w", padx=6, pady=3)
        if not auto_usable:
            auto_check.state(["disabled"])

        ttk.Label(manual_frame, text=folder_name).grid(row=idx + 1, column=0, sticky="w", padx=6, pady=3)
        combo = ttk.Combobox(
            manual_frame,
            textvariable=manual_choices[idx],
            values=["请手动选择", *MODULE_CHOICE_LABELS.values()],
            state="readonly",
            width=22,
        )
        combo.grid(row=idx + 1, column=1, sticky="w", padx=6, pady=3)
        ttk.Label(manual_frame, text=rep_path).grid(row=idx + 1, column=2, sticky="w", padx=6, pady=3)
        ttk.Checkbutton(
            manual_frame,
            text="采用手动",
            variable=manual_vars[idx],
            command=lambda row_idx=idx: set_mode(row_idx, "manual"),
        ).grid(row=idx + 1, column=3, sticky="w", padx=6, pady=3)

    button_frame = ttk.Frame(dialog)
    button_frame.grid(row=2, column=0, sticky="ew", padx=14, pady=(8, 12))
    button_frame.columnconfigure(0, weight=1)
    action_frame = ttk.Frame(button_frame)
    action_frame.grid(row=0, column=1, sticky="e")

    def confirm() -> None:
        selected: list[dict[str, object]] = []
        errors: list[str] = []
        for idx, row in enumerate(records):
            folder_name = str(row.get("FolderName", "未识别目录") or "未识别目录")
            chosen = dict(row)
            if manual_vars[idx].get():
                label = manual_choices[idx].get()
                module_id = label_to_id.get(label, "")
                if not module_id:
                    errors.append(folder_name)
                    continue
                chosen["ManualModuleId"] = module_id
                chosen["ModuleId"] = module_id
                chosen["ModuleName"] = config.module_specs[module_id].chapter_name
                chosen["Run"] = True
                chosen["ApplyMode"] = "manual"
            elif auto_vars[idx].get() and bool(row.get("AutoUsable", False)):
                module_id = str(row.get("SuggestedModuleId", "skip"))
                if module_id not in config.module_specs:
                    errors.append(folder_name)
                    continue
                chosen["ModuleId"] = module_id
                chosen["ModuleName"] = config.module_specs[module_id].chapter_name
                chosen["Run"] = True
                chosen["ApplyMode"] = "auto"
            else:
                errors.append(folder_name)
                continue
            if int(chosen.get("CsvFileCount", 0) or 0) <= 0:
                errors.append(f"{folder_name}（未找到表格数据）")
                continue
            selected.append(chosen)
        if errors:
            messagebox.showerror("请选择寻优类型", "以下目录需要选择有效的寻优类型：\n" + "\n".join(errors), parent=dialog)
            return
        if not selected:
            messagebox.showerror("没有可运行任务", "至少需要确认一个寻优任务。", parent=dialog)
            return
        result.extend(selected)
        dialog.destroy()

    ttk.Button(action_frame, text="取消", command=dialog.destroy, width=12).pack(side=LEFT, padx=(0, 8))
    ttk.Button(action_frame, text="确认并继续", command=confirm, width=14).pack(side=LEFT)
    dialog.wait_window()
    if not result:
        raise RuntimeError("用户取消寻优目录确认，终止流程。")
    return pd.DataFrame(result)


def confirm_output_options(root: Tk) -> OutputOptions:
    from PyQt5.QtWidgets import QApplication, QDialog

    root.withdraw()
    root.update_idletasks()
    app = QApplication.instance() or QApplication([])
    dialog = OutputLevelCompareDialog()
    if dialog.exec_() != QDialog.Accepted:
        raise RuntimeError("用户取消输出内容确认，终止流程。")
    return _output_options_from_payload(dialog.selection_payload())


def _output_options_from_payload(payload: dict[str, object]) -> OutputOptions:
    profile = str(payload.get("profile") or "main_report")
    raw_features = payload.get("features", {})
    features = raw_features if isinstance(raw_features, dict) else {}
    if profile == "full_diagnostic":
        opts = OutputOptions.full_diagnostic()
        opts.export_plot_bundles = True
        return opts

    if profile == "custom":
        opts = OutputOptions(
            output_profile="full_diagnostic" if bool(features.get("single_metric_plots", False)) else "custom",
            tables=bool(features.get("tables", True)),
            states=bool(features.get("state_files", True)),
            logs=bool(features.get("diagnostic_logs", True)),
            trend_plots=bool(features.get("trend_overview", True) or features.get("single_metric_plots", False)),
            overlay_spectra=bool(features.get("overlay_spectrum", True)),
            local_windows=bool(features.get("line_local_window", True) or features.get("line_metric_trend", True)),
            sample_comparison=bool(features.get("sample_comparison", False)),
            export_plot_bundles=True,
        )
        return opts

    opts = OutputOptions.main_report()
    opts.export_plot_bundles = True
    return opts


def _mapping_template_columns() -> list[str]:
    return ["GroupId", "GroupPath", "FolderName", "SampleGroupName", "ParameterValue", "ParameterUnit", "Run", "Notes"]


def _coerce_run_flag(value: object) -> bool:
    if pd.isna(value):
        return False
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "是", "参与", "run"}:
        return True
    if text in {"0", "false", "no", "n", "否", "不参与", "skip", ""}:
        return False
    return bool(value)


def _write_mapping_templates(mapping: pd.DataFrame, template_dir: Path, module_spec: ModuleSpec, config: AppConfig) -> tuple[Path, Path | None]:
    template_dir.mkdir(parents=True, exist_ok=True)
    stem = f"第{module_spec.chapter_no}章_{module_spec.chapter_name}_手动参数映射模板"
    data = mapping.copy()
    for col in _mapping_template_columns():
        if col not in data.columns:
            data[col] = ""
    data = data[_mapping_template_columns()]
    display_data = data.rename(columns=MAPPING_TEMPLATE_COLUMN_LABELS)
    csv_path = write_user_table(display_data, template_dir / f"{stem}.csv", config, localize=False)
    xlsx_path = template_dir / f"{stem}.xlsx"
    try:
        display_data.to_excel(xlsx_path, index=False)
    except Exception:
        xlsx_path = None
    return csv_path, xlsx_path


def _read_mapping_template(file_name: str) -> pd.DataFrame:
    path = Path(file_name)
    if path.suffix.lower() in {".xlsx", ".xls"}:
        edited = pd.read_excel(path)
    else:
        edited = pd.read_csv(path, encoding="utf-8-sig")
    edited = edited.rename(columns={label: key for key, label in MAPPING_TEMPLATE_COLUMN_LABELS.items()})
    required = {"GroupId", "SampleGroupName", "ParameterValue", "ParameterUnit"}
    missing = sorted(required.difference(edited.columns))
    if missing:
        raise ValueError("参数映射模板缺少列：" + "、".join(MAPPING_TEMPLATE_COLUMN_LABELS.get(col, col) for col in missing))
    if "Run" not in edited.columns:
        edited["Run"] = True
    if "Notes" not in edited.columns:
        edited["Notes"] = ""
    edited["ParameterValue"] = pd.to_numeric(edited["ParameterValue"], errors="coerce")
    return edited


def _merge_mapping_edits(mapping: pd.DataFrame, edited: pd.DataFrame) -> pd.DataFrame:
    out = mapping.drop(columns=["SampleGroupName", "ParameterValue", "ParameterUnit", "Notes", "Run"], errors="ignore").merge(
        edited[["GroupId", "SampleGroupName", "ParameterValue", "ParameterUnit", "Run", "Notes"]],
        on="GroupId",
        how="left",
    )
    out["Run"] = out["Run"].where(out["Run"].notna(), out["ParameterValue"].notna()).map(_coerce_run_flag)
    return out


def _sort_and_renumber_mapping(mapping: pd.DataFrame) -> pd.DataFrame:
    rows = mapping.copy()
    rows["ParameterValue"] = pd.to_numeric(rows["ParameterValue"], errors="coerce")
    rows = rows.sort_values(["ParameterValue", "FolderName"], na_position="last").reset_index(drop=True)
    rows["GroupId"] = [f"G{idx:03d}" for idx in range(1, len(rows) + 1)]
    return rows


def _display_number(value: object) -> str:
    if pd.isna(value):
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"


def _make_cell(parent: ttk.Frame, text: object, row: int, column: int, width: int, bg: str) -> Label:
    label = Label(
        parent,
        text=str(text or ""),
        bg=bg,
        anchor="w",
        relief="solid",
        borderwidth=1,
        padx=5,
        pady=4,
        width=width,
    )
    label.grid(row=row, column=column, sticky="nsew")
    return label


def _mapping_editor_dialog(
    root: Tk,
    mapping: pd.DataFrame,
    module_spec: ModuleSpec,
    template_dir: Path,
    config: AppConfig,
) -> pd.DataFrame:
    rows = _sort_and_renumber_mapping(mapping)
    for col in ["SampleGroupName", "ParameterUnit", "Notes", "ParseStatus"]:
        if col not in rows.columns:
            rows[col] = ""
    if "Run" not in rows.columns:
        rows["Run"] = True
    rows["Run"] = rows["Run"].map(_coerce_run_flag)
    rows["ParameterValue"] = pd.to_numeric(rows["ParameterValue"], errors="coerce")
    records = rows.to_dict(orient="records")
    result: list[dict[str, object]] = []

    dialog = Toplevel(root)
    dialog.title(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：参数映射修正")
    dialog.geometry("1320x620")

    ttk.Label(
        dialog,
        text="提示：浅灰色背景列为程序解析结果（只读），浅黄色背景列可直接双击修改。",
        foreground="#b00020",
    ).pack(anchor="w", padx=10, pady=(10, 4))

    body = ttk.Frame(dialog)
    body.pack(fill=BOTH, expand=True, padx=10, pady=6)

    table_area = ttk.Frame(body)
    table_area.pack(side=LEFT, fill=BOTH, expand=True)
    panel = ttk.Frame(body)
    panel.pack(side=RIGHT, fill="y", padx=(10, 0))

    canvas = Canvas(table_area, highlightthickness=0)
    yscroll = ttk.Scrollbar(table_area, orient=VERTICAL, command=canvas.yview)
    xscroll = ttk.Scrollbar(table_area, orient="horizontal", command=canvas.xview)
    table = ttk.Frame(canvas)
    table_id = canvas.create_window((0, 0), window=table, anchor="nw")
    canvas.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")
    xscroll.grid(row=1, column=0, sticky="ew")
    table_area.rowconfigure(0, weight=1)
    table_area.columnconfigure(0, weight=1)

    table_columns = [
        ("Run", "参与优化分析", 12, "check"),
        ("GroupId", "组别编号", 10, "readonly"),
        ("FolderName", "来源文件夹", 18, "readonly"),
        ("AutoParameterValue", "自动解析值", 12, "readonly"),
        ("SampleGroupName", "寻优类型", 16, "editable"),
        ("ParameterValue", "修正参数值", 12, "editable"),
        ("ParameterUnit", "单位", 8, "editable"),
        ("ParseStatus", "解析状态", 12, "readonly"),
        ("Notes", "备注", 36, "readonly"),
    ]
    variables: list[dict[str, object]] = []

    def configure_scroll_region(_event: object | None = None) -> None:
        canvas.configure(scrollregion=canvas.bbox("all"))

    def resize_table(_event: object | None = None) -> None:
        canvas.itemconfigure(table_id, height=max(table.winfo_reqheight(), canvas.winfo_height()))

    table.bind("<Configure>", configure_scroll_region)
    canvas.bind("<Configure>", resize_table)

    def sync_records() -> None:
        for idx, row_vars in enumerate(variables):
            if idx >= len(records):
                continue
            record = records[idx]
            record["Run"] = bool(row_vars["Run"].get())  # type: ignore[index, union-attr]
            sample = str(row_vars["SampleGroupName"].get()).strip()  # type: ignore[index, union-attr]
            value_text = str(row_vars["ParameterValue"].get()).strip()  # type: ignore[index, union-attr]
            unit = str(row_vars["ParameterUnit"].get()).strip()  # type: ignore[index, union-attr]
            changed = (
                sample != str(record.get("SampleGroupName", ""))
                or value_text != _display_number(record.get("ParameterValue", ""))
                or unit != str(record.get("ParameterUnit", ""))
            )
            record["SampleGroupName"] = sample
            record["ParameterValue"] = pd.to_numeric(value_text, errors="coerce") if value_text else np.nan
            record["ParameterUnit"] = unit
            if changed:
                record["ParseStatus"] = "gui_edited"

    def rebuild_records_from_frame(sort_after_edit: bool = False) -> None:
        nonlocal records
        sync_records()
        if sort_after_edit:
            records = _sort_and_renumber_mapping(pd.DataFrame(records)).to_dict(orient="records")
            render_table()

    def focus_entry(entry: Entry) -> None:
        entry.focus_set()
        entry.selection_range(0, END)

    def render_table() -> None:
        for child in table.winfo_children():
            child.destroy()
        variables.clear()
        for col_idx, (_, title, width, kind) in enumerate(table_columns):
            bg = EDITABLE_CELL_BG if kind in {"editable", "check"} else HEADER_CELL_BG
            _make_cell(table, title, 0, col_idx, width, bg)
            table.columnconfigure(col_idx, weight=1 if title in {"来源文件夹", "备注"} else 0)
        for row_idx, record in enumerate(records, start=1):
            row_vars: dict[str, object] = {
                "Run": BooleanVar(value=bool(record.get("Run", True))),
                "SampleGroupName": StringVar(value=str(record.get("SampleGroupName", ""))),
                "ParameterValue": StringVar(value=_display_number(record.get("ParameterValue", ""))),
                "ParameterUnit": StringVar(value=str(record.get("ParameterUnit", ""))),
            }
            variables.append(row_vars)
            for col_idx, (key, _, width, kind) in enumerate(table_columns):
                if kind == "check":
                    cell = ttk.Frame(table)
                    cell.grid(row=row_idx, column=col_idx, sticky="nsew")
                    Label(cell, bg=EDITABLE_CELL_BG, relief="solid", borderwidth=1, width=width, height=1).pack(fill=BOTH, expand=True)
                    check = ttk.Checkbutton(
                        cell,
                        variable=row_vars["Run"],  # type: ignore[arg-type]
                        command=sync_records,
                    )
                    check.place(relx=0.5, rely=0.5, anchor="center")
                elif kind == "editable":
                    text_var = row_vars[key]  # type: ignore[index]
                    entry = Entry(
                        table,
                        textvariable=text_var,  # type: ignore[arg-type]
                        bg=EDITABLE_CELL_BG,
                        relief="solid",
                        borderwidth=1,
                        width=width,
                    )
                    entry.grid(row=row_idx, column=col_idx, sticky="nsew")
                    entry.bind("<Double-1>", lambda _event, widget=entry: focus_entry(widget))
                    if key == "ParameterValue":
                        entry.bind("<FocusOut>", lambda _event: rebuild_records_from_frame(True))
                        entry.bind("<Return>", lambda _event: rebuild_records_from_frame(True))
                    else:
                        entry.bind("<FocusOut>", lambda _event: sync_records())
                        entry.bind("<Return>", lambda _event: sync_records())
                else:
                    if key == "AutoParameterValue":
                        value = _display_number(record.get(key, ""))
                    elif key == "ParseStatus":
                        value = _parse_status_label(record.get(key, ""))
                    else:
                        value = record.get(key, "")
                    _make_cell(table, value, row_idx, col_idx, width, READONLY_CELL_BG)
        configure_scroll_region()

    def import_template() -> None:
        file_name = filedialog.askopenfilename(
            parent=dialog,
            title="请选择修正后的参数映射表",
            filetypes=[("参数映射表", "*.csv *.xlsx *.xls"), ("所有文件", "*.*")],
        )
        if not file_name:
            return
        try:
            sync_records()
            edited = _read_mapping_template(file_name)
            merged = _merge_mapping_edits(pd.DataFrame(records), edited)
            records.clear()
            records.extend(_sort_and_renumber_mapping(merged).to_dict(orient="records"))
            render_table()
        except Exception as exc:
            messagebox.showerror("导入失败", str(exc), parent=dialog)

    def export_template() -> None:
        sync_records()
        csv_path, xlsx_path = _write_mapping_templates(pd.DataFrame(records), template_dir, module_spec, config)
        message = f"已导出逗号分隔模板：\n{csv_path}"
        if xlsx_path is not None:
            message += f"\n\n已导出电子表格模板：\n{xlsx_path}"
        messagebox.showinfo("模板已导出", message, parent=dialog)

    def select_all(run: bool) -> None:
        for idx, row_vars in enumerate(variables):
            row_vars["Run"].set(run)  # type: ignore[index, union-attr]
            if idx < len(records):
                records[idx]["Run"] = run

    def confirm() -> None:
        sync_records()
        final_records = _sort_and_renumber_mapping(pd.DataFrame(records)).to_dict(orient="records")
        enabled = [row for row in final_records if bool(row.get("Run", False))]
        if not enabled:
            messagebox.showerror("没有可运行分组", "至少需要保留一个参与分析的参数组。", parent=dialog)
            return
        bad = [str(row["GroupId"]) for row in enabled if pd.isna(row.get("ParameterValue"))]
        if bad:
            messagebox.showerror("参数值无效", "以下分组缺少有效参数值：" + ", ".join(bad), parent=dialog)
            return
        result.extend(final_records)
        dialog.destroy()

    render_table()
    ttk.Label(panel, text="全局操作").pack(anchor="w", pady=(0, 8))
    ttk.Button(panel, text="全部参与", command=lambda: select_all(True)).pack(fill="x", pady=3)
    ttk.Button(panel, text="全部取消", command=lambda: select_all(False)).pack(fill="x", pady=3)
    ttk.Separator(panel).pack(fill="x", pady=8)
    ttk.Button(panel, text="导出表格模板", command=export_template).pack(fill="x", pady=3)
    ttk.Button(panel, text="导入修正表", command=import_template).pack(fill="x", pady=3)
    ttk.Separator(panel).pack(fill="x", pady=8)
    ttk.Button(panel, text="确认并继续", command=confirm).pack(fill="x", pady=3)
    ttk.Button(panel, text="取消本章节", command=dialog.destroy).pack(fill="x", pady=3)
    dialog.wait_window()
    if not result:
        raise RuntimeError("用户取消参数映射修正，终止当前章节。")
    return pd.DataFrame(result)


def edit_parameter_mapping(
    root: Tk,
    groups: pd.DataFrame,
    module_spec: ModuleSpec,
    template_dir: Path,
    config: AppConfig,
) -> pd.DataFrame:
    mapping = groups.copy()
    mapping["Run"] = True
    mapping = _mapping_editor_dialog(root, mapping, module_spec, template_dir, config)
    mapping = mapping[mapping["Run"].astype(bool)].copy()
    if mapping.empty:
        raise ValueError("参数识别确认表中没有任何参与分析的分组。")
    if mapping["ParameterValue"].isna().any():
        bad = ", ".join(mapping.loc[mapping["ParameterValue"].isna(), "GroupId"].astype(str))
        raise ValueError(f"参数映射仍有无效值，分组：{bad}。")
    mapping["ParseStatus"] = mapping["ParseStatus"].where(mapping["ParseStatus"].astype(str).str.len() > 0, "gui_confirmed")
    return mapping.drop(columns=["Run"], errors="ignore")


def choose_sample_groups(root: Tk, mapping: pd.DataFrame) -> list[str]:
    names = list(dict.fromkeys(mapping["SampleGroupName"].astype(str)))
    if not names:
        raise RuntimeError("未找到寻优类型。请在参数映射中填写寻优类型。")
    if len(names) == 1:
        return names
    dialog = Toplevel(root)
    dialog.title("寻优类型选择")
    variables = []
    for name in names:
        var = BooleanVar(value=True)
        variables.append((name, var))
        ttk.Checkbutton(dialog, text=name, variable=var).pack(anchor="w", padx=12, pady=4)
    result: list[str] = []

    def confirm() -> None:
        result.extend([name for name, var in variables if var.get()])
        dialog.destroy()

    ttk.Button(dialog, text="确认并继续", command=confirm).pack(side=LEFT, padx=12, pady=12)
    ttk.Button(dialog, text="取消", command=dialog.destroy).pack(side=RIGHT, padx=12, pady=12)
    dialog.wait_window()
    if not result:
        raise RuntimeError("用户取消寻优类型选择，终止当前章节。")
    return result


def _reference_candidate_rows(config: AppConfig, mean_preview: dict[str, np.ndarray]) -> list[dict[str, object]]:
    rows = recommended_reference_rows(config, mean_preview, max_rows=None)
    if rows.empty:
        example = default_line_config()
        candidates: list[dict[str, object]] = []
        for _, row in example.iterrows():
            center = float(row.LineCenter)
            peak_half = max(float(center - row.PeakLeft), float(row.PeakRight - center))
            bg_inner = min(float(center - row.BgRight1), float(row.BgLeft2 - center))
            bg_outer = max(float(center - row.BgLeft1), float(row.BgRight2 - center))
            candidates.append(
                {
                    "Use": _is_default_enabled_reference_element(str(row.Element)),
                    "Element": str(row.Element),
                    "ReferenceWavelength": center,
                    "MatchHalfWidth": 0.30,
                    "PeakHalfWidth": peak_half,
                    "BgInner": bg_inner,
                    "BgOuter": bg_outer,
                    "Weight": float(row.Weight),
                }
            )
        return candidates
    candidates = []
    for _, row in rows.iterrows():
        element = str(row.get("元素", row.get("名称", "谱线")))
        wave = float(row["波长"])
        candidates.append(
            {
                "Use": _is_default_enabled_reference_element(element),
                "Element": element,
                "ReferenceWavelength": wave,
                "MatchHalfWidth": 0.30,
                "PeakHalfWidth": 0.20,
                "BgInner": 0.45,
                "BgOuter": 0.85,
                "Weight": 1.0,
            }
        )
    return candidates


def _is_default_enabled_reference_element(element: object) -> bool:
    text = str(element or "").strip()
    if not text:
        return False
    if any(name in text for name in DEFAULT_ENABLED_LINE_NAMES):
        return True
    parenthesized = re.findall(r"\(([A-Za-z]{1,2})\)", text)
    symbols = parenthesized or re.findall(r"\b[A-Za-z]{1,2}\b", text)
    return any(symbol.upper() in DEFAULT_ENABLED_LINE_SYMBOLS for symbol in symbols)


class ReferenceLineConfigDialog:
    columns = (
        ("Use", "启用"),
        ("Element", "元素"),
        ("ReferenceWavelength", "参考波长(nm)"),
        ("MatchHalfWidth", "匹配半宽"),
        ("PeakHalfWidth", "峰区半宽"),
        ("BgInner", "背景内侧"),
        ("BgOuter", "背景外侧"),
        ("Weight", "权重"),
    )
    numeric_keys = ("ReferenceWavelength", "MatchHalfWidth", "PeakHalfWidth", "BgInner", "BgOuter", "Weight")

    def __init__(self, config: AppConfig, mean_preview: dict[str, np.ndarray], module_spec: ModuleSpec) -> None:
        from PyQt5.QtCore import Qt
        from PyQt5.QtGui import QColor
        from PyQt5.QtWidgets import (
            QAbstractItemView,
            QDialog,
            QHBoxLayout,
            QLabel,
            QMessageBox,
            QPushButton,
            QTableWidget,
            QTableWidgetItem,
            QVBoxLayout,
        )

        self.Qt = Qt
        self.QMessageBox = QMessageBox
        self.config = config
        self.mean_preview = mean_preview
        self.module_spec = module_spec
        # 谱线库路径来自 AppConfig；AppConfig 内部通过包目录和相对路径
        # config/default_spectral_lines.csv 拼接，避免任何硬编码绝对路径。
        self.library_path = Path(config.reference_line_library_csv)
        self.dialog = QDialog()
        self.dialog.setWindowTitle(f"第{module_spec.chapter_no}章 {module_spec.chapter_name}：参考波长谱线配置")
        self.dialog.resize(1040, 600)
        layout = QVBoxLayout(self.dialog)
        context = QLabel(
            f"当前配置用于：第{module_spec.chapter_no}章 {module_spec.chapter_name}"
            f"（{module_spec.parameter_name}寻优，单位：{module_spec.parameter_unit}）"
        )
        context.setStyleSheet("font-weight: 600; color: #1f2937;")
        layout.addWidget(context)
        hint = QLabel("提示：默认仅勾选 C/H/O/N 元素谱线；其他元素可手动勾选参与分析。元素和参考波长为只读，其他参数可双击单元格直接修改。")
        hint.setStyleSheet("color: #b00020;")
        layout.addWidget(hint)

        library_row = QHBoxLayout()
        open_library = QPushButton("打开本地谱线库")
        reload_library = QPushButton("重新载入库")
        open_library.clicked.connect(self.open_library_file)
        reload_library.clicked.connect(self.reload_library_rows)
        library_row.addWidget(open_library)
        library_row.addWidget(reload_library)
        library_row.addStretch(1)
        layout.addLayout(library_row)

        self.table = QTableWidget()
        self.table.setColumnCount(len(self.columns))
        self.table.setHorizontalHeaderLabels([title for _, title in self.columns])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)

        button_row = QHBoxLayout()
        select_all = QPushButton("全选")
        select_none = QPushButton("全不选")
        add_custom = QPushButton("添加自定义谱线")
        confirm = QPushButton("确认配置")
        cancel = QPushButton("取消")
        select_all.clicked.connect(lambda: self.set_all_checked(True))
        select_none.clicked.connect(lambda: self.set_all_checked(False))
        add_custom.clicked.connect(self.add_custom_line)
        confirm.clicked.connect(self._accept_if_valid)
        cancel.clicked.connect(self.dialog.reject)
        button_row.addWidget(select_all)
        button_row.addWidget(select_none)
        button_row.addWidget(add_custom)
        button_row.addStretch(1)
        button_row.addWidget(confirm)
        button_row.addWidget(cancel)
        layout.addLayout(button_row)

        self.readonly_bg = QColor("#f3f4f6")
        self.editable_bg = QColor("#fff7cc")
        self.reload_library_rows(show_message=False)

    def set_candidate_rows(self, candidate_rows: list[dict[str, object]]) -> None:
        self.table.setRowCount(len(candidate_rows))
        for row_idx, row in enumerate(candidate_rows):
            self._populate_row(row_idx, row, custom=False)
        self.table.resizeColumnsToContents()

    def _populate_row(self, row_idx: int, row: dict[str, object], custom: bool) -> None:
        for col_idx, (key, _title) in enumerate(self.columns):
            if key == "Use":
                item = self._item("")
                item.setCheckState(self.Qt.Checked if bool(row.get("Use", True)) else self.Qt.Unchecked)
                item.setFlags(self.Qt.ItemIsEnabled | self.Qt.ItemIsUserCheckable | self.Qt.ItemIsSelectable)
                item.setBackground(self.editable_bg)
            elif key in {"Element", "ReferenceWavelength"} and not custom:
                item = self._item(self._format_value(row.get(key, "")))
                item.setFlags(self.Qt.ItemIsEnabled | self.Qt.ItemIsSelectable)
                item.setBackground(self.readonly_bg)
            else:
                item = self._item(self._format_value(row.get(key, "")))
                item.setFlags(self.Qt.ItemIsEnabled | self.Qt.ItemIsSelectable | self.Qt.ItemIsEditable)
                item.setBackground(self.editable_bg)
            self.table.setItem(row_idx, col_idx, item)

    def reload_library_rows(self, show_message: bool = True) -> None:
        try:
            rows = _reference_candidate_rows(self.config, self.mean_preview)
            self.set_candidate_rows(rows)
            if show_message:
                self.QMessageBox.information(self.dialog, "重新载入完成", f"已从本地谱线库载入 {len(rows)} 条当前波长范围内的候选谱线。")
        except Exception as exc:
            self.QMessageBox.warning(self.dialog, "重新载入失败", str(exc))

    def open_library_file(self) -> None:
        if not self.library_path.exists():
            self.QMessageBox.warning(self.dialog, "文件不存在", f"未找到本地谱线库：\n{self.library_path}")
            return
        try:
            # Windows 使用 os.startfile 交给系统默认程序打开；其他系统使用等价命令。
            if os.name == "nt":
                os.startfile(str(self.library_path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self.library_path)])
            else:
                subprocess.Popen(["xdg-open", str(self.library_path)])
        except Exception as exc:
            self.QMessageBox.warning(self.dialog, "打开失败", str(exc))
            return
        self.QMessageBox.information(self.dialog, "已打开本地谱线库", "请在外部程序中修改保存后，点击重新载入。")

    def add_custom_line(self) -> None:
        row_idx = self.table.rowCount()
        self.table.insertRow(row_idx)
        # 自定义行允许用户临时补充谱线，因此元素和参考波长也设置为可编辑。
        self._populate_row(
            row_idx,
            {
                "Use": True,
                "Element": "",
                "ReferenceWavelength": "",
                "MatchHalfWidth": 0.30,
                "PeakHalfWidth": 0.20,
                "BgInner": 0.45,
                "BgOuter": 0.85,
                "Weight": 1.0,
            },
            custom=True,
        )
        self.table.scrollToBottom()
        self.table.setCurrentCell(row_idx, 1)

    def selected_rows(self) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for row_idx in range(self.table.rowCount()):
            if self.table.item(row_idx, 0).checkState() != self.Qt.Checked:
                continue
            row: dict[str, object] = {"Use": True}
            row["Element"] = self.table.item(row_idx, 1).text().strip()
            if not row["Element"]:
                raise ValueError(f"第 {row_idx + 1} 行“元素”不能为空。")
            row["ReferenceWavelength"] = self._read_float(row_idx, 2, "参考波长(nm)")
            row["MatchHalfWidth"] = self._read_float(row_idx, 3, "匹配半宽")
            row["PeakHalfWidth"] = self._read_float(row_idx, 4, "峰区半宽")
            row["BgInner"] = self._read_float(row_idx, 5, "背景内侧")
            row["BgOuter"] = self._read_float(row_idx, 6, "背景外侧")
            row["Weight"] = self._read_float(row_idx, 7, "权重")
            rows.append(row)
        return rows

    def exec(self) -> int:
        return int(self.dialog.exec_())

    def set_all_checked(self, checked: bool) -> None:
        for row_idx in range(self.table.rowCount()):
            self.table.item(row_idx, 0).setCheckState(self.Qt.Checked if checked else self.Qt.Unchecked)

    def _accept_if_valid(self) -> None:
        try:
            rows = self.selected_rows()
            if not rows:
                self.QMessageBox.warning(self.dialog, "未选择谱线", "请至少勾选一条谱线。")
                return
            for idx, row in enumerate(rows, start=1):
                if float(row["MatchHalfWidth"]) <= 0:
                    raise ValueError(f"第 {idx} 行匹配半宽必须大于 0。")
                if float(row["PeakHalfWidth"]) <= 0:
                    raise ValueError(f"第 {idx} 行峰区半宽必须大于 0。")
                if float(row["BgInner"]) <= 0:
                    raise ValueError(f"第 {idx} 行背景内侧必须大于 0。")
                if float(row["BgOuter"]) <= float(row["BgInner"]):
                    raise ValueError(f"第 {idx} 行背景外侧必须大于背景内侧。")
                if float(row["Weight"]) <= 0:
                    raise ValueError(f"第 {idx} 行权重必须大于 0。")
        except ValueError as exc:
            self.QMessageBox.warning(self.dialog, "配置无效", str(exc))
            return
        self.dialog.accept()

    def _item(self, text: object) -> object:
        from PyQt5.QtWidgets import QTableWidgetItem

        return QTableWidgetItem(str(text))

    def _read_float(self, row: int, column: int, label: str) -> float:
        text = self.table.item(row, column).text().strip()
        try:
            return float(text)
        except ValueError as exc:
            raise ValueError(f"第 {row + 1} 行“{label}”不是有效数值。") from exc

    @staticmethod
    def _format_value(value: object) -> str:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        return f"{number:.6g}"


def configure_lines(
    root: Tk,
    mean_preview: dict[str, np.ndarray],
    module_spec: ModuleSpec,
    config: AppConfig,
) -> pd.DataFrame:
    try:
        from PyQt5.QtWidgets import QApplication, QDialog
    except ImportError as exc:
        raise RuntimeError("当前环境缺少图形表格组件，无法打开参考波长谱线配置窗口。") from exc

    app = QApplication.instance() or QApplication([])
    _ = app
    dialog = ReferenceLineConfigDialog(config, mean_preview, module_spec)
    if dialog.exec() != int(QDialog.Accepted):
        raise RuntimeError("用户取消谱线配置，终止当前章节。")
    rows = dialog.selected_rows()
    return build_line_config_from_reference_rows(rows, mean_preview)


def show_error(root: Tk | None, title: str, message: str) -> None:
    if root is not None:
        messagebox.showerror(title, message, parent=root)
