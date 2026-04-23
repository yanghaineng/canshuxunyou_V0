from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from ..config import AppConfig
from ..models import ModuleSpec, SourceInfo
from ..utils.paths import (
    is_under_any_path,
    last_path_part,
    normalize_for_compare,
    sanitize_filename,
)


BLOCKED_OUTPUT_TOKENS = (
    "参数映射模板",
    "谱线配置模板",
    "manifest",
    "会话摘要",
    "参数组识别表",
    "参数映射最终表",
    "参数手动映射表",
    "批处理状态表",
    "异常替换报告",
    "谱线配置表",
    "每条线指标明细表",
    "每样品组指标汇总表",
    "每参数组综合汇总表",
    "人工判读辅助表",
    "诊断日志",
    "来源文件清单",
)


def list_immediate_subfolders(
    root_path: Path | str,
    excluded_roots: list[Path] | tuple[Path, ...] | None = None,
    config: AppConfig | None = None,
) -> list[Path]:
    root = Path(root_path)
    if not root.exists():
        return []
    excluded = tuple(excluded_roots or ())
    folders = [p for p in root.iterdir() if p.is_dir()]
    if excluded:
        folders = [p for p in folders if not is_under_any_path(p, excluded)]
    if config is not None:
        prefixes = tuple(prefix.lower() for prefix in config.generated_output_folder_prefixes)
        folders = [p for p in folders if not p.name.lower().startswith(prefixes)]
    return sorted(folders, key=lambda p: p.name.lower())


def filter_candidate_spectra_files(
    files: list[Path] | tuple[Path, ...],
    excluded_roots: list[Path] | tuple[Path, ...] | None,
    config: AppConfig,
) -> list[Path]:
    excluded = tuple(excluded_roots or ())
    filtered: list[Path] = []
    prefixes = tuple(prefix.lower() for prefix in config.generated_output_folder_prefixes)
    for path in files:
        if excluded and is_under_any_path(path, excluded):
            continue
        name = path.name.lower()
        if any(token.lower() in name for token in BLOCKED_OUTPUT_TOKENS):
            continue
        normalized = normalize_for_compare(path)
        if any(f"/{prefix}" in normalized for prefix in prefixes):
            continue
        filtered.append(path)
    return sorted(dict.fromkeys(filtered), key=lambda p: str(p).lower())


def find_spectra_files(
    root_path: Path | str,
    extensions: tuple[str, ...],
    recursive: bool,
    excluded_roots: list[Path] | tuple[Path, ...] | None,
    config: AppConfig,
) -> list[Path]:
    root = Path(root_path)
    if not root.exists():
        return []
    files: list[Path] = []
    iterator = root.rglob("*") if recursive else root.glob("*")
    wanted = {ext.lower() for ext in extensions}
    for path in iterator:
        if path.is_file() and path.suffix.lower() in wanted:
            files.append(path)
    return filter_candidate_spectra_files(files, excluded_roots, config)


def count_spectra_files(
    root_path: Path | str,
    extensions: tuple[str, ...],
    recursive: bool,
    excluded_roots: list[Path] | tuple[Path, ...] | None,
    config: AppConfig,
) -> int:
    return len(find_spectra_files(root_path, extensions, recursive, excluded_roots, config))


def _discovery_extensions(config: AppConfig) -> tuple[str, ...]:
    return getattr(config, "spectra_discovery_extensions", (".csv",))


def _normalize_keyword_text(value: object) -> str:
    return str(value).lower().replace("μ", "u").replace("µ", "u")


def _weak_keyword_matches(text: str, keyword: str) -> bool:
    keyword = _normalize_keyword_text(keyword)
    if keyword not in text:
        return False
    if any(ch.isdigit() for ch in text):
        return bool(re.search(rf"[+-]?\d+(?:[._-]\d+)?[\s_\-]*{re.escape(keyword)}\b", text))
    return bool(re.fullmatch(rf".*(^|[\s_\-]){re.escape(keyword)}($|[\s_\-]).*", text))


