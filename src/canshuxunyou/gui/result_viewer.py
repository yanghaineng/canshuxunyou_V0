from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import matplotlib
import numpy as np
import pandas as pd
from matplotlib.figure import Figure

from ..analysis.metrics import robust_normalize
from ..config import AppConfig, build_default_config
from ..models import ModuleSpec, SpectraGroup


matplotlib.rcParams["axes.unicode_minus"] = False
matplotlib.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Arial Unicode MS", "DejaVu Sans"]


try:  # PyQt 只在结果窗口真正打开时使用；导入失败不影响无界面自检。
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import (
        QApplication,
        QFrame,
        QHBoxLayout,
        QLabel,
        QListWidget,
        QListWidgetItem,
        QMainWindow,
        QSizePolicy,
        QSplitter,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )
    from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg as FigureCanvas
    from matplotlib.backends.backend_qt5agg import NavigationToolbar2QT as NavigationToolbar

    QT_IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover - depends on local GUI installation
    QT_IMPORT_ERROR = exc


@dataclass(frozen=True)
class ViewTarget:
    kind: str
    chapter_index: int | None = None
    line_id: str | None = None
    metric_column: str | None = None


@dataclass
class ChapterViewData:
    module_spec: ModuleSpec
    spectra_groups: list[SpectraGroup]
    line_config: pd.DataFrame
    line_metrics: pd.DataFrame
    parameter_summary: pd.DataFrame


METRIC_COLUMNS = (
    ("MeanNetPeak", "平均净峰强度", "强度 (a.u.)"),
    ("MeanBackground", "平均背景强度", "强度 (a.u.)"),
    ("MeanSBR", "平均信背比", "信背比"),
    ("MeanSNR", "平均信噪比", "信噪比"),
    ("RSDPercent", "光谱强度相对标准偏差", "相对标准偏差 (%)"),
    ("Score", "综合评分", "评分"),
)

TOOLBAR_TRANSLATIONS = {
    "Home": "复位",
    "Back": "后退",
    "Forward": "前进",
    "Pan": "平移",
    "Zoom": "框选放大",
    "Subplots": "边距设置",
    "Customize": "图形设置",
    "Save": "保存图片",
}


def _chapter_data_from_result(result: dict[str, object]) -> list[ChapterViewData]:
    chapters: list[ChapterViewData] = []
    for state in result.get("chapters", []):  # type: ignore[union-attr]
        if not isinstance(state, dict):
            continue
        module_spec = state.get("module_spec")
        if not isinstance(module_spec, ModuleSpec):
            continue
        chapters.append(
            ChapterViewData(
                module_spec=module_spec,
                spectra_groups=list(state.get("spectra_groups", [])),
                line_config=_as_frame(state.get("line_config")),
                line_metrics=_as_frame(state.get("line_metrics")),
                parameter_summary=_as_frame(state.get("parameter_summary")),
            )
        )
    return chapters


def _as_frame(value: object) -> pd.DataFrame:
    return value.copy() if isinstance(value, pd.DataFrame) else pd.DataFrame()


def _selected_lines(line_config: pd.DataFrame) -> pd.DataFrame:
    if line_config.empty:
        return line_config
    if "UseForOptimization" in line_config.columns:
        return line_config[line_config["UseForOptimization"].astype(bool)].reset_index(drop=True)
    return line_config.reset_index(drop=True)


def _format_line_label(line: pd.Series) -> str:
    element = str(line.get("Element", "未知元素"))
    center = float(line.get("LineCenter", line.get("ReferenceWavelength", np.nan)))
    if np.isfinite(center):
        return f"{element} {center:.2f} nm"
    return element


def _downsample(x: np.ndarray, y: np.ndarray, max_points: int = 5000) -> tuple[np.ndarray, np.ndarray]:
    if x.size <= max_points:
        return x, y
    step = max(1, int(np.ceil(x.size / max_points)))
    return x[::step], y[::step]


def _score_summary(summary: pd.DataFrame, module_spec: ModuleSpec, config: AppConfig) -> pd.Series:
    weights = config.score_weights.get(module_spec.module_id, {})
    score = np.zeros(len(summary), dtype=float)
    score += float(weights.get("NetPeak", 0.25)) * robust_normalize(summary.get("MeanNetPeak", np.nan), "positive")
    score += float(weights.get("SBR", 0.20)) * robust_normalize(summary.get("MeanSBR", np.nan), "positive")
    score += float(weights.get("SNR", 0.25)) * robust_normalize(summary.get("MeanSNR", np.nan), "positive")
    score += float(weights.get("RSD", 0.15)) * robust_normalize(summary.get("RSDPercent", np.nan), "negative")
    score += float(weights.get("Background", 0.15)) * robust_normalize(summary.get("MeanBackground", np.nan), "negative")
    return pd.Series(np.clip(score, 0.0, 1.0) * 100.0, index=summary.index)


