# CLAUDE.md — 防詐小幫手 LINE Bot

> 只放現況，更新時覆蓋。歷史見 `docs/PROGRESS.md`。

## 專案概要

LINE 防詐騙機器人：每日推播台灣詐騙新聞、AI 問答、圖片詐騙判斷。
Python 3.12 + Flask + gunicorn + APScheduler + Claude Haiku + PostgreSQL (Supabase)。
部署 Oracle Cloud Always Free VM（Ubuntu 24.04），Caddy 自動 HTTPS。
主要模組：`main.py`（入口）/ `bot/handler.py`（webhook）/ `ai/summarizer.py`（AI）/
`db/database.py`（DB）/ `crawler/base.py`（爬蟲）/ `scheduler/daily_job.py`（排程）

## 目前狀態（2026-12-12）

- **已上線穩定運行**，部署於 Oracle Cloud VM
- Webhook：https://scam-bot-tw.duckdns.org/callback
- VM：140.238.62.14（VM.Standard.E2.1.Micro, Always Free）
- DB：Supabase Tokyo，Session pooler，免費 500MB
- 排程：APScheduler 在 VM 上直接運行（爬蟲 3hr / 推播 08:00-09:00 / 清理 04:00）
- HTTPS：Caddy + Let's Encrypt 自動憑證
- GitHub：https://github.com/carson215079/line-scam-bot（公開，master）

## 待辦／未修

（無）

## 規則（使用者明確要求，不可改）

- **設計訴求：好維護、安全**，所有決策以此為準
- **不自動 commit**：完成後提建議訊息（Conventional Commits），待用戶確認
- **資安先行**：施作功能前先評估並說明資安風險，再動工
- **否決方案**：B（Render 付費 $7/月）用戶要免費；C（繼續修 cron-job）治標不治本——不要再提
- **DELETE 前人工驗證**：曾直接 DELETE 全庫永久誤刪合格文章。破壞性操作前必須列結果清單、人工確認
- **中文關鍵字用完整詞彙**，不用單字；排除詞不可無條件套用
- **安全網修法先想「條件長期不成立會怎樣」**——曾因過濾條件導致推播卡舊文

## 修改流程

1. 改程式碼（命名：變數 `camelCase` / 類別 `PascalCase` / 常數 `UPPER_SNAKE_CASE` / 檔案 `kebab-case`）
2. `pytest` 跑測試
3. `python main.py` 本地驗證
4. 完成後更新 `CLAUDE.md`（覆蓋）與 `docs/PROGRESS.md`（附加一筆），再 commit
5. 部署：`ssh ubuntu@140.238.62.14` → `cd line-scam-bot && git pull && sudo systemctl restart scam-bot`

## 注意事項

- **VM SSH**：`ssh -i <key> ubuntu@140.238.62.14`，金鑰在本機 Downloads
- **systemd 服務**：`scam-bot.service`（gunicorn）、`caddy.service`（HTTPS）
- **DuckDNS**：每 5 分鐘 cron 自動更新 IP，子網域 `scam-bot-tw`
- **ADMIN_KEY 在 Authorization header**（非 URL query），SQL 全參數化
- **關鍵字比對只碰標題**，不碰含 HTML 的 description（圖檔名曾誤觸「165」）
- **改連結格式前必須實測能開啟**——早期 fallback 產出必 400 的死連結
- **RSS 來源**：某媒體改版/失效時爬蟲跳過繼續跑，在 `crawler/base.py` 的 `TAIWAN_FEEDS` 增減
- 依賴審查用 `pip audit`（非 npm audit）
