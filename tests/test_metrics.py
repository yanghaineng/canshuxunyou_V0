from __future__ import annotations

import numpy as np
import pandas as pd

from canshuxunyou.analysis.line_config import build_line_config_from_reference_rows, recommended_reference_rows
from canshuxunyou.analysis.metrics import aggregate_metrics, compute_line_metrics
from canshuxunyou.analysis.scoring import score_candidates, score_sample_summary
from canshuxunyou.config import build_default_config
from canshuxunyou.models import SourceInfo, SpectraGroup
from conftest import make_work_dir


def test_metrics_and_scoring() -> None:
    cfg = build_default_config()
    spec = cfg.module_specs["energy"]
    work = make_work_dir("metrics")
    w = np.arange(392.0, 398.0001, 0.02)
    groups = []
    for idx, amp in enumerate((1.0, 1.5), start=1):
        spectra = []
        for rep in range(4):
            y = 80 + amp * 400 * np.exp(-((w - 393.366) / 0.055) ** 2) + rep
            spectra.append(y)
        groups.append(
            SpectraGroup(
                group_id=f"G{idx:03d}",
                group_path=work,
                folder_name=f"{idx}mJ",
                sample_group_name="sample",
                parameter_value=float(idx),
                parameter_unit="mJ",
                wavelength=w,
                spectra=np.column_stack(spectra),
                source_info=SourceInfo("sample", "sample", ""),
                file_table=pd.DataFrame(),
                invalid_report=pd.DataFrame(),
            )
        )
    mean_preview = {"Wavelength": w, "Intensity": np.nanmedian(np.column_stack([np.nanmedian(g.spectra, axis=1) for g in groups]), axis=1)}
    lines = build_line_config_from_reference_rows(
        [{"Use": True, "Element": "Ca", "ReferenceWavelength": 393.366, "MatchHalfWidth": 0.35, "PeakHalfWidth": 0.1, "BgInner": 0.18, "BgOuter": 0.36, "Weight": 1}],
        mean_preview,
    )
    line_metrics, _ = compute_line_metrics(groups, lines, spec, cfg)
    sample_summary, parameter_summary = aggregate_metrics(line_metrics, spec, cfg)
    sample_summary = score_sample_summary(sample_summary, spec, cfg)
    parameter_summary = score_candidates(parameter_summary, line_metrics, spec, cfg)
    assert len(line_metrics) == 2
    assert set(parameter_summary["Rank"]) == {1, 2}
    assert parameter_summary.iloc[0]["Score"] >= parameter_summary.iloc[1]["Score"]


def test_default_spectral_line_library_uses_relative_path_without_truncation() -> None:
    cfg = build_default_config()
    assert cfg.reference_line_library_csv.exists()
    assert cfg.reference_line_library_csv.name == "default_spectral_lines.csv"
    w = np.arange(190.0, 870.0, 1.0)
    rows = recommended_reference_rows(cfg, {"Wavelength": w, "Intensity": np.ones_like(w)}, max_rows=None)
    assert len(rows) > 8
