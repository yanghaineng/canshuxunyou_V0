# LIBS 参数寻优 Python 项目

这是从原 LIBS 参数寻优实时脚本迁移来的纯 Python 桌面工具，用于激光能量、光谱采集延时、离焦量等参数的批量寻优分析。项目保留人工选择输入目录、输出目录和关键配置的使用方式，同时将核心逻辑迁移为独立 Python 包。

## 运行方式

推荐在项目根目录运行：

```powershell
python main.py
```

也可以安装为本地包后运行：

```powershell
pip install -e .
canshuxunyou
```

合成数据自检：

```powershell
python main.py --self-test --headless
```

## 使用流程

1. 启动 `python main.py`。
2. 在 GUI 对话框中选择 LIBS 寻优数据根目录。
3. 在 GUI 对话框中选择输出目录。
4. 确认自动识别出的寻优类型。
5. 选择输出级别。
6. 确认或修正参数映射、样品组和谱线配置。
7. 等待程序输出表格、日志、状态、图像和 dashboard。

## 输入数据

输入目录通常按参数条件组织：

```text
data_root/
  50mJ/
    sample_001.csv
    sample_002.csv
  60mJ/
    sample_001.csv
    sample_002.csv
```

自动目录发现和寻优类型解析只使用 `.csv` 原始光谱文件，说明文档、日志、`.txt`、`.dat` 不参与目录结构判断。读取阶段仍保留 `.txt`、`.dat` 数值光谱文件兼容入口。常见布局包括第一列为波长、第一行为波长；程序会统一为“波长 x 光谱条数”的内部结构。

## 输出内容

每次运行会在用户选择的输出目录下创建：

```text
LIBS_参数寻优输出_LIBSOPT_yyyyMMdd_HHmmss/
```

主要产物：

- 会话摘要与 JSON 状态
- 参数组识别表
- 参数映射最终表
- 批处理状态表
- 异常光谱替换报告
- 谱线配置表
- 每条线指标明细表
- 每样品组指标汇总表
- 每参数组综合汇总表
- 人工判读辅助表与说明
- 必要指标趋势图
- 平均谱叠图
- 代表谱线局部窗口图
- 样品组间对比图
- 静态 HTML dashboard

## 目录结构

```text
canshuxunyou_V0/
  main.py
  launcher.py
  pyproject.toml
  requirements.txt
  src/canshuxunyou/
    app.py
    config.py
    models.py
    workflow.py
    state.py
    analysis/
    gui/
    io/
    plotting/
    resources/
    utils/
  docs/
  tests/
```

## 依赖

- Python 3.10+
- numpy
- pandas
- matplotlib
- scipy
- openpyxl
- Pillow
- pytest（测试用）

Tkinter 使用 Python 标准库提供，不需要额外安装。项目运行不需要 MATLAB，也不会调用 `.m` 或 `.mlx` 文件。

## 可迁移性

项目内部资源通过包相对路径读取。复制整个目录到其他位置后，只要重新安装依赖或使用已有 Python 环境运行 `python main.py`，即可继续工作。用户选择的真实输入/输出目录会写入结果文件用于实验追溯，不属于源码硬编码。

## GitHub 上传前注意

`.gitignore` 已忽略运行输出、缓存、虚拟环境、测试缓存、构建文件和旧脚本产物。建议上传前运行：

```powershell
python main.py --self-test --headless
pytest
```
