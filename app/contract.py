"""Agent、审核页和数据库共用的字段与校验规则。"""

import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path


def _project_root():
    configured = os.environ.get("MARKET_LIBRARY_HOME")
    if configured:
        return Path(configured).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


ROOT = _project_root()
CONFIG = ROOT / "config"
EXPORTS = ROOT / "exports"
DATABASE = ROOT / "library.db"
PRODUCT_VERSION = "1.8.1"
LEGACY_SCHEMA_VERSION = "1.2"
DATABASE_SCHEMA_VERSION = 2
SCHEMA_VERSION = str(DATABASE_SCHEMA_VERSION)

DEFAULT_TAXONOMY = {
    "version": "1",
    "categories": {
        "unknown": "待确认",
        "skin_care": "护肤",
        "hair_care": "头发护理",
        "oral_care": "口腔护理",
        "household_cleaning": "家居清洁",
        "food_beverage": "食品饮料",
        "clothing": "服饰",
        "home": "家居用品",
        "digital": "数码产品",
    },
}

ANGLES = ["功效", "保障", "价格", "痛点", "场景", "人群", "成分技术", "对比竞品", "信任背书", "紧迫感", "unknown"]
CARRIERS = ["主图大字", "角标", "详情页标题", "图文封面", "直播话术", "其他", "unknown"]
SENTENCES = ["数字型", "否定型", "疑问型", "命令型", "结果承诺型", "其他", "unknown"]
EVIDENCE = ["none", "data", "comparison", "report", "certification", "user_feedback", "other", "unknown"]
STATUSES = ["pending", "approved", "rejected"]
LEVELS = ["none", "low", "medium", "high"]
RISK_LEVELS = {
    "absolute_claim": "high",
    "efficacy_overclaim": "high",
    "guarantee_claim": "high",
    "medical_claim": "high",
    "data_without_evidence": "medium",
    "certification_claim": "medium",
    "price_urgency": "low",
}
DEFAULT_TERMS = {
    "absolute_claim": ["绝对", "唯一", "第一", "最佳", "最好", "顶级", "最强", "全网最低", "史上最"],
    "efficacy_overclaim": ["永久有效", "永久去除", "立刻见效", "立即见效", "瞬间见效", "一用就好", "零副作用"],
    "guarantee_claim": ["保证", "包治", "包赔", "无效退款", "无效全退", "假一赔十", "100%有效"],
    "medical_claim": ["治疗", "治愈", "根治", "疗效", "消炎", "药用", "医治"],
    "data_without_evidence": [],
    "certification_claim": ["认证", "国家专利", "权威检测", "权威背书"],
    "price_urgency": ["限时", "仅限今日", "最后一天", "限量抢", "秒杀", "倒计时", "即将涨价"],
}

IMPORT_FIELDS = {"text", "category", "angles", "carrier", "sentence_type", "evidence_types", "risk_flags"}
REVIEW_FIELDS = IMPORT_FIELDS | {"applicable_categories", "review_status"}
ARRAY_FIELDS = ("angles", "evidence_types", "risk_flags", "applicable_categories")


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"JSON 字段重复 {key}")
        obj[key] = value
    return obj


def parse_json(text: str):
    try:
        return json.loads(text, object_pairs_hook=unique_object)
    except json.JSONDecodeError as exc:
        raise ValueError(f"第 {exc.lineno} 行第 {exc.colno} 列的 JSON 格式有误，{exc.msg}") from exc


def read_json(path: Path):
    try:
        return parse_json(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"{path.name} 格式错误，{exc}") from exc


def check_fields(obj, allowed, required=()):
    if not isinstance(obj, dict):
        raise ValueError("需要 JSON 对象")
    extra = obj.keys() - allowed
    missing = set(required) - obj.keys()
    if extra:
        raise ValueError("不允许的字段 " + ", ".join(sorted(extra)))
    if missing:
        raise ValueError("缺少字段 " + ", ".join(sorted(missing)))


