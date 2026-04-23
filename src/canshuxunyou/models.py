from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class ModuleSpec:
    module_id: str
    chapter_no: int
    chapter_name: str
    parameter_name: str
    parameter_unit: str
    x_axis_label: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class OutputOptions:
    output_profile: str = "main_report"
    tables: bool = True
    states: bool = True
    logs: bool = True
    trend_plots: bool = True
    overlay_spectra: bool = True
    local_windows: bool = True
    sample_comparison: bool = False
    export_plot_bundles: bool = True

    @classmethod
    def main_report(cls) -> "OutputOptions":
        return cls()

    @classmethod
    def full_diagnostic(cls) -> "OutputOptions":
        return cls(
            output_profile="full_diagnostic",
            sample_comparison=True,
            export_plot_bundles=True,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SourceInfo:
    source_label: str
    source_slug: str
    representative_path: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SpectraGroup:
    group_id: str
    group_path: Path
    folder_name: str
    sample_group_name: str
    parameter_value: float
    parameter_unit: str
    wavelength: np.ndarray
    spectra: np.ndarray
    source_info: SourceInfo
    file_table: pd.DataFrame
    invalid_report: pd.DataFrame
    interpolation_messages: list[str] = field(default_factory=list)

    @property
    def spectrum_count(self) -> int:
        return int(self.spectra.shape[1]) if self.spectra.ndim == 2 else 0


@dataclass
class ChapterPaths:
    chapter_root: Path
    tables: Path
    figures: Path
    plot_data: Path
    group_outputs: Path
    logs: Path
    state: Path

    def as_dict(self) -> dict[str, str]:
        return {k: str(v) for k, v in asdict(self).items()}

    def all_dirs(self) -> list[Path]:
        return [
            self.chapter_root,
            self.tables,
            self.figures,
            self.plot_data,
            self.group_outputs,
            self.logs,
            self.state,
        ]


@dataclass
class SessionPaths:
    output_root: Path
    template_root: Path
    session_root: Path
    group_root: Path
    state_root: Path

    def as_dict(self) -> dict[str, str]:
        return {k: str(v) for k, v in asdict(self).items()}

    def all_dirs(self) -> list[Path]:
        return [
            self.output_root,
            self.template_root,
            self.session_root,
            self.group_root,
            self.state_root,
        ]
