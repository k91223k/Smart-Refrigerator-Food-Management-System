"""LINE Bot Webhook（FastAPI）。
第一步：文字快速入庫、查庫存。
第二步：照片 → Gemini 辨識 → 確認 → 入庫。"""
import base64
import hashlib
import hmac
import json
import os
import re
import uuid
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request

from . import core
from .gemini import GeminiError, recognize

load_dotenv()
SECRET = os.environ["LINE_CHANNEL_SECRET"]
TOKEN = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
PHOTO_DIR = core.ROOT / "data" / "photos"
PHOTO_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI()
_conn = core.get_db()
core.init_db(_conn)

CONFIRM_QR = {"items": [
    {"type": "action", "action": {"type": "message", "label": "✅ 全部入庫", "text": "確認入庫"}},
    {"type": "action", "action": {"type": "message", "label": "❌ 取消", "text": "取消"}},
]}


def verify(body: bytes, signature: str) -> bool:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


async def reply(reply_token: str, text: str, quick_reply: dict | None = None):
    msg = {"type": "text", "text": text[:4900]}
    if quick_reply:
        msg["quickReply"] = quick_reply
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"replyToken": reply_token, "messages": [msg]},
        )


async def download_image(message_id: str) -> bytes:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://api-data.line.me/v2/bot/message/{message_id}/content",
                        headers={"Authorization": f"Bearer {TOKEN}"})
        r.raise_for_status()
    return r.content


def inventory_text(user_id: int) -> str:
    rows = core.list_inventory(_conn, user_id)
    if not rows:
        return "目前庫存是空的。試試輸入：買了雞蛋 10 顆、牛奶 1 瓶，或直接傳食材照片 📷"
    lines = ["📦 目前庫存（期限為預估值）"]
    for r in rows:
        exp = r["expiry_date"]
        if exp:
            left = (date.fromisoformat(exp) - date.today()).days
            tag = f"剩 {left} 天" if left >= 0 else f"已過 {-left} 天"
        else:
            tag = "未設期限"
        lines.append(f"• {r['name']} {core.fmt_qty(r['qty'])}{r['unit']}｜{tag}")
    return "\n".join(lines)


def pending_text(items: list[dict]) -> str:
    lines = ["🔍 我辨識到這些食材："]
    for i, it in enumerate(items, 1):
        lines.append(f"{i}. {it['name']} {core.fmt_qty(it['qty'])}{it['unit']}")
    lines.append("\n沒問題請按「全部入庫」。\n有誤可輸入「去掉 2」，缺的可輸入「買了牛奶 1 瓶」補上。")
    return "\n".join(lines)


def commit_items(user_id: int, items: list[dict], source: str) -> str:
    out = ["✅ 已入庫（期限為預估值，可再修正）"]
    for it in items:
        r = core.add_item(_conn, user_id, it["name"], it["qty"], it["unit"], source)
        exp = r["expiry"].isoformat() if r["expiry"] else "未設期限"
        note = "" if r["known"] else "（未收錄品項，已以自訂入庫）"
        out.append(f"• {r['name']} {core.fmt_qty(r['qty'])}{r['unit']}｜預估到 {exp}{note}")
    return "\n".join(out)


async def handle_text(user_id: int, token: str, text: str):
    if text in ("庫存", "查庫存", "我的庫存"):
        return await reply(token, inventory_text(user_id))

    if text == "確認入庫":
        items, source = core.get_pending(_conn, user_id)
        if not items:
            return await reply(token, "目前沒有待確認的食材。傳一張食材照片試試 📷")
        msg = commit_items(user_id, items, source or "photo")
        core.clear_pending(_conn, user_id)
        return await reply(token, msg)

    if text == "取消":
        core.clear_pending(_conn, user_id)
        return await reply(token, "已取消這次的辨識結果。")

    m = re.match(r"^(去掉|刪除|移除)\s*(\d+)$", text)
    if m:
        res = core.remove_pending_item(_conn, user_id, int(m.group(2)))
        if res is None:
            return await reply(token, "找不到這個編號，請對照清單上的號碼。")
        removed, left = res
        if not left:
            return await reply(token, f"已去掉「{removed['name']}」，清單已空。")
        return await reply(token, f"已去掉「{removed['name']}」。\n\n" + pending_text(left), CONFIRM_QR)

    items = core.parse_quick_add(text)
    if items:
        return await reply(token, commit_items(user_id, items, "text"))

    return await reply(token, "可以這樣輸入：\n買了雞蛋 10 顆、牛奶 1 瓶\n或輸入「庫存」查看目前庫存。\n也可以直接傳食材照片 📷")


async def handle_image(user_id: int, token: str, message_id: str):
    data = await download_image(message_id)
    path = PHOTO_DIR / f"{uuid.uuid4().hex}.jpg"
    path.write_bytes(data)
    _conn.execute("INSERT INTO photos(user_id,path) VALUES (?,?)", (user_id, str(path)))
    _conn.commit()
    try:
        raw = await recognize(data, core.catalog_names(_conn))
    except GeminiError as e:
        return await reply(token, f"⚠️ {e}")
    items = core.parse_gemini_json(raw)
    if not items:
        return await reply(token, "這張照片裡我沒找到食材 🤔\n可以換一張更清楚的，或直接輸入：買了雞蛋 10 顆")
    core.save_pending(_conn, user_id, items, "photo")
    return await reply(token, pending_text(items), CONFIRM_QR)


async def handle_event(ev: dict):
    if ev.get("type") != "message":
        return
    uid = ev["source"].get("userId")
    token = ev["replyToken"]
    user_id = core.get_or_create_user(_conn, uid)
    msg = ev["message"]
    if msg["type"] == "text":
        return await handle_text(user_id, token, msg["text"].strip())
    if msg["type"] == "image":
        return await handle_image(user_id, token, msg["id"])


@app.post("/callback")
async def callback(request: Request, x_line_signature: str = Header(None)):
    body = await request.body()
    if not verify(body, x_line_signature):
        raise HTTPException(status_code=400, detail="invalid signature")
    for ev in json.loads(body).get("events", []):
        await handle_event(ev)
    return "OK"


@app.get("/")
def health():
    return {"status": "ok"}
