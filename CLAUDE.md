# CLAUDE.md — 防詐小幫手 LINE Bot

> 只放現況，更新時覆蓋。歷史見 `docs/PROGRESS.md`。

## 專案概要

LINE 防詐騙機器人：每日推播台灣詐騙新聞、AI 問答、圖片詐騙判斷。
Python 3.12 + Flask + gunicorn + APScheduler + Claude Haiku + PostgreSQL (Supabase)。
部署 Oracle Cloud Always Free VM（Ubuntu 24.04），Caddy 自動 HTTPS。
主要模組：`main.py`（入口）/ `config.py`（可調設定）/ `bot/emergency.py`（受害緊急流程）/ `bot/handler.py`（webhook）/ `bot/cards.py`（LINE 卡片版面與文案）/ `ai/summarizer.py`（AI）/
`db/database.py`（DB）/ `crawler/base.py`（爬蟲）/ `scheduler/daily_job.py`（排程）

## 目前狀態（2026-12-24）

- **已上線穩定運行**，部署於 Oracle Cloud VM
- Webhook：https://scam-bot-tw.duckdns.org/callback
- VM：VM.Standard.E2.1.Micro, Always Free（IP 不寫進公開 repo，見本機 SSH config）
- DB：Supabase Tokyo，Session pooler，免費 500MB
- 排程：APScheduler 在 VM 上直接運行（爬蟲 3hr / 推播 09:00，09-12 點間重啟會補推 / 清理 04:00）
- HTTPS：Caddy + Let's Encrypt 自動憑證
- 全專案檢視第一批修正（群組隱私、限額、AI 逾時、測試隔離、補推播）已於 2026-12-23 部署，LINE 私訊與群組實測正常
- 第二批修正（資料刪除與隱私告知、連結 / 去重 / 重送錯誤、日誌、容量保護、斷線啟動、套件、Haiku 5.5）已於 2026-12-23 部署，LINE 實測正常
- 第三批修正（受害緊急流程、圖片警語、請求大小上限、DB 強制加密、設定集中）已於 2026-12-24 01:59 部署，服務回應正常
- 介面改版（卡片式回覆與推播、底部選單、刪除前確認）已寫好並通過測試與 LINE 官方格式驗證，**尚未 commit、尚未部署**
- GitHub：https://github.com/carson215079/line-scam-bot（公開，master）

## 待辦／未修

1. 確認 2026-12-24 09:00 推播正常（三批修正後首次線上推播；12-23 的推播是舊版發出的，不能當作驗證）
2. 於 LINE 實測第三批：「統計」（確認資料庫加密連線）、「我剛匯款了」、傳圖片
3. 09:00 推播確認後部署介面改版，接著在 VM 執行 `venv/bin/python scripts/setup_rich_menu.py --apply` 啟用底部選單，並用手機實測（含「撥打 165」按鈕）
4. LINE 名稱「防詐專家」與程式自稱「防詐小幫手」不一致：待使用者至 LINE 後台修改
5. LINE 免費額度每月 200 則、按人數計，約 7 位好友就超過（2026-12-24 查詢：本月已用 26 則）
6. `deploy/setup.sh` 的防火牆段落仍用 UFW，但 VM 實際用 iptables；待取得 VM 實際設定後對齊

## 規則（使用者明確要求，不可改）

- **設計訴求：好維護、安全**，所有決策以此為準
- **不自動 commit**：完成後提建議訊息（Conventional Commits），待用戶確認
- **資安先行**：施作功能前先評估並說明資安風險，再動工
- **否決方案**：B（Render 付費 $7/月）用戶要免費；C（繼續修 cron-job）治標不治本——不要再提
- **DELETE 前人工驗證**：曾直接 DELETE 全庫永久誤刪合格文章。破壞性操作前必須列結果清單、人工確認
- **私訊與群組的對話歷史必須分開**（`chat_id`），群組未 @ 機器人的成員不得記錄
- **受害緊急步驟用固定文字，不可改由 AI 產生**；AI、DB 故障或超過限額時也必須回覆，判斷寧可多提醒
- **圖片沒判斷為詐騙時，不可用綠色、勾勾或「安全」字樣**，警語固定放在最上面
- **中文關鍵字用完整詞彙**，不用單字；排除詞不可無條件套用
- **安全網修法先想「條件長期不成立會怎樣」**——曾因過濾條件導致推播卡舊文

## 修改流程

1. 改程式碼（命名：變數 `camelCase` / 類別 `PascalCase` / 常數 `UPPER_SNAKE_CASE` / 檔案 `kebab-case`）
2. `pytest` 跑測試（不會連正式庫；資料庫測試需設 `TEST_DATABASE_URL`，可用 Docker 開臨時 `postgres:16`，連線字串要加 `?sslmode=disable`）
3. `python main.py` 本地驗證（不啟動爬蟲與推播，但 `.env` 的資料庫仍是正式庫）
4. 完成後更新 `CLAUDE.md`（覆蓋）與 `docs/PROGRESS.md`（附加一筆），再 commit
5. 部署：`ssh scam-bot` → `cd ~/line-scam-bot && git pull && venv/bin/pip install -U --upgrade-strategy eager -r requirements.txt && sudo systemctl restart scam-bot`

## 注意事項

- **VM SSH**：`ssh scam-bot`（別名設定在本機 SSH config；金鑰位置不寫進公開 repo）
- **systemd 服務**：`scam-bot.service`（gunicorn）、`caddy.service`（HTTPS）
- **DuckDNS**：每 5 分鐘 cron 自動更新 IP，子網域 `scam-bot-tw`
- **排程開關**：gunicorn 預設啟動、`python main.py` 預設不啟動；`ENABLE_SCHEDULER=true/false` 可強制指定
- **限額**：每人 30 則、全體 300 則 / 24 小時；限額、模型、推播時間、新聞來源、保存天數都在 `config.py`
- **刪除用戶資料**（`delete_user_data`）會保留 24 小時去識別化次數，否則反覆刪除可繞過限額，不可省略
- **AI 呼叫一律走 `ai/summarizer.py` 的 `_ask()`**；換模型或改提示詞後要用真實 API 實測（曾把用戶問句直接當問題回答，模擬測試抓不到）
- **改卡片只改 `bot/cards.py`**：每張卡片都要附同內容純文字（LINE 拒收時備援）；會代替用戶發話的按鈕不可放在群組；新增卡片要加進 `tests/test_cards.py` 的 `all_replies()`
- **底部選單**：原稿 `assets/rich-menu.html`，會影響所有好友，須在程式部署後才套用；`--remove` 可移除
- **看日誌**：VM 上 `journalctl -u scam-bot -f`；程式用 `logging`，不用 `print`，且不可記錄用戶訊息內容
- **ADMIN_KEY 在 Authorization header**（非 URL query），SQL 全參數化
- **關鍵字比對只碰標題**，不碰含 HTML 的 description（圖檔名曾誤觸「165」）
- **改連結格式前必須實測能開啟**——早期 fallback 產出必 400 的死連結
- **RSS 來源**：某媒體改版/失效時爬蟲跳過繼續跑，在 `config.py` 的 `TAIWAN_FEEDS` 增減
- 依賴審查用 `pip audit`（非 npm audit）
