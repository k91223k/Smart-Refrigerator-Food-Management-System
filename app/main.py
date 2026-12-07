"""LINE Bot Webhook（FastAPI）。第一步：收文字快速入庫、查庫存、收照片存檔。"""
import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import date
from pathlib import Path

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request

from . import core

load_dotenv()
SECRET = os.environ["LINE_CHANNEL_SECRET"]
TOKEN = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
PHOTO_DIR = core.ROOT / "data" / "photos"
PHOTO_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI()
_conn = core.get_db()
core.init_db(_conn)


def verify(body: bytes, signature: str) -> bool:
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), signature or "")


async def reply(reply_token: str, text: str):
    async with httpx.AsyncClient(timeout=10) as c:
        await c.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"replyToken": reply_token, "messages": [{"type": "text", "text": text[:4900]}]},
        )


async def save_photo(message_id: str) -> Path:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(f"https://api-data.line.me/v2/bot/message/{message_id}/content",
                        headers={"Authorization": f"Bearer {TOKEN}"})
        r.raise_for_status()
    path = PHOTO_DIR / f"{uuid.uuid4().hex}.jpg"
    path.write_bytes(r.content)
    return path


def inventory_text(user_id: int) -> str:
    rows = core.list_inventory(_conn, user_id)
    if not rows:
        return "目前庫存是空的。試試輸入：買了雞蛋 10 顆、牛奶 1 瓶"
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


async def handle_event(ev: dict):
    if ev.get("type") != "message":
        return
    uid = ev["source"].get("userId")
    token = ev["replyToken"]
    user_id = core.get_or_create_user(_conn, uid)
    msg = ev["message"]

    if msg["type"] == "text":
        text = msg["text"].strip()
        if text in ("庫存", "查庫存", "我的庫存"):
            return await reply(token, inventory_text(user_id))
        items = core.parse_quick_add(text)
        if items:
            out = ["✅ 已入庫（期限為預估值，可再修正）"]
            for it in items:
                r = core.add_item(_conn, user_id, it["name"], it["qty"], it["unit"], "text")
                exp = r["expiry"].isoformat() if r["expiry"] else "未設期限"
                note = "" if r["known"] else "（未收錄品項，已以自訂入庫）"
                out.append(f"• {r['name']} {core.fmt_qty(r['qty'])}{r['unit']}｜預估到 {exp}{note}")
            return await reply(token, "\n".join(out))
        return await reply(token, "可以這樣輸入：\n買了雞蛋 10 顆、牛奶 1 瓶\n或輸入「庫存」查看目前庫存。\n也可以直接傳食材照片 📷")

    if msg["type"] == "image":
        path = await save_photo(msg["id"])
        _conn.execute("INSERT INTO photos(user_id,path) VALUES (?,?)", (user_id, str(path)))
        _conn.commit()
        return await reply(token, "📷 照片收到了！（辨識功能下一步接上，目前先存檔）")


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