def _module_keyword_hits(folder_name: Path | str, config: AppConfig) -> tuple[set[str], set[str]]:
    text = _normalize_keyword_text(last_path_part(folder_name))
    strong_hits: set[str] = set()
    weak_hits: set[str] = set()
    for module_id, groups in config.module_keyword_groups.items():
        strong = tuple(_normalize_keyword_text(keyword) for keyword in groups.get("strong", ()))
        weak = tuple(groups.get("weak", ()))
        if any(keyword in text for keyword in strong):
            strong_hits.add(module_id)
        elif any(_weak_keyword_matches(text, keyword) for keyword in weak):
            weak_hits.add(module_id)
    return strong_hits, weak_hits


def infer_module_from_folder_name(folder_path: Path | str) -> str:
    config = AppConfig()
    strong_hits, weak_hits = _module_keyword_hits(folder_path, config)
    hits = strong_hits or weak_hits
    if len(hits) == 1:
        return next(iter(hits))
    return "skip"


def is_pure_numeric_folder_set(folder_names: list[str] | pd.Series) -> bool:
    names = [str(name).strip() for name in folder_names if str(name).strip()]
    if not names:
        return False
    hits = [bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", name)) for name in names]
    return float(np.mean(hits)) >= 0.60


def _is_pure_numeric_name(folder_name: object) -> bool:
    return bool(re.fullmatch(r"[+-]?\d+(?:\.\d+)?", str(folder_name).strip()))


def parse_parameter_from_folder_name(folder_name: str, module_spec: ModuleSpec) -> tuple[float, str, str, str]:
    name = _normalize_keyword_text(folder_name)
    value = float("nan")
    unit = module_spec.parameter_unit
    status = "failed"
    number = r"([+-]?\d+(?:\.\d+)?)"
    if module_spec.module_id == "energy":
        patterns = (
            rf"{number}\s*mj",
            rf"(?:^|[_\-\s])(?:e|energy|laser|power|能量|激光|功率)[_\-\s]*{number}",
            rf"(?:energy|laser|power)[_\-\s]*{number}",
        )
        unit = "mJ"
    elif module_spec.module_id == "delay":
        patterns = (
            rf"{number}\s*us",
            rf"(?:delay|gate_delay|td|time|t|延时|延迟|采集延时|门延)[_\-\s]*{number}",
            rf"(?:^|[_\-\s])t{number}",
        )
        unit = "us"
    elif module_spec.module_id == "defocus":
        patterns = (
            rf"{number}\s*mm",
            rf"(?:defocus|z|focus|离焦|焦距|z轴)[_\-\s]*{number}",
            rf"(?:^|[_\-\s])z{number}",
        )
        unit = "mm"
    else:
        patterns = (number,)
    for pattern in patterns:
        match = re.search(pattern, name)
        if match:
            value = float(match.group(1))
            if np.isfinite(value):
                return value, unit, "ok", "由文件夹名自动识别。"
    if _is_pure_numeric_name(name):
        value = float(name.strip())
        return value, unit, "ok", "由纯数字参数目录名自动识别，单位采用当前寻优类型默认单位。"
    return value, unit, status, "未能从文件夹名自动识别参数值。"


def _parameter_module_matches(folder_name: object, config: AppConfig) -> tuple[set[str], bool]:
    if _is_pure_numeric_name(folder_name):
        return set(config.module_specs), True
    modules: set[str] = set()
    for module_id, spec in config.module_specs.items():
        _, _, status, _ = parse_parameter_from_folder_name(str(folder_name), spec)
        if status == "ok":
            modules.add(module_id)
    return modules, False


def module_id_to_name(module_id: str, config: AppConfig) -> str:
    if module_id in config.module_specs:
        return config.module_specs[module_id].chapter_name
    return "自动跳过"


def _ancestors_up_to_root(path: Path, root: Path, max_levels: int) -> list[Path]:
    ancestors: list[Path] = []
    current = Path(path)
    for _ in range(max_levels):
        if not current.exists() and current != root:
            pass
        normalized = normalize_for_compare(current)
        root_norm = normalize_for_compare(root)
        if normalized != root_norm and not normalized.startswith(root_norm + "/"):
            break
        ancestors.append(current)
        if current == root:
            break
        current = current.parent
    if ancestors and ancestors[-1] != root and normalize_for_compare(root).startswith(normalize_for_compare(ancestors[-1])):
        ancestors.append(root)
    return ancestors


def _topmost_child_under_root(path: Path, root: Path) -> Path:
    try:
        parts = Path(path).relative_to(root).parts
    except ValueError:
        return root
    if not parts:
        return root
    return root / parts[0]


def _parent_or_self(path: Path, root: Path) -> Path:
    if path == root:
        return path
    return path.parent


def _classify_csv_path(csv_path: Path, input_root: Path, config: AppConfig) -> dict[str, object]:
    ancestors = _ancestors_up_to_root(csv_path.parent, input_root, config.spectra_discovery_max_parent_levels)
    if not ancestors:
        return {"root": input_root, "module_hints": set(), "conflict": False, "reason": "CSV 不在输入根目录下。"}

    for ancestor in ancestors:
        strong_hits, _ = _module_keyword_hits(ancestor.name, config)
        if strong_hits:
            candidate_root = ancestor
            if len(strong_hits) == 1:
                parsed, pure_numeric = _parameter_module_matches(ancestor.name, config)
                if not pure_numeric and parsed == strong_hits:
                    candidate_root = _parent_or_self(ancestor, input_root)
            return {
                "root": candidate_root,
                "module_hints": strong_hits,
                "conflict": len(strong_hits) > 1,
                "reason": "由 CSV 上级目录关键词识别。",
            }

    for ancestor in ancestors:
        parsed, pure_numeric = _parameter_module_matches(ancestor.name, config)
        if parsed:
            candidate_root = _parent_or_self(ancestor, input_root)
            module_hints = set() if pure_numeric or len(parsed) != 1 else parsed
            return {
                "root": candidate_root,
                "module_hints": module_hints,
                "conflict": False,
                "reason": "由 CSV 上级参数目录识别。",
            }

    for ancestor in ancestors:
        _, weak_hits = _module_keyword_hits(ancestor.name, config)
        if weak_hits:
            return {
                "root": ancestor,
                "module_hints": weak_hits,
                "conflict": len(weak_hits) > 1,
                "reason": "由 CSV 上级目录弱关键词识别。",
            }

    candidate_root = _topmost_child_under_root(csv_path.parent, input_root)
    return {"root": candidate_root, "module_hints": set(), "conflict": False, "reason": "未识别目录。"}


def score_optimization_root(
    root_path: Path | str,
    config: AppConfig,
    excluded_roots: list[Path] | tuple[Path, ...] | None = None,
) -> dict[str, object]:
    root = Path(root_path)
    children = list_immediate_subfolders(root, excluded_roots, config)
    if not children:
        children = [root]
    folder_names = [child.name for child in children]
    discovery_ext = _discovery_extensions(config)
    csv_counts = [
        count_spectra_files(child, discovery_ext, True, excluded_roots, config)
        for child in children
    ]
    csv_files = find_spectra_files(root, discovery_ext, True, excluded_roots, config)
    module_ids = tuple(config.module_specs)
    strong_hits, weak_hits = _module_keyword_hits(root.name, config)
    root_hits = strong_hits or weak_hits
    ok_counts: list[int] = []
    distinct_counts: list[int] = []
    for module_id in module_ids:
        spec = config.module_specs[module_id]
        values = []
        ok = []
        for folder_name in folder_names:
            value, _, status, _ = parse_parameter_from_folder_name(folder_name, spec)
            values.append(value)
            ok.append(status == "ok")
        ok_counts.append(sum(ok))
        distinct_counts.append(len({values[i] for i, flag in enumerate(ok) if flag}))
    best_idx = int(np.argmax(ok_counts)) if ok_counts else 0
    best_ok = ok_counts[best_idx] if ok_counts else 0
    coverage = best_ok / max(1, len(folder_names))
    distinct_bonus = min(0.25, distinct_counts[best_idx] / max(1, len(folder_names)) * 0.25)
    csv_bonus = min(0.20, sum(1 for count in csv_counts if count > 0) / max(1, len(csv_counts)) * 0.20)
    confidence = min(1.0, coverage + distinct_bonus + csv_bonus)
    suggested = module_ids[best_idx] if module_ids else "skip"
    auto_status = "success"
    if len(root_hits) > 1:
        suggested = "skip"
        confidence = 0.0
        reason = "目录名称同时命中多个寻优类型关键词"
        auto_status = "conflict"
    elif len(root_hits) == 1:
        suggested = next(iter(root_hits))
        confidence = max(confidence, 0.75 if strong_hits else 0.55)
        reason = "由 CSV 上级目录名称识别寻优类型"
    elif is_pure_numeric_folder_set(folder_names):
        suggested = "skip"
        confidence = 0.25
        reason = "参数目录为纯数字，需要人工确认寻优类型"
        auto_status = "low_confidence"
    elif best_ok == 0:
        suggested = "skip"
        confidence = 0.0
        reason = "未能由目录名称或参数目录识别寻优类型"
        auto_status = "unrecognized"
    else:
        reason = "由参数目录名称识别寻优类型"
        auto_status = "success" if confidence >= 0.55 else "low_confidence"
    if not csv_files:
        auto_status = "no_csv"
        suggested = "skip"
        confidence = 0.0
        reason = "未找到可用于自动发现的 CSV 光谱文件"
    notes = (
        f"{reason}：{module_id_to_name(suggested, config)}；"
        f"解析到 {best_ok}/{len(folder_names)} 个参数目录；"
        f"CSV 文件 {sum(csv_counts)} 个。"
    )
    return {
        "InputRoot": str(root),
        "FolderName": root.name,
        "SuggestedModuleId": suggested,
        "SuggestedConfidence": confidence,
        "ParameterFolderCount": len(folder_names),
        "ParsedFolderCount": best_ok,
        "CsvFileCount": int(sum(csv_counts)),
        "RepresentativeCsvPath": str(csv_files[0]) if csv_files else "",
        "AutoStatus": auto_status,
        "AutoReason": reason,
        "Notes": notes,
    }


def _score_to_plan_row(score: dict[str, object], input_root: Path, is_root: bool, config: AppConfig) -> dict[str, object]:
    suggested = str(score["SuggestedModuleId"])
    auto_status = str(score.get("AutoStatus", "success"))
    auto_usable = suggested != "skip" and auto_status == "success"
    return {
        "InputRoot": str(input_root),
        "FolderName": str(score["FolderName"]) or "未识别目录",
        "Level": "输入根目录" if is_root else "自动候选目录",
        "SuggestedModuleId": suggested,
        "SuggestedConfidence": float(score["SuggestedConfidence"]),
        "ModuleId": suggested,
        "ModuleName": module_id_to_name(suggested, config),
        "DisplayName": str(score["FolderName"]) or "未识别目录",
        "Run": auto_usable,
        "ParameterFolderCount": int(score["ParameterFolderCount"]),
        "ParsedFolderCount": int(score["ParsedFolderCount"]),
        "CsvFileCount": int(score["CsvFileCount"]),
        "RepresentativeCsvPath": str(score.get("RepresentativeCsvPath", "")),
        "AutoUsable": auto_usable,
        "AutoStatus": auto_status,
        "AutoReason": str(score.get("AutoReason", "")),
        "ManualModuleId": "",
        "ApplyMode": "auto" if auto_usable else "manual",
        "Notes": str(score["Notes"]),
    }


def detect_optimization_plan(
    input_root: Path | str,
    config: AppConfig,
    excluded_roots: list[Path] | tuple[Path, ...] | None = None,
) -> pd.DataFrame:
    root = Path(input_root)
    discovery_ext = _discovery_extensions(config)
    csv_files = find_spectra_files(root, discovery_ext, True, excluded_roots, config)
    if not csv_files:
        score = score_optimization_root(root, config, excluded_roots)
        rows = [_score_to_plan_row(score, root, True, config)]
        return pd.DataFrame(rows)

    buckets: dict[str, dict[str, object]] = {}
    for csv_path in csv_files:
        classified = _classify_csv_path(csv_path, root, config)
        candidate_root = Path(classified["root"])
        key = normalize_for_compare(candidate_root)
        if key not in buckets:
            buckets[key] = {
                "root": candidate_root,
                "files": [],
                "module_hints": set(),
                "conflict": False,
                "reasons": [],
            }
        bucket = buckets[key]
        bucket["files"].append(csv_path)  # type: ignore[index, union-attr]
        bucket["module_hints"].update(classified["module_hints"])  # type: ignore[union-attr]
        bucket["conflict"] = bool(bucket["conflict"]) or bool(classified["conflict"])
        bucket["reasons"].append(str(classified["reason"]))  # type: ignore[union-attr]

    rows: list[dict[str, object]] = []
    for bucket in sorted(buckets.values(), key=lambda item: normalize_for_compare(item["root"])):  # type: ignore[arg-type]
        candidate_root = Path(bucket["root"])  # type: ignore[arg-type]
        score = score_optimization_root(candidate_root, config, excluded_roots)
        files = sorted(bucket["files"], key=lambda p: str(p).lower())  # type: ignore[arg-type]
        hints = set(bucket["module_hints"])  # type: ignore[arg-type]
        if bool(bucket["conflict"]) or len(hints) > 1:
            score["SuggestedModuleId"] = "skip"
            score["SuggestedConfidence"] = 0.0
            score["AutoStatus"] = "conflict"
            score["AutoReason"] = "同一候选目录下命中多个寻优类型，需要人工选择"
            score["Notes"] = str(score["Notes"]) + " 自动识别冲突，需要人工选择。"
        elif len(hints) == 1:
            hinted = next(iter(hints))
            score["SuggestedModuleId"] = hinted
            score["SuggestedConfidence"] = max(float(score["SuggestedConfidence"]), 0.75)
            if str(score.get("AutoStatus")) != "no_csv":
                score["AutoStatus"] = "success"
            score["AutoReason"] = "由 CSV 路径自底向上关键词识别"
            score["Notes"] = (
                f"由 CSV 路径自底向上关键词识别：{module_id_to_name(hinted, config)}；"
                f"解析到 {score['ParsedFolderCount']}/{score['ParameterFolderCount']} 个参数目录；"
                f"CSV 文件 {score['CsvFileCount']} 个。"
            )
        score["RepresentativeCsvPath"] = str(files[0]) if files else str(score.get("RepresentativeCsvPath", ""))
        rows.append(_score_to_plan_row(score, candidate_root, candidate_root == root, config))

    plan = pd.DataFrame(rows)
    plan["Run"] = plan["AutoUsable"].astype(bool)
    plan["ModuleId"] = plan["SuggestedModuleId"]
    plan["ModuleName"] = plan["ModuleId"].map(lambda x: module_id_to_name(str(x), config))
    return plan


def resolve_source_info(paths: list[Path] | tuple[Path, ...] | pd.Series | Path | str, fallback: object) -> SourceInfo:
    if isinstance(paths, (str, Path)):
        path_list = [Path(paths)]
    else:
        path_list = [Path(p) for p in list(paths) if str(p)]
    if path_list:
        rep = path_list[0]
        current = rep.name or str(fallback)
        parent = rep.parent.name
        label = f"{parent}/{current}" if parent else current
        return SourceInfo(label, sanitize_filename(label), str(rep))
    label = "/".join(str(x) for x in np.atleast_1d(fallback))
    return SourceInfo(label, sanitize_filename(label), "")


def discover_groups(input_root: Path | str, module_spec: ModuleSpec, config: AppConfig) -> pd.DataFrame:
    paths = list_immediate_subfolders(Path(input_root), (), config)
    if not paths:
        paths = [Path(input_root)]
    rows: list[dict[str, object]] = []
    for path in paths:
        folder_name = path.name
        value, unit, status, note = parse_parameter_from_folder_name(folder_name, module_spec)
        source = resolve_source_info(path, folder_name)
        rows.append(
            {
                "ModuleId": module_spec.module_id,
                "ChapterNo": module_spec.chapter_no,
                "ChapterName": module_spec.chapter_name,
                "GroupId": "",
                "GroupPath": str(path),
                "FolderName": folder_name,
                "SampleGroupName": Path(input_root).name,
                "AutoParameterValue": value,
                "AutoParameterUnit": unit,
                "ParameterValue": value,
                "ParameterUnit": unit,
                "ParseStatus": status,
                "Notes": note,
                "SourceLabel": source.source_label,
                "SourceSlug": source.source_slug,
                "RepresentativePath": source.representative_path,
            }
        )
    groups = pd.DataFrame(rows)
    groups["ParameterValue"] = pd.to_numeric(groups["ParameterValue"], errors="coerce")
    groups = groups.sort_values(["ParameterValue", "FolderName"], na_position="last").reset_index(drop=True)
    groups["GroupId"] = [f"G{idx:03d}" for idx in range(1, len(groups) + 1)]
    if groups["ParameterValue"].isna().all():
        groups["Notes"] = "自动解析全部失败，需要手动映射。"
    return groups
