# 迁移审计记录

生成日期：2026-04-20

## 源项目入口

- `LIBS_parameter_optimization_live_script.mlx`
- `LIBS_parameter_optimization_frontend.mlx`
- `LIBS_parameter_optimization_frontend.m`
- `LIBS_parameter_optimization_backend.m`

前端入口只负责启动交互和展示结果。实际业务逻辑集中在后端单文件内，包含 100 多个局部函数。

## 识别出的主流程

```text
选择输入/输出目录
  -> 自动识别寻优类型并确认
  -> 输出级别确认
  -> 参数组发现
  -> 参数映射确认/修正
  -> 样品组筛选
  -> 光谱读取与布局判断
  -> 波长轴对齐
  -> 异常光谱替换
  -> 平均谱预览
  -> 谱线配置
  -> 指标计算
  -> 聚合与评分
  -> 趋势图、平均谱叠图、局部窗口图
  -> 表格、日志、状态和 dashboard
```

## 依赖结论

参数寻优入口未发现必须调用源目录外自定义函数。原工作区中的通用代码、历史输出、其他大型工作流不进入 Python 项目运行依赖。

## 迁移修正

- 原先的单文件后端拆为配置、检测、读取、谱线配置、指标、评分、绘图、状态、GUI 和 workflow 模块。
- 原 `.mat` 状态和绘图包替换为 JSON、CSV、NPZ 和 HTML dashboard。
- 原本的盘符示例路径改为中性目录说明，不进入源码。
- 输出产物过滤逻辑保留，避免把历史结果表误读为光谱输入。
- 趋势图按参数值排序，并保留辅助评分第 1 标记。