def _line_metric_summary(chapter: ChapterViewData, line_id: str, config: AppConfig) -> pd.DataFrame:
    metrics = chapter.line_metrics
    if metrics.empty or "LineId" not in metrics.columns:
        return pd.DataFrame()
    sub = metrics[metrics["LineId"].astype(str) == str(line_id)].copy()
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
    existing = {key: value for key, value in agg_map.items() if key in sub.columns}
    summary = sub.groupby("ParameterValue", sort=True, dropna=False).agg(existing).reset_index()
    summary["Score"] = _score_summary(summary, chapter.module_spec, config)
    return summary.sort_values("ParameterValue").reset_index(drop=True)


def _ensure_score(summary: pd.DataFrame, module_spec: ModuleSpec, config: AppConfig) -> pd.DataFrame:
    out = summary.copy()
    if "Score" not in out.columns and not out.empty:
        out["Score"] = _score_summary(out, module_spec, config)
    return out


def _output_options_from_result(result: dict[str, object]) -> dict[str, object]:
    value = result.get("output_options")
    if isinstance(value, dict):
        return value
    session = result.get("session")
    if isinstance(session, dict) and isinstance(session.get("OutputOptions"), dict):
        return dict(session["OutputOptions"])
    return {"output_profile": "main_report"}


def _output_profile_label(output_options: dict[str, object]) -> str:
    profile = str(output_options.get("output_profile") or "main_report")
    if profile == "full_diagnostic":
        return "级别 2：完整诊断集"
    if profile == "custom":
        return "级别 3：自定义配置"
    return "级别 1：主报告集（推荐）"


