from __future__ import annotations

import argparse
import json
from pathlib import Path

from .workflow import run_interactive, run_self_test


def run_cli(args: argparse.Namespace) -> int:
    if args.self_test:
        result = run_self_test(args.work_root, headless=args.headless)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("Passed") else 1
    run_interactive()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LIBS 参数寻优 Python 桌面工具")
    parser.add_argument("--self-test", action="store_true", help="运行合成数据自检")
    parser.add_argument("--headless", action="store_true", help="不打开 GUI 或浏览器")
    parser.add_argument("--work-root", type=Path, default=None, help="自检工作目录")
    return run_cli(parser.parse_args(argv))
