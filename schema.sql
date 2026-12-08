-- 智慧食材與健康管理系統 Schema v0.1（SQLite，免費、零設定）
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  line_user_id  TEXT UNIQUE NOT NULL,
  created_at    TEXT DEFAULT (datetime('now'))
);

-- 食材標準資料表（含別名對齊、保存天數、過敏原標籤）
CREATE TABLE IF NOT EXISTS food_catalog (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  name            TEXT UNIQUE NOT NULL,
  aliases         TEXT DEFAULT '',          -- 以 | 分隔
  category        TEXT NOT NULL,            -- 蔬菜/蛋奶/肉品/水果/主食/海鮮/豆製品/辛香料
  default_storage TEXT NOT NULL CHECK (default_storage IN ('room','fridge','freezer')),
  days_room       INTEGER,
  days_fridge     INTEGER,
  days_freezer    INTEGER,
  allergens       TEXT DEFAULT ''           -- 以 | 分隔，例：蛋|奶
);

-- 庫存（期限為「預估值」，可人工修正）
CREATE TABLE IF NOT EXISTS inventory (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id       INTEGER NOT NULL REFERENCES users(id),
  food_id       INTEGER REFERENCES food_catalog(id),   -- 找不到標準品項時為 NULL
  name          TEXT NOT NULL,
  qty           REAL NOT NULL,
  unit          TEXT DEFAULT '',
  storage       TEXT NOT NULL DEFAULT 'fridge',
  start_date    TEXT NOT NULL,
  expiry_date   TEXT,
  source        TEXT NOT NULL,              -- photo/text/barcode/receipt/manual
  status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','used','discarded')),
  created_at    TEXT DEFAULT (datetime('now'))
);

-- 庫存異動歷程（驗收：資料庫正確記錄庫存異動）
CREATE TABLE IF NOT EXISTS inventory_log (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  inventory_id  INTEGER REFERENCES inventory(id),
  user_id       INTEGER NOT NULL,
  action        TEXT NOT NULL,              -- add/use/adjust/discard
  delta_qty     REAL,
  note          TEXT,
  created_at    TEXT DEFAULT (datetime('now'))
);

-- 個人偏好（愛吃／不吃／過敏）— 延伸功能先建表
CREATE TABLE IF NOT EXISTS preferences (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id   INTEGER NOT NULL REFERENCES users(id),
  kind      TEXT NOT NULL CHECK (kind IN ('like','dislike','allergy','goal')),
  value     TEXT NOT NULL,
  UNIQUE (user_id, kind, value)
);

-- 照片紀錄（辨識前先存檔，第二步接辨識）
CREATE TABLE IF NOT EXISTS photos (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users(id),
  path       TEXT NOT NULL,
  created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_inv_user_status ON inventory(user_id, status);
CREATE INDEX IF NOT EXISTS idx_inv_expiry ON inventory(expiry_date);

-- 待確認清單（照片辨識後，等使用者按「全部入庫」）
CREATE TABLE IF NOT EXISTS pending_items (
  user_id    INTEGER PRIMARY KEY REFERENCES users(id),
  payload    TEXT NOT NULL,              -- JSON：[{name, qty, unit}]
  source     TEXT NOT NULL DEFAULT 'photo',
  created_at TEXT DEFAULT (datetime('now'))
);
