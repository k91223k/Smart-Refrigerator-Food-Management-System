# 智慧食材與健康管理系統 — 第一步：LINE Bot 基礎 + 資料庫 + 文字快速入庫

全部免費：LINE Messaging API（免費方案）、SQLite、Python/FastAPI、Cloudflare Tunnel（開發用）。

## 這一步完成後你會有
- LINE 傳「買了雞蛋 10 顆、牛奶 1 瓶」→ 自動對齊標準食材、預估期限、寫入庫存與異動紀錄
- 傳「庫存」→ 依期限排序列出
- 傳照片 → 先存檔（第二步再接辨識）

## 操作步驟

### 1. 建立 LINE 官方帳號與 Messaging API（約 10 分鐘）
1. 到 https://developers.line.biz/ 用 LINE 帳號登入 → Create a new provider
2. Create a Messaging API channel（會一併建立官方帳號）
3. 在 channel 頁面取得：
   - Basic settings → **Channel secret**
   - Messaging API → **Channel access token (long-lived)** → Issue
4. Messaging API → **Auto-reply messages 關閉**、**Greeting 可關閉**（避免干擾 Bot 回覆）
5. 用手機掃 Messaging API 頁的 QR code 加 Bot 為好友

### 2. 本機啟動
```bash
cd smart-food
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # 填入 Channel secret / access token
uvicorn app.main:app --reload --port 8000
```
瀏覽器開 http://localhost:8000 看到 {"status":"ok"} 即成功。

### 3. 開對外網址（免費，免註冊）
另開一個終端機（需先安裝 cloudflared：https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/）
```bash
cloudflared tunnel --url http://localhost:8000
```
會得到 `https://xxxx.trycloudflare.com`。（也可用 ngrok 免費版）

### 4. 設定 Webhook
LINE Developers → Messaging API → Webhook URL 填 `https://xxxx.trycloudflare.com/callback` → Verify（要顯示 Success）→ 開啟 **Use webhook**。
> 每次重開 cloudflared 網址會變，要重貼。正式 Demo 前再改部署到固定主機。

### 5. 測試
在 LINE 傳：
- `買了雞蛋 10 顆、牛奶 1 瓶`
- `排骨 2 公斤，彩椒 3 顆`
- `庫存`
- 隨便傳一張食材照片

## 檔案說明
| 檔案 | 用途 |
| --- | --- |
| schema.sql | 資料表：users、food_catalog、inventory、inventory_log、preferences、photos |
| foods.csv | 21 種常見食材種子資料（別名、保存天數、過敏原標籤） |
| app/core.py | 解析、入庫、期限估算（無外部依賴，可單獨測試） |
| app/main.py | LINE Webhook（簽章驗證、回覆、存照片） |

## 注意
- foods.csv 的保存天數是**暫定參考值**，請對照權威資料（如食藥署、農業部、冷藏冷凍保存指南）校正後再當正式標準，並在報告中標註出處。
- 免費 LINE 方案「主動推播」有每月則數上限（以官方當前方案為準）；回覆訊息（reply）不受此限。第三階段做期限提醒時要留意。
- `.env` 與 `data/` 已列入 .gitignore，不要上傳 GitHub。

## 下一步（第二步）
接 Gemini 免費額度做多物件辨識 → 回傳 LINE 確認卡片（Flex Message / Quick Reply）→ 一鍵入庫。
