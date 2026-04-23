# 验证报告

验证时间：2026-04-20

## 已执行验证

| 验证项 | 命令或方式 | 结果 |
|---|---|---|
| Python 主入口自检 | `python main.py --self-test --headless` | 通过 |
| 单元测试 | `pytest -q` | 通过，`7 passed in 5.68s` |
| 语法编译 | `python -m compileall -q src main.py launcher.py` | 通过 |
| MATLAB 运行依赖检查 | 扫描正式源码、配置、文档和测试文件 | 通过，正式文件中无 `.m`/`.mlx` 运行文件，无 MATLAB 调用 |
| 机器路径硬编码检查 | 扫描正式源码、配置、文档和测试文件 | 通过，未发现源码级盘符依赖 |
| 项目可移动性检查 | 复制项目正式文件到临时目录并运行 self-test | 通过 |
| dashboard 输出检查 | self-test 输出 HTML dashboard 和图表清单 | 通过 |

## self-test 摘要

自检会在项目内生成合成 LIBS 光谱数据，覆盖自动识别、光谱读取、布局判断、波长插值、异常值替换、谱线配置、指标计算、评分、图表、状态和 dashboard 主链路。

本次结果摘要：

- `Passed`: true
- `DetectedModule`: `energy`
- `GroupCount`: 3
- `LineMetricCount`: 6
- `ParameterSummaryRows`: 3
- `FigureCount`: 10
- `TableCount`: 9
- `DashboardReady`: true

## 输出完整性

self-test 输出目录包含：

- 会话摘要与运行日志
- 参数组汇总表
- 谱线指标表
- 评分与推荐表
- 状态 JSON
- 绘图数据包 manifest
- 趋势图
- 平均谱叠图
- 局部谱线窗口图
- 离线 HTML dashboard

## 独立性结论

正式 Python 项目不调用原 MATLAB 源目录，不调用 `.m` 或 `.mlx` 作为运行主体，也不依赖 MATLAB Runtime。包内默认谱线库通过 `src/canshuxunyou/resources/` 下的相对资源读取，项目整体复制到其他目录后 self-test 仍可运行。

## GUI 交互结论

桌面入口保留人工选择输入目录和输出目录。参数映射修正已迁移为 Tkinter 表格窗口，支持选中行编辑、参与分析开关、全部参与/全部取消、CSV/XLSX 模板导出和修正表导入。谱线配置使用包内参考谱线库预填候选线，用户可在确认窗口内直接修改。

## 清理结论

测试、自检和缓存产物已从最终项目目录移除。当前项目根目录仅保留源码、测试、文档、依赖说明和仓库配置文件。早期调试时由 Windows ACL 锁住的 pytest 临时目录已被隔离到最终项目目录外，不再属于本项目交付内容。

## 未覆盖边界

真实实验数据未随任务提供，因此数值一致性验证使用合成 LIBS 光谱完成。真实数据接入后，建议再运行一次完整 GUI 流程，对比 MATLAB 版历史输出的峰强、SBR、SNR、RSD 和推荐排序。
