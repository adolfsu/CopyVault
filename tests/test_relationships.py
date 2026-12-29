"""V1.3 标签、审核及旧库迁移回归，所有数据隔离在临时目录。"""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from app import contract, library, outputs
from app import mcp_stdio


class RelationshipRegression(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="claims-regression-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        paths = {"ROOT": self.root, "CONFIG": self.root / "config",
                 "EXPORTS": self.root / "exports", "DATABASE": self.root / "library.db"}
        for module in (contract, library, outputs):
            for name, value in paths.items():
                if hasattr(module, name):
                    patcher = patch.object(module, name, value)
                    patcher.start()
                    self.addCleanup(patcher.stop)
        self.db = sqlite3.connect(paths["DATABASE"])
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        library.initialize(self.db)
        self.db.commit()
        self.catalog = contract.load_catalog()

    def import_claim(self, text="隔离测试文案", **extra):
        result = library.write_batch(self.db, self.catalog, [{
            "text": text, "category": "home", "angles": ["场景"], "carrier": "角标",
            "sentence_type": None, "evidence_types": [], "risk_flags": [], **extra,
        }])
        self.assertEqual(result["failed"], 0)
        return self.db.execute("SELECT * FROM claim WHERE text = ?", (text,)).fetchone()

    def test_append_links_is_additive_and_atomic(self):
        first = self.import_claim("文案一")
        second = self.import_claim("文案二")
        product_id = library.create_product(self.db, "商品甲", None)
        tag_id = library.list_tags(self.db)[0]["tag_id"]
        self.db.commit()
        versions = {row["claim_id"]: row["updated_at"] for row in [first, second]}
        with self.assertRaises(ValueError), self.db:
            library.append_links(self.db, {**versions, second["claim_id"]: "过期"}, [tag_id], [product_id])
        self.assertEqual(self.db.execute("SELECT count(*) FROM claim_product").fetchone()[0], 0)
        with self.db:
            library.append_links(self.db, versions, [tag_id], [product_id])
        for item in library.query_tagged_claims(self.db, {})["items"]:
            self.assertIn("场景", item["tags"]["angle"])
            self.assertEqual(item["products"][0]["product_id"], product_id)

    def test_product_inline_category(self):
        with self.db:
            first = library.create_product(self.db, "商品一", category_name="清洁用品", catalog=self.catalog)
            library.create_product(self.db, "商品二", category_name=" 清洁用品 ", catalog=self.catalog)
        self.assertEqual(len(library.list_tags(self.db)), 1)
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            library.create_product(self.db, "商品一", category_name="回滚测试", catalog=self.catalog)
        self.assertEqual(len(library.list_tags(self.db)), 1)
        library.update_product(self.db, first, "商品一", category_name="日用品", catalog=self.catalog)
        products = {p["product_id"]: p for p in library.list_products(self.db)}
        self.assertEqual(products[first]["primary_category"], "日用品")
        library.update_product(self.db, first, "商品一", None)
        self.assertIsNone(library.list_products(self.db)[0]["primary_category"])

    def test_category_directory(self):
        source = library.create_category(self.db, self.catalog, "纸品")
        target = library.create_category(self.db, self.catalog, "百货")
        with self.assertRaises(ValueError):
            library.create_category(self.db, self.catalog, " 纸品 ")
        library.create_product(self.db, "抽纸", source)
        self.import_claim(category="纸品")
        library.rename_tag(self.db, source, "生活用纸")
        self.assertEqual(library.list_products(self.db)[0]["primary_category"], "生活用纸")
        library.merge_tags(self.db, source, target)
        self.assertEqual(library.list_products(self.db)[0]["primary_category_tag_id"], target)
        self.assertEqual(library.delete_tag(self.db, target), 1)
        self.assertIsNone(library.list_products(self.db)[0]["primary_category"])
        self.assertEqual(library.query_tagged_claims(self.db, {})["total"], 1)

    def tags(self, claim_id):
        return library.query_tagged_claims(self.db, {}, self.catalog)["items"][0]["tags"]

    def test_review_keeps_free_tags_and_products(self):
        row = self.import_claim()
        library.set_claim_tags(self.db, self.catalog, row["claim_id"], {
            "angle": ["收纳体验"], "carrier": ["角标", "详情正文"], "risk": ["待核对"],
        })
        product = library.create_product(self.db, "测试商品")
        library.set_claim_products(self.db, [row["claim_id"]], [product])
        before = self.tags(row["claim_id"])
        for status in ("approved", "rejected"):
            row = self.db.execute("SELECT * FROM claim").fetchone()
            result = library.write_batch(self.db, self.catalog, [{
                "claim_id": row["claim_id"], "updated_at": row["updated_at"], "review_status": status,
            }], review=True)
            self.assertEqual(result["updated"], 1)
            self.assertEqual(self.tags(row["claim_id"]), before)
        self.assertEqual(library.list_products(self.db)[0]["claim_count"], 1)

    def test_old_review_changes_only_changed_labels(self):
        row = self.import_claim()
        library.set_claim_tags(self.db, self.catalog, row["claim_id"], {"carrier": ["角标", "自由载体"]})
        result = library.write_batch(self.db, self.catalog, [{
            "claim_id": row["claim_id"], "updated_at": row["updated_at"], "carrier": "详情页标题",
        }], review=True)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(set(self.tags(row["claim_id"])["carrier"]), {"自由载体", "详情页标题"})
        row = self.db.execute("SELECT * FROM claim").fetchone()
        page = outputs.review_page(self.db, self.catalog)
        self.assertEqual(page["count"], 1)
        self.assertIn("review-apply", Path(page["path"]).read_text(encoding="utf-8"))

    def test_free_import_optional_evidence_and_duplicate_supplement(self):
        product = library.create_product(self.db, "重复导入商品")
        item = {"text": "自由格式原文", "tags": {"category": ["居家", "厨房"],
                "carrier": ["角标", "长图正文"], "angle": ["节省空间"], "risk": ["待核对"]}}
        result = library.write_batch(self.db, self.catalog, [item])
        self.assertEqual(result["inserted"], 1)
        row = self.db.execute("SELECT * FROM claim").fetchone()
        library.write_batch(self.db, self.catalog, [{"claim_id": row["claim_id"],
            "updated_at": row["updated_at"], "review_status": "approved"}], review=True)
        result = library.write_batch(self.db, self.catalog, {
            "batch": {"default_product_id": product}, "claims": [item]})
        self.assertEqual((result["duplicates"], result["supplemented_claims"], result["supplemented_relations"]), (1, 1, 1))
        claim = library.query_tagged_claims(self.db, {"product_ids": [product]})["items"][0]
        self.assertEqual(claim["review_status"], "approved")
        self.assertEqual(set(claim["tags"]), {"category", "carrier", "angle", "risk"})
        self.assertEqual(library.query_tagged_claims(self.db, {"tags": {"category": ["厨房", "无"], "angle": ["节省空间"]}})["total"], 1)
        self.assertEqual(library.query_tagged_claims(self.db, {"tags": {"angle": ["无"]}})["total"], 0)
        exported = outputs.export_jsonl(self.db, True)
        data = json.loads(Path(exported["path"]).read_text(encoding="utf-8"))
        self.assertEqual(data["tags"], claim["tags"])
        self.assertEqual(data["products"][0]["product_id"], product)

    def test_legacy_fields_accept_new_tags_and_stats_follow_edits(self):
        row = self.import_claim(category="新类目", angles=["自由角度"], carrier="新载体", risk_flags=["人工核对"])
        self.assertEqual(library.stats(self.db)["by_carrier"], {"新载体": 1})
        library.set_claim_tags(self.db, self.catalog, row["claim_id"], {"carrier": ["多个", "载体"]})
        self.assertEqual(library.stats(self.db)["by_carrier"], {"多个": 1, "载体": 1})
        self.assertEqual(library.query_tagged_claims(self.db, {"category": "新类目"}, self.catalog)["total"], 1)
        outputs.review_page(self.db, self.catalog)

    def test_invalid_tags_do_not_partially_replace(self):
        row = self.import_claim()
        before = self.tags(row["claim_id"])
        with self.assertRaises(ValueError):
            library.set_claim_tags(self.db, self.catalog, row["claim_id"], {"angle": ["新"], "risk": None})
        self.assertEqual(self.tags(row["claim_id"]), before)
        result = library.write_batch(self.db, self.catalog, [{"text": "无效", "tags": {"carrier": [None]}}])
        self.assertEqual(result["failed"], 1)
        self.assertEqual(library.stats(self.db)["total"], 1)

    def test_pagination_and_stale_review(self):
        row = self.import_claim()
        self.import_claim("第二条测试文案")
        first = library.query_tagged_claims(self.db, {"limit": 1})
        second = library.query_tagged_claims(self.db, {"limit": 1, "offset": 1})
        self.assertEqual(first["total"], 2)
        self.assertNotEqual(first["items"][0]["claim_id"], second["items"][0]["claim_id"])
        patch = {"claim_id": row["claim_id"], "updated_at": row["updated_at"], "review_status": "approved"}
        self.assertEqual(library.write_batch(self.db, self.catalog, [patch], review=True)["updated"], 1)
        self.assertEqual(library.write_batch(self.db, self.catalog, [patch], review=True)["failed"], 1)
        with self.assertRaises(ValueError):
            library.query_tagged_claims(self.db, {"offset": -1})

    def test_character_length_range_is_inclusive(self):
        self.import_claim("两字")
        self.import_claim("四个汉字")
        self.import_claim("六个中文字啊")

        result = library.query_tagged_claims(self.db, {"min_length": 2, "max_length": 4})
        self.assertEqual(result["total"], 2)
        self.assertEqual({claim["text"] for claim in result["items"]}, {"两字", "四个汉字"})
        self.assertEqual(library.query_tagged_claims(self.db, {"min_length": 5})["total"], 1)
        with self.assertRaises(ValueError):
            library.query_tagged_claims(self.db, {"min_length": 5, "max_length": 4})

    def test_merge_delete_and_suggestion_rollback(self):
        row = self.import_claim()
        library.set_claim_tags(self.db, self.catalog, row["claim_id"], {"category": ["来源", "目标"]})
        tags = {tag["name"]: tag["tag_id"] for tag in library.list_tags(self.db)}
        product = library.create_product(self.db, "测试", tags["来源"])
        before = library.list_tags(self.db)
        with self.assertRaises(ValueError):
            library.apply_tag_suggestions(self.db, [
                {"action": "rename", "tag_id": tags["来源"], "name": "改名"},
                {"action": "merge", "tag_id": tags["来源"], "target_id": tags["角标"]},
            ])
        self.assertEqual(library.list_tags(self.db), before)
        library.merge_tags(self.db, tags["来源"], tags["目标"])
        self.assertEqual(library.list_products(self.db)[0]["primary_category_tag_id"], tags["目标"])
        self.assertEqual(library.delete_tag(self.db, tags["目标"]), 1)
        self.assertIsNone(library.list_products(self.db)[0]["primary_category_tag_id"])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.db.execute("SELECT product_id FROM product").fetchone()[0], product)

    def test_migration_backup_and_idempotence(self):
        row = self.import_claim()
        self.db.execute("UPDATE claim SET review_status = 'approved'")
        for table in ("claim_tag", "claim_product", "product", "tag"):
            self.db.execute(f"DROP TABLE {table}")
        self.db.execute("DELETE FROM meta WHERE key = 'db_schema_version'")
        self.db.execute("UPDATE meta SET value = '1.2' WHERE key = 'schema_version'")
        self.db.commit()
        before = tuple(self.db.execute("SELECT claim_id, text_hash, review_status FROM claim").fetchone())
        library.initialize(self.db)
        self.db.commit()
        self.assertEqual(tuple(self.db.execute("SELECT claim_id, text_hash, review_status FROM claim").fetchone()), before)
        tags = library.list_tags(self.db)
        library.initialize(self.db)
        self.db.commit()
        self.assertEqual(library.list_tags(self.db), tags)
        backups = list((self.root / "backups").glob("*/library.db"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as backup:
            self.assertEqual(backup.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0], "1.2")
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_product_version_does_not_reject_existing_schema_v2_database(self):
        self.import_claim()
        self.db.execute("UPDATE meta SET value = '1.3.0' WHERE key = 'schema_version'")
        self.db.execute("UPDATE meta SET value = '2' WHERE key = 'db_schema_version'")
        self.db.commit()

        with library.open_library(init=True) as (db, _):
            self.assertEqual(db.execute("SELECT COUNT(*) FROM claim").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0], "1.3.0")

    def test_manual_claim_crud_preserves_tags_products_and_status(self):
        product = library.create_product(self.db, "人工维护商品")
        groups = {"category": ["家居", "收纳"], "angle": ["省空间"],
                  "carrier": ["图片大字"], "evidence": [], "risk": ["复核"]}
        claim_id = library.create_manual_claim(self.db, self.catalog,
            "人工新增的原始文案", groups, [product], "疑问型")
        row = self.db.execute("SELECT * FROM claim WHERE claim_id = ?", (claim_id,)).fetchone()
        self.assertEqual(row["review_status"], "pending")
        library.edit_claim(self.db, self.catalog, claim_id, row["updated_at"],
            "改过的原始文案", "approved", "结果承诺型",
            {"category": ["家居", "新类目"], "angle": ["新角度"],
             "carrier": ["图片大字", "详情"], "evidence": ["可见报告"], "risk": []}, [product])
        edited = library.query_tagged_claims(self.db, {"product_ids": [product], "review_status": "approved"})["items"]
        self.assertEqual(len(edited), 1)
        self.assertEqual(edited[0]["text"], "改过的原始文案")
        self.assertEqual(edited[0]["tags"]["category"], ["家居", "新类目"])
        self.assertEqual(edited[0]["sentence_type"], "结果承诺型")
        with self.assertRaises(ValueError):
            library.create_manual_claim(self.db, self.catalog, "改过的原始文案", {}, [])
        self.assertEqual(library.delete_claim(self.db, claim_id), 1)
        self.assertEqual(library.query_tagged_claims(self.db, {})["total"], 0)
        self.assertEqual(library.list_products(self.db)[0]["claim_count"], 0)

    def test_product_edit_disable_and_delete(self):
        row = self.import_claim("保留文案")
        product = library.create_product(self.db, "旧商品")
        library.set_claim_products(self.db, [row["claim_id"]], [product])
        library.update_product(self.db, product, "新商品")
        library.set_product_active(self.db, product, False)
        self.assertEqual(library.list_products(self.db)[0]["name"], "新商品")
        self.assertEqual(library.list_products(self.db)[0]["is_active"], 0)
        with self.assertRaises(ValueError):
            library.write_batch(self.db, self.catalog, {"batch": {"default_product_id": product}, "claims": []})
        self.assertEqual(library.delete_product(self.db, product), 1)
        self.assertEqual(library.query_tagged_claims(self.db, {})["total"], 1)
        self.assertEqual(library.query_tagged_claims(self.db, {"product_ids": [product]})["total"], 0)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_mcp_protocol_lists_tools_and_imports_directly(self):
        initialize = mcp_stdio.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(initialize["result"]["serverInfo"]["name"], "market-library")
        listed = mcp_stdio.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        self.assertEqual({tool["name"] for tool in listed["result"]["tools"]},
                         {"list_products", "list_tags", "search_claims", "import_batch", "export_approved"})
        product = library.create_product(self.db, "MCP 直连商品")
        self.db.commit()
        imported = mcp_stdio.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "import_batch", "arguments": {"batch_data": {"batch": {"default_product_id": product},
                "claims": [{"text": "MCP 直接写入文案", "category": "home", "angles": ["体验"],
                    "carrier": "长图", "sentence_type": "其他", "evidence_types": ["none"], "risk_flags": []}]}}
        }})
        result = json.loads(imported["result"]["content"][0]["text"])
        self.assertEqual((result["inserted"], result["failed"]), (1, 0))
        search = mcp_stdio.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "search_claims", "arguments": {"product_ids": [product]}
        }})
        self.assertEqual(json.loads(search["result"]["content"][0]["text"])["items"][0]["text"], "MCP 直接写入文案")
        self.assertIsNone(mcp_stdio.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))


if __name__ == "__main__":
    unittest.main()
