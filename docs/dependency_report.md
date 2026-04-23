# 依赖报告

## Python 运行依赖

项目运行依赖：

- numpy
- pandas
- matplotlib
- scipy
- openpyxl
- Pillow

测试依赖：

- pytest

GUI 使用标准库 Tkinter。项目不需要 MATLAB 运行环境，不调用 `.m` 或 `.mlx` 作为运行主体。

## 内部资源

包内资源：

- `src/canshuxunyou/resources/reference_lines/default_reference_lines.csv`

资源通过包内相对路径读取，项目整体移动后仍可使用。

## 未纳入运行依赖

- 源工作区历史输出目录
- 其他 LIBS 工作流文件
- 原通用函数目录
- 旧目标目录中的 `.m`、`.mlx`、`startup.m`、验证脚本

这些内容只作为迁移审计参考，不参与 Python 运行。
