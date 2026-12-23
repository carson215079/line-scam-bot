# 防詐小幫手 LINE Bot

一個結合 AI 與新聞爬蟲的 LINE 防詐騙機器人。每日自動抓取詐騙相關新聞、用 AI 整理重點推播給用戶，並支援關鍵字問答與圖片詐騙判斷。

---

## 功能特色

| 功能 | 說明 |
|---|---|
| 🔍 **關鍵字問答** | 傳入詐騙關鍵字，AI 從資料庫整理相關案例並提供防範建議；整句搜不到時自動萃取關鍵詞重搜 |
| 🖼️ **圖片判斷** | 傳送可疑截圖，Claude Vision 判斷是否為詐騙（限私訊） |
| 🚨 **緊急流程** | 用戶表示已匯款或被騙時，立即提供 165、銀行、保留證據等固定步驟 |
| 📰 **每日推播** | 每天早上 9:00 自動推播最新詐騙資訊，合併成一則可左右滑動的卡片 |
| 🎨 **卡片介面** | 回覆以卡片呈現，附一鍵撥打 165 與底部選單；卡片無法顯示時自動改送純文字 |
| 🕷️ **自動爬蟲** | 每 3 小時從台灣媒體 RSS（中央社/自由/ETtoday）抓取，關鍵字過濾詐騙新聞 |
| 🤖 **AI 摘要** | 抓取文章內文，AI 讀全文生成易懂的標題與摘要 |
| 🔁 **推播去重** | 標題相似度 + AI 語意去重，不同來源報同一件事也只推一則 |
| 💬 **多輪對話** | 儲存對話歷史，支援上下文延續（私訊與群組分開）；30 天自動清理 |
| 👥 **群組支援** | 加入群組後，@TAG 機器人即可查詢 |
| 🛡️ **防濫用限額** | 每人每 24 小時 30 則、全體 300 則上限，超額不呼叫 AI |
| 🔒 **隱私保護** | 加好友時告知資料用途；傳「刪除我的資料」並確認，或封鎖即刪除；對話約 30 天自動清除 |
| 💾 **容量保護** | DB 達 400MB 時自動刪除最舊 20% 文章 |

---

## 技術棧

| 項目 | 技術 |
|---|---|
| 語言 | Python 3.12 |
| Web Framework | Flask + gunicorn |
| LINE SDK | line-bot-sdk v3 |
| AI 模型 | Claude Haiku (`claude-haiku-5-5`) |
| 資料庫 | PostgreSQL (psycopg3) — Supabase |
| 排程 | APScheduler（VM 常駐） |
| 部署 | Oracle Cloud Always Free VM（Ubuntu 24.04） |
| HTTPS | Caddy + Let's Encrypt + DuckDNS |

---

## 專案結構

```
Linebot/
├── main.py                      # 入口，Flask app + 排程啟動
├── config.py                    # 可調設定（模型、限額、排程時間、新聞來源）
├── requirements.txt
├── .env                         # 環境變數（不進版控）
│
├── bot/
│   ├── handler.py               # LINE Webhook 處理
│   ├── cards.py                 # LINE 卡片版面與文案
│   └── emergency.py             # 受害緊急流程（固定規則與文字）
│
├── ai/
│   └── summarizer.py            # AI 功能（摘要 / 問答 / 圖片分析 / 語意去重）
│
├── db/
│   └── database.py              # 資料庫操作
│
├── crawler/
│   └── base.py                  # 台灣媒體 RSS 爬蟲（關鍵字過濾）+ 內文抓取
│
├── scheduler/
│   └── daily_job.py             # 定時爬蟲 + 每日推播（去重）+ 每日清理（對話/容量）
│
├── deploy/
│   ├── scam-bot.service         # systemd 服務設定
│   ├── Caddyfile                # Caddy 反向代理範本
│   └── setup.sh                 # VM 一鍵部署腳本
│
├── assets/                      # 底部選單圖片與原稿
│
└── scripts/
    ├── setup_rich_menu.py       # 套用 / 移除 LINE 底部選單
    ├── run_tasks.py             # 手動任務腳本（爬蟲/推播/清理）
    └── remigrate_articles.py    # 舊文章重整（抓內文 + 重寫摘要）
```