if QT_IMPORT_ERROR is None:

    class MatplotlibPanel(QWidget):
        def __init__(self, title: str, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            layout = QVBoxLayout(self)
            layout.setContentsMargins(6, 6, 6, 6)
            layout.setSpacing(4)
            title_label = QLabel(title)
            title_label.setStyleSheet("font-weight: 600; color: #1f2937;")
            self.figure = Figure(figsize=(8, 4), constrained_layout=False)
            self.canvas = FigureCanvas(self.figure)
            self.canvas.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            self.toolbar = NavigationToolbar(self.canvas, self)
            self._localize_toolbar()
            layout.addWidget(title_label)
            layout.addWidget(self.toolbar)
            layout.addWidget(self.canvas, 1)

        def _localize_toolbar(self) -> None:
            for action in self.toolbar.actions():
                key = action.text().replace("&", "").strip()
                label = TOOLBAR_TRANSLATIONS.get(key)
                if label:
                    action.setText(label)
                    action.setToolTip(label)
                    action.setStatusTip(label)


    class ResultReviewWindow(QMainWindow):
        def __init__(self, result: dict[str, object], config: AppConfig | None = None, parent: QWidget | None = None) -> None:
            super().__init__(parent)
            self.config = config or build_default_config()
            self.chapters = sorted(_chapter_data_from_result(result), key=lambda item: item.module_spec.chapter_no)
            self.output_options = _output_options_from_result(result)
            self.output_profile_label = _output_profile_label(self.output_options)
            if not self.chapters:
                raise ValueError("没有可用于结果审查的章节数据。")

            self.setWindowTitle(f"结果审查与可视化分析 - {self.output_profile_label}")
            self.resize(1500, 920)
            self.setMinimumSize(1100, 720)

            splitter = QSplitter(Qt.Horizontal)
            self.setCentralWidget(splitter)

            nav_panel = QWidget()
            nav_layout = QVBoxLayout(nav_panel)
            nav_layout.setContentsMargins(8, 8, 8, 8)
            nav_layout.setSpacing(6)
            nav_title = QLabel("谱线导航")
            nav_title.setStyleSheet("font-weight: 600;")
            profile_label = QLabel(f"当前输出级别：{self.output_profile_label}")
            profile_label.setWordWrap(True)
            profile_label.setStyleSheet("color: #374151;")
            self.nav_list = QListWidget()
            self.nav_list.setMinimumWidth(250)
            self.nav_list.setMaximumWidth(360)
            self.nav_list.itemSelectionChanged.connect(self._on_selection_changed)
            nav_layout.addWidget(nav_title)
            nav_layout.addWidget(profile_label)
            nav_layout.addWidget(self.nav_list, 1)

            self.right_stack = QStackedWidget()

            overview_splitter = QSplitter(Qt.Vertical)
            overview_splitter.setFrameShape(QFrame.NoFrame)
            self.local_panel = MatplotlibPanel("全谱平均叠图区")
            self.trend_panel = MatplotlibPanel("核心指标趋势区")
            overview_splitter.addWidget(self.local_panel)
            overview_splitter.addWidget(self.trend_panel)
            overview_splitter.setSizes([360, 560])

            self.line_panel = MatplotlibPanel("单一谱线寻优审查图")
            self.right_stack.addWidget(overview_splitter)
            self.right_stack.addWidget(self.line_panel)

            splitter.addWidget(nav_panel)
            splitter.addWidget(self.right_stack)
            splitter.setSizes([300, 1200])

            self._populate_navigation()
            self.nav_list.setCurrentRow(0)

        def _populate_navigation(self) -> None:
            overview = QListWidgetItem("全谱平均概览")
            overview.setData(Qt.UserRole, ViewTarget(kind="overview"))
            self.nav_list.addItem(overview)

            multi_chapter = len(self.chapters) > 1
            for chapter_index, chapter in enumerate(self.chapters):
                lines = _selected_lines(chapter.line_config)
                for _, line in lines.iterrows():
                    line_id = str(line.get("LineId", ""))
                    label = _format_line_label(line)
                    if multi_chapter:
                        label = f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}｜{label}"
                    item = QListWidgetItem(label)
                    item.setData(Qt.UserRole, ViewTarget(kind="line", chapter_index=chapter_index, line_id=line_id))
                    self.nav_list.addItem(item)
            if self._show_diagnostic_views():
                for chapter_index, chapter in enumerate(self.chapters):
                    for metric_col, metric_title, _ylabel in METRIC_COLUMNS:
                        label = f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}｜诊断单图：{metric_title}"
                        item = QListWidgetItem(label)
                        item.setData(Qt.UserRole, ViewTarget(kind="diagnostic_metric", chapter_index=chapter_index, metric_column=metric_col))
                        self.nav_list.addItem(item)

        def _show_diagnostic_views(self) -> bool:
            return str(self.output_options.get("output_profile") or "main_report") == "full_diagnostic"

        def _on_selection_changed(self) -> None:
            item = self.nav_list.currentItem()
            if item is None:
                return
            target = item.data(Qt.UserRole)
            if not isinstance(target, ViewTarget):
                return
            if target.kind == "overview":
                self._draw_overview()
                return
            if target.chapter_index is None or target.line_id is None:
                if target.kind == "diagnostic_metric" and target.chapter_index is not None and target.metric_column is not None:
                    self._draw_diagnostic_metric(self.chapters[target.chapter_index], target.metric_column)
                    return
                return
            self._draw_line_detail(self.chapters[target.chapter_index], target.line_id)

        def _draw_overview(self) -> None:
            self.right_stack.setCurrentIndex(0)
            self._activate_current_layout()
            self._draw_full_spectrum_overview()
            self._draw_overview_trends()
            self._refresh_panel(self.local_panel)
            self._refresh_panel(self.trend_panel)

        def _draw_full_spectrum_overview(self) -> None:
            fig = self.local_panel.figure
            fig.clear()
            self._fit_figure_to_canvas(fig, self.local_panel.canvas, min_width=900, min_height=300)
            axes = fig.subplots(len(self.chapters), 1, squeeze=False)
            for ax, chapter in zip(axes.ravel(), self.chapters, strict=True):
                groups = sorted(chapter.spectra_groups, key=lambda g: g.parameter_value)
                if not groups:
                    ax.text(0.5, 0.5, "暂无光谱数据", ha="center", va="center", transform=ax.transAxes)
                    continue
                for group in groups:
                    y = np.nanmedian(group.spectra, axis=1)
                    x_plot, y_plot = _downsample(np.asarray(group.wavelength, dtype=float), np.asarray(y, dtype=float))
                    ax.plot(x_plot, y_plot, linewidth=1.0, label=f"{group.parameter_value:g} {group.parameter_unit}")
                ax.set_title(f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}：全谱平均叠图")
                ax.set_xlabel("波长 (nm)")
                ax.set_ylabel("强度 (a.u.)")
                ax.grid(True, alpha=0.25)
                ax.legend(loc="best", fontsize=8, ncol=2 if len(groups) > 6 else 1)
            fig.tight_layout()

        def _draw_overview_trends(self) -> None:
            fig = self.trend_panel.figure
            fig.clear()
            self._fit_figure_to_canvas(fig, self.trend_panel.canvas, min_width=900, min_height=520)
            chapter_count = len(self.chapters)
            outer = fig.add_gridspec(1, chapter_count, wspace=0.20)
            for chapter_idx, chapter in enumerate(self.chapters):
                block = outer[0, chapter_idx].subgridspec(3, 2, hspace=0.58, wspace=0.32)
                summary = _ensure_score(chapter.parameter_summary, chapter.module_spec, self.config).sort_values("ParameterValue")
                for metric_idx, (metric_col, metric_title, ylabel) in enumerate(METRIC_COLUMNS):
                    ax = fig.add_subplot(block[metric_idx // 2, metric_idx % 2])
                    self._plot_one_metric(ax, summary, chapter.module_spec, metric_col, metric_title, ylabel)
                    if metric_idx == 0:
                        ax.set_title(f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}\n{metric_title}")
            fig.suptitle("全谱平均概览：各章核心指标趋势")
            fig.subplots_adjust(left=0.055, right=0.985, bottom=0.075, top=0.90, wspace=0.22, hspace=0.35)

        def _draw_line_detail(self, chapter: ChapterViewData, line_id: str) -> None:
            self.right_stack.setCurrentIndex(1)
            self._activate_current_layout()
            line_rows = chapter.line_config[chapter.line_config.get("LineId", pd.Series(dtype=str)).astype(str) == str(line_id)]
            if line_rows.empty:
                return
            line = line_rows.iloc[0]
            summary = _line_metric_summary(chapter, line_id, self.config)
            self._draw_line_review_figure(chapter, line, summary)

        def _draw_line_review_figure(self, chapter: ChapterViewData, line: pd.Series, summary: pd.DataFrame) -> None:
            fig = self.line_panel.figure
            fig.clear()
            self._fit_figure_to_canvas(fig, self.line_panel.canvas, min_width=900, min_height=620)
            grid = fig.add_gridspec(2, 2, width_ratios=[1.0, 1.18], height_ratios=[1.0, 1.0], wspace=0.20, hspace=0.32)
            ax_local = fig.add_subplot(grid[0, 0])
            top_right = grid[0, 1].subgridspec(1, 2, wspace=0.24)
            bottom_left = grid[1, 0].subgridspec(1, 2, wspace=0.24)
            bottom_right = grid[1, 1].subgridspec(1, 2, wspace=0.24)

            self._plot_local_window_axis(ax_local, chapter, line)
            metric_axes = [
                fig.add_subplot(top_right[0, 0]),
                fig.add_subplot(top_right[0, 1]),
                fig.add_subplot(bottom_left[0, 0]),
                fig.add_subplot(bottom_left[0, 1]),
                fig.add_subplot(bottom_right[0, 0]),
                fig.add_subplot(bottom_right[0, 1]),
            ]
            for ax, (col, metric_title, ylabel) in zip(metric_axes, METRIC_COLUMNS, strict=True):
                self._plot_one_metric(ax, summary, chapter.module_spec, col, metric_title, ylabel)

            fig.suptitle(f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}：{_format_line_label(line)}")
            fig.subplots_adjust(left=0.055, right=0.985, bottom=0.075, top=0.915, wspace=0.20, hspace=0.30)
            self._refresh_panel(self.line_panel)

        def _draw_diagnostic_metric(self, chapter: ChapterViewData, metric_column: str) -> None:
            self.right_stack.setCurrentIndex(1)
            self._activate_current_layout()
            metric = next((item for item in METRIC_COLUMNS if item[0] == metric_column), None)
            if metric is None:
                return
            column, title, ylabel = metric
            summary = _ensure_score(chapter.parameter_summary, chapter.module_spec, self.config).sort_values("ParameterValue")
            fig = self.line_panel.figure
            fig.clear()
            self._fit_figure_to_canvas(fig, self.line_panel.canvas, min_width=900, min_height=620)
            ax = fig.subplots(1, 1)
            self._plot_one_metric(ax, summary, chapter.module_spec, column, title, ylabel)
            fig.suptitle(f"{self.output_profile_label}｜第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}：{title}独立诊断图")
            fig.tight_layout(rect=(0, 0, 1, 0.93))
            self._refresh_panel(self.line_panel)

        def _plot_local_window_axis(self, ax: Any, chapter: ChapterViewData, line: pd.Series) -> None:
            left = float(line.get("BgLeft1", line.get("PeakLeft", np.nan)))
            right = float(line.get("BgRight2", line.get("PeakRight", np.nan)))
            peak_left = float(line.get("PeakLeft", np.nan))
            peak_right = float(line.get("PeakRight", np.nan))
            center = float(line.get("LineCenter", np.nan))
            if not np.isfinite(left) or not np.isfinite(right) or left >= right:
                half_width = float(line.get("MatchHalfWidth", 0.4))
                left, right = center - half_width, center + half_width

            groups = sorted(chapter.spectra_groups, key=lambda g: g.parameter_value)
            for group in groups:
                w = np.asarray(group.wavelength, dtype=float)
                y = np.asarray(np.nanmedian(group.spectra, axis=1), dtype=float)
                mask = (w >= left) & (w <= right)
                if int(np.sum(mask)) < 2:
                    continue
                ax.plot(w[mask], y[mask], linewidth=1.3, label=f"{group.parameter_value:g} {group.parameter_unit}")

            if np.isfinite(peak_left) and np.isfinite(peak_right):
                ax.axvspan(peak_left, peak_right, color="#f59e0b", alpha=0.14, label="峰区")
                ax.axvline(peak_left, color="#555555", linestyle="--", linewidth=0.9)
                ax.axvline(peak_right, color="#555555", linestyle="--", linewidth=0.9)
            if np.isfinite(center):
                ax.axvline(center, color="#d7191c", linestyle="-.", linewidth=1.4, label="参考峰位置")
            ax.set_title(f"第{chapter.module_spec.chapter_no}章 {chapter.module_spec.chapter_name}：{_format_line_label(line)} 局部窗口叠图")
            ax.set_xlabel("波长 (nm)")
            ax.set_ylabel("强度 (a.u.)")
            ax.grid(True, alpha=0.25)
            ax.legend(loc="best", fontsize=8, ncol=2 if len(groups) > 6 else 1)
            try:
                ax.set_box_aspect(1.5)
            except Exception:
                pass

        def _plot_metric_grid(self, fig: Figure, summary: pd.DataFrame, module_spec: ModuleSpec, title: str) -> None:
            fig.clear()
            axes = fig.subplots(2, 3, squeeze=False)
            for ax, (col, metric_title, ylabel) in zip(axes.ravel(), METRIC_COLUMNS, strict=True):
                self._plot_one_metric(ax, summary, module_spec, col, metric_title, ylabel)
            fig.suptitle(title)
            fig.tight_layout(rect=(0, 0, 1, 0.94))

        def _plot_one_metric(
            self,
            ax: Any,
            summary: pd.DataFrame,
            module_spec: ModuleSpec,
            column: str,
            title: str,
            ylabel: str,
        ) -> None:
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
                        ax.text(best_x, 0.98, "评分最高", transform=ax.get_xaxis_transform(), ha="right", va="top", fontsize=8)
            ax.set_title(title)
            ax.set_xlabel(module_spec.x_axis_label)
            ax.set_ylabel(ylabel)
            ax.grid(True, alpha=0.25)

        def _activate_current_layout(self) -> None:
            widgets = [self, self.centralWidget(), self.right_stack, self.right_stack.currentWidget()]
            for widget in widgets:
                if widget is None:
                    continue
                widget.updateGeometry()
                layout = widget.layout()
                if layout is not None:
                    layout.activate()
            QApplication.processEvents()

        def _fit_figure_to_canvas(self, fig: Figure, canvas: FigureCanvas, min_width: int = 800, min_height: int = 480) -> None:
            self._activate_current_layout()
            width = max(int(canvas.width()), min_width)
            height = max(int(canvas.height()), min_height)
            parent = canvas.parentWidget()
            if parent is not None:
                width = max(width, int(parent.width()) - 16)
                height = max(height, int(parent.height()) - 72)
            fig.set_size_inches(width / fig.dpi, height / fig.dpi, forward=False)

        def _refresh_panel(self, panel: MatplotlibPanel) -> None:
            self._activate_current_layout()
            self._fit_figure_to_canvas(panel.figure, panel.canvas)
            panel.canvas.draw()
            panel.canvas.flush_events()
            panel.canvas.updateGeometry()
            panel.canvas.update()
            QApplication.processEvents()


def show_result_viewer(result: dict[str, object], config: AppConfig | None = None) -> int:
    if QT_IMPORT_ERROR is not None:
        raise RuntimeError(f"结果审查窗口需要 PyQt5 与 Matplotlib Qt 后端：{QT_IMPORT_ERROR}") from QT_IMPORT_ERROR
    app = QApplication.instance() or QApplication([])
    window = ResultReviewWindow(result, config)
    window.show()
    app._canshuxunyou_result_window = window  # type: ignore[attr-defined]
    return int(app.exec_())
