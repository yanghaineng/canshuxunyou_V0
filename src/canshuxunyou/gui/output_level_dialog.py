from __future__ import annotations

from dataclasses import dataclass
import sys
from typing import Any

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)


@dataclass(frozen=True)
class OutputFeatureRow:
    """输出级别对比表的一行 Mock 数据，后续可替换为真实业务配置。"""

    key: str
    name: str
    level_1: str
    level_2: str
    custom_label: str = "可选"
    custom_default: bool = True


MOCK_OUTPUT_FEATURES: list[OutputFeatureRow] = [
    OutputFeatureRow("tables", "会话摘要、参数映射表与核心结果表", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("trend_overview", "六项核心指标趋势总览图", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("overlay_spectrum", "不同参数下平均谱叠图", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("line_local_window", "逐元素局部窗口叠图", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("line_metric_trend", "逐元素六指标趋势图", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("sample_comparison", "样品组间对比图", "❌", "✔️", custom_default=False),
    OutputFeatureRow("single_metric_plots", "单指标独立趋势图", "❌", "✔️", custom_default=False),
    OutputFeatureRow("plot_data_bundle", "绘图数据包与中间 XY 表", "✔️", "✔️", "固定输出", custom_default=True),
    OutputFeatureRow("diagnostic_logs", "异常替换报告与诊断日志", "基础日志", "完整日志", custom_default=True),
    OutputFeatureRow("state_files", "会话状态与章节状态文件", "✔️", "✔️", custom_default=True),
    OutputFeatureRow("pulse_audit", "异常脉冲排查底稿", "❌", "仅异常时提供", custom_default=False),
]


class OutputLevelCompareDialog(QDialog):
    """矩阵式输出级别确认弹窗。

    当前类只负责 UI 展示和选择结果收集，不直接调用后端流程。
    主流程接入时只需要读取 selected_profile 与 selected_features。
    """

    def __init__(
        self,
        features: list[OutputFeatureRow] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.features = features or MOCK_OUTPUT_FEATURES
        self.selected_profile: str | None = None
        self.selected_features: dict[str, bool] = {}
        self._custom_expanded = False

        self.setWindowTitle("输出级别确认")
        self.resize(980, 680)
        self.setMinimumSize(860, 560)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        title = QLabel("请选择输出级别")
        title_font = QFont()
        title_font.setPointSize(13)
        title_font.setBold(True)
        title.setFont(title_font)
        root.addWidget(title)

        hint = QLabel("下表按输出内容逐项对比不同级别。点击对应列下方的按钮即可选择；自定义配置可展开后逐项勾选。")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #4b5563;")
        root.addWidget(hint)

        self.table = QTableWidget(len(self.features), 4)
        self.table.setHorizontalHeaderLabels(
            [
                "输出内容",
                "级别 1：主报告集（推荐）",
                "级别 2：完整诊断集",
                "级别 3：自定义配置",
            ]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 4):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self._populate_table()
        root.addWidget(self.table, 1)

        select_panel = QFrame()
        select_panel.setFrameShape(QFrame.StyledPanel)
        select_layout = QGridLayout(select_panel)
        select_layout.setContentsMargins(10, 8, 10, 8)
        select_layout.setHorizontalSpacing(10)
        select_layout.setColumnStretch(0, 1)

        self.status_label = QLabel("当前未选择输出级别。")
        self.status_label.setStyleSheet("color: #374151;")
        select_layout.addWidget(self.status_label, 0, 0)

        btn_level_1 = QPushButton("选择级别 1")
        btn_level_2 = QPushButton("选择级别 2")
        btn_custom = QPushButton("展开自定义")
        btn_level_1.clicked.connect(lambda: self._accept_builtin("main_report"))
        btn_level_2.clicked.connect(lambda: self._accept_builtin("full_diagnostic"))
        btn_custom.clicked.connect(self._toggle_custom_panel)
        select_layout.addWidget(btn_level_1, 0, 1)
        select_layout.addWidget(btn_level_2, 0, 2)
        select_layout.addWidget(btn_custom, 0, 3)
        root.addWidget(select_panel)

        self.custom_box = QGroupBox("自定义输出项")
        custom_layout = QVBoxLayout(self.custom_box)
        custom_layout.setContentsMargins(10, 10, 10, 10)
        custom_layout.setSpacing(8)

        custom_hint = QLabel("勾选需要导出的内容。后续接入主流程时，这些勾选项将映射到 OutputOptions。")
        custom_hint.setWordWrap(True)
        custom_hint.setStyleSheet("color: #6b7280;")
        custom_layout.addWidget(custom_hint)

        self.custom_tree = QTreeWidget()
        self.custom_tree.setHeaderLabels(["输出项", "说明"])
        self.custom_tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.custom_tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self._populate_custom_tree()
        custom_layout.addWidget(self.custom_tree, 1)

        custom_buttons = QHBoxLayout()
        custom_buttons.addStretch(1)
        select_all = QPushButton("全部勾选")
        clear_all = QPushButton("全部取消")
        confirm_custom = QPushButton("确认自定义并继续")
        select_all.clicked.connect(lambda: self._set_all_custom_checked(True))
        clear_all.clicked.connect(lambda: self._set_all_custom_checked(False))
        confirm_custom.clicked.connect(self._accept_custom)
        custom_buttons.addWidget(select_all)
        custom_buttons.addWidget(clear_all)
        custom_buttons.addWidget(confirm_custom)
        custom_layout.addLayout(custom_buttons)

        self.custom_box.setVisible(False)
        root.addWidget(self.custom_box, 1)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        root.addLayout(bottom)

        self.setStyleSheet(
            """
            QTableWidget {
                gridline-color: #d1d5db;
                background: #ffffff;
                alternate-background-color: #f9fafb;
            }
            QHeaderView::section {
                background: #e8edf3;
                padding: 6px;
                border: 1px solid #cbd5e1;
                font-weight: 600;
            }
            QPushButton {
                padding: 6px 14px;
            }
            """
        )

    def _populate_table(self) -> None:
        for row, feature in enumerate(self.features):
            values = [feature.name, feature.level_1, feature.level_2, feature.custom_label]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setFlags(Qt.ItemIsEnabled)
                if col == 0:
                    item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                else:
                    item.setTextAlignment(Qt.AlignCenter)
                    if value == "✔️":
                        item.setForeground(QColor("#047857"))
                    elif value == "❌":
                        item.setForeground(QColor("#b91c1c"))
                    else:
                        item.setForeground(QColor("#374151"))
                self.table.setItem(row, col, item)
            self.table.setRowHeight(row, 34)

    def _populate_custom_tree(self) -> None:
        for feature in self.features:
            item = QTreeWidgetItem([feature.name, "自定义配置中可独立选择"])
            item.setData(0, Qt.UserRole, feature.key)
            if feature.key == "plot_data_bundle":
                item.setFlags(item.flags())
                item.setText(1, "所有级别固定输出，用于按数据复绘每一幅图")
            else:
                item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(0, Qt.Checked if feature.custom_default else Qt.Unchecked)
            self.custom_tree.addTopLevelItem(item)

    def _toggle_custom_panel(self) -> None:
        self._custom_expanded = not self._custom_expanded
        self.custom_box.setVisible(self._custom_expanded)
        self.status_label.setText("正在编辑级别 3：自定义配置。请在下方勾选输出项。")
        if self._custom_expanded:
            self.resize(max(self.width(), 980), max(self.height(), 760))

    def _accept_builtin(self, profile: str) -> None:
        self.selected_profile = profile
        if profile == "main_report":
            included = {feature.key: feature.level_1 != "❌" for feature in self.features}
        else:
            included = {feature.key: feature.level_2 != "❌" for feature in self.features}
        self.selected_features = included
        self.accept()

    def _accept_custom(self) -> None:
        selected: dict[str, bool] = {}
        for idx in range(self.custom_tree.topLevelItemCount()):
            item = self.custom_tree.topLevelItem(idx)
            key = str(item.data(0, Qt.UserRole))
            selected[key] = item.checkState(0) == Qt.Checked
        selected["plot_data_bundle"] = True
        if not any(selected.values()):
            self.status_label.setText("至少需要勾选一项输出内容。")
            self.status_label.setStyleSheet("color: #b91c1c;")
            return
        self.selected_profile = "custom"
        self.selected_features = selected
        self.accept()

    def _set_all_custom_checked(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        for idx in range(self.custom_tree.topLevelItemCount()):
            item = self.custom_tree.topLevelItem(idx)
            if str(item.data(0, Qt.UserRole)) == "plot_data_bundle":
                item.setCheckState(0, Qt.Checked)
            else:
                item.setCheckState(0, state)

    def selection_payload(self) -> dict[str, Any]:
        return {
            "profile": self.selected_profile,
            "features": dict(self.selected_features),
        }


def show_output_level_compare_dialog_demo() -> None:
    app = QApplication.instance() or QApplication(sys.argv)
    dialog = OutputLevelCompareDialog()
    if dialog.exec_() == QDialog.Accepted:
        print(dialog.selection_payload())


if __name__ == "__main__":
    show_output_level_compare_dialog_demo()
