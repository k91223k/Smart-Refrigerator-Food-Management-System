"""核心邏輯（不依賴外部套件，方便單獨測試）：資料庫初始化、快速輸入解析、入庫、查詢。"""
import csv
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "smartfood.db"

UNITS = "顆|個|瓶|包|盒|條|公斤|公克|kg|斤|克|g|把|片|袋|罐|隻|塊|根|顆"
ITEM_RE = re.compile(rf"^(?P<name>[\u4e00-\u9fffA-Za-z]+?)\s*(?P<qty>\d+(?:\.\d+)?)\s*(?P<unit>{UNITS})?$")
QTY_FIRST_RE = re.compile(rf"^(?P<qty>\d+(?:\.\d+)?)\s*(?P<unit>{UNITS})?\s*(?P<name>[\u4e00-\u9fffA-Za-z]+)$")
PREFIX_RE = re.compile(r"^(我)?(買了|買|入庫|新增|加入)\s*")


def get_db(path=DB_PATH) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    if conn.execute("SELECT COUNT(*) FROM food_catalog").fetchone()[0] == 0:
        with open(ROOT / "foods.csv", encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                conn.execute(
                    "INSERT INTO food_catalog(name,aliases,category,default_storage,"
                    "days_room,days_fridge,days_freezer,allergens) VALUES (?,?,?,?,?,?,?,?)",
                    (r["name"], r["aliases"], r["category"], r["default_storage"],
                     r["days_room"] or None, r["days_fridge"] or None,
                     r["days_freezer"] or None, r["allergens"]),
                )
    conn.commit()


def get_or_create_user(conn, line_user_id: str) -> int:
    row = conn.execute("SELECT id FROM users WHERE line_user_id=?", (line_user_id,)).fetchone()
    if row:
        return row["id"]
    cur = conn.execute("INSERT INTO users(line_user_id) VALUES (?)", (line_user_id,))
    conn.commit()
    return cur.lastrowid


def parse_quick_add(text: str):
    """『買了雞蛋 10 顆、牛奶 1 瓶』→ [{'name','qty','unit'}]；解析不出回傳 []。"""
    text = PREFIX_RE.sub("", text.strip())
    parts = [p.strip() for p in re.split(r"[、，,；;\n]+", text) if p.strip()]
    items = []
    for p in parts:
        m = ITEM_RE.match(p) or QTY_FIRST_RE.match(p)
        if not m:
            return []  # 任一段解析失敗就整則不處理，避免誤入庫
        items.append({"name": m["name"], "qty": float(m["qty"]), "unit": m["unit"] or ""})
    return items


def match_food(conn, name: str):
    for r in conn.execute("SELECT * FROM food_catalog"):
        names = [r["name"]] + [a for a in r["aliases"].split("|") if a]
        if name in names:
            return r
    return None


def estimate_expiry(food, start: date, storage: str | None = None):
    storage = storage or food["default_storage"]
    days = food[f"days_{storage}"]
    return storage, (start + timedelta(days=days) if days else None)


def add_item(conn, user_id, name, qty, unit, source="text"):
    today = date.today()
    food = match_food(conn, name)
    if food:
        storage, expiry = estimate_expiry(food, today)
        food_id, std_name = food["id"], food["name"]
    else:
        storage, expiry, food_id, std_name = "fridge", None, None, name
    cur = conn.execute(
        "INSERT INTO inventory(user_id,food_id,name,qty,unit,storage,start_date,expiry_date,source)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        (user_id, food_id, std_name, qty, unit, storage, today.isoformat(),
         expiry.isoformat() if expiry else None, source),
    )
    conn.execute("INSERT INTO inventory_log(inventory_id,user_id,action,delta_qty,note)"
                 " VALUES (?,?,?,?,?)", (cur.lastrowid, user_id, "add", qty, source))
    conn.commit()
    return {"name": std_name, "qty": qty, "unit": unit, "expiry": expiry, "known": food is not None}


def list_inventory(conn, user_id):
    return conn.execute(
        "SELECT * FROM inventory WHERE user_id=? AND status='active' "
        "ORDER BY expiry_date IS NULL, expiry_date", (user_id,)).fetchall()


def fmt_qty(q: float) -> str:
    return str(int(q)) if q == int(q) else str(q)


# ---------- 第二步：照片辨識 → 待確認清單 ----------
import json


def parse_gemini_json(text: str, max_items: int = 20):
    """把 Gemini 回傳的 JSON 文字整理成 [{'name','qty','unit'}]；容錯處理。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        data = data.get("items", [])
    items = []
    for d in data if isinstance(data, list) else []:
        if not isinstance(d, dict):
            continue
        name = str(d.get("name", "")).strip()
        if not name:
            continue
        try:
            qty = float(d.get("qty") or 1)
        except (TypeError, ValueError):
            qty = 1.0
        if qty <= 0:
            qty = 1.0
        items.append({"name": name, "qty": qty, "unit": str(d.get("unit", "") or "").strip()})
    return items[:max_items]


def catalog_names(conn):
    return [r["name"] for r in conn.execute("SELECT name FROM food_catalog")]


def save_pending(conn, user_id, items, source="photo"):
    conn.execute("INSERT OR REPLACE INTO pending_items(user_id,payload,source) VALUES (?,?,?)",
                 (user_id, json.dumps(items, ensure_ascii=False), source))
    conn.commit()


def get_pending(conn, user_id):
    row = conn.execute("SELECT payload, source FROM pending_items WHERE user_id=?", (user_id,)).fetchone()
    return (json.loads(row["payload"]), row["source"]) if row else ([], None)


def clear_pending(conn, user_id):
    conn.execute("DELETE FROM pending_items WHERE user_id=?", (user_id,))
    conn.commit()


def remove_pending_item(conn, user_id, index_1based: int):
    items, source = get_pending(conn, user_id)
    if not 1 <= index_1based <= len(items):
        return None
    removed = items.pop(index_1based - 1)
    if items:
        save_pending(conn, user_id, items, source)
    else:
        clear_pending(conn, user_id)
    return removed, items
