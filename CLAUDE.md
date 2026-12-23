# CLAUDE.md — 防詐小幫手 LINE Bot

> 只放現況，更新時覆蓋。歷史見 `docs/PROGRESS.md`。

## 專案概要

LINE 防詐騙機器人：每日推播台灣詐騙新聞、AI 問答、圖片詐騙判斷。
Python 3.12 + Flask + gunicorn + APScheduler + Claude Haiku + PostgreSQL (Supabase)。
部署 Oracle Cloud Always Free VM（Ubuntu 24.04），Caddy 自動 HTTPS。
主要模組：`main.py`（入口）/ `bot/handler.py`（webhook）/ `ai/summarizer.py`（AI）/
`db/database.py`（DB）/ `crawler/base.py`（爬蟲）/ `scheduler/daily_job.py`（排程）

## 目前狀態（2026-12-23）

- **已上線穩定運行**，部署於 Oracle Cloud VM
- Webhook：https://scam-bot-tw.duckdns.org/callback
- VM：140.238.62.14（VM.Standard.E2.1.Micro, Always Free）
- DB：Supabase Tokyo，Session pooler，免費 500MB
- 排程：APScheduler 在 VM 上直接運行（爬蟲 3hr / 推播 09:00，09-12 點間重啟會補推 / 清理 04:00）
- HTTPS：Caddy + Let's Encrypt 自動憑證
- 全專案檢視第一批修正（群組隱私、限額、AI 逾時、測試隔離、補推播）已寫好並通過全部測試，**尚未部署**
- GitHub：https://github.com/carson215079/line-scam-bot（公開，master）

## 待辦／未修

1. 部署第一批修正（啟動時會自動新增 `conversations.chat_id` 欄位，可安全回退舊版）
2. 隱私：封鎖機器人後未刪 user_id、無「刪除我的資料」指令、未告知訊息會送 Anthropic 並保存 30 天
3. 功能錯誤：連結訊息超過 300 字被切斷；`title_exists` 比對到 AI 改寫後的標題而失效；AI 選文編號重複會推兩次；LINE 重送事件會重複回覆
4. 容量保護：DELETE 後 `pg_database_size` 不一定變小，超標後可能每天再刪 20%
5. LINE 免費額度：台灣免費方案每月 200 則、按人數計，約 7 位好友就超過（待至後台確認）
6. 維運：AI 失敗無日誌、`print` 在 systemd 下延遲、DB 斷線時服務無法啟動、套件版本過舊未鎖定
7. 模型 Haiku 4.5 已過官方保證期（2026-10-15）；換 Haiku 5.5 要連同思考模式與回應解析一起調整
8. 改善：已匯款的緊急應對流程、圖片「否」加註警語、設定集中管理、請求大小上限、DB 強制 SSL、`setup.sh` 與實際 VM 不符、公開 repo 含 VM IP

## 規則（使用者明確要求，不可改）

- **設計訴求：好維護、安全**，所有決策以此為準
- **不自動 commit**：完成後提建議訊息（Conventional Commits），待用戶確認
- **資安先行**：施作功能前先評估並說明資安風險，再動工
- **否決方案**：B（Render 付費 $7/月）用戶要免費；C（繼續修 cron-job）治標不治本——不要再提
- **DELETE 前人工驗證**：曾直接 DELETE 全庫永久誤刪合格文章。破壞性操作前必須列結果清單、人工確認
- **私訊與群組的對話歷史必須分開**（`chat_id`），群組未 @ 機器人的成員不得記錄
- **中文關鍵字用完整詞彙**，不用單字；排除詞不可無條件套用
- **安全網修法先想「條件長期不成立會怎樣」**——曾因過濾條件導致推播卡舊文

## 修改流程

1. 改程式碼（命名：變數 `camelCase` / 類別 `PascalCase` / 常數 `UPPER_SNAKE_CASE` / 檔案 `kebab-case`）
2. `pytest` 跑測試（不會連正式庫；資料庫測試需設 `TEST_DATABASE_URL`，可用 Docker 開臨時 `postgres:16`）
3. `python main.py` 本地驗證（不啟動爬蟲與推播，但 `.env` 的資料庫仍是正式庫）
4. 完成後更新 `CLAUDE.md`（覆蓋）與 `docs/PROGRESS.md`（附加一筆），再 commit
5. 部署：`ssh ubuntu@140.238.62.14` → `cd line-scam-bot && git pull && sudo systemctl restart scam-bot`

## 注意事項

- **VM SSH**：`ssh -i <key> ubuntu@140.238.62.14`，金鑰在本機 Downloads
- **systemd 服務**：`scam-bot.service`（gunicorn）、`caddy.service`（HTTPS）
- **DuckDNS**：每 5 分鐘 cron 自動更新 IP，子網域 `scam-bot-tw`
- **排程開關**：gunicorn 預設啟動、`python main.py` 預設不啟動；`ENABLE_SCHEDULER=true/false` 可強制指定
- **限額**：每人 30 則、全體 300 則 / 24 小時（`bot/handler.py` 的 `DAILY_MESSAGE_LIMIT`、`GLOBAL_DAILY_LIMIT`）
- **ADMIN_KEY 在 Authorization header**（非 URL query），SQL 全參數化
- **關鍵字比對只碰標題**，不碰含 HTML 的 description（圖檔名曾誤觸「165」）
- **改連結格式前必須實測能開啟**——早期 fallback 產出必 400 的死連結
- **RSS 來源**：某媒體改版/失效時爬蟲跳過繼續跑，在 `crawler/base.py` 的 `TAIWAN_FEEDS` 增減
- 依賴審查用 `pip audit`（非 npm audit）
