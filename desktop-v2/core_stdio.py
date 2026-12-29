"""为 Tauri 原型提供仅经标准输入/输出通信的本机文案库接口。"""

import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
from pathlib import Path
import sys

from app.contract import DATABASE_SCHEMA_VERSION, ROOT
from app.library import (
    append_links, apply_tag_suggestions, create_category, create_manual_claim, create_product, delete_claim, delete_product, delete_tag, edit_claim, list_products, list_tags, merge_tags, open_library,
    pending_count, query_tagged_claims, rename_tag, set_claim_products,
    set_claim_tags, set_product_active, update_product, write_batch,
)
from app.outputs import backup, export_jsonl, export_tag_audit


def emit(value):
    sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run(request):
    with open_library() as (db, catalog):
        return _run(request, db, catalog)


def _run(request, db, catalog):
    action = request.get("action")
    if action == "backup_before_update":
        return backup(db)
    if action == "health":
        return {"ready": True, "db_schema_version": DATABASE_SCHEMA_VERSION}
    if action == "list_claims":
        result = query_tagged_claims(db, {}, catalog)
        items = result["items"]
        return {"items": items, "total": len(items), "pending": pending_count(db)}
    if action == "query_claims":
        result = query_tagged_claims(db, request.get("query", {}), catalog)
        result["pending"] = pending_count(db)
        return result
    if action == "list_tags":
        return {"items": list_tags(db)}
    if action == "list_products":
        return {"items": list_products(db)}
    if action == "export_approved":
        return export_jsonl(db, approved_only=True)
    if action == "export_tag_audit":
        return export_tag_audit(db)
    if action == "apply_tag_suggestions":
        return apply_tag_suggestions(db, request.get("suggestions"))
    if action == "create_category":
        return {"tag_id": create_category(db, catalog, request.get("name"))}
    if action == "create_product":
        product_id = create_product(db, request.get("name"), request.get("primary_category_id"),
                                    category_name=request.get("category_name"), catalog=catalog)
        return {"product_id": product_id}
    if action == "update_product":
        update_product(db, request.get("product_id"), request.get("name"), request.get("primary_category_id"),
                                    category_name=request.get("category_name"), catalog=catalog)
        return {"updated": True}
    if action == "set_product_active":
        set_product_active(db, request.get("product_id"), request.get("is_active"))
        return {"updated": True}
    if action == "delete_product":
        return {"removed_claim_links": delete_product(db, request.get("product_id"))}
    if action == "create_claim":
        claim_id = create_manual_claim(db, catalog, request.get("text"), request.get("groups", {}), request.get("product_ids", []), request.get("sentence_type"))
        return {"claim_id": claim_id}
    if action == "edit_claim":
        claim_id = edit_claim(db, catalog, request.get("claim_id"), request.get("updated_at"), request.get("text"), request.get("status"), request.get("sentence_type"), request.get("groups", {}), request.get("product_ids", []))
        return {"claim_id": claim_id}
    if action == "delete_claim":
        return {"deleted": delete_claim(db, request.get("claim_id"))}
    if action == "append_links":
        return {"count": append_links(db, request["versions"], request["tag_ids"], request["product_ids"])}
    if action == "set_claim_tags":
        set_claim_tags(db, catalog, request.get("claim_id"), request.get("groups", {}))
        return {"updated": True}
    if action == "set_claim_products":
        count = set_claim_products(db, request.get("claim_ids"), request.get("product_ids"))
        return {"relationships_set": count}
    if action == "set_claim_links":
        claim_id = request.get("claim_id")
        set_claim_tags(db, catalog, claim_id, request.get("groups"))
        set_claim_products(db, [claim_id], request.get("product_ids"))
        return {"updated": True}
    if action == "set_review_status":
        item = {"claim_id": request.get("claim_id"), "updated_at": request.get("updated_at"), "review_status": request.get("status")}
        result = write_batch(db, catalog, [item], review=True)
        if result["failed"]:
            raise ValueError(result["errors"][0]["error"])
        return result
    if action == "import_batch":
        return write_batch(db, catalog, request.get("batch_data"))
    if action == "rename_tag":
        rename_tag(db, request.get("tag_id"), request.get("name"))
        return {"updated": True}
    if action == "merge_tags":
        merge_tags(db, request.get("source_id"), request.get("target_id"))
        return {"merged": True}
    if action == "delete_tag":
        count = delete_tag(db, request.get("tag_id"))
        return {"removed_relationships": count}
    raise ValueError("不支持的本地接口操作")


def migrate_desktop_data(root):
    # Only the default desktop profile may import a previous installation.
    if not os.getenv("APPDATA") or root != Path(os.environ["APPDATA"]) / "app.copyvault.desktop":
        return
    target = root / "library.db"
    if target.exists():
        return
    legacy_id = "0a5119edf8db713c1e014eae4020cd91f93bce7c0d463f9ec9f7fe94ff0608d0"
    for folder in root.parent.iterdir():
        if hashlib.sha256(folder.name.lower().encode()).hexdigest() != legacy_id:
            continue
        source = folder / "library.db"
        if not source.is_file():
            return
        root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as temp:
            snapshot = Path(temp) / target.name
            with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as old, sqlite3.connect(snapshot) as new:
                old.backup(new)
                if new.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise RuntimeError("旧版数据库校验失败")
            old.close()
            new.close()
            for name in ("config", "exports", "imports", "backups"):
                if (folder / name).is_dir() and not (root / name).exists():
                    staged = Path(temp) / name
                    shutil.copytree(folder / name, staged)
                    staged.rename(root / name)
            snapshot.rename(target)
        return


def main():
    sys.stdin.reconfigure(encoding="utf-8", errors="strict")
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    with open_library(init=True):
        pass
    emit({"ready": True, "db_schema_version": DATABASE_SCHEMA_VERSION})
    for line in sys.stdin:
        try:
            request = json.loads(line)
            result = run(request)
            emit({"ok": True, "result": result})
        except Exception as exc:
            emit({"ok": False, "error": str(exc)})


if __name__ == "__main__":
    migrate_desktop_data(ROOT)
    if sys.argv[1:] == ["--mcp"]:
        from app.mcp_stdio import main as mcp_main

        mcp_main()
    else:
        main()
