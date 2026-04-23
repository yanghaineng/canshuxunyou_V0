# MATLAB 到 Python 功能映射

| 原功能 | Python 模块 | 状态 |
|---|---|---|
| 实时脚本入口 | `main.py`、`src/canshuxunyou/app.py` | 重构替代 |
| 默认配置 | `src/canshuxunyou/config.py` | 等价迁移 |
| 寻优类型自动识别 | `src/canshuxunyou/analysis/detection.py` | 等价迁移并增强过滤 |
| 参数组发现与解析 | `src/canshuxunyou/analysis/detection.py` | 等价迁移 |
| 参数映射确认 | `src/canshuxunyou/gui/dialogs.py` | GUI 替代实现 |
| 样品组筛选 | `src/canshuxunyou/gui/dialogs.py` | GUI 替代实现 |
| 光谱读取和布局归一化 | `src/canshuxunyou/io/spectra_reader.py` | 等价迁移 |
| 波长轴对齐 | `src/canshuxunyou/io/spectra_reader.py` | 等价迁移 |
| NaN/Inf 光谱替换 | `src/canshuxunyou/io/spectra_reader.py` | 等价迁移 |
| 谱线配置 | `src/canshuxunyou/analysis/line_config.py` | 等价迁移并接入包内谱线库 |
| 指标计算 | `src/canshuxunyou/analysis/metrics.py` | 等价迁移 |
| 综合评分与判读辅助 | `src/canshuxunyou/analysis/scoring.py` | 等价迁移 |
| 趋势图和谱图 | `src/canshuxunyou/plotting/figures.py` | 等价迁移 |
| 结果 dashboard | `src/canshuxunyou/gui/dashboard.py` | HTML 增强替代 |
| 状态保存 | `src/canshuxunyou/state.py` | JSON/CSV 替代 |

## 增强点

- 项目内部路径完全改为包相对路径。
- 输出状态从二进制状态改为可读 JSON。
- dashboard 可脱离运行环境打开。
- 自检流程可在无真实实验数据时验证主链路。