---

## 資料庫 Tables

| Table | 說明 |
|---|---|
| `articles` | 爬蟲文章（標題、摘要、URL、來源）|
| `users` | LINE 用戶 ID |
| `conversations` | 對話歷史（支援多輪對話）|

---

## 核心流程

### 爬蟲（每 3 小時）
```
台灣媒體 RSS（中央社/自由/ETtoday）→ 關鍵字過濾詐騙新聞
→ 確認是新文章（避免重複耗費 API）→ 抓取內文 → AI 讀全文寫標題+摘要
→ 存入 DB（URL 唯一，自動擋重複；來源即真實網址，免解碼）
```

### 用戶傳文字
```
LINE Webhook → 檢查每日限額 → 搜尋 DB（落空則 AI 萃取關鍵詞重搜）
→ AI 整理回覆 → 兩張卡片（AI 內容 + 相關新聞）
```

### 用戶傳圖片（私訊限定）
```
LINE Webhook → 檢查每日限額 → 下載圖片 → Claude Vision 分析
→ 判斷是否詐騙 + 萃取關鍵字 → 搜尋 DB → 回覆
```

### 每日排程（APScheduler on VM）
```
每 3 小時     爬取台灣媒體 RSS
09:00        推播最新 5 篇文章（標題相似度 + AI 語意去重，不重複）
04:00        清理 30 天前舊對話 + 容量超標時刪最舊文章
```

> 回覆一律優先用 reply（免費）；若 reply token 逾時失效，自動改用 push 補送。

---

## 環境變數

於 VM 的 `/home/ubuntu/line-scam-bot/.env` 設定：

```
LINE_CHANNEL_ACCESS_TOKEN    # LINE Messaging API Token
LINE_CHANNEL_SECRET          # LINE Channel Secret
ANTHROPIC_API_KEY            # Anthropic API Key
DATABASE_URL                 # PostgreSQL 連線字串（Supabase Session pooler）
ADMIN_KEY                    # 管理端點的存取密碼（建議長隨機字串）
```

---

## 本機開發

```bash
# 安裝依賴
pip install -r requirements.txt

# 複製 .env.example 為 .env 並填入環境變數

# 啟動（本機預設不啟動爬蟲與推播；要啟動請設 ENABLE_SCHEDULER=true）
python main.py
```

### 測試

```bash
pip install -r requirements-dev.txt
pytest
```

測試不會連到 `.env` 的正式資料庫。資料庫測試需另外用 `TEST_DATABASE_URL` 指定測試用 PostgreSQL，未指定則略過。

---

## 部署

部署於 Oracle Cloud Always Free VM，透過 git pull 更新：

```
本機修改 → git push → SSH 進 VM → git pull → venv/bin/pip install -U --upgrade-strategy eager -r requirements.txt
→ sudo systemctl restart scam-bot
```

---

## 特殊指令

| 指令 | 說明 |
|---|---|
| `統計` | 查詢資料庫文章數、用戶數、最新入庫時間、DB 容量 |
| `使用說明` | 查看用法 |
| `被騙怎麼辦`、`我已經匯款` | 顯示緊急處理步驟（不呼叫 AI、不計次）|
| `隱私`、`隱私說明` | 查看資料如何使用與保存 |
| `刪除我的資料`（限私訊）| 確認後刪除使用者代碼與所有對話 |
| `GET /admin/remigrate`（需 Authorization header）| 觸發舊資料重新整理（抓內文 + 重寫摘要）|

---

## 專案花費

除 Anthropic API 外，所有服務（Oracle Cloud / Supabase / DuckDNS / LINE / GitHub）皆為免費方案。

| 階段 | 費用 |
|---|---|
| **開發（一次性）** | 約 USD $5（Anthropic API 儲值）|
| **維護（每月）** | 5 人內約 TWD 10 元以內（僅 Anthropic API 依用量計費）|

- Anthropic 為預付制，餘額用完即停，不會自動扣款（未開 Auto-recharge 時）
- 已設每人每日 30 則上限，防止 API 額度被濫用

> 詳細分項與各用戶規模估算見 [`專案花費.txt`](專案花費.txt)