def is_text(value):
    return isinstance(value, str) and value.strip() and "\x00" not in value and is_utf8(value)


def is_utf8(value):
    try:
        value.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


@dataclass(frozen=True)
class Catalog:
    version: str
    categories: dict[str, str]
    terms: dict[str, list[str]]


def load_catalog() -> Catalog:
    taxonomy = read_json(CONFIG / "taxonomy.json")
    check_fields(taxonomy, {"version", "categories"}, {"version", "categories"})
    categories = taxonomy["categories"]
    if not is_text(taxonomy["version"]) or not isinstance(categories, dict) or "unknown" not in categories:
        raise ValueError("taxonomy.json 需包含字符串 version 和含 unknown 的 categories 对象")
    for key, label in categories.items():
        if not is_text(key) or key != key.strip() or not is_text(label):
            raise ValueError("品类 ID 和名称应为非空文本，ID 两端不可留空格")
    terms = read_json(CONFIG / "compliance_terms.json")
    check_fields(terms, RISK_LEVELS, RISK_LEVELS)
    for flag, words in terms.items():
        if not isinstance(words, list) or not all(is_text(word) for word in words):
            raise ValueError(f"{flag} 词表应为非空字符串组成的数组")
    return Catalog(taxonomy["version"], categories, terms)


# 仅折叠宽度，避免把 ①、²、™ 等有语义的符号也替换掉。
WIDTH_MAP = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
WIDTH_MAP.update(str.maketrans("　￥￡￠", " ¥£¢"))
TRAILING = " !?,.:;~、。…·～｡★☆✨"


def normalize(text):
    if not is_text(text):
        raise ValueError("text 应为非空文本")
    result = " ".join(text.translate(WIDTH_MAP).split()).rstrip(TRAILING)
    if not result:
        raise ValueError("去除装饰标点后文案为空")
    return result


def choice(field, value, options):
    if not isinstance(value, str) or value not in options:
        raise ValueError(f"{field} 标签无效 {value!r}")
    return value


def choices(field, values, options, *, allow_empty=False):
    if not isinstance(values, list) or (not allow_empty and not values):
        raise ValueError(f"{field} 需要" + ("数组" if allow_empty else "非空数组"))
    selected = list(dict.fromkeys(choice(field, value, options) for value in values))
    if field in ("angles", "evidence_types") and len(selected) > 1 and {"none", "unknown"}.intersection(selected):
        raise ValueError(f"{field} 中的 none 或 unknown 只能单独使用")
    return selected


def tag_label(field, value):
    if not is_text(value):
        raise ValueError(f"{field} 需要非空文本标签")
    return value.strip()


def tag_labels(field, values):
    if not isinstance(values, list):
        raise ValueError(f"{field} 需要字符串标签数组")
    return list(dict.fromkeys(tag_label(field, value) for value in values))


def prepare_claim(item: dict, catalog: Catalog) -> dict:
    text = normalize(item["text"])
    sentence = item["sentence_type"]
    if sentence is not None:
        choice("sentence_type", sentence, SENTENCES)
    flags = set(tag_labels("risk_flags", item["risk_flags"]))
    for flag, words in catalog.terms.items():
        if any(word in text for word in words):
            flags.add(flag)
    level = max((RISK_LEVELS[flag] for flag in flags if flag in RISK_LEVELS), key=LEVELS.index, default="none")
    applicable = tag_labels("applicable_categories", item.get("applicable_categories", []))
    if "unknown" in applicable:
        raise ValueError("可迁移品类需要人工确认，未确定时请留空")
    return {
        "text": text,
        "text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "category": tag_label("category", item["category"]),
        "angles": tag_labels("angles", item["angles"]),
        "carrier": tag_label("carrier", item["carrier"]),
        "sentence_type": sentence,
        "evidence_types": tag_labels("evidence_types", item["evidence_types"]),
        "risk_flags": sorted(flags),
        "risk_level": level,
        "applicable_categories": applicable,
        "review_status": choice("review_status", item.get("review_status", "pending"), STATUSES),
    }
