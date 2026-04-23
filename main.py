from __future__ import annotations

import argparse
import sys
from pathlib import Path


def _bootstrap_src() -> None:
    root = Path(__file__).resolve().parent
    src = root / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))


def main(argv: list[str] | None = None) -> int:
    _bootstrap_src()
    from canshuxunyou.app import run_cli

    parser = argparse.ArgumentParser(description="LIBS 参数寻优 Python 桌面工具")
    parser.add_argument("--self-test", action="store_true", help="运行合成数据自检")
    parser.add_argument("--headless", action="store_true", help="不打开 GUI 或浏览器")
    parser.add_argument("--work-root", type=Path, default=None, help="自检工作目录")
    args = parser.parse_args(argv)
    return run_cli(args)


if __name__ == "__main__":
    raise SystemExit(main())
