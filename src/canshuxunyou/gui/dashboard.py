from __future__ import annotations

import html
import webbrowser
from pathlib import Path

import pandas as pd

from ..config import AppConfig
from ..models import ChapterPaths, ModuleSpec
from ..utils.paths import ensure_dir


def _table_html(df: pd.DataFrame, max_rows: int = 200) -> str:
    safe = df.head(max_rows).copy()
    return safe.to_html(index=False, escape=True, border=0, classes="data-table")


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def create_dashboard_html(
    output_root: Path,
    chapters: list[dict[str, object]],
    config: AppConfig,
) -> Path:
    ensure_dir(output_root)
    sections: list[str] = []
    for state in chapters:
        module: ModuleSpec = state["module_spec"]  # type: ignore[assignment]
        paths: ChapterPaths = state["paths"]  # type: ignore[assignment]
        decision = state["decision_aid"]["Table"]  # type: ignore[index]
        summary = state["parameter_summary"]  # type: ignore[assignment]
        figures = sorted(paths.figures.glob("*.png"))
        image_html = "\n".join(
            f'<figure><img src="{html.escape(_relative(path, output_root))}" alt="{html.escape(path.stem)}"><figcaption>{html.escape(path.stem)}</figcaption></figure>'
            for path in figures
        )
        sections.append(
            f"""
            <section>
              <h2>第{module.chapter_no}章 {html.escape(module.chapter_name)}</h2>
              <p>{html.escape(str(state["decision_aid"]["Text"]))}</p>
              <h3>人工判读辅助表</h3>
              {_table_html(decision)}
              <h3>参数汇总</h3>
              {_table_html(summary)}
              <h3>结果图</h3>
              <div class="fig-grid">{image_html}</div>
            </section>
            """
        )
    body = "\n".join(sections)
    dashboard = output_root / "dashboard.html"
    dashboard.write_text(
        f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <title>LIBS 参数寻优结果 dashboard</title>
  <style>
    body {{ font-family: "Microsoft YaHei", Arial, sans-serif; margin: 24px; color: #1f2933; background: #f7f9fb; }}
    h1, h2, h3 {{ color: #102a43; }}
    section {{ background: white; border: 1px solid #d9e2ec; border-radius: 8px; padding: 18px; margin: 0 0 24px; }}
    .data-table {{ border-collapse: collapse; width: 100%; font-size: 13px; }}
    .data-table th, .data-table td {{ border: 1px solid #d9e2ec; padding: 6px 8px; text-align: left; }}
    .data-table th {{ background: #e6f0f4; }}
    .fig-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 18px; }}
    figure {{ margin: 0; border: 1px solid #d9e2ec; border-radius: 8px; padding: 8px; background: #fbfdfe; }}
    img {{ width: 100%; height: auto; display: block; }}
    figcaption {{ font-size: 12px; margin-top: 6px; color: #52606d; }}
  </style>
</head>
<body>
  <h1>LIBS 参数寻优结果 dashboard</h1>
  {body}
</body>
</html>
""",
        encoding="utf-8",
    )
    return dashboard


def open_dashboard(path: Path, headless: bool = False) -> None:
    if not headless:
        webbrowser.open(path.resolve().as_uri())
