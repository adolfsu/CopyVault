"""面向本机 Agent 的 Model Context Protocol stdio 服务。"""

import json
import sys

from .contract import DATABASE_SCHEMA_VERSION
from .library import list_products, list_tags, open_library, query_tagged_claims, stats, write_batch
from .outputs import export_jsonl


PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "list_products",
        "description": "列出文案知识库中的商品 ID、名称、主类目、启用状态和关联文案数量。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_tags",
        "description": "列出所有标签的组别、名称和使用文案数量。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "search_claims",
        "description": "按关键词、标签组、商品 ID 或审核状态组合查询文案。每个标签组内为 OR，不同标签组间为 AND。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keyword": {"type": "string"},
                "tags": {"type": "object", "properties": {
                    "category": {"type": "array", "items": {"type": "string"}},
                    "angle": {"type": "array", "items": {"type": "string"}},
                    "carrier": {"type": "array", "items": {"type": "string"}},
                    "evidence": {"type": "array", "items": {"type": "string"}},
                    "risk": {"type": "array", "items": {"type": "string"}},
                }},
                "product_ids": {"type": "array", "items": {"type": "string"}},
                "review_status": {"type": "string", "enum": ["pending", "approved", "rejected"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 2000},
                "offset": {"type": "integer", "minimum": 0},
            },
        },
    },
    {
        "name": "import_batch",
        "description": "把商品图片分析的 batch/claims JSON 批次直接导入文案知识库。重复原文保留审核状态并补充新商品和标签关联。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "batch_data": {
                    "type": "object",
                    "properties": {
                        "batch": {"type": "object", "properties": {
                            "default_product_id": {"type": ["string", "null"]},
                        }},
                        "claims": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["batch", "claims"],
                },
            },
            "required": ["batch_data"],
        },
    },
    {
        "name": "export_approved",
        "description": "把已审核通过的文案及其标签和商品关联导出为 JSONL。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _tool_call(name, arguments):
    with open_library(init=True) as (db, catalog):
        if name == "list_products":
            result = {"items": list_products(db)}
        elif name == "list_tags":
            result = {"items": list_tags(db)}
        elif name == "search_claims":
            result = query_tagged_claims(db, arguments, catalog)
            result["pending"] = db.execute("SELECT COUNT(*) FROM claim WHERE review_status = 'pending'").fetchone()[0]
        elif name == "import_batch":
            result = write_batch(db, catalog, arguments.get("batch_data"))
        elif name == "export_approved":
            result = export_jsonl(db, approved_only=True)
        else:
            raise ValueError("不支持的文案知识库 MCP 工具")
    return result


def _result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle(request):
    request_id = request.get("id")
    method = request.get("method")
    params = request.get("params") or {}
    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "market-library", "title": "文案知识库", "version": "1.8.1"},
            "instructions": "商品图片分析后，请调用 import_batch 直接导入 batch_data，并如实报告 inserted、duplicates、supplemented_claims、supplemented_relations 和 failed。",
        })
    if method == "ping":
        return _result(request_id, {})
    if method == "tools/list":
        return _result(request_id, {"tools": TOOLS})
    if method == "tools/call":
        try:
            result = _tool_call(params.get("name"), params.get("arguments") or {})
            return _result(request_id, {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
                "isError": False,
            })
        except Exception as exc:
            return _result(request_id, {
                "content": [{"type": "text", "text": str(exc)}],
                "isError": True,
            })
    if method in {"notifications/initialized", "notifications/cancelled"}:
        return None
    if method == "resources/list":
        return _result(request_id, {"resources": []})
    if method == "prompts/list":
        return _result(request_id, {"prompts": []})
    if request_id is None:
        return None
    return _error(request_id, -32601, "未知的 MCP 方法")


def main():
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                response = _error(None, -32600, "无效的 JSON-RPC 请求")
            elif request.get("method") == "initialize":
                with open_library(init=True):
                    pass
                response = handle(request)
            else:
                response = handle(request)
        except Exception as exc:
            response = _error(None, -32603, str(exc))
        if response is not None:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
