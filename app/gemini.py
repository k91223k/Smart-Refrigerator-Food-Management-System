"""呼叫 Gemini（免費額度）辨識食材照片。使用 REST，不需額外套件。"""
import base64
import os

import httpx

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiError(Exception):
    """可直接回報給使用者的辨識錯誤訊息。"""


PROMPT = """你是冰箱食材辨識助手。請辨識照片中「可食用的食材或食品」，每種各列一筆。
規則：
- name：用繁體中文的常見名稱；若屬於以下標準名稱請直接使用：{catalog}
- qty：你數得出的數量（數字）；無法確定時填 1
- unit：常見量詞（顆、瓶、包、盒、條、把、片、袋、罐、塊、根、公斤）；不確定留空字串
- 容器、餐具、背景等非食材不要列出
- 照片中沒有任何食材就回傳空陣列"""

SCHEMA = {
    "type": "ARRAY",
    "items": {
        "type": "OBJECT",
        "properties": {
            "name": {"type": "STRING"},
            "qty": {"type": "NUMBER"},
            "unit": {"type": "STRING"},
        },
        "required": ["name", "qty", "unit"],
    },
}


def _detail(r) -> str:
    try:
        return str(r.json()["error"]["message"])[:200]
    except Exception:
        return r.text[:200]


async def recognize(image_bytes: bytes, catalog_names: list[str], mime: str = "image/jpeg") -> str:
    """回傳 Gemini 的 JSON 文字，交給 core.parse_gemini_json 解析。"""
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise GeminiError("尚未設定 GEMINI_API_KEY，請先在 .env 加入金鑰。")
    model = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
    body = {
        "contents": [{
            "parts": [
                {"text": PROMPT.format(catalog="、".join(catalog_names))},
                {"inline_data": {"mime_type": mime, "data": base64.b64encode(image_bytes).decode()}},
            ]
        }],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": SCHEMA,
            "temperature": 0.2,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(API.format(model=model), headers={"x-goog-api-key": key}, json=body)
    except httpx.HTTPError:
        raise GeminiError("連線辨識服務失敗，請稍後再試。")
    if r.status_code != 200:
        detail = _detail(r)
        print(f"[gemini] model={model} status={r.status_code} detail={detail}", flush=True)
        if r.status_code == 429:
            raise GeminiError("辨識額度暫時用完（免費額度限制），請稍後再試，或先用文字輸入。")
        raise GeminiError(f"辨識失敗（{r.status_code}，模型：{model}）\n{detail}")
    try:
        return r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, ValueError):
        raise GeminiError("這張照片無法辨識，請換一張更清楚的照片。")
