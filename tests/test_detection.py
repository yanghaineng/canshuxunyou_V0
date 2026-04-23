from __future__ import annotations

import numpy as np

from canshuxunyou.analysis.detection import detect_optimization_plan, discover_groups, parse_parameter_from_folder_name
from canshuxunyou.config import build_default_config
from conftest import make_work_dir


def test_parse_parameter_patterns() -> None:
    cfg = build_default_config()
    value, unit, status, _ = parse_parameter_from_folder_name("laser_70mJ", cfg.module_specs["energy"])
    assert value == 70
    assert unit == "mJ"
    assert status == "ok"
    value, unit, status, _ = parse_parameter_from_folder_name("td_1.5us", cfg.module_specs["delay"])
    assert value == 1.5
    assert unit == "us"
    assert status == "ok"
    value, unit, status, _ = parse_parameter_from_folder_name("z-2.0mm", cfg.module_specs["defocus"])
    assert value == -2.0
    assert unit == "mm"
    assert status == "ok"


def test_detect_single_energy_root() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect")
    for value in (50, 60, 70):
        folder = work / f"{value}mJ"
        folder.mkdir()
        np.savetxt(folder / "s.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")
    plan = detect_optimization_plan(work, cfg)
    assert len(plan) == 1
    assert plan["ModuleId"].iloc[0] == "energy"
    assert bool(plan["Run"].iloc[0])


def test_discover_groups_sorts_before_group_ids() -> None:
    cfg = build_default_config()
    work = make_work_dir("group_sort")
    for value in ("0.5", "1", "1.5", "100", "2", "2.5", "3", "3.5", "4"):
        folder = work / value
        folder.mkdir()
        np.savetxt(folder / "s.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")

    groups = discover_groups(work, cfg.module_specs["delay"], cfg)

    assert groups["GroupId"].tolist() == [f"G{idx:03d}" for idx in range(1, 10)]
    assert groups["ParameterValue"].tolist() == [0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4, 100]
    assert groups["FolderName"].tolist()[-1] == "100"


def test_detect_multi_task_root_ignores_text_notes() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect_multi")
    delay_root = work / "延时寻优"
    energy_root = work / "能量寻优"
    delay_root.mkdir()
    energy_root.mkdir()
    (delay_root / "数据说明.txt").write_text("说明文档不应参与自动发现", encoding="utf-8")
    (energy_root / "数据说明.txt").write_text("说明文档不应参与自动发现", encoding="utf-8")
    for value in ("0.5", "1", "1.5"):
        folder = delay_root / value
        folder.mkdir()
        np.savetxt(folder / "1-1.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")
    for value in ("70", "80", "90"):
        folder = energy_root / value
        folder.mkdir()
        np.savetxt(folder / "1-1.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")

    plan = detect_optimization_plan(work, cfg)

    by_name = {row.FolderName: row for _, row in plan.iterrows()}
    assert set(by_name) == {"延时寻优", "能量寻优"}
    assert by_name["延时寻优"].ModuleId == "delay"
    assert by_name["能量寻优"].ModuleId == "energy"
    assert bool(by_name["延时寻优"].AutoUsable)
    assert bool(by_name["能量寻优"].AutoUsable)
    assert by_name["延时寻优"].CsvFileCount == 3
    assert str(by_name["能量寻优"].RepresentativeCsvPath).endswith(".csv")


def test_detect_bottom_up_from_deeper_csv_path() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect_deep")
    folder = work / "2026_04_19" / "laser power opt" / "70" / "sample_a"
    folder.mkdir(parents=True)
    np.savetxt(folder / "1-1.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")

    plan = detect_optimization_plan(work, cfg)

    assert len(plan) == 1
    assert plan["FolderName"].iloc[0] == "laser power opt"
    assert plan["ModuleId"].iloc[0] == "energy"
    assert bool(plan["AutoUsable"].iloc[0])


def test_detect_fuzzy_keywords_for_all_modules() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect_fuzzy")
    cases = {
        "延迟测试": "delay",
        "laser power opt": "energy",
        "离焦量测试": "defocus",
    }
    for name in cases:
        folder = work / name / "1"
        folder.mkdir(parents=True)
        np.savetxt(folder / "s.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")

    plan = detect_optimization_plan(work, cfg)

    by_name = {row.FolderName: row.ModuleId for _, row in plan.iterrows()}
    assert by_name == cases


def test_detect_conflicting_keywords_requires_manual_choice() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect_conflict")
    folder = work / "能量延时混合" / "70"
    folder.mkdir(parents=True)
    np.savetxt(folder / "s.csv", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")

    plan = detect_optimization_plan(work, cfg)

    assert len(plan) == 1
    assert plan["SuggestedModuleId"].iloc[0] == "skip"
    assert plan["AutoStatus"].iloc[0] == "conflict"
    assert not bool(plan["AutoUsable"].iloc[0])
    assert plan["ApplyMode"].iloc[0] == "manual"


def test_discovery_ignores_non_csv_data_files() -> None:
    cfg = build_default_config()
    work = make_work_dir("detect_non_csv")
    folder = work / "能量寻优" / "70"
    folder.mkdir(parents=True)
    np.savetxt(folder / "s.dat", np.column_stack([np.arange(10), np.arange(10)]), delimiter=",")
    (folder / "readme.txt").write_text("not a spectrum for discovery", encoding="utf-8")

    plan = detect_optimization_plan(work, cfg)

    assert len(plan) == 1
    assert plan["SuggestedModuleId"].iloc[0] == "skip"
    assert plan["AutoStatus"].iloc[0] == "no_csv"
    assert plan["CsvFileCount"].iloc[0] == 0
