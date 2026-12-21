#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""binlookup.py - 多源银行卡 BIN/IIN 查询与反查 CLI（只接受 6-11 位前缀）

整合来源（对应推文中的 7 个工具 + 1 个免密钥补充源）：
  1. binlist.net           免密钥，6-8 位
  2. binlist.io 开放数据    本地 SQLite，6 位卡段，支持反查
  3. FraudLabs Pro         网页表单带人机校验，仅提供入口
  4. NeutrinoAPI           需密钥（NEUTRINO_USER_ID + NEUTRINO_API_KEY）
  5. API Ninjas            需密钥（API_NINJAS_KEY）
  6. APIVerve              需密钥（APIVERVE_KEY）
  7. Adyen BinLookup       需密钥（ADYEN_API_KEY + ADYEN_MERCHANT_ACCOUNT）
  +  HandyAPI              免密钥补充交叉验证源（6-10 位）

安全约束：本脚本只处理 6-11 位 BIN/IIN 前缀，拒绝任何更长的数字串，
不接收、不回显、不存储完整卡号、有效期或 CVV。
"""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# 基础配置
# ---------------------------------------------------------------------------

HOME = Path(os.environ.get("BINLOOKUP_HOME") or (Path.home() / ".binlookup"))
DB_PATH = HOME / "binlookup.db"

DATASET_URL = "https://raw.githubusercontent.com/venelinkochev/bin-list-data/master/bin-list-data.csv"
DATASET_LICENSE = "CC-BY-4.0 · binlist.io open dataset (github.com/venelinkochev/bin-list-data)"

DEFAULT_TTL = 30 * 24 * 3600
BINLIST_HOURLY_LIMIT = int(os.environ.get("BINLIST_HOURLY_LIMIT", "5") or 5)
HTTP_TIMEOUT = 15

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# ---------------------------------------------------------------------------
# 展示用字典
# ---------------------------------------------------------------------------

SCHEME_MAP = {
    "visa": "visa",
    "mastercard": "mastercard",
    "master card": "mastercard",
    "amex": "amex",
    "american express": "amex",
    "discover": "discover",
    "jcb": "jcb",
    "unionpay": "unionpay",
    "china union pay": "unionpay",
    "china unionpay": "unionpay",
    "union pay": "unionpay",
    "diners": "diners",
    "diners club": "diners",
    "diners club international": "diners",
    "maestro": "maestro",
    "rupay": "rupay",
    "elo": "elo",
    "mir": "mir",
    "vpay": "vpay",
    "v pay": "vpay",
    "cirrus": "cirrus",
    "private label": "private_label",
    "ebt": "ebt",
    "uatp": "uatp",
    "local brand": "local",
    "local": "local",
}

SCHEME_LABELS = {
    "visa": "Visa",
    "mastercard": "Mastercard",
    "amex": "American Express",
    "discover": "Discover",
    "jcb": "JCB",
    "unionpay": "UnionPay 银联",
    "diners": "Diners Club",
    "maestro": "Maestro",
    "rupay": "RuPay",
    "elo": "Elo",
    "mir": "Mir",
    "vpay": "VPay",
    "cirrus": "Cirrus",
    "private_label": "Private Label",
    "ebt": "EBT",
    "uatp": "UATP",
    "local": "Local Brand",
}

TYPE_MAP = {
    "debit": "debit",
    "credit": "credit",
    "charge": "charge",
    "charge card": "charge",
    "prepaid": "prepaid",
    "prepaid card": "prepaid",
    "atm": "atm",
}

TYPE_LABELS = {
    "debit": "借记卡 Debit",
    "credit": "信用卡 Credit",
    "charge": "签账卡 Charge",
    "prepaid": "预付卡 Prepaid",
    "atm": "ATM 卡",
}

REGION_DISPLAY = {"HK": "中国香港", "TW": "中国台湾", "MO": "中国澳门"}

BUILTIN_COUNTRIES = {
    "UNITED STATES": "US", "UNITED STATES OF AMERICA": "US", "USA": "US",
    "UNITED KINGDOM": "GB", "GREAT BRITAIN": "GB", "ENGLAND": "GB",
    "CHINA": "CN", "CHINA MAINLAND": "CN",
    "HONG KONG": "HK", "HONG KONG SAR": "HK",
    "TAIWAN": "TW", "TAIWAN, PROVINCE OF CHINA": "TW",
    "MACAO": "MO", "MACAU": "MO",
    "JAPAN": "JP", "SOUTH KOREA": "KR", "KOREA, REPUBLIC OF": "KR", "KOREA": "KR",
    "SINGAPORE": "SG", "GERMANY": "DE", "FRANCE": "FR", "CANADA": "CA",
    "AUSTRALIA": "AU", "NETHERLANDS": "NL", "SWITZERLAND": "CH", "SPAIN": "ES",
    "ITALY": "IT", "DENMARK": "DK", "SWEDEN": "SE", "NORWAY": "NO",
    "FINLAND": "FI", "IRELAND": "IE", "BELGIUM": "BE", "AUSTRIA": "AT",
    "PORTUGAL": "PT", "POLAND": "PL", "RUSSIA": "RU", "RUSSIAN FEDERATION": "RU",
    "INDIA": "IN", "BRAZIL": "BR", "MEXICO": "MX", "INDONESIA": "ID",
    "MALAYSIA": "MY", "THAILAND": "TH", "VIETNAM": "VN", "VIET NAM": "VN",
    "PHILIPPINES": "PH", "TURKEY": "TR", "TURKIYE": "TR",
    "UNITED ARAB EMIRATES": "AE", "SAUDI ARABIA": "SA", "ISRAEL": "IL",
    "SOUTH AFRICA": "ZA", "NEW ZEALAND": "NZ", "ARGENTINA": "AR",
    "CHILE": "CL", "COLOMBIA": "CO", "CZECH REPUBLIC": "CZ", "CZECHIA": "CZ",
    "HUNGARY": "HU", "ROMANIA": "RO", "GREECE": "GR", "UKRAINE": "UA",
    "LUXEMBOURG": "LU", "LIECHTENSTEIN": "LI", "MALTA": "MT", "CYPRUS": "CY",
    "ESTONIA": "EE", "LATVIA": "LV", "LITHUANIA": "LT", "SLOVAKIA": "SK",
    "SLOVENIA": "SI", "CROATIA": "HR", "BULGARIA": "BG",
}

SOURCE_META = {
    "binlist": {
        "label": "binlist.net", "kind": "免密钥",
        "desc": "老牌免费 BIN 查询，6-8 位，5 次/小时", "url": "https://binlist.net",
    },
    "local": {
        "label": "binlist.io 开放库", "kind": "本地数据",
        "desc": "binlist.io 公开数据集，6 位卡段，支持反查", "url": "https://www.binlist.io",
    },
    "fraudlabspro": {
        "label": "FraudLabs Pro", "kind": "网页人工",
        "desc": "8 位 BIN 交叉验证，网页带人机校验",
        "url": "https://www.fraudlabspro.com/credit-card-bin-or-iin-lookup",
    },
    "handyapi": {
        "label": "HandyAPI", "kind": "免密钥",
        "desc": "补充交叉验证源，支持 6-10 位", "url": "https://data.handyapi.com",
    },
    "neutrino": {
        "label": "NeutrinoAPI", "kind": "需密钥",
        "desc": "约 250 万条 BIN，6/8/10 位", "url": "https://www.neutrinoapi.com/api/bin-lookup/",
    },
    "api_ninjas": {
        "label": "API Ninjas", "kind": "需密钥",
        "desc": "BIN API v2，含卡属性标签", "url": "https://api-ninjas.com/api/bin",
    },
    "apiverve": {
        "label": "APIVerve", "kind": "需密钥",
        "desc": "BIN Lookup API，免费额度", "url": "https://apiverve.com/marketplace/binlookup",
    },
    "adyen": {
        "label": "Adyen BinLookup", "kind": "需密钥",
        "desc": "查询卡段 3DS1/3DS2 支持情况",
        "url": "https://docs.adyen.com/api-explorer/BinLookup/50/post/get3dsAvailability",
    },
}

DISPLAY_ORDER = ["binlist", "local", "fraudlabspro", "handyapi", "neutrino",
                 "api_ninjas", "apiverve", "adyen"]
DEFAULT_SOURCES = ["binlist", "local", "fraudlabspro", "handyapi", "neutrino",
                   "api_ninjas", "apiverve", "adyen"]
VALID_SOURCES = ["binlist", "local", "fraudlabspro", "handyapi", "neutrino",
                 "api_ninjas", "apiverve", "adyen"]

SOURCE_ALIASES = {
    "binlist.net": "binlist", "binlist": "binlist",
    "binlist.io": "local", "local": "local", "open-data": "local", "opendata": "local",
    "fraudlabspro": "fraudlabspro", "flp": "fraudlabspro", "fraudlabs": "fraudlabspro",
    "handyapi": "handyapi", "handy": "handyapi",
    "neutrino": "neutrino", "neutrinoapi": "neutrino",
    "api_ninjas": "api_ninjas", "api-ninjas": "api_ninjas", "ninjas": "api_ninjas",
    "apiverve": "apiverve", "verve": "apiverve",
    "adyen": "adyen", "adyen-binlookup": "adyen",
}

STATUS_TAG = {
    "ok": "[OK]",
    "not_found": "[无记录]",
    "error": "[失败]",
    "skipped": "[跳过]",
    "rate_limited": "[限流]",
}

FIELD_CN = {"scheme": "卡组织", "type": "卡类型", "country": "国家",
            "issuer": "发卡行", "prepaid": "预付卡", "commercial": "商业卡"}

# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def die(msg: str, code: int = 2):
    print(f"错误：{msg}", file=sys.stderr)
    sys.exit(code)


def clean(v):
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        return s or None
    return v


def disp_width(s: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def pad(s: str, width: int) -> str:
    s = str(s)
    return s + " " * max(0, width - disp_width(s))


def canon_scheme(s):
    if not s:
        return None
    k = re.sub(r"[^a-z ]", " ", str(s).lower())
    k = re.sub(r"\s+", " ", k).strip()
    if not k:
        return None
    if k in SCHEME_MAP:
        return SCHEME_MAP[k]
    for key, val in SCHEME_MAP.items():
        if key in k:
            return val
    return k


def canon_type(s):
    if not s:
        return None
    k = str(s).lower().strip()
    if k in TYPE_MAP:
        return TYPE_MAP[k]
    if "debit" in k:
        return "debit"
    if "credit" in k:
        return "credit"
    if "charge" in k:
        return "charge"
    if "prepaid" in k:
        return "prepaid"
    return k


def validate_bin(raw: str) -> str:
    """只接受 6-11 位数字前缀；任何更长的数字串一律拒绝，且错误信息不回显输入。"""
    s = str(raw or "").strip().replace(" ", "").replace("-", "").replace("_", "")
    if not s:
        raise ValueError("未提供 BIN")
    if not s.isdigit():
        raise ValueError("BIN 只能包含数字（可带空格或连字符），且不要包含有效期、CVV 等其他信息")
    if len(s) < 6:
        raise ValueError("BIN/IIN 至少需要 6 位数字")
    if len(s) > 11:
        raise ValueError(
            f"输入长度为 {len(s)} 位，超出 BIN/IIN 前缀范围（6-11 位）。"
            "出于安全考虑，本工具拒绝处理完整卡号；请只提供卡号前 6-8 位。"
        )
    return s


# ---------------------------------------------------------------------------
# 国家名 -> ISO2
# ---------------------------------------------------------------------------

_COUNTRY_CACHE = None


def country_lookup_map():
    global _COUNTRY_CACHE
    if _COUNTRY_CACHE is not None:
        return _COUNTRY_CACHE
    m = dict(BUILTIN_COUNTRIES)
    try:
        conn = connect()
        for r in conn.execute(
                "SELECT DISTINCT UPPER(country) AS c, iso2 FROM open_bins "
                "WHERE iso2 IS NOT NULL AND iso2 <> ''"):
            if r["c"]:
                m.setdefault(r["c"], r["iso2"].upper())
        conn.close()
    except Exception:
        pass
    _COUNTRY_CACHE = m
    return m


def name_to_iso2(name):
    if not name:
        return None
    return country_lookup_map().get(str(name).strip().upper())


def country_display(name, code):
    if code and code.upper() in REGION_DISPLAY:
        return REGION_DISPLAY[code.upper()]
    if name:
        s = str(name).strip()
        if s.isupper() and len(s) > 3:
            return s.title()
        return s
    return code or "未知"


# ---------------------------------------------------------------------------
# 发卡行名称比较
# ---------------------------------------------------------------------------

ISSUER_STOP = {
    "BANK", "BANKING", "THE", "OF", "AND", "LTD", "LIMITED", "INC", "CORP",
    "CORPORATION", "GROUP", "SA", "AB", "AS", "AG", "BV", "NV", "PLC", "LLC",
    "CO", "COMPANY", "HOLDINGS", "FINANCIAL", "SERVICES", "INTERNATIONAL",
    "NA", "N", "A", "S", "CARD", "CARDS",
}


def norm_issuer(s):
    s = str(s or "").upper()
    s = re.sub(r"[^A-Z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def issuer_key(s):
    toks = [t for t in norm_issuer(s).split() if t not in ISSUER_STOP]
    return " ".join(toks) if toks else norm_issuer(s)


def issuer_similar(a, b):
    ka, kb = issuer_key(a), issuer_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if len(ka) >= 4 and len(kb) >= 4 and (ka in kb or kb in ka):
        return True
    ta, tb = set(ka.split()), set(kb.split())
    if not ta or not tb:
        return False
    return len(ta & tb) / len(ta | tb) >= 0.6


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


def short_err(e):
    msg = str(e)
    if isinstance(e, urllib.error.URLError):
        msg = str(e.reason)
    low = msg.lower()
    if "timed out" in low or "timeout" in low:
        return "请求超时"
    if "getaddrinfo" in low or "name or service" in low or "nodename" in low:
        return "域名解析失败（网络不可用？）"
    if "refused" in low:
        return "连接被拒绝"
    if "reset" in low or "aborted" in low or "closed" in low:
        return "连接被重置"
    return msg[:120]


def http_request(method, url, headers=None, body=None, timeout=HTTP_TIMEOUT):
    """返回 (status_code, text, headers)。网络层异常抛出 RuntimeError。"""
    h = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            return resp.status, raw.decode("utf-8", "replace"), dict(resp.headers)
    except urllib.error.HTTPError as e:
        try:
            text = e.read().decode("utf-8", "replace")
        except Exception:
            text = ""
        return e.code, text, dict(e.headers or {})
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(short_err(e)) from e


def parse_json(text):
    try:
        return json.loads(text)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# SQLite：开放数据集 / 缓存 / 配额
# ---------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS open_bins (
  bin TEXT PRIMARY KEY,
  brand TEXT, type TEXT, category TEXT, issuer TEXT,
  phone TEXT, url TEXT, iso2 TEXT, iso3 TEXT, country TEXT
);
CREATE INDEX IF NOT EXISTS idx_open_bins_iso2 ON open_bins(iso2);
CREATE INDEX IF NOT EXISTS idx_open_bins_brand ON open_bins(brand);
CREATE INDEX IF NOT EXISTS idx_open_bins_issuer ON open_bins(issuer);
CREATE TABLE IF NOT EXISTS cache (
  source TEXT NOT NULL, bin TEXT NOT NULL, fetched_at REAL NOT NULL,
  payload TEXT NOT NULL, PRIMARY KEY (source, bin)
);
CREATE TABLE IF NOT EXISTS quota_log (source TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS source_state (
  source TEXT PRIMARY KEY, blocked_until REAL DEFAULT 0, note TEXT
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def connect():
    HOME.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=20)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def meta_get(conn, key, default=None):
    try:
        row = conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default
    except Exception:
        return default


def meta_set(conn, key, value):
    conn.execute("INSERT INTO meta(k, v) VALUES (?, ?) "
                 "ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, str(value)))


def dataset_count(conn):
    try:
        return conn.execute("SELECT COUNT(*) AS n FROM open_bins").fetchone()["n"]
    except Exception:
        return 0


def cache_get(conn, source, bin_, ttl):
    row = conn.execute("SELECT fetched_at, payload FROM cache WHERE source=? AND bin=?",
                       (source, bin_)).fetchone()
    if not row:
        return None
    if time.time() - row["fetched_at"] > ttl:
        return None
    try:
        return json.loads(row["payload"])
    except Exception:
        return None


def cache_put(conn, source, bin_, payload):
    conn.execute(
        "INSERT INTO cache(source, bin, fetched_at, payload) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(source, bin) DO UPDATE SET fetched_at=excluded.fetched_at, payload=excluded.payload",
        (source, bin_, time.time(), json.dumps(payload, ensure_ascii=False)))


def quota_used(conn, source, window=3600):
    cutoff = time.time() - window
    conn.execute("DELETE FROM quota_log WHERE ts < ?", (cutoff - 86400,))
    return conn.execute("SELECT COUNT(*) AS n FROM quota_log WHERE source=? AND ts>=?",
                        (source, cutoff)).fetchone()["n"]


def quota_add(conn, source):
    conn.execute("INSERT INTO quota_log(source, ts) VALUES (?, ?)", (source, time.time()))
    conn.commit()


def get_blocked(conn, source):
    row = conn.execute("SELECT blocked_until FROM source_state WHERE source=?",
                       (source,)).fetchone()
    return float(row["blocked_until"] or 0) if row else 0.0


def set_block(conn, source, seconds, note=""):
    conn.execute(
        "INSERT INTO source_state(source, blocked_until, note) VALUES (?, ?, ?) "
        "ON CONFLICT(source) DO UPDATE SET blocked_until=excluded.blocked_until, note=excluded.note",
        (source, time.time() + seconds, note))
    conn.commit()


# ---------------------------------------------------------------------------
# 数据源适配器
# ---------------------------------------------------------------------------


def ok_result(data, raw=None):
    return {"status": "ok", "data": data, "raw": raw, "reason": None}


def not_found_result(reason="未收录该卡段"):
    return {"status": "not_found", "data": None, "raw": None, "reason": reason}


def error_result(reason):
    return {"status": "error", "data": None, "raw": None, "reason": reason}


def rate_limited_result(reason):
    return {"status": "rate_limited", "data": None, "raw": None, "reason": reason}


def skipped_result(reason):
    return {"status": "skipped", "data": None, "raw": None, "reason": reason}


class Adapter:
    name = ""
    label = ""
    kind = ""
    priority = 50  # 数字越小，共识冲突时越优先

    def cache_key(self, bin_):
        return bin_

    def missing_config(self):
        return None

    def query(self, bin_):  # pragma: no cover - 子类实现
        raise NotImplementedError


class BinlistAdapter(Adapter):
    name = "binlist"
    label = "binlist.net"
    priority = 10

    def cache_key(self, bin_):
        return bin_[:8]

    def query(self, bin_):
        prefix = bin_[:8]
        try:
            st, text, _ = http_request(
                "GET", f"https://lookup.binlist.net/{prefix}",
                headers={"Accept-Version": "3", "Accept": "application/json"})
        except RuntimeError as e:
            return error_result(str(e))
        if st == 404:
            return not_found_result("binlist.net 未收录该卡段")
        if st == 429:
            return rate_limited_result("binlist.net 触发限流（免费 5 次/小时）")
        if st == 400:
            return not_found_result("binlist.net 拒绝请求：BIN 无效或长度不支持（仅支持 6-8 位）")
        if st != 200:
            return error_result(f"binlist.net 返回 HTTP {st}")
        raw = parse_json(text)
        if not isinstance(raw, dict) or not raw.get("scheme"):
            return not_found_result("binlist.net 未返回有效数据")
        country = raw.get("country") or {}
        bank = raw.get("bank") or {}
        prepaid = raw.get("prepaid")
        data = {
            "scheme": canon_scheme(raw.get("scheme")),
            "brand": clean(raw.get("brand")),
            "type": canon_type(raw.get("type")),
            "category": None,
            "prepaid": prepaid if isinstance(prepaid, bool) else None,
            "reloadable": None,
            "commercial": None,
            "issuer": clean(bank.get("name")),
            "country": clean(country.get("name")),
            "country_code": (clean(country.get("alpha2")) or "").upper() or None,
            "currency": clean(country.get("currency")),
            "phone": clean(bank.get("phone")),
            "website": clean(bank.get("url")),
            "extra": {"number": raw.get("number") or {}, "city": clean(bank.get("city"))},
        }
        return ok_result(data, raw)


class HandyAdapter(Adapter):
    name = "handyapi"
    label = "HandyAPI"
    priority = 30

    def query(self, bin_):
        try:
            st, text, _ = http_request("GET", f"https://data.handyapi.com/bin/{bin_}")
        except RuntimeError as e:
            return error_result(str(e))
        if st == 429:
            return rate_limited_result("HandyAPI 触发限流")
        if st != 200:
            return error_result(f"HandyAPI 返回 HTTP {st}")
        raw = parse_json(text)
        if not isinstance(raw, dict):
            return error_result("HandyAPI 返回内容无法解析")
        if str(raw.get("Status", "")).upper() != "SUCCESS":
            return not_found_result("HandyAPI 未收录该卡段")
        c = raw.get("Country") or {}
        data = {
            "scheme": canon_scheme(raw.get("Scheme")),
            "brand": None,
            "type": canon_type(raw.get("Type")),
            "category": clean(raw.get("CardTier")),
            "prepaid": None,
            "reloadable": None,
            "commercial": None,
            "issuer": clean(raw.get("Issuer")),
            "country": clean(c.get("Name")),
            "country_code": (clean(c.get("A2")) or "").upper() or None,
            "currency": None,
            "phone": None,
            "website": None,
            "extra": {"luhn": raw.get("Luhn"), "iso3": c.get("A3"), "numeric": c.get("N3")},
        }
        return ok_result(data, raw)


class LocalAdapter(Adapter):
    name = "local"
    label = "binlist.io 开放库"
    priority = 70

    def query(self, bin_):
        try:
            conn = connect()
            total = dataset_count(conn)
            if total <= 0:
                conn.close()
                return skipped_result("本地开放数据未同步（先运行 sync）")
            row = conn.execute("SELECT * FROM open_bins WHERE bin=?", (bin_,)).fetchone()
            matched = bin_
            if row is None:
                for length in range(len(bin_) - 1, 5, -1):
                    r2 = conn.execute("SELECT * FROM open_bins WHERE bin=?",
                                      (bin_[:length],)).fetchone()
                    if r2:
                        row, matched = r2, bin_[:length]
                        break
            conn.close()
        except Exception as e:  # noqa: BLE001
            return error_result(f"读取本地库失败：{e}")
        if row is None:
            return not_found_result("开放数据集未收录该卡段（数据集以 6 位卡段为主）")
        cat = clean(row["category"])
        cat_u = (cat or "").upper()
        prepaid = True if "PREPAID" in cat_u else None
        commercial = True if any(k in cat_u for k in
                                 ("BUSINESS", "CORPORATE", "COMMERCIAL", "PURCHASING", "FLEET")) else None
        brand_raw = clean(row["brand"])
        data = {
            "scheme": canon_scheme(brand_raw),
            "brand": brand_raw.title() if brand_raw else None,
            "type": canon_type(row["type"]),
            "category": cat.title() if cat else None,
            "prepaid": prepaid,
            "reloadable": None,
            "commercial": commercial,
            "issuer": clean(row["issuer"]),
            "country": (clean(row["country"]) or "").title() or None,
            "country_code": (clean(row["iso2"]) or "").upper() or None,
            "currency": None,
            "phone": clean(row["phone"]),
            "website": clean(row["url"]),
            "extra": {
                "dataset_bin": row["bin"],
                "matched_prefix": matched if matched != bin_ else None,
                "iso3": clean(row["iso3"]),
            },
        }
        return ok_result(data, dict(row))


class NeutrinoAdapter(Adapter):
    name = "neutrino"
    label = "NeutrinoAPI"
    priority = 15

    def missing_config(self):
        if not (os.environ.get("NEUTRINO_USER_ID") and os.environ.get("NEUTRINO_API_KEY")):
            return "未配置密钥（需 NEUTRINO_USER_ID + NEUTRINO_API_KEY）"
        return None

    def query(self, bin_):
        body = urllib.parse.urlencode({"bin-number": bin_, "customer-ip": ""}).encode()
        try:
            st, text, _ = http_request(
                "POST", "https://neutrinoapi.net/bin-lookup",
                headers={
                    "User-ID": os.environ["NEUTRINO_USER_ID"],
                    "API-Key": os.environ["NEUTRINO_API_KEY"],
                    "Content-Type": "application/x-www-form-urlencoded",
                }, body=body)
        except RuntimeError as e:
            return error_result(str(e))
        raw = parse_json(text)
        if st != 200:
            msg = raw.get("api-error") if isinstance(raw, dict) else None
            if msg is not None and str(msg).strip().isdigit():
                msg = None
            return error_result(f"NeutrinoAPI 返回 HTTP {st}" + (f"：{msg}" if msg else ""))
        if not isinstance(raw, dict) or not raw.get("valid"):
            return not_found_result("NeutrinoAPI 未收录该卡段")
        data = {
            "scheme": canon_scheme(raw.get("card-brand")),
            "brand": clean(raw.get("card-brand")),
            "type": canon_type(raw.get("card-type")),
            "category": clean(raw.get("card-category")),
            "prepaid": raw.get("is-prepaid") if isinstance(raw.get("is-prepaid"), bool) else None,
            "reloadable": raw.get("is-reloadable") if isinstance(raw.get("is-reloadable"), bool) else None,
            "commercial": raw.get("is-commercial") if isinstance(raw.get("is-commercial"), bool) else None,
            "issuer": clean(raw.get("issuer")),
            "country": clean(raw.get("country")),
            "country_code": (clean(raw.get("country-code")) or "").upper() or None,
            "currency": clean(raw.get("currency-code")),
            "phone": clean(raw.get("issuer-phone")),
            "website": clean(raw.get("issuer-website")),
            "extra": {"country_code3": raw.get("country-code3")},
        }
        return ok_result(data, raw)


class ApiNinjasAdapter(Adapter):
    name = "api_ninjas"
    label = "API Ninjas"
    priority = 40

    def missing_config(self):
        if not os.environ.get("API_NINJAS_KEY"):
            return "未配置密钥（需 API_NINJAS_KEY）"
        return None

    def query(self, bin_):
        try:
            st, text, _ = http_request(
                "GET", f"https://api.api-ninjas.com/v2/bin?bin={bin_}",
                headers={"X-Api-Key": os.environ["API_NINJAS_KEY"]})
        except RuntimeError as e:
            return error_result(str(e))
        raw = parse_json(text)
        if st != 200:
            msg = None
            if isinstance(raw, dict):
                msg = raw.get("message") or raw.get("error")
            return error_result(f"API Ninjas 返回 HTTP {st}" + (f"：{msg}" if msg else ""))
        item = None
        if isinstance(raw, list) and raw:
            item = raw[0]
        elif isinstance(raw, dict) and raw.get("bin"):
            item = raw
        if not isinstance(item, dict):
            return not_found_result("API Ninjas 未收录该卡段")
        cats = item.get("categories") or []
        if isinstance(cats, str):
            cats = [cats]
        cats_l = [str(c).lower() for c in cats]
        data = {
            "scheme": canon_scheme(item.get("brand")),
            "brand": clean(item.get("brand")),
            "type": canon_type(item.get("type")),
            "category": ", ".join(str(c) for c in cats) if cats else None,
            "prepaid": True if "prepaid" in cats_l else None,
            "reloadable": None,
            "commercial": True if any(k in cats_l for k in
                                      ("business", "corporate", "government", "purchasing", "fleet")) else None,
            "issuer": clean(item.get("issuer")),
            "country": clean(item.get("country")),
            "country_code": (clean(item.get("country_iso2")) or "").upper() or None,
            "currency": None,
            "phone": None,
            "website": None,
            "extra": {"is_eu": item.get("is_eu"), "is_eea": item.get("is_eea"),
                      "is_sepa": item.get("is_sepa"), "is_valid": item.get("is_valid")},
        }
        return ok_result(data, raw)


class ApiVerveAdapter(Adapter):
    name = "apiverve"
    label = "APIVerve"
    priority = 45

    def missing_config(self):
        if not os.environ.get("APIVERVE_KEY"):
            return "未配置密钥（需 APIVERVE_KEY）"
        return None

    def query(self, bin_):
        try:
            st, text, _ = http_request(
                "GET", f"https://api.apiverve.com/v1/binlookup?bin={bin_}",
                headers={"x-api-key": os.environ["APIVERVE_KEY"]})
        except RuntimeError as e:
            return error_result(str(e))
        raw = parse_json(text)
        if st != 200 or not isinstance(raw, dict) or raw.get("status") != "ok":
            msg = None
            if isinstance(raw, dict):
                msg = raw.get("message") or raw.get("error")
            return error_result(f"APIVerve 返回异常（HTTP {st}）" + (f"：{msg}" if msg else ""))
        d = raw.get("data") or {}
        loc = d.get("location") or {}
        iss = d.get("issuer") or {}
        data = {
            "scheme": canon_scheme(d.get("brand")),
            "brand": clean(d.get("level")),
            "type": canon_type(d.get("type")),
            "category": clean(d.get("category")),
            "prepaid": d.get("isPrepaid") if isinstance(d.get("isPrepaid"), bool) else None,
            "reloadable": d.get("isReloadable") if isinstance(d.get("isReloadable"), bool) else None,
            "commercial": d.get("isCommercial") if isinstance(d.get("isCommercial"), bool) else None,
            "issuer": clean(iss.get("name")),
            "country": clean(d.get("country")),
            "country_code": (clean(loc.get("alpha2")) or "").upper() or None,
            "currency": clean(loc.get("currency")),
            "phone": clean(iss.get("phone")),
            "website": clean(iss.get("website")),
            "extra": {"isEU": loc.get("isEU"), "isEEA": loc.get("isEEA"),
                      "isSEPA": loc.get("isSEPA"), "number": d.get("number")},
        }
        return ok_result(data, raw)


class AdyenAdapter(Adapter):
    name = "adyen"
    label = "Adyen BinLookup"
    priority = 60

    def missing_config(self):
        if not os.environ.get("ADYEN_API_KEY"):
            return "未配置密钥（需 ADYEN_API_KEY + ADYEN_MERCHANT_ACCOUNT）"
        if not os.environ.get("ADYEN_MERCHANT_ACCOUNT"):
            return "未配置商户号（需 ADYEN_MERCHANT_ACCOUNT）"
        return None

    def query(self, bin_):
        env = (os.environ.get("ADYEN_ENV") or "test").strip().lower()
        host = "checkout-live.adyen.com" if env == "live" else "checkout-test.adyen.com"
        body = json.dumps({
            "cardNumber": bin_,
            "merchantAccount": os.environ["ADYEN_MERCHANT_ACCOUNT"],
        }).encode()
        try:
            st, text, _ = http_request(
                "POST", f"https://{host}/v71/binLookup/get3dsAvailability",
                headers={"x-API-Key": os.environ["ADYEN_API_KEY"],
                         "Content-Type": "application/json"}, body=body)
        except RuntimeError as e:
            return error_result(str(e))
        raw = parse_json(text)
        if st != 200 or not isinstance(raw, dict):
            msg = None
            if isinstance(raw, dict):
                msg = raw.get("message") or raw.get("errorCode")
            return error_result(f"Adyen 返回 HTTP {st}" + (f"：{msg}" if msg else ""))
        ranges = []
        for r in raw.get("threeDS2CardRangeDetails") or []:
            ranges.append({
                "brand": r.get("brandCode"),
                "startRange": r.get("startRange"),
                "endRange": r.get("endRange"),
                "version": r.get("threeDS2Version"),
                "methodURL": r.get("threeDSMethodURL"),
            })
        scheme = None
        keys = raw.get("dsPublicKeys") or []
        if keys and isinstance(keys[0], dict):
            scheme = canon_scheme(keys[0].get("brand"))
        if not scheme and ranges:
            scheme = canon_scheme(ranges[0].get("brand"))
        data = {
            "scheme": scheme,
            "brand": None,
            "type": None,
            "category": None,
            "prepaid": None,
            "reloadable": None,
            "commercial": None,
            "issuer": None,
            "country": None,
            "country_code": ((raw.get("binDetails") or {}).get("issuerCountry") or "").upper() or None,
            "currency": None,
            "phone": None,
            "website": None,
            "extra": {
                "threeDS1Supported": raw.get("threeDS1Supported"),
                "threeDS2supported": raw.get("threeDS2supported"),
                "ranges": ranges,
                "publicKeys": len(keys),
            },
        }
        return ok_result(data, raw)


ADAPTERS = [BinlistAdapter(), HandyAdapter(), LocalAdapter(), NeutrinoAdapter(),
            ApiNinjasAdapter(), ApiVerveAdapter(), AdyenAdapter()]
ADAPTERS_BY_NAME = {a.name: a for a in ADAPTERS}


def _prio(name):
    ad = ADAPTERS_BY_NAME.get(name)
    return ad.priority if ad else 99


# ---------------------------------------------------------------------------
# 聚合查询
# ---------------------------------------------------------------------------


def lookup_one(bin_, sources=None, use_cache=True, write_cache=True,
               ttl=DEFAULT_TTL, no_network=False, refresh=False):
    sources = sources or list(DEFAULT_SOURCES)
    conn = connect()
    results = {}
    pending = []

    for name in sources:
        if name == "fraudlabspro":
            results[name] = {
                "label": SOURCE_META[name]["label"], "status": "skipped",
                "reason": ("网页表单带人机校验，脚本无法直连；需要时用浏览器打开 "
                           f"{SOURCE_META[name]['url']}?bin={bin_} 人工查询"),
                "data": None, "raw": None,
            }
            continue
        ad = ADAPTERS_BY_NAME[name]
        key = ad.cache_key(bin_)
        if use_cache and not refresh:
            cached = cache_get(conn, name, key, ttl)
            if cached is not None:
                results[name] = dict(cached, label=ad.label, cached=True)
                continue
        if no_network:
            results[name] = {"label": ad.label, "status": "skipped",
                             "reason": "离线模式，且本地无缓存", "data": None, "raw": None}
            continue
        miss = ad.missing_config()
        if miss:
            results[name] = {"label": ad.label, "status": "skipped", "reason": miss,
                             "data": None, "raw": None}
            continue
        if name == "binlist":
            used = quota_used(conn, "binlist")
            if used >= BINLIST_HOURLY_LIMIT:
                results[name] = {
                    "label": ad.label, "status": "skipped",
                    "reason": f"binlist.net 免费配额已用尽（{used}/{BINLIST_HOURLY_LIMIT} 次/小时），稍后重试或改用其他源",
                    "data": None, "raw": None,
                }
                continue
        blocked = get_blocked(conn, name)
        if blocked > time.time():
            mins = max(1, int((blocked - time.time()) / 60) + 1)
            results[name] = {"label": ad.label, "status": "rate_limited",
                             "reason": f"限流冷却中，约 {mins} 分钟后自动恢复",
                             "data": None, "raw": None}
            continue
        pending.append(name)

    if pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(pending)) as pool:
            futs = {pool.submit(ADAPTERS_BY_NAME[n].query, bin_): n for n in pending}
            for fut in concurrent.futures.as_completed(futs):
                name = futs[fut]
                ad = ADAPTERS_BY_NAME[name]
                try:
                    res = fut.result()
                except Exception as e:  # noqa: BLE001
                    res = error_result(f"请求异常：{short_err(e)}")
                res.setdefault("data", None)
                res.setdefault("raw", None)
                res.setdefault("reason", None)
                res["label"] = ad.label
                results[name] = res
                if name == "binlist":
                    quota_add(conn, name)
                if res["status"] in ("ok", "not_found"):
                    if write_cache:
                        cache_put(conn, name, ad.cache_key(bin_), {
                            "status": res["status"], "data": res["data"],
                            "raw": res["raw"], "reason": res.get("reason"),
                        })
                elif res["status"] == "rate_limited":
                    set_block(conn, name, 3600 if name == "binlist" else 900,
                              res.get("reason") or "")
    conn.commit()
    conn.close()
    return results


def _bool_consensus(items, field):
    entries = [(n, d.get(field)) for n, d in items if isinstance(d.get(field), bool)]
    if not entries:
        return None
    yes = [n for n, v in entries if v]
    no = [n for n, v in entries if not v]
    win_yes = len(yes) >= len(no)
    return {
        "value": win_yes,
        "agree": yes if win_yes else no,
        "differ": no if win_yes else yes,
        "conflict": bool(yes and no),
    }


def build_summary(results):
    items = [(n, r["data"]) for n, r in results.items()
             if r.get("status") == "ok" and r.get("data")]
    items.sort(key=lambda x: _prio(x[0]))
    summary = {}

    # 卡组织
    entries = [(n, d.get("scheme")) for n, d in items if d.get("scheme")]
    if entries:
        groups = {}
        for n, v in entries:
            groups.setdefault(v, []).append(n)
        best_val, best_srcs = max(
            groups.items(), key=lambda kv: (len(kv[1]), -min(_prio(x) for x in kv[1])))
        summary["scheme"] = {
            "value": best_val,
            "display": SCHEME_LABELS.get(best_val, str(best_val).title()),
            "agree": best_srcs,
            "differ": [n for n, _ in entries if n not in best_srcs],
            "conflict": len(groups) > 1,
            "groups": groups,
        }

    # 卡类型
    entries = [(n, d.get("type")) for n, d in items if d.get("type")]
    if entries:
        groups = {}
        for n, v in entries:
            groups.setdefault(v, []).append(n)
        best_val, best_srcs = max(
            groups.items(), key=lambda kv: (len(kv[1]), -min(_prio(x) for x in kv[1])))
        summary["type"] = {
            "value": best_val,
            "display": TYPE_LABELS.get(best_val, str(best_val)),
            "agree": best_srcs,
            "differ": [n for n, _ in entries if n not in best_srcs],
            "conflict": len(groups) > 1,
            "groups": groups,
        }

    # 国家
    entries = []
    for n, d in items:
        code = (d.get("country_code") or "").upper() or name_to_iso2(d.get("country"))
        name = d.get("country")
        if not code and not name:
            continue
        entries.append((n, code, name))
    if entries:
        groups = {}
        for n, code, name in entries:
            key = code or norm_issuer(name)
            g = groups.setdefault(key, {"sources": [], "names": []})
            g["sources"].append(n)
            if name:
                g["names"].append(name)
        best_key = max(groups.keys(), key=lambda k: (
            len(groups[k]["sources"]), -min(_prio(x) for x in groups[k]["sources"])))
        best = groups[best_key]
        disp_name = next((nm for n, code, nm in entries
                          if (code or norm_issuer(nm)) == best_key and nm), None)
        summary["country"] = {
            "code": best_key if len(best_key) == 2 else None,
            "name": disp_name,
            "agree": best["sources"],
            "differ": [n for n, _, _ in entries if n not in best["sources"]],
            "conflict": len(groups) > 1,
            "groups": {k: v["sources"] for k, v in groups.items()},
        }
        summary["currency"] = next((d.get("currency") for _, d in items if d.get("currency")), None)

    # 发卡行（按名称相似度聚类）
    entries = [(n, d.get("issuer")) for n, d in items if d.get("issuer")]
    if entries:
        clusters = []
        for n, name in entries:
            for cl in clusters:
                if any(issuer_similar(name, other) for other in cl["names"]):
                    cl["names"].append(name)
                    cl["sources"].append(n)
                    break
            else:
                clusters.append({"names": [name], "sources": [n]})
        best = max(clusters, key=lambda c: (len(c["sources"]), -min(_prio(x) for x in c["sources"])))
        summary["issuer"] = {
            "value": best["names"][0],
            "agree": best["sources"],
            "differ": [n for n, _ in entries if n not in best["sources"]],
            "conflict": len(clusters) > 1,
            "groups": {c["names"][0]: c["sources"] for c in clusters},
        }

    for field in ("prepaid", "commercial", "reloadable"):
        b = _bool_consensus(items, field)
        if b:
            summary[field] = b

    summary["brands"] = [{"source": n, "value": d.get("brand")} for n, d in items if d.get("brand")]
    summary["categories"] = [{"source": n, "value": d.get("category")}
                             for n, d in items if d.get("category")]

    adyen = results.get("adyen")
    if adyen and adyen.get("status") == "ok" and adyen.get("data"):
        ex = adyen["data"].get("extra") or {}
        summary["3ds"] = {
            "threeDS1Supported": ex.get("threeDS1Supported"),
            "threeDS2supported": ex.get("threeDS2supported"),
            "ranges": ex.get("ranges") or [],
        }
    return summary


# ---------------------------------------------------------------------------
# 渲染
# ---------------------------------------------------------------------------


SCHEME_NAME_TOKENS = {
    "visa": {"visa"}, "mastercard": {"master", "mastercard", "card"},
    "amex": {"american", "express", "amex"}, "discover": {"discover"},
    "jcb": {"jcb"}, "unionpay": {"china", "union", "pay", "unionpay"},
    "diners": {"diners", "club", "international"}, "maestro": {"maestro"},
    "rupay": {"rupay"}, "elo": {"elo"}, "uatp": {"uatp"},
    "private_label": {"private", "label"}, "ebt": {"ebt"},
    "cirrus": {"cirrus"}, "local": {"local", "brand"},
    "mir": {"mir"}, "vpay": {"vpay"},
}


def _brand_display(summary):
    """取产品级品牌名（如 Visa Classic/Dankort）；纯卡组织同义词（如 China Union Pay）不重复展示。"""
    s = summary.get("scheme")
    scheme_val = s["value"] if s else None
    for b in summary.get("brands", []):
        v = b["value"]
        if not v:
            continue
        cv = canon_scheme(v)
        if scheme_val and cv != scheme_val:
            continue
        toks = set(re.findall(r"[a-z0-9]+", str(v).lower()))
        extra = toks - SCHEME_NAME_TOKENS.get(scheme_val or "", set())
        if extra:
            return v
    return None


def source_brief(name, r):
    d = r.get("data") or {}
    if name == "adyen":
        ex = d.get("extra") or {}
        parts = [
            "3DS1 " + ("支持" if ex.get("threeDS1Supported") else "不支持/未知"),
            "3DS2 " + ("支持" if ex.get("threeDS2supported") else "不支持/未知"),
        ]
        if d.get("country_code"):
            parts.append(f"发卡国 {d['country_code']}")
        if ex.get("ranges"):
            parts.append(f"卡段 {ex['ranges'][0].get('startRange')}-{ex['ranges'][0].get('endRange')}")
        return " · ".join(parts)

    parts = []
    scheme_val = d.get("scheme")
    scheme_txt = SCHEME_LABELS.get(scheme_val, scheme_val or "")
    brand_txt = d.get("brand") or ""
    if brand_txt and canon_scheme(brand_txt) == scheme_val:
        toks = set(re.findall(r"[a-z0-9]+", str(brand_txt).lower()))
        if toks - SCHEME_NAME_TOKENS.get(scheme_val or "", set()):
            scheme_txt = brand_txt  # 产品级名称，如 Visa Classic/Dankort、VISA/DANKORT
    if scheme_txt:
        parts.append(scheme_txt)
    if d.get("type"):
        parts.append(TYPE_LABELS.get(d["type"], d["type"]))
    if d.get("prepaid") is True:
        parts.append("预付")
    if d.get("country_code"):
        parts.append(d["country_code"])
    if d.get("issuer"):
        parts.append(str(d["issuer"]))
    if name == "local" and (d.get("extra") or {}).get("matched_prefix"):
        mp = d["extra"]["matched_prefix"]
        parts.append(f"（按前 {len(mp)} 位 {mp} 匹配）")
    return " · ".join(parts)


def render_lookup(bin_, results, summary):
    names = [n for n in DISPLAY_ORDER if n in results]
    ok_n = sum(1 for n in names if results[n]["status"] == "ok")
    lines = [f"BIN {bin_} · 多源查询结果（{ok_n} 个来源命中）", ""]

    s = summary.get("scheme")
    t = summary.get("type")
    c = summary.get("country")
    i = summary.get("issuer")

    brand = _brand_display(summary)
    scheme_line = s["display"] if s else "未知"
    if brand:
        scheme_line += f"（{brand}）"
    lines.append("  " + pad("卡组织", 10) + scheme_line)
    lines.append("  " + pad("卡类型", 10) + (t["display"] if t else "未知"))
    lines.append("  " + pad("发卡行", 10) + (i["value"] if i else "未知"))

    if c:
        cname = country_display(c.get("name"), c.get("code"))
        line = cname + (f"（{c['code']}）" if c.get("code") else "")
        if summary.get("currency"):
            line += f" · {summary['currency']}"
    else:
        line = "未知"
    lines.append("  " + pad("国家", 10) + line)

    p = summary.get("prepaid")
    if p:
        lines.append("  " + pad("预付卡", 10) + ("是" if p["value"] else "否")
                     + ("（来源有分歧）" if p["conflict"] else ""))
    com = summary.get("commercial")
    if com:
        lines.append("  " + pad("商业卡", 10) + ("是" if com["value"] else "否")
                     + ("（来源有分歧）" if com["conflict"] else ""))
    cat = next((x["value"] for x in summary.get("categories", []) if x["value"]), None)
    if cat:
        lines.append("  " + pad("卡等级", 10) + str(cat))
    if summary.get("3ds"):
        d3 = summary["3ds"]
        parts = [
            "3DS1 " + ("支持" if d3["threeDS1Supported"] else "不支持/未知"),
            "3DS2 " + ("支持" if d3["threeDS2supported"] else "不支持/未知"),
        ]
        lines.append("  " + pad("3D Secure", 10) + " · ".join(parts) + "（Adyen）")

    lines.append("")
    agree_parts, conflicts = [], []
    for key in ("scheme", "type", "country", "issuer", "prepaid", "commercial"):
        v = summary.get(key)
        if not v:
            continue
        if v.get("conflict"):
            agree_parts.append(f"{FIELD_CN[key]} 冲突")
            conflicts.append(key)
        else:
            agree_parts.append(f"{FIELD_CN[key]} 一致({len(v.get('agree', []))})")
    if agree_parts:
        lines.append("  一致性   " + " · ".join(agree_parts))
    for key in conflicts:
        groups = summary[key].get("groups") or {}
        desc = "；".join(f"{'、'.join(srcs)} → {val}" for val, srcs in groups.items())
        lines.append(f"  [冲突] {FIELD_CN[key]}：{desc}")
    if conflicts:
        lines.append("           实时源优先；本地开放库可能更新滞后，建议用 8 位 BIN 复核。")

    lines.append("")
    lines.append("  来源明细")
    for n in names:
        r = results[n]
        meta = SOURCE_META.get(n, {})
        label = meta.get("label", n)
        tag = pad(STATUS_TAG.get(r["status"], "[?]"), 9)
        detail = source_brief(n, r) if r["status"] == "ok" else ""
        if r["status"] != "ok" and r.get("reason"):
            detail = r["reason"]
        if r.get("cached"):
            detail = (detail + "（缓存）").strip()
        lines.append(f"  {tag}{pad(label, 20)}{detail}".rstrip())

    lines.append("")
    lines.append("  提示：数据库存在更新延迟，重要场景请用 8 位 BIN 多源交叉验证；"
                 "切勿向任何工具提交完整卡号、有效期或 CVV。")
    return "\n".join(lines)


def lookup_payload(bin_, results, summary):
    return {
        "bin": bin_,
        "queried_at": now_iso(),
        "summary": summary,
        "sources": {
            n: {
                "label": r.get("label"),
                "status": r.get("status"),
                "reason": r.get("reason"),
                "cached": bool(r.get("cached")),
                "data": r.get("data"),
                "raw": r.get("raw"),
            }
            for n, r in sorted(results.items(),
                               key=lambda kv: DISPLAY_ORDER.index(kv[0])
                               if kv[0] in DISPLAY_ORDER else 99)
        },
    }


def brief_row(bin_, results, summary):
    s = summary.get("scheme")
    t = summary.get("type")
    c = summary.get("country")
    i = summary.get("issuer")
    p = summary.get("prepaid")
    ok_srcs = [n for n in DISPLAY_ORDER if n in results and results[n]["status"] == "ok"]
    conflicts = [FIELD_CN[k] for k in ("scheme", "type", "country", "issuer", "prepaid")
                 if summary.get(k, {}).get("conflict")]
    return {
        "bin": bin_,
        "scheme": s["display"] if s else "-",
        "type": TYPE_LABELS.get(t["value"], t["value"]) if t else "-",
        "prepaid": ("是" if p["value"] else "否") if p else "-",
        "issuer": (i["value"] if i else "-"),
        "country": (country_display(c.get("name"), c.get("code")) if c else "-")
                   + (f"({c['code']})" if c and c.get("code") else ""),
        "sources_ok": len(ok_srcs),
        "conflicts": "、".join(conflicts) if conflicts else "-",
    }


def render_batch(rows):
    headers = ["BIN", "卡组织", "卡类型", "预付", "发卡行", "国家", "来源数", "冲突"]
    keys = ["bin", "scheme", "type", "prepaid", "issuer", "country", "sources_ok", "conflicts"]
    widths = [10, 10, 14, 4, 36, 16, 6, 10]
    lines = ["  ".join(pad(h, w) for h, w in zip(headers, widths)).rstrip()]
    lines.append("  ".join("-" * w for w in widths))
    for r in rows:
        cells = []
        for k, w in zip(keys, widths):
            v = str(r.get(k, ""))
            if k == "issuer" and disp_width(v) > w:
                # 按显示宽度截断
                out, cur = "", 0
                for ch in v:
                    cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
                    if cur + cw > w - 1:
                        break
                    out += ch
                    cur += cw
                v = out + "~"
            cells.append(pad(v, w))
        lines.append("  ".join(cells).rstrip())
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 子命令
# ---------------------------------------------------------------------------


def parse_sources(spec):
    if not spec:
        return list(DEFAULT_SOURCES)
    out = []
    for tok in re.split(r"[,，\s]+", spec.strip().lower()):
        if not tok:
            continue
        if tok in ("all", "全部"):
            return list(DEFAULT_SOURCES)
        name = SOURCE_ALIASES.get(tok, tok)
        if name not in VALID_SOURCES:
            raise ValueError(f"未知来源：{tok}；可选：{', '.join(VALID_SOURCES)}")
        if name not in out:
            out.append(name)
    return out or list(DEFAULT_SOURCES)


def cmd_lookup(args):
    try:
        bin_ = validate_bin(args.bin)
        sources = parse_sources(args.sources)
    except ValueError as e:
        die(str(e))
    results = lookup_one(bin_, sources, use_cache=not args.no_cache,
                         write_cache=not args.no_cache, ttl=args.ttl,
                         no_network=args.no_network, refresh=args.refresh)
    summary = build_summary(results)
    if args.json:
        print(json.dumps(lookup_payload(bin_, results, summary), ensure_ascii=False, indent=2))
    else:
        print(render_lookup(bin_, results, summary))


def extract_bin_from_line(line):
    for tok in re.split(r"[,;\t| ]+", line.strip()):
        digits = re.sub(r"[^0-9]", "", tok)
        if len(digits) >= 6:
            return digits
    return None


def cmd_batch(args):
    if args.file == "-":
        try:
            sys.stdin.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
        text = sys.stdin.read()
    else:
        p = Path(args.file)
        if not p.exists():
            die(f"找不到文件：{p}")
        text = p.read_text(encoding="utf-8-sig", errors="replace")

    try:
        sources = parse_sources(args.sources)
    except ValueError as e:
        die(str(e))

    bins, rejected = [], []
    for lineno, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        cand = extract_bin_from_line(s)
        if not cand:
            rejected.append((lineno, "未找到 BIN 数字"))
            continue
        try:
            b = validate_bin(cand)
        except ValueError as e:
            rejected.append((lineno, str(e)))
            continue
        if b not in bins:
            bins.append(b)

    if not bins:
        die("没有可查询的有效 BIN（需 6-11 位数字前缀）")

    rows, payloads = [], []
    for idx, b in enumerate(bins, 1):
        results = lookup_one(b, sources, use_cache=not args.no_cache,
                             write_cache=not args.no_cache, ttl=args.ttl,
                             no_network=args.no_network, refresh=args.refresh)
        summary = build_summary(results)
        rows.append(brief_row(b, results, summary))
        payloads.append(lookup_payload(b, results, summary))
        if idx < len(bins) and args.delay > 0:
            time.sleep(args.delay)

    if args.out:
        outp = Path(args.out)
        if outp.suffix.lower() == ".json":
            outp.write_text(json.dumps({"queried_at": now_iso(), "results": payloads},
                                       ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            with outp.open("w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["BIN", "卡组织", "卡类型", "预付", "发卡行", "国家", "命中来源数", "冲突字段"])
                for r in rows:
                    w.writerow([r["bin"], r["scheme"], r["type"], r["prepaid"],
                                r["issuer"], r["country"], r["sources_ok"], r["conflicts"]])
        print(f"已写入：{outp}")

    if args.json:
        print(json.dumps({"queried_at": now_iso(), "results": payloads}, ensure_ascii=False, indent=2))
    else:
        print(render_batch(rows))
        if rejected:
            print()
            print(f"已拒绝 {len(rejected)} 行输入：")
            for lineno, why in rejected[:20]:
                print(f"  第 {lineno} 行：{why}")
            if len(rejected) > 20:
                print(f"  …… 其余 {len(rejected) - 20} 行省略")
        print()
        print(f"共 {len(bins)} 个 BIN；binlist.net 免费配额 5 次/小时，已命中缓存的结果不会重复请求。")


BRAND_QUERY = {
    "visa": "VISA%",
    "mastercard": "MASTERCARD%",
    "amex": "AMERICAN EXPRESS%",
    "discover": "DISCOVER%",
    "jcb": "JCB%",
    "unionpay": "%UNION%",
    "diners": "DINERS%",
    "maestro": "MAESTRO%",
    "rupay": "RUPAY%",
    "elo": "ELO%",
    "uatp": "UATP%",
    "private_label": "PRIVATE LABEL%",
    "ebt": "EBT%",
    "cirrus": "CIRRUS%",
    "local": "LOCAL BRAND%",
}


def pretty_country(name, code):
    if code and code.upper() in REGION_DISPLAY:
        return REGION_DISPLAY[code.upper()]
    if name:
        return str(name).title()
    return code or "-"


def cmd_reverse(args):
    conn = connect()
    total_rows = dataset_count(conn)
    if total_rows <= 0:
        conn.close()
        die("本地开放数据尚未同步。先运行：binlookup.py sync")

    where, params = [], []
    if args.country:
        c = args.country.strip()
        if len(c) == 2:
            where.append("UPPER(iso2)=?")
            params.append(c.upper())
        else:
            where.append("UPPER(country)=?")
            params.append(c.upper())
    if args.brand:
        cs = canon_scheme(args.brand)
        pattern = BRAND_QUERY.get(cs)
        if pattern:
            where.append("UPPER(brand) LIKE ?")
            params.append(pattern)
        else:
            where.append("UPPER(brand) LIKE ?")
            params.append(f"%{args.brand.strip().upper()}%")
    if args.type:
        ct = canon_type(args.type)
        db_type = {"debit": "DEBIT", "credit": "CREDIT", "charge": "CHARGE CARD",
                   "prepaid": "PREPAID"}.get(ct, args.type.strip().upper())
        where.append("UPPER(type)=?")
        params.append(db_type)
    if args.category:
        where.append("UPPER(category) LIKE ?")
        params.append(f"%{args.category.strip().upper()}%")
    if args.bank:
        where.append("UPPER(issuer) LIKE ?")
        params.append(f"%{args.bank.strip().upper()}%")
    if args.prepaid:
        where.append("UPPER(category) LIKE '%PREPAID%'")
    if args.prefix:
        p = re.sub(r"[^0-9]", "", args.prefix)
        if not p:
            die("--prefix 需要数字前缀")
        where.append("bin LIKE ?")
        params.append(f"{p}%")

    if not where:
        conn.close()
        die("至少提供一个筛选条件：--country / --brand / --type / --bank / --category / --prepaid / --prefix")

    sql_where = " WHERE " + " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) AS n FROM open_bins{sql_where}", params).fetchone()["n"]
    limit = args.limit if args.limit and args.limit > 0 else 20
    rows = conn.execute(
        f"SELECT * FROM open_bins{sql_where} ORDER BY bin LIMIT ?", params + [limit]).fetchall()
    conn.close()

    if args.json:
        print(json.dumps({
            "filters": {k: v for k, v in vars(args).items()
                        if k in ("country", "brand", "type", "bank", "category",
                                 "prepaid", "prefix", "limit") and v},
            "total": total,
            "returned": len(rows),
            "dataset_rows": total_rows,
            "license": DATASET_LICENSE,
            "results": [{
                "bin": r["bin"], "brand": r["brand"], "scheme": canon_scheme(r["brand"]),
                "type": canon_type(r["type"]), "category": clean(r["category"]),
                "issuer": clean(r["issuer"]), "phone": clean(r["phone"]),
                "website": clean(r["url"]),
                "country": pretty_country(clean(r["country"]), clean(r["iso2"])),
                "country_code": clean(r["iso2"]),
            } for r in rows],
        }, ensure_ascii=False, indent=2))
        return

    headers = ["BIN", "品牌", "类型", "等级/类别", "发卡行", "国家", "电话", "网站"]
    keys = ["bin", "brand", "type", "category", "issuer", "country", "phone", "url"]
    widths = [8, 22, 12, 16, 36, 16, 16, 30]
    print(f"反查条件命中 {total} 条（显示前 {len(rows)} 条，--limit 可调；数据集共 {total_rows:,} 条）")
    print()
    print("  ".join(pad(h, w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * w for w in widths))
    for r in rows:
        cells = []
        for k, w in zip(keys, widths):
            if k == "country":
                v = pretty_country(clean(r["country"]), clean(r["iso2"]))
            else:
                v = str(clean(r[k]) or "-")
            if disp_width(v) > w:
                out, cur = "", 0
                for ch in v:
                    cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
                    if cur + cw > w - 1:
                        break
                    out += ch
                    cur += cw
                v = out + "~"
            cells.append(pad(v, w))
        print("  ".join(cells).rstrip())
    print()
    print("数据来源：binlist.io 开放数据集（CC-BY-4.0）。仅含 6 位卡段，可能滞后，建议与实时源交叉验证。")


def download_to(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as resp, open(dest, "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        got, last = 0, 0
        while True:
            chunk = resp.read(262144)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if total and got - last >= total * 0.25:
                last = got
                print(f"  ... 已下载 {min(100, got * 100 // total)}%")
        if total and got < total:
            raise IOError(f"下载不完整（{got}/{total} 字节）")


def cmd_sync(args):
    tmp = None
    if args.file:
        src = Path(args.file)
        if not src.exists():
            die(f"找不到文件：{src}")
        url_note = str(src)
    else:
        print(f"正在下载开放数据集（约 27 MB）：{args.url}")
        HOME.mkdir(parents=True, exist_ok=True)
        tmp = HOME / "dataset_download.tmp"
        try:
            download_to(args.url, tmp)
        except Exception as e:  # noqa: BLE001
            die(f"下载失败：{short_err(e)}\n可手动下载 CSV 后执行：binlookup.py sync --file <csv路径>")
        src = tmp
        url_note = args.url

    rows = 0
    conn = connect()
    try:
        conn.execute("DROP TABLE IF EXISTS open_bins")
        conn.execute("""
            CREATE TABLE open_bins (
              bin TEXT PRIMARY KEY,
              brand TEXT, type TEXT, category TEXT, issuer TEXT,
              phone TEXT, url TEXT, iso2 TEXT, iso3 TEXT, country TEXT
            )
        """)
        batch = []
        with open(src, newline="", encoding="utf-8-sig", errors="replace") as f:
            reader = csv.DictReader(f)
            for r in reader:
                b = re.sub(r"[^0-9]", "", (r.get("BIN") or "").strip())
                if not b or len(b) < 6:
                    continue
                batch.append((
                    b, clean(r.get("Brand")), clean(r.get("Type")), clean(r.get("Category")),
                    clean(r.get("Issuer")), clean(r.get("IssuerPhone")), clean(r.get("IssuerUrl")),
                    (clean(r.get("isoCode2")) or "").upper() or None,
                    clean(r.get("isoCode3")), clean(r.get("CountryName")),
                ))
                if len(batch) >= 5000:
                    conn.executemany(
                        "INSERT OR REPLACE INTO open_bins VALUES (?,?,?,?,?,?,?,?,?,?)", batch)
                    rows += len(batch)
                    batch.clear()
            if batch:
                conn.executemany(
                    "INSERT OR REPLACE INTO open_bins VALUES (?,?,?,?,?,?,?,?,?,?)", batch)
                rows += len(batch)
        conn.executescript(SCHEMA)
        meta_set(conn, "dataset_rows", str(rows))
        meta_set(conn, "dataset_synced_at", now_iso())
        meta_set(conn, "dataset_source", url_note)
        meta_set(conn, "dataset_license", DATASET_LICENSE)
        conn.commit()
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        die(f"导入失败：{e}")
    finally:
        conn.close()
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass

    print(f"同步完成：{rows:,} 条卡段已写入 {DB_PATH}")
    print(f"数据许可：{DATASET_LICENSE}")


def cmd_sources(args):
    conn = connect()
    total = dataset_count(conn)
    synced_at = meta_get(conn, "dataset_synced_at", "")
    used = quota_used(conn, "binlist")
    cached = conn.execute("SELECT COUNT(*) AS n FROM cache").fetchone()["n"]
    rows = []
    for name in DISPLAY_ORDER:
        meta = SOURCE_META[name]
        if name == "local":
            status = f"已同步 {total:,} 条" if total else "未同步（运行 sync）"
        elif name == "fraudlabspro":
            status = "人工/浏览器查询"
        elif name == "binlist":
            status = f"可用（本小时 {used}/{BINLIST_HOURLY_LIMIT}）" if used < BINLIST_HOURLY_LIMIT \
                else f"配额已用尽（{used}/{BINLIST_HOURLY_LIMIT}）"
        else:
            ad = ADAPTERS_BY_NAME[name]
            miss = ad.missing_config()
            status = "已配置" if not miss else "未配置"
        rows.append((name, meta["label"], meta["kind"], status, meta["desc"], meta["url"]))
    conn.close()

    if args.json:
        print(json.dumps({
            "sources": [{"id": r[0], "label": r[1], "kind": r[2], "status": r[3],
                         "desc": r[4], "url": r[5]} for r in rows],
            "dataset_rows": total, "dataset_synced_at": synced_at,
            "dataset_license": DATASET_LICENSE, "cache_entries": cached,
            "binlist_quota_used_this_hour": used, "binlist_hourly_limit": BINLIST_HOURLY_LIMIT,
        }, ensure_ascii=False, indent=2))
        return

    headers = ["来源", "类型", "状态", "说明"]
    widths = [22, 10, 26, 44]
    print("  ".join(pad(h, w) for h, w in zip(headers, widths)).rstrip())
    print("  ".join("-" * w for w in widths))
    for _, label, kind, status, desc, _url in rows:
        print("  ".join(pad(x, w) for x, w in
                        zip([label, kind, status, desc], widths)).rstrip())
    print()
    print(f"本地数据：{total:,} 条" + (f"（同步于 {synced_at}）" if synced_at else "（尚未同步）")
          + f" · 缓存 {cached} 条 · 数据库 {DB_PATH}")
    print("密钥环境变量：NEUTRINO_USER_ID + NEUTRINO_API_KEY / API_NINJAS_KEY / "
          "APIVERVE_KEY / ADYEN_API_KEY + ADYEN_MERCHANT_ACCOUNT（+ ADYEN_ENV=live）")
    print(f"数据许可：{DATASET_LICENSE}")


def cmd_validate(args):
    try:
        b = validate_bin(args.bin)
    except ValueError as e:
        die(str(e))
    print(b)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def build_parser():
    p = argparse.ArgumentParser(
        prog="binlookup.py",
        description="多源银行卡 BIN/IIN 查询与反查（仅接受 6-11 位前缀）")
    p.add_argument("--version", action="version", version=f"binlookup {VERSION}")
    sub = p.add_subparsers(dest="cmd")

    def add_common(sp):
        sp.add_argument("--json", action="store_true", help="输出 JSON")
        sp.add_argument("--sources", help="逗号分隔来源：binlist,local,handyapi,neutrino,api_ninjas,apiverve,adyen（可含 fraudlabspro）")
        sp.add_argument("--no-cache", action="store_true", help="不读也不写本地缓存")
        sp.add_argument("--no-network", action="store_true", help="离线模式：只用本地数据与缓存")
        sp.add_argument("--refresh", action="store_true", help="忽略缓存重新请求")
        sp.add_argument("--ttl", type=int, default=DEFAULT_TTL, help="缓存有效期（秒），默认 30 天")

    sp = sub.add_parser("lookup", help="查询单个 BIN/IIN")
    sp.add_argument("bin")
    add_common(sp)
    sp.set_defaults(func=cmd_lookup)

    sp = sub.add_parser("batch", help="批量查询：每行一个 BIN，文件或 - 标准输入")
    sp.add_argument("file")
    sp.add_argument("-o", "--out", help="结果写入 .json 或 .csv")
    sp.add_argument("--delay", type=float, default=0.25, help="每个 BIN 之间的间隔秒数")
    add_common(sp)
    sp.set_defaults(func=cmd_batch)

    sp = sub.add_parser("reverse", help="反查：按国家/银行/卡组织/类型筛选卡段")
    sp.add_argument("--country", help="国家（ISO2 如 US，或英文国名）")
    sp.add_argument("--brand", help="卡组织：visa/mastercard/amex/unionpay/...")
    sp.add_argument("--type", help="类型：debit/credit/charge/prepaid")
    sp.add_argument("--bank", help="发卡行名称关键词")
    sp.add_argument("--category", help="等级/类别关键词：PREPAID/PLATINUM/BUSINESS...")
    sp.add_argument("--prepaid", action="store_true", help="只看预付卡")
    sp.add_argument("--prefix", help="BIN 前缀，如 6222")
    sp.add_argument("--limit", type=int, default=20, help="返回条数上限，默认 20")
    sp.add_argument("--json", action="store_true", help="输出 JSON")
    sp.set_defaults(func=cmd_reverse)

    sp = sub.add_parser("sync", help="下载/导入 binlist.io 开放数据集")
    sp.add_argument("--file", help="从本地 CSV 导入，不下载")
    sp.add_argument("--url", default=DATASET_URL, help="数据集 CSV 地址")
    sp.set_defaults(func=cmd_sync)

    sp = sub.add_parser("sources", help="查看各来源配置与配额状态")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_sources)

    sp = sub.add_parser("validate", help="校验 BIN 输入（安全预检）")
    sp.add_argument("bin")
    sp.set_defaults(func=cmd_validate)
    return p


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 0
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
