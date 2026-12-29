"""SQLite 建库、批量写入和检索。"""

import json
import shutil
import sqlite3
import uuid
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from .contract import (
    ANGLES, ARRAY_FIELDS, CARRIERS, CONFIG, DATABASE, DEFAULT_TAXONOMY, DEFAULT_TERMS,
    DATABASE_SCHEMA_VERSION, EXPORTS, IMPORT_FIELDS, LEGACY_SCHEMA_VERSION, LEVELS, REVIEW_FIELDS, ROOT, SCHEMA_VERSION, SENTENCES,
    STATUSES, check_fields, choice, choices, is_text, load_catalog, prepare_claim,
)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _backup_before_migration():
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_dir = ROOT / "backups" / f"before-schema-{DATABASE_SCHEMA_VERSION}-{timestamp}"
    backup_dir.mkdir(parents=True, exist_ok=False)
    backup_db = backup_dir / DATABASE.name
    with closing(sqlite3.connect(DATABASE, timeout=15)) as source, closing(sqlite3.connect(backup_db)) as target:
        source.backup(target)
        check = target.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            raise ValueError(f"迁移备份校验失败：{check}")
    if CONFIG.is_dir():
        shutil.copytree(CONFIG, backup_dir / "config")
    return backup_dir


def _ensure_relationship_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tag (
        tag_id TEXT PRIMARY KEY NOT NULL,
        tag_group TEXT NOT NULL CHECK (tag_group IN ('category', 'angle', 'carrier', 'evidence', 'risk')),
        name TEXT NOT NULL, normalized_name TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        UNIQUE(tag_group, normalized_name))""")
    db.execute("""CREATE TABLE IF NOT EXISTS claim_tag (
        claim_id TEXT NOT NULL REFERENCES claim(claim_id) ON DELETE CASCADE,
        tag_id TEXT NOT NULL REFERENCES tag(tag_id) ON DELETE CASCADE,
        created_at TEXT NOT NULL, PRIMARY KEY(claim_id, tag_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS product (
        product_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL UNIQUE,
        primary_category_tag_id TEXT REFERENCES tag(tag_id) ON DELETE SET NULL,
        is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS claim_product (
        claim_id TEXT NOT NULL REFERENCES claim(claim_id) ON DELETE CASCADE,
        product_id TEXT NOT NULL REFERENCES product(product_id) ON DELETE CASCADE,
        created_at TEXT NOT NULL, PRIMARY KEY(claim_id, product_id))""")


def _migrate_v12_to_v2(db, catalog):
    backup_dir = _backup_before_migration()
    try:
        db.execute("BEGIN IMMEDIATE")
        _ensure_relationship_tables(db)
        before = db.execute("SELECT claim_id, text_hash, review_status FROM claim ORDER BY claim_id").fetchall()
        tags = {}
        expected_relations = 0

        def attach(claim_id, group, value):
            nonlocal expected_relations
            if not value:
                return
            label = catalog.categories.get(value, value) if group == "category" else value
            normalized = " ".join(label.casefold().split())
            key = (group, normalized)
            tag_id = tags.get(key)
            if tag_id is None:
                existing = db.execute("SELECT tag_id FROM tag WHERE tag_group = ? AND normalized_name = ?", key).fetchone()
                tag_id = existing[0] if existing else str(uuid.uuid4())
                if not existing:
                    timestamp = now()
                    db.execute("INSERT INTO tag VALUES (?, ?, ?, ?, ?, ?)", (tag_id, group, label, normalized, timestamp, timestamp))
                tags[key] = tag_id
            result = db.execute("INSERT OR IGNORE INTO claim_tag (claim_id, tag_id, created_at) VALUES (?, ?, ?)", (claim_id, tag_id, now()))
            expected_relations += result.rowcount

        rows = db.execute("SELECT claim_id, category, carrier, angles_json, evidence_types_json, risk_flags_json, applicable_categories_json FROM claim ORDER BY claim_id").fetchall()
        for row in rows:
            claim_id = row["claim_id"]
            attach(claim_id, "category", row["category"])
            attach(claim_id, "carrier", row["carrier"])
            for field, group in (("angles_json", "angle"), ("evidence_types_json", "evidence"), ("risk_flags_json", "risk"), ("applicable_categories_json", "category")):
                for value in json.loads(row[field]):
                    attach(claim_id, group, value)

        db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('db_schema_version', ?)", (str(DATABASE_SCHEMA_VERSION),))
        db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        after = db.execute("SELECT claim_id, text_hash, review_status FROM claim ORDER BY claim_id").fetchall()
        actual_relations = db.execute("SELECT COUNT(*) FROM claim_tag").fetchone()[0]
        foreign_key_errors = db.execute("PRAGMA foreign_key_check").fetchall()
        if before != after or expected_relations != actual_relations or foreign_key_errors:
            raise ValueError("迁移后文案数量、哈希、审核状态或标签关联核验失败")
        db.commit()
    except Exception as exc:
        db.rollback()
        raise ValueError(f"数据库迁移失败，原库未提交变更。备份位置：{backup_dir}。原因：{exc}") from exc
    return backup_dir


def initialize(db):
    db.execute("BEGIN IMMEDIATE")
    for directory in (CONFIG, ROOT / "imports", EXPORTS):
        directory.mkdir(exist_ok=True)
    for filename, default in [("taxonomy.json", DEFAULT_TAXONOMY), ("compliance_terms.json", DEFAULT_TERMS)]:
        path = CONFIG / filename
        if not path.exists():
            path.write_text(json.dumps(default, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL)")
    current_meta = dict(db.execute("SELECT key, value FROM meta"))
    if not current_meta:
        db.executemany("INSERT OR IGNORE INTO meta VALUES (?, ?)",
                       [("schema_version", SCHEMA_VERSION),
                        ("db_schema_version", str(DATABASE_SCHEMA_VERSION)),
                        ("created_at", now())])
    db.execute("""
        CREATE TABLE IF NOT EXISTS claim (
            claim_id TEXT PRIMARY KEY NOT NULL,
            text TEXT NOT NULL,
            text_hash TEXT NOT NULL UNIQUE,
            category TEXT NOT NULL,
            angles_json TEXT NOT NULL,
            carrier TEXT NOT NULL,
            sentence_type TEXT,
            evidence_types_json TEXT NOT NULL,
            risk_flags_json TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            applicable_categories_json TEXT NOT NULL,
            review_status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
    """)
    current_meta = dict(db.execute("SELECT key, value FROM meta"))
    catalog = load_catalog()
    if current_meta.get("db_schema_version") is None and current_meta.get("schema_version") in {SCHEMA_VERSION, LEGACY_SCHEMA_VERSION}:
        db.commit()
        _migrate_v12_to_v2(db, catalog)
    elif current_meta.get("db_schema_version") == str(DATABASE_SCHEMA_VERSION):
        _ensure_relationship_tables(db)
    else:
        raise ValueError("数据库版本与工具版本不匹配，未执行迁移")


@contextmanager
def open_library(*, init=False):
    if not init and not DATABASE.is_file():
        raise ValueError("请先执行 python -m app.cli init")
    with closing(sqlite3.connect(DATABASE, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        with db:
            if init:
                initialize(db)
            meta = dict(db.execute("SELECT key, value FROM meta"))
            if meta.get("db_schema_version") != str(DATABASE_SCHEMA_VERSION):
                raise ValueError("数据库版本与工具版本不匹配")
            catalog = load_catalog()
            if meta.get("taxonomy_version") != catalog.version:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('taxonomy_version', ?)", (catalog.version,))
        with db:
            yield db, catalog


def decode(row):
    claim = dict(row)
    for field in ARRAY_FIELDS:
        claim[field] = json.loads(claim.pop(field + "_json"))
    return claim


def encode(claim):
    values = claim.copy()
    for field in ARRAY_FIELDS:
        values[field + "_json"] = json.dumps(values.pop(field), ensure_ascii=False)
    return values


def _get_or_create_tag(db, group, label, catalog):
    if group == "category":
        label = catalog.categories.get(label, label)
    normalized = " ".join(label.casefold().split())
    row = db.execute("SELECT tag_id FROM tag WHERE tag_group = ? AND normalized_name = ?", (group, normalized)).fetchone()
    if row:
        return row[0]
    tag_id = str(uuid.uuid4())
    timestamp = now()
    db.execute("INSERT INTO tag VALUES (?, ?, ?, ?, ?, ?)", (tag_id, group, label, normalized, timestamp, timestamp))
    return tag_id


TAG_GROUPS = {"category", "angle", "carrier", "evidence", "risk"}
LEGACY_TAG_FIELDS = {
    "category": ("category", "applicable_categories"),
    "angle": ("angles",),
    "carrier": ("carrier",),
    "evidence": ("evidence_types",),
    "risk": ("risk_flags",),
}


def _legacy_labels(claim, group):
    labels = []
    for field in LEGACY_TAG_FIELDS[group]:
        value = claim[field]
        labels.extend([value] if isinstance(value, str) else value)
    return labels


def _validated_tags(groups):
    check_fields(groups, TAG_GROUPS)
    for group, labels in groups.items():
        if not isinstance(labels, list) or not all(is_text(label) for label in labels):
            raise ValueError(f"{group} 需要字符串标签数组")
    return {group: list(dict.fromkeys(label.strip() for label in labels)) for group, labels in groups.items()}


def _add_claim_tags(db, catalog, claim_id, group, labels):
    for label in labels:
        tag_id = _get_or_create_tag(db, group, label, catalog)
        db.execute("INSERT OR IGNORE INTO claim_tag (claim_id, tag_id, created_at) VALUES (?, ?, ?)", (claim_id, tag_id, now()))


def insert_claim(db, catalog, item):
    check_fields(item, IMPORT_FIELDS | {"tags"}, {"text"})
    if "tags" not in item:
        check_fields(item, IMPORT_FIELDS, IMPORT_FIELDS - {"evidence_types", "risk_flags"})
    groups = _validated_tags(item.get("tags", {}))
    defaults = {"category": "unknown", "angles": ["unknown"], "carrier": "unknown",
                "sentence_type": None, "evidence_types": ["none"], "risk_flags": []}
    claim = prepare_claim(defaults | item, catalog)
    values = encode(claim)
    values.update(claim_id=str(uuid.uuid4()), timestamp=now())
    result = db.execute("""
        INSERT INTO claim (
            claim_id, text, text_hash, category, angles_json, carrier, sentence_type,
            evidence_types_json, risk_flags_json, risk_level, applicable_categories_json,
            review_status, created_at, updated_at
        ) VALUES (
            :claim_id, :text, :text_hash, :category, :angles_json, :carrier, :sentence_type,
            :evidence_types_json, :risk_flags_json, :risk_level, :applicable_categories_json,
            :review_status, :timestamp, :timestamp
        ) ON CONFLICT(text_hash) DO NOTHING
    """, values)
    claim_id = values["claim_id"] if result.rowcount else db.execute("SELECT claim_id FROM claim WHERE text_hash = ?", (values["text_hash"],)).fetchone()[0]
    links_before = db.execute("SELECT COUNT(*) FROM claim_tag WHERE claim_id = ?", (claim_id,)).fetchone()[0]
    for group, fields in LEGACY_TAG_FIELDS.items():
        labels = groups.get(group, [])
        if group == "risk" or any(field in item for field in fields):
            labels = labels + _legacy_labels(claim, group)
        _add_claim_tags(db, catalog, claim_id, group, labels)
    links_after = db.execute("SELECT COUNT(*) FROM claim_tag WHERE claim_id = ?", (claim_id,)).fetchone()[0]
    return ("inserted" if result.rowcount else "duplicates"), claim_id, links_after - links_before


def apply_review(db, catalog, item):
    identity = {"claim_id", "updated_at"}
    check_fields(item, REVIEW_FIELDS | identity, identity)
    if not is_text(item["claim_id"]) or not is_text(item["updated_at"]) or not REVIEW_FIELDS.intersection(item):
        raise ValueError("审核需提供 claim_id、原 updated_at 及要修改的字段")
    row = db.execute("SELECT * FROM claim WHERE claim_id = ?", (item["claim_id"],)).fetchone()
    if not row:
        raise ValueError("找不到该文案")
    original = decode(row)
    if set(item) - identity == {"review_status"}:
        updated = original | {"review_status": choice("review_status", item["review_status"], STATUSES)}
    else:
        updated = prepare_claim(original | item, catalog)
    if item["updated_at"] != original["updated_at"]:
        raise ValueError("文案已被修改，请重新生成审核页")
    if all(original[key] == value for key, value in updated.items()):
        return "unchanged"
    values = encode(updated)
    values.update(claim_id=item["claim_id"], updated_at=now())
    try:
        db.execute("""
            UPDATE claim SET text = :text, text_hash = :text_hash, category = :category,
                angles_json = :angles_json, carrier = :carrier, sentence_type = :sentence_type,
                evidence_types_json = :evidence_types_json, risk_flags_json = :risk_flags_json,
                risk_level = :risk_level, applicable_categories_json = :applicable_categories_json,
                review_status = :review_status, updated_at = :updated_at
            WHERE claim_id = :claim_id
        """, values)
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise ValueError("修改后的文案与库中另一条重复") from exc
        raise
    for group in LEGACY_TAG_FIELDS:
        def normalized_labels(claim):
            labels = _legacy_labels(claim, group)
            if group == "category":
                labels = [catalog.categories.get(label, label) for label in labels]
            return {" ".join(label.casefold().split()): label for label in labels}

        before = normalized_labels(original)
        after = normalized_labels(updated)
        for normalized in before.keys() - after.keys():
            db.execute("""DELETE FROM claim_tag WHERE claim_id = ? AND tag_id IN
                (SELECT tag_id FROM tag WHERE tag_group = ? AND normalized_name = ?)""",
                (item["claim_id"], group, normalized))
        _add_claim_tags(db, catalog, item["claim_id"], group,
                        (after[key] for key in after.keys() - before.keys()))
    return "updated"


def write_batch(db, catalog, items, *, review=False, default_product_id=None):
    if isinstance(items, dict):
        check_fields(items, {"batch", "claims"}, {"batch", "claims"})
        batch = items["batch"]
        check_fields(batch, {"default_product_id"})
        default_product_id = batch.get("default_product_id")
        items = items["claims"]
    if not isinstance(items, list):
        raise ValueError("文件顶层应为 JSON 数组")
    if default_product_id is not None:
        if not is_text(default_product_id) or not db.execute("SELECT 1 FROM product WHERE product_id = ? AND is_active = 1", (default_product_id,)).fetchone():
            raise ValueError("批次默认商品不存在或未启用，已在导入前中止")
    counts = {"updated": 0, "unchanged": 0} if review else {
        "inserted": 0, "duplicates": 0, "supplemented_claims": 0, "supplemented_relations": 0,
    }
    errors = []
    # 读原记录和更新在同一写事务内，避免两个审核页相互覆盖。
    owns_transaction = not db.in_transaction
    if owns_transaction:
        db.execute("BEGIN IMMEDIATE")
    else:
        db.execute("SAVEPOINT write_batch")
    try:
        for index, item in enumerate(items, 1):
            try:
                if review:
                    counts[apply_review(db, catalog, item)] += 1
                    continue
                result, claim_id, added_links = insert_claim(db, catalog, item)
                counts[result] += 1
                if default_product_id:
                    link = db.execute("INSERT OR IGNORE INTO claim_product (claim_id, product_id, created_at) VALUES (?, ?, ?)", (claim_id, default_product_id, now()))
                    added_links += link.rowcount
                if result == "duplicates" and added_links:
                    counts["supplemented_claims"] += 1
                    counts["supplemented_relations"] += added_links
            except ValueError as exc:
                errors.append({"row": index, "error": str(exc)})
    except Exception:
        if owns_transaction:
            db.rollback()
        else:
            db.execute("ROLLBACK TO SAVEPOINT write_batch")
            db.execute("RELEASE SAVEPOINT write_batch")
        raise
    if not owns_transaction:
        db.execute("RELEASE SAVEPOINT write_batch")
    return {**counts, "failed": len(errors), "errors": errors}


def list_tags(db):
    rows = db.execute("""
        SELECT tag.tag_id, tag.tag_group, tag.name, COUNT(DISTINCT claim_tag.claim_id) AS usage_count
        FROM tag LEFT JOIN claim_tag ON claim_tag.tag_id = tag.tag_id
        GROUP BY tag.tag_id ORDER BY tag.tag_group, tag.name COLLATE NOCASE
    """).fetchall()
    return [dict(row) for row in rows]


def _require_tag(db, tag_id):
    row = db.execute("SELECT tag_id, tag_group, name, normalized_name FROM tag WHERE tag_id = ?", (tag_id,)).fetchone()
    if not row:
        raise ValueError("找不到该标签")
    return row


def rename_tag(db, tag_id, name):
    if not is_text(name):
        raise ValueError("标签名称需要是非空文本")
    name = name.strip()
    tag = _require_tag(db, tag_id)
    normalized = " ".join(name.casefold().split())
    duplicate = db.execute("SELECT tag_id FROM tag WHERE tag_group = ? AND normalized_name = ? AND tag_id != ?", (tag["tag_group"], normalized, tag_id)).fetchone()
    if duplicate:
        raise ValueError("同一标签组中已存在该名称，请使用合并操作")
    db.execute("UPDATE tag SET name = ?, normalized_name = ?, updated_at = ? WHERE tag_id = ?", (name, normalized, now(), tag_id))


def merge_tags(db, source_id, target_id):
    source = _require_tag(db, source_id)
    target = _require_tag(db, target_id)
    if source_id == target_id:
        raise ValueError("来源标签与目标标签相同")
    if source["tag_group"] != target["tag_group"]:
        raise ValueError("只能合并同一标签组中的标签")
    db.execute("INSERT OR IGNORE INTO claim_tag (claim_id, tag_id, created_at) SELECT claim_id, ?, ? FROM claim_tag WHERE tag_id = ?", (target_id, now(), source_id))
    db.execute("UPDATE product SET primary_category_tag_id = ?, updated_at = ? WHERE primary_category_tag_id = ?", (target_id, now(), source_id))
    db.execute("DELETE FROM tag WHERE tag_id = ?", (source_id,))


def delete_tag(db, tag_id):
    tag = _require_tag(db, tag_id)
    usage_count = db.execute("SELECT COUNT(DISTINCT claim_id) FROM claim_tag WHERE tag_id = ?", (tag_id,)).fetchone()[0]
    db.execute("DELETE FROM tag WHERE tag_id = ?", (tag_id,))
    return usage_count


def apply_tag_suggestions(db, suggestions):
    if not isinstance(suggestions, list):
        raise ValueError("标签整理建议应为数组")
    db.execute("SAVEPOINT apply_tag_suggestions")
    applied = []
    try:
        for index, suggestion in enumerate(suggestions, 1):
            check_fields(suggestion, {"action", "tag_id", "name", "target_id"}, {"action", "tag_id"})
            action = suggestion["action"]
            tag = _require_tag(db, suggestion["tag_id"])
            if action == "rename":
                rename_tag(db, tag["tag_id"], suggestion.get("name"))
            elif action == "merge":
                merge_tags(db, tag["tag_id"], suggestion.get("target_id"))
            elif action == "delete":
                delete_tag(db, tag["tag_id"])
            else:
                raise ValueError(f"第 {index} 条建议操作无效")
            applied.append({"row": index, "action": action})
    except Exception:
        db.execute("ROLLBACK TO SAVEPOINT apply_tag_suggestions")
        db.execute("RELEASE SAVEPOINT apply_tag_suggestions")
        raise
    db.execute("RELEASE SAVEPOINT apply_tag_suggestions")
    return {"applied": len(applied), "operations": applied}


def list_products(db):
    rows = db.execute("""
        SELECT product.product_id, product.name, product.is_active, product.primary_category_tag_id,
               category.name AS primary_category, COUNT(DISTINCT claim_product.claim_id) AS claim_count
        FROM product
        LEFT JOIN tag AS category ON category.tag_id = product.primary_category_tag_id
        LEFT JOIN claim_product ON claim_product.product_id = product.product_id
        GROUP BY product.product_id ORDER BY product.name COLLATE NOCASE
    """).fetchall()
    return [dict(row) for row in rows]


def create_category(db, catalog, name):
    if not is_text(name):
        raise ValueError("请输入类目名称")
    previous = db.total_changes
    tag_id = _get_or_create_tag(db, "category", name.strip(), catalog)
    if db.total_changes == previous:
        raise ValueError("该类目已经存在")
    return tag_id


def _product_category(db, category_id, category_name, catalog):
    if category_name is not None:
        if category_id or not is_text(category_name):
            raise ValueError("请选择已有类目或输入新类目名称")
        return _get_or_create_tag(db, "category", category_name.strip(), catalog)
    if category_id and _require_tag(db, category_id)["tag_group"] != "category":
        raise ValueError("主类目标签不存在")
    return category_id or None


def create_product(db, name, primary_category=None, *, category_name=None, catalog=None):
    if not is_text(name):
        raise ValueError("商品名称需要是非空文本")
    name = name.strip()
    category_id = _product_category(db, primary_category, category_name, catalog)
    product_id = str(uuid.uuid4())
    timestamp = now()
    db.execute("INSERT INTO product (product_id, name, primary_category_tag_id, created_at, updated_at) VALUES (?, ?, ?, ?, ?)", (product_id, name, category_id, timestamp, timestamp))
    return product_id


def update_product(db, product_id, name, primary_category=None, *, category_name=None, catalog=None):
    if not is_text(product_id) or not is_text(name):
        raise ValueError("商品 ID 和名称均不能为空")
    name = name.strip()
    category_id = _product_category(db, primary_category, category_name, catalog)
    result = db.execute("UPDATE product SET name = ?, primary_category_tag_id = ?, updated_at = ? WHERE product_id = ?",
                        (name, category_id, now(), product_id))
    if not result.rowcount:
        raise ValueError("找不到该商品")


def set_product_active(db, product_id, is_active):
    if type(is_active) is not bool:
        raise ValueError("商品启用状态无效")
    result = db.execute("UPDATE product SET is_active = ?, updated_at = ? WHERE product_id = ?",
                        (int(is_active), now(), product_id))
    if not result.rowcount:
        raise ValueError("找不到该商品")


def delete_product(db, product_id):
    linked = db.execute("SELECT COUNT(*) FROM claim_product WHERE product_id = ?", (product_id,)).fetchone()[0]
    result = db.execute("DELETE FROM product WHERE product_id = ?", (product_id,))
    if not result.rowcount:
        raise ValueError("找不到该商品")
    return linked


def create_manual_claim(db, catalog, text, groups, product_ids, sentence_type=None):
    if not is_text(text):
        raise ValueError("文案原文不能为空")
    if sentence_type is not None and sentence_type not in SENTENCES:
        raise ValueError("句式类型无效")
    validated = _validated_tags(groups)
    item = {
        "text": text,
        "category": "unknown",
        "angles": ["unknown"],
        "carrier": "unknown",
        "sentence_type": sentence_type,
        "evidence_types": ["none"],
        "risk_flags": [],
        "tags": validated,
    }
    result, claim_id, _ = insert_claim(db, catalog, item)
    if result == "duplicates":
        raise ValueError("这条原文已存在，请在原文记录中编辑标签或商品")
    set_claim_products(db, [claim_id], product_ids)
    return claim_id


def edit_claim(db, catalog, claim_id, updated_at, text, status, sentence_type, groups, product_ids):
    if not is_text(text):
        raise ValueError("文案原文不能为空")
    validated = _validated_tags(groups)
    claim = db.execute("SELECT * FROM claim WHERE claim_id = ?", (claim_id,)).fetchone()
    if not claim:
        raise ValueError("找不到该文案")
    if claim["updated_at"] != updated_at:
        raise ValueError("文案已在其他窗口修改，请重新打开后再保存")
    values = prepare_claim({
        **decode(claim),
        "text": text,
        "review_status": status,
        "sentence_type": sentence_type,
        "category": (validated["category"] or ["unknown"])[0],
        "applicable_categories": validated["category"][1:],
        "angles": validated["angle"] or ["unknown"],
        "carrier": (validated["carrier"] or ["unknown"])[0],
        "evidence_types": validated["evidence"] or ["none"],
        "risk_flags": validated["risk"],
    }, catalog)
    encoded = encode(values)
    encoded.update(claim_id=claim_id, updated_at=now())
    try:
        db.execute("""UPDATE claim SET text=:text, text_hash=:text_hash, category=:category,
            angles_json=:angles_json, carrier=:carrier, sentence_type=:sentence_type,
            evidence_types_json=:evidence_types_json, risk_flags_json=:risk_flags_json,
            risk_level=:risk_level, applicable_categories_json=:applicable_categories_json,
            review_status=:review_status, updated_at=:updated_at WHERE claim_id=:claim_id""", encoded)
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
            raise ValueError("修改后的文案原文与库中另一条重复") from exc
        raise
    set_claim_tags(db, catalog, claim_id, validated)
    set_claim_products(db, [claim_id], product_ids)
    return claim_id


def delete_claim(db, claim_id):
    result = db.execute("DELETE FROM claim WHERE claim_id = ?", (claim_id,))
    if not result.rowcount:
        raise ValueError("找不到该文案")
    return result.rowcount


def append_links(db, versions, tag_ids, product_ids):
    if not versions or not (tag_ids or product_ids):
        raise ValueError("请选择文案和要追加的标签或商品")
    db.execute("BEGIN IMMEDIATE")
    for tag_id in tag_ids:
        if not db.execute("SELECT 1 FROM tag WHERE tag_id=?", (tag_id,)).fetchone():
            raise ValueError("标签已变更，请刷新")
    for product_id in product_ids:
        if not db.execute("SELECT 1 FROM product WHERE product_id=? AND is_active=1", (product_id,)).fetchone():
            raise ValueError("商品已停用或删除，请刷新")
    for claim_id, version in versions.items():
        timestamp = now()
        changed = db.execute("UPDATE claim SET updated_at=? WHERE claim_id=? AND updated_at=?", (timestamp, claim_id, version))
        if not changed.rowcount:
            raise ValueError("所选文案已变更，请刷新后重新选择")
        db.executemany("INSERT OR IGNORE INTO claim_tag (claim_id, tag_id, created_at) VALUES (?, ?, ?)",
                       [(claim_id, tag_id, timestamp) for tag_id in tag_ids])
        db.executemany("INSERT OR IGNORE INTO claim_product (claim_id, product_id, created_at) VALUES (?, ?, ?)",
                       [(claim_id, product_id, timestamp) for product_id in product_ids])
    return len(versions)


def set_claim_tags(db, catalog, claim_id, groups):
    if not db.execute("SELECT 1 FROM claim WHERE claim_id = ?", (claim_id,)).fetchone():
        raise ValueError("找不到该文案")
    for group, labels in _validated_tags(groups).items():
        db.execute("DELETE FROM claim_tag WHERE claim_id = ? AND tag_id IN (SELECT tag_id FROM tag WHERE tag_group = ?)", (claim_id, group))
        _add_claim_tags(db, catalog, claim_id, group, labels)


def set_claim_products(db, claim_ids, product_ids):
    if not isinstance(claim_ids, list) or not all(is_text(value) for value in claim_ids):
        raise ValueError("claim_ids 需要文案 ID 数组")
    if not isinstance(product_ids, list) or not all(is_text(value) for value in product_ids):
        raise ValueError("product_ids 需要商品 ID 数组")
    product_ids = list(dict.fromkeys(product_ids))
    existing = {row[0] for row in db.execute("SELECT product_id FROM product WHERE product_id IN (" + ",".join("?" for _ in product_ids) + ")", product_ids)} if product_ids else set()
    if existing != set(product_ids):
        raise ValueError("商品列表包含不存在的商品 ID")
    for claim_id in dict.fromkeys(claim_ids):
        if not db.execute("SELECT 1 FROM claim WHERE claim_id = ?", (claim_id,)).fetchone():
            raise ValueError("文案列表包含不存在的文案 ID")
        db.execute("DELETE FROM claim_product WHERE claim_id = ?", (claim_id,))
        for product_id in product_ids:
            db.execute("INSERT OR IGNORE INTO claim_product (claim_id, product_id, created_at) VALUES (?, ?, ?)", (claim_id, product_id, now()))
    return len(set(claim_ids)) * len(product_ids)


def query_tagged_claims(db, query, catalog=None):
    allowed_groups = {"category", "angle", "carrier", "evidence", "risk"}
    check_fields(query, {"keyword", "tags", "product_ids", "review_status", "limit", "offset", "category", "angles", "carrier", "sentence_type", "min_length", "max_length", "max_risk_level"})
    tags = query.get("tags", {})
    check_fields(tags, allowed_groups)
    tags = {group: list(labels) if isinstance(labels, list) else labels for group, labels in tags.items()}
    if "category" in query:
        category = query["category"]
        if not is_text(category):
            raise ValueError("category 需要文本")
        if catalog is not None:
            category = catalog.categories.get(category, category)
        tags.setdefault("category", []).append(category)
    if "angles" in query:
        if not isinstance(query["angles"], list) or not all(is_text(label) for label in query["angles"]):
            raise ValueError("angles 需要字符串数组")
        tags.setdefault("angle", []).extend(query["angles"])
    if "carrier" in query:
        if not is_text(query["carrier"]):
            raise ValueError("carrier 需要文本")
        tags.setdefault("carrier", []).append(query["carrier"])
    filters = []
    params = []
    for group, labels in tags.items():
        if not isinstance(labels, list) or not all(is_text(label) for label in labels):
            raise ValueError(f"{group} 需要字符串标签数组")
        labels = list(dict.fromkeys(label.strip() for label in labels))
        if labels:
            placeholders = ",".join("?" for _ in labels)
            normalized_labels = [" ".join(label.casefold().split()) for label in labels]
            filters.append(f"EXISTS (SELECT 1 FROM claim_tag ct JOIN tag t ON t.tag_id = ct.tag_id WHERE ct.claim_id = claim.claim_id AND t.tag_group = ? AND t.normalized_name IN ({placeholders}))")
            params.extend([group, *normalized_labels])
    product_ids = query.get("product_ids", [])
    if not isinstance(product_ids, list) or not all(is_text(value) for value in product_ids):
        raise ValueError("product_ids 需要商品 ID 数组")
    product_ids = list(dict.fromkeys(product_ids))
    if product_ids:
        placeholders = ",".join("?" for _ in product_ids)
        filters.append(f"EXISTS (SELECT 1 FROM claim_product cp WHERE cp.claim_id = claim.claim_id AND cp.product_id IN ({placeholders}))")
        params.extend(product_ids)
    if "review_status" in query:
        status = query["review_status"]
        if status not in STATUSES:
            raise ValueError("审核状态无效")
        filters.append("claim.review_status = ?")
        params.append(status)
    if "sentence_type" in query:
        sentence = query["sentence_type"]
        if sentence is None:
            filters.append("claim.sentence_type IS NULL")
        else:
            if sentence not in SENTENCES:
                raise ValueError("sentence_type 标签无效")
            filters.append("claim.sentence_type = ?")
            params.append(sentence)
    for field, operator in (("min_length", ">="), ("max_length", "<=")):
        if field in query:
            value = query[field]
            if type(value) is not int or value < 0:
                raise ValueError(f"{field} 应为非负整数")
            filters.append("length(claim.text) " + operator + " ?")
            params.append(value)
    if query.get("min_length", 0) > query.get("max_length", 2**63 - 1):
        raise ValueError("min_length 不能大于 max_length")
    if "max_risk_level" in query:
        maximum = query["max_risk_level"]
        if maximum not in LEVELS:
            raise ValueError("max_risk_level 无效")
        levels = LEVELS[:LEVELS.index(maximum) + 1]
        filters.append("claim.risk_level IN (" + ",".join("?" for _ in levels) + ")")
        params.extend(levels)
    keyword = query.get("keyword", "")
    if not isinstance(keyword, str):
        raise ValueError("keyword 需要文本")
    if keyword.strip():
        filters.append("instr(claim.text, ?) > 0")
        params.append(keyword.strip())
    limit = query.get("limit", 500)
    if type(limit) is not int or not 1 <= limit <= 2000:
        raise ValueError("limit 应为 1 到 2000 的整数")
    offset = query.get("offset", 0)
    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("offset 应为 SQLite 支持的非负整数")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    total = db.execute("SELECT COUNT(*) FROM claim" + where, params).fetchone()[0]
    rows = db.execute("SELECT claim.* FROM claim" + where + " ORDER BY claim.created_at DESC, claim.rowid DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
    items = [dict(decode(row), tags={}, products=[]) for row in rows]
    by_id = {item["claim_id"]: item for item in items}
    ids = list(by_id)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        placeholders = ",".join("?" for _ in chunk)
        for tag in db.execute(f"""SELECT claim_id, tag_group, name FROM claim_tag JOIN tag USING(tag_id)
                WHERE claim_id IN ({placeholders}) ORDER BY tag_group, name""", chunk):
            by_id[tag["claim_id"]]["tags"].setdefault(tag["tag_group"], []).append(tag["name"])
        for product in db.execute(f"""SELECT claim_id, product_id, name FROM claim_product JOIN product USING(product_id)
                WHERE claim_id IN ({placeholders}) ORDER BY name""", chunk):
            by_id[product["claim_id"]]["products"].append({"product_id": product["product_id"], "name": product["name"]})
    return {"items": items, "total": total}


def search(db, catalog, query, *, sample=False):
    exact = {"category": catalog.categories, "carrier": CARRIERS,
             "sentence_type": SENTENCES, "review_status": STATUSES}
    allowed = set(exact) | {"angles", "keyword", "min_length", "max_length", "max_risk_level"}
    if sample:
        allowed.add("limit")
    check_fields(query, allowed)
    filters, params = [], []
    for field, options in exact.items():
        if field not in query:
            continue
        if field == "sentence_type" and query[field] is None:
            filters.append("sentence_type IS NULL")
        else:
            filters.append(field + " = ?")
            params.append(choice(field, query[field], options))
    angles = None
    if "angles" in query:
        angles = set(choices("angles", query["angles"], ANGLES))
    for field, op in [("min_length", ">="), ("max_length", "<=")]:
        if field in query:
            value = query[field]
            if type(value) is not int or not 0 <= value <= 2**63 - 1:
                raise ValueError(f"{field} 应为非负整数且在 SQLite 整数范围内")
            filters.append("length(text) " + op + " ?")
            params.append(value)
    if query.get("min_length", 0) > query.get("max_length", 2**63 - 1):
        raise ValueError("min_length 不能大于 max_length")
    if "keyword" in query:
        keyword = query["keyword"]
        if not is_text(keyword):
            raise ValueError("keyword 应为非空文本")
        escaped = keyword.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        filters.append("text LIKE ? ESCAPE '!'")
        params.append(f"%{escaped}%")
    if "max_risk_level" in query:
        maximum = choice("max_risk_level", query["max_risk_level"], LEVELS)
        levels = LEVELS[:LEVELS.index(maximum) + 1]
        filters.append("risk_level IN (" + ",".join("?" for _ in levels) + ")")
        params.extend(levels)
    if sample and "review_status" not in query:
        filters.append("review_status != 'rejected'")
    where = " WHERE " + " AND ".join(filters) if filters else ""
    rows = [decode(row) for row in db.execute("SELECT * FROM claim" + where + " ORDER BY rowid DESC", params)]
    if angles is not None:
        rows = [row for row in rows if angles.intersection(row["angles"])]
    return rows


def pending_count(db):
    return db.execute("SELECT COUNT(*) FROM claim WHERE review_status = 'pending'").fetchone()[0]


def stats(db):
    result = {"total": db.execute("SELECT COUNT(*) FROM claim").fetchone()[0],
              "pending": pending_count(db), **{f"by_{group}": Counter() for group in TAG_GROUPS}}
    for tag in list_tags(db):
        if tag["usage_count"]:
            result[f"by_{tag['tag_group']}"][tag["name"]] = tag["usage_count"]
    result["by_product"] = {product["name"]: product["claim_count"] for product in list_products(db)}
    return result
