"""python -m app.cli 的 JSON 接口。"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .contract import DATABASE, DATABASE_SCHEMA_VERSION, SCHEMA_VERSION, read_json
from .library import open_library, query_tagged_claims, stats, write_batch
from .outputs import backup, export_jsonl, review_page


def emit(result):
    print(json.dumps(result, ensure_ascii=False))


class JsonParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, allow_abbrev=False, **kwargs)

    def error(self, message):
        emit({"error": message, "usage": self.format_usage().strip()})
        self.exit(2)

    def print_help(self, file=None):
        emit({"help": self.format_help()})


def parse_args():
    parser = JsonParser(prog="python -m app.cli", description="文案知识库 V1.8.1")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="初始化数据库、目录及缺少的配置")
    for name, description in [
        ("import", "导入文案数组或商品批次对象"), ("search", "查询文案"),
        ("review-apply", "回写审核结果"),
    ]:
        sub = commands.add_parser(name, help=description)
        sub.add_argument("--input", type=Path, required=True, help="UTF-8 JSON 文件")
    commands.add_parser("review-export", help="生成离线 HTML 审核页")
    commands.add_parser("stats", help="统计文案分布")
    export = commands.add_parser("export", help="导出 JSONL")
    export.add_argument("--format", choices=["jsonl"], default="jsonl")
    export.add_argument("--approved-only", action="store_true", help="只导出审核通过的文案")
    commands.add_parser("backup", help="备份数据库及配置")
    return parser.parse_args()


def run(args):
    command = args.command
    data = read_json(args.input) if hasattr(args, "input") else None
    with open_library(init=command == "init") as (db, catalog):
        match command:
            case "init":
                return {"path": str(DATABASE), "schema_version": SCHEMA_VERSION,
                        "db_schema_version": DATABASE_SCHEMA_VERSION,
                        "taxonomy_version": catalog.version}
            case "import" | "review-apply":
                return write_batch(db, catalog, data, review=command == "review-apply")
            case "search":
                result = query_tagged_claims(db, data, catalog)
                items = result["items"]
                for item in items:
                    item["length"] = len(item["text"])
                return {"count": result["total"], "items": items}
            case "review-export":
                return review_page(db, catalog)
            case "stats":
                return stats(db)
            case "export":
                return export_jsonl(db, args.approved_only)
            case "backup":
                return backup(db)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parse_args()
    try:
        result = run(args)
    except (OSError, sqlite3.Error, ValueError, RecursionError) as exc:
        emit({"error": str(exc)})
        return 3
    emit(result)
    if result.get("failed"):
        succeeded = sum(result.get(key, 0) for key in ("inserted", "duplicates", "updated", "unchanged"))
        return 4 if succeeded else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
