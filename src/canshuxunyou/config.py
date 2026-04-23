from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .models import ModuleSpec
from .utils.paths import package_root


DEFAULT_SPECTRAL_LINES_RELATIVE_PATH = Path("config") / "default_spectral_lines.csv"


@dataclass
class AppConfig:
    script_name: str = "LIBS 参数寻优 Python 桌面工具"
    script_version: str = "0.1.0"
    default_language: str = "zh-CN"
    output_session_prefix: str = "LIBS_参数寻优输出"
    csv_extensions: tuple[str, ...] = (".csv", ".txt", ".dat")
    spectra_discovery_extensions: tuple[str, ...] = (".csv",)
    spectra_discovery_max_parent_levels: int = 4
    min_spectra_per_point_warn: int = 3
    interp_overlap_min_fraction: float = 0.60
    score_tie_tolerance: float = 5.0
    platform_tolerance_fraction: float = 0.90
    min_net_peak_fraction_for_delay: float = 0.25
    saturation_quantile: float = 0.995
    max_lines_per_local_window_figure: int = 6
    output_profile: str = "main_report"
    export_plot_bundles: bool = False
    project_root: Path = field(default_factory=package_root)

    @property
    def resources_root(self) -> Path:
        return self.project_root / "resources"

    @property
    def reference_line_library_csv(self) -> Path:
        return self.project_root / DEFAULT_SPECTRAL_LINES_RELATIVE_PATH

    @property
    def generated_output_folder_prefixes(self) -> tuple[str, ...]:
        return (self.output_session_prefix.lower(),)

    @property
    def module_specs(self) -> dict[str, ModuleSpec]:
        return {
            "energy": ModuleSpec("energy", 1, "激光能量寻优", "能量", "mJ", "激光能量 (mJ)"),
            "delay": ModuleSpec("delay", 2, "光谱采集延时参数寻优", "延时", "us", "采集延时 (us)"),
            "defocus": ModuleSpec("defocus", 3, "离焦量寻优", "离焦量", "mm", "离焦量 (mm)"),
        }

    @property
    def module_keyword_groups(self) -> dict[str, dict[str, tuple[str, ...]]]:
        return {
            "energy": {
                "strong": ("能量", "激光能量", "激光", "energy", "laser", "power", "功率"),
                "weak": ("mj",),
            },
            "delay": {
                "strong": ("延时", "延迟", "采集延时", "delay", "gate", "td", "time", "门延"),
                "weak": ("us", "μs", "µs"),
            },
            "defocus": {
                "strong": ("离焦", "焦距", "离焦量", "defocus", "focus", "z轴", "z_", "z-"),
                "weak": ("mm",),
            },
        }

    @property
    def score_weights(self) -> dict[str, dict[str, float]]:
        return {
            "energy": {"NetPeak": 0.30, "SBR": 0.25, "SNR": 0.25, "RSD": 0.15, "Background": 0.05},
            "delay": {"NetPeak": 0.18, "SBR": 0.32, "SNR": 0.32, "RSD": 0.13, "Background": 0.05},
            "defocus": {"NetPeak": 0.18, "SBR": 0.25, "SNR": 0.25, "RSD": 0.25, "Background": 0.07},
        }

    @property
    def metric_specs(self) -> list[dict[str, str]]:
        return [
            {"MetricId": "NetPeak", "MetricName": "平均净峰强度", "Unit": "a.u.", "Direction": "positive"},
            {"MetricId": "Background", "MetricName": "平均背景强度", "Unit": "a.u.", "Direction": "negative"},
            {"MetricId": "SBR", "MetricName": "平均 SBR", "Unit": "", "Direction": "positive"},
            {"MetricId": "SNR", "MetricName": "平均 SNR", "Unit": "", "Direction": "positive"},
            {"MetricId": "RSD", "MetricName": "光谱强度 RSD (%)", "Unit": "%", "Direction": "negative"},
            {"MetricId": "Score", "MetricName": "综合评分", "Unit": "分", "Direction": "positive"},
        ]

    @property
    def output_column_aliases(self) -> dict[str, str]:
        return {
            "SessionId": "会话编号",
            "CreatedAt": "创建时间",
            "InputRoot": "数据根目录",
            "OutputRoot": "输出根目录",
            "ModuleId": "模块编号",
            "ChapterNo": "章节",
            "ChapterName": "章节名称",
            "GroupId": "分组编号",
            "GroupPath": "分组路径",
            "FolderName": "来源文件夹",
            "SampleGroupName": "寻优类型",
            "ParameterValue": "修正参数值",
            "ParameterUnit": "单位",
            "AutoParameterValue": "自动解析值",
            "AutoParameterUnit": "自动解析单位",
            "ParseStatus": "解析状态",
            "Notes": "备注",
            "Run": "参与优化分析",
            "SourceLabel": "来源标签",
            "SourceSlug": "来源标识",
            "RepresentativePath": "代表路径",
            "LineId": "谱线编号",
            "Element": "元素",
            "LineCenter": "中心波长",
            "PeakLeft": "峰左边界",
            "PeakRight": "峰右边界",
            "BgLeft1": "背景1左边界",
            "BgRight1": "背景1右边界",
            "BgLeft2": "背景2左边界",
            "BgRight2": "背景2右边界",
            "UseForOptimization": "参与寻优",
            "Weight": "权重",
            "IsOptional": "可选",
            "SpectrumCount": "光谱数量",
            "MeanNetPeak": "平均净峰强度",
            "MeanBackground": "平均背景强度",
            "MeanSBR": "平均 SBR",
            "MeanSNR": "平均 SNR",
            "RSDPercent": "光谱强度 RSD (%)",
            "PeakArea": "峰面积",
            "FWHM": "半高宽",
            "Symmetry": "峰形对称性",
            "DiagnosticWarning": "诊断警告",
            "Score": "综合评分",
            "Rank": "排序",
            "DecisionHint": "人工判读提示",
            "DecisionRole": "判读角色",
            "Status": "状态",
            "Message": "消息",
            "FilePath": "文件路径",
            "SpectrumIndex": "光谱序号",
            "ReplacementIndex": "替换来源序号",
        }


def build_default_config() -> AppConfig:
    return AppConfig()
