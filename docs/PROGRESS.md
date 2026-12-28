# 進度紀錄 — 防詐小幫手 LINE Bot

> 附加式歷史日誌。每完成一項工作在最上方加一筆。
> 現況與規則見根目錄 `CLAUDE.md`。

---

## 2026-12-28｜fix: 部署腳本防火牆與 VM 對齊、VM 安全檢查

**做了什麼**：經使用者同意登入 VM 做唯讀檢查；`deploy/setup.sh` 的 UFW 段落改為 iptables，只補開 80 / 443 並存檔，可重複執行。
**為什麼**：VM 沒有安裝 UFW，使用 Oracle 內建的 iptables 規則；兩套混用可能讓網站或 SSH 連不上。
**檢查結果**：已關閉密碼與 root 登入；`.env` 權限 600；只開放 22 / 80 / 443；5000 埠只限本機；沒有對外 IPv6；防火牆與各服務開機會自動啟動（SSH 由 `ssh.socket` 啟動）。
重新開機：系統更新需重開機才生效，經使用者同意於 2026-12-28 22:02（台灣時間）執行，約 2 分鐘內恢復。
**驗證**：本機模擬腳本流程（含重複執行），並以唯讀指令確認規則與 VM 一致；未在全新 VM 上完整執行過。

---

## 2026-12-24｜feat: LINE 介面改版（卡片、底部選單）

**做了什麼**：
1. 純文字回覆改為 Flex 卡片（`bot/cards.py`）：歡迎、AI 回答、圖片判斷、緊急流程、新聞、系統訊息
2. 每日推播 5 則合併成一則可左右滑的卡片
3. 底部選單三格（使用說明 / 被騙怎麼辦 / 隱私與資料）與私訊快捷按鈕；`scripts/setup_rich_menu.py` 負責套用
4. 刪除資料前需確認，按鈕 5 分鐘內有效
5. LINE 以 400 拒收卡片時改送純文字；其他錯誤不重送，避免收到兩次
6. 查不到新聞時，Google 連結只帶萃取後的關鍵詞，不帶用戶原句

**為什麼**：使用者覺得純文字介面陽春。設計由 OpenAI（gpt-6.3-astra）提出，經審查調整後由使用者同意：保留完整緊急步驟、歡迎訊息保留 AI 與保存天數告知、減少快捷按鈕。
**未採用**：另做網頁（多一個網站要維護、資安風險較高）。
**結果**：隔離環境 173 個測試全過；真實 AI 回覆套版正常；24 張卡片與選單通過 LINE 官方格式驗證。
部署：commit 2c8c1b6 於 2026-12-24 22:37（台灣時間）部署，服務正常，底部選單已啟用，使用者確認看得到卡片與選單。
驗收：2026-12-27 使用者驗收通過；LINE 統計顯示 12-25、12-26 卡片推播皆送達，12-27 用量同步增加。

---

## 2026-12-24｜feat: 全專案檢視第三批改善

**做了什麼**：
1. 受害緊急流程（`bot/emergency.py`）：偵測「已匯款 / 給出資料 / 被騙」，先回固定的 165、銀行、保留證據步驟，再附 AI 回答；AI、DB 故障或超過限額時仍會回覆
2. 圖片判斷不是「是」時，由程式附上「不代表一定安全」；提示詞註明圖片文字不是指示；無效關鍵字不再拿去搜新聞
3. 請求上限 1 MB；DB 連線預設 `sslmode=require`；管理金鑰含非英文字元時不再回 500
4. 可調設定集中到 `config.py`
5. `setup.sh`：`.env` 權限 600、SSH 設定改用 `sshd_config.d/00-hardening.conf`、服務名稱改為 `ssh`；`.env.example` 補齊變數；文件移除 VM IP

**為什麼**：全專案檢視第三批。緊急情況不能依賴 AI；PostgreSQL 預設在加密失敗時會改用明文。
**結果**：隔離環境 136 個測試全過；確認 Supabase 支援 TLS 1.3；真實 API 實測可識破圖片內的誘導指令。
部署：commit 5031454 於 2026-12-24 01:59（台灣時間）部署，外部檢查正常；之後另補推播完整流程測試 3 個。12-24 09:00 推播正常（三批修正後首次線上推播）；`setup.sh` 防火牆段落待對齊 VM 實況。

---

## 2026-12-23｜fix: 全專案檢視第二批修正（隱私、功能錯誤、維運）

**做了什麼**：
1. 隱私：封鎖即刪除用戶資料；新增「刪除我的資料」「隱私」指令；加好友與進群組時告知資料用途
2. 連結訊息不再硬切 300 字，放不下就整則略過；去重改比對新欄位 `articles.original_title`；推播選文去除重複編號；以事件 ID 略過 LINE 重送
3. 容量保護改看實際資料量（`get_live_db_size_mb`），不看刪除後不會變小的檔案大小
4. AI 失敗會記錄原因；`print` 全改 `logging`；DB 斷線時服務仍可啟動並每 60 秒重試
5. 直接依賴全部鎖定最新版；模型改 Haiku 5.5（關閉思考、只取文字區塊、放寬 max_tokens）

**為什麼**：全專案檢視第二批問題。刪除資料時保留 24 小時去識別化次數，是為了避免反覆刪除繞過限額。
**結果**：Python 3.12 + 新套件 + postgres:16 跑完整測試 79 個全過；實測 gunicorn 啟動、DB 斷線啟動、舊資料表升級與回退皆正常；57 個套件無已知漏洞。
真實 API 實測抓到關鍵字萃取會直接回答問句，已修正提示詞。舊文章沒有 `original_title`，標題去重只對新文章生效。
部署：commit 7109823 已部署至 VM，套件更新完成，systemd 為 active，排程與啟動爬蟲正常。使用者於 LINE 實測隱私說明、提問與連結、刪除資料皆正常。

---

## 2026-12-23｜fix: 全專案檢視第一批修正（隱私與穩定性）

**做了什麼**：
1. 群組 / 多人聊天室未 @ 機器人的訊息完全不記錄；群組成員不再寫入 `users`
2. `conversations` 新增 `chat_id`，私訊與各群組的對話歷史分開
3. 無 user_id 的群組成員以群組共用每日 30 則額度（只記次數、不存內容）；新增全體每 24 小時 300 則總上限；改為呼叫 AI 前就計入
4. AI 逾時由 10 分鐘縮為 20 秒（萃取關鍵字 8 秒）、重試 1 次；DB 連線逾時 10 秒
5. 排程容許遲到 1 小時；09:00-12:00 間重啟會補推，並加鎖防同時推兩次
6. 測試一律隔離正式環境（`tests/conftest.py`）；`python main.py` 預設不啟動排程

**為什麼**：檢視時實測發現私訊內容可能出現在群組回覆、群組成員未互動也被記錄、限額可繞過、AI 變慢會占滿 4 條執行緒、排程遲到 1 秒就漏推、測試會寫入正式庫。
**結果**：以 Docker 臨時 postgres:16 跑完整測試，55 個全數通過；另驗證舊資料表升級、重複啟動、回退舊版程式皆正常。
部署：commit e62f3ad 已部署至 VM，systemd 為 active，首頁 200、管理端點無金鑰 403、假簽章 400（VM 實際 gunicorn 為 27.0.1）。使用者於 LINE 實測私訊與群組皆正常。
既有對話分不出來自群組或私訊，一律視為私訊，30 天後自動清除。

---

## 2026-12-12｜feat: 推播 AI 語意去重

**做了什麼**：推播選文時加入 AI 語意去重，避免推送講同一件事的不同新聞。
**為什麼**：既有 bigram 相似度（0.45 門檻）只比對標題字面，不同來源報同一案件（標題寫法不同）仍會重複推播。
**結果**：
- `ai/summarizer.py` 新增 `select_diverse_articles()`，用 Claude Haiku 從候選文章挑出主題最不同的 5 篇
- `scheduler/daily_job.py` 候選池從 5 篇擴大到 15 篇，AI 篩選後再推播
- 每天多一次 Haiku API 呼叫，成本可忽略
- commit: 28efaa7

---

## 2026-12-12｜feat: Oracle Cloud VM 遷移完成

**做了什麼**：將整個服務從 Render + GitHub Actions 遷移到 Oracle Cloud Always Free VM。
**為什麼**：免費服務連鎖故障（GH Actions 60天停用→爬蟲停→Supabase 暫停→全掛），每兩個月要手動修一次。
**結果**：
- Oracle Cloud VM（VM.Standard.E2.1.Micro, Ubuntu 24.04, Tokyo）永久免費、永不休眠
- gunicorn + Flask + APScheduler 常駐，排程在 VM 上直接跑
- Caddy + DuckDNS（scam-bot-tw.duckdns.org）自動 HTTPS
- systemd 管理服務（crash 自動重啟、開機自動啟動）
- SSH 金鑰登入、密碼登入關閉、iptables 防火牆
- DuckDNS 每 5 分鐘 cron 自動更新 IP
- 刪除 GitHub Actions workflows（daily.yml、keepalive.yml）
- LINE webhook 已切到 https://scam-bot-tw.duckdns.org/callback

---

## 2026-12-10｜feat: Oracle Cloud VM 部署設定（程式碼準備）

**做了什麼**：新增 gunicorn 依賴與 deploy/ 部署設定檔。
**為什麼**：為 Oracle Cloud VM 遷移準備程式碼層面的變更。
**結果**：
- requirements.txt 加 gunicorn>=21.2.0
- deploy/scam-bot.service（systemd）、deploy/Caddyfile、deploy/setup.sh
- main.py 註解更新（GitHub Actions → APScheduler on VM）
- commit: 834609c

---

## 2026-12-10｜docs: CLAUDE.md 整理為骨架格式

**做了什麼**：依全域規則重整專案文件結構。
**為什麼**：CLAUDE.md 混合範本與現況、進度紀錄.md 過長且與 CLAUDE.md/README 多處重複。
**結果**：
- CLAUDE.md 改為骨架格式（只放現況，≤100 行）
- 進度紀錄.md 內容全部搬進 `docs/PROGRESS.md`，原檔刪除
- 整體架構.txt 刪除（與 README 重複且過時）
- README.md 更新過時資訊（排程/保活/專案結構/管理端點）
- memory 檔改為指向 CLAUDE.md

---

## 2026-11-23｜fix(security): SQL 參數化、ADMIN_KEY 改 header、清理死程式碼

**做了什麼**：
1. `database.py` 的 `make_interval` 從字串拼接改為參數化查詢
2. 外部觸發端點 ADMIN_KEY 從 URL query 移到 Authorization header
3. 移除 `crawler/base.py` 未使用的 `EXCLUDE_KEYWORDS`，簡化 `is_scam_article()`
4. `main.py` 更新過時的 cron-job.org 註解為 GitHub Actions
5. 刪除 `scripts/migrate_to_supabase.py`（一次性遷移腳本，DB 已穩定運行 4 個月）
6. pytest/pytest-mock 移至 `requirements-dev.txt`

**為什麼**：消除 SQL injection 風險、避免密鑰洩漏至 access log、減少死程式碼。
**結果**：6 檔 +13/-134 行。需同步更新 GitHub Actions workflow 的 ADMIN_KEY 傳送方式。

---

## 2026-11-22｜fix(ci): 系統停擺修復 + 防呆強化（階段十一）

**做了什麼**：
1. 新增 `.github/workflows/keepalive.yml`：每兩個月自動 push 空 commit
2. 修改 `daily.yml` 加註解觸發 GitHub 重新讀取並啟用 workflow
3. 用戶在 Supabase Dashboard 手動 Resume project
4. 本地執行推播成功驗證

**為什麼**：機器人完全停止運作。診斷出兩層連鎖故障：
- GitHub Actions 60 天無 repo 活動 → 自動停用 Daily Tasks workflow → 爬蟲/推播/清理全停
- 爬蟲停了 → DB 無活動 → Supabase 7 天閒置暫停

**結果**：系統恢復正常。防呆機制：keepalive.yml 防 GH Actions 停用 + 3hr 爬蟲防 Supabase 暫停。

---

## 2026-09-05｜fix(broadcast): 推播去重窗口拓寬 + 自動循環

**做了什麼**：推播去重窗口從 7 天拓寬到 14 天，候選池從 30 擴到 50。新增自動循環：全部文章都推過時，先清 14 天前的標記；仍不夠則全部重設。
**為什麼**：長期運行後所有文章都會被標記為已推播，導致無文章可推。
**結果**：推播不再因候選池耗盡而停擺。

---

## 2026-08-27｜fix(ci): 推播改多時段

**做了什麼**：推播改多時段（08:00/08:30/09:00 台灣時間）。
**為什麼**：GitHub Actions cron 延遲導致推播到下午 6 點才發出。
**結果**：多時段容忍延遲，確保早上收到推播。

---

## 2026-08-26｜feat(ci): GitHub Actions 排程 — 方案A（階段十）

**做了什麼**：
- `.github/workflows/daily.yml`：三個 cron 排程（爬蟲 3hr / 推播 09:00 / 清理 04:00）
- `scripts/run_tasks.py`：獨立任務腳本，直連 Supabase + LINE API

**為什麼**：08/18 之後連續 8 天沒有推播。cron-job.org 再次失效，Render 休眠 → APScheduler 停擺。同一問題已發生 4-5 次。
**結果**：排程從 Render 搬到 GitHub Actions（不會休眠、免費）。與 Render 端 APScheduler 並存不衝突。

---

## 2026-07-26｜feat(broadcast): 推播新聞去重（階段八）

**做了什麼**：
- `title_similarity()`：字元 bigram Jaccard 相似度
- `get_articles_for_broadcast()`：過濾相似度 ≥0.45 的重複新聞
- 爬蟲存入前加 `title_exists()` 擋同標題重複
- 清理 1 組同標題重複 + 61 篇殘留 Google 舊連結

**為什麼**：推播出現內容雷同的新聞（同事件不同報導），`broadcasted_at` 只防同一篇推兩次。
**結果**：跨天＋同批都不重複。31 測試通過。能力範圍：標題用詞差異大的同事件仍可能都被選中。

---

## 2026-07-26｜refactor: 專案體檢與清理（階段九）

**做了什麼**：
1. 修雙重推播 race condition：加 `has_broadcast_within(12h)` 守衛
2. 修對話歷史可能以 assistant 開頭（Anthropic API 要求首則為 user）
3. 修 system prompt 矛盾：圖片分析改用中性 `IMAGE_SYSTEM_PROMPT`
4. 清掉 `resolve_url`（50 行）、`get_latest_articles`、Google News 死分支、過時腳本

**為什麼**：APScheduler 與 cron-job 都在 9:00 觸發 → 用戶一早收到 10 篇；system prompt 指令打架。
**結果**：減少 143 行、新增 47 行，31 測試全過。

---

## 2026-07-22｜fix(crawler): 修正非詐騙新聞誤收 + 排程改外部觸發（階段七）

**做了什麼**：
- 新增外部觸發端點 `/tasks/crawl`、`/tasks/broadcast`、`/tasks/cleanup`（需 ADMIN_KEY）
- 關鍵字比對改為僅比對標題，改用完整詞彙，新增排除詞
- 抽出 `is_scam_article()` 並加 9 個測試

**為什麼**：
- 早上 9 點沒推播：Render 休眠 → APScheduler 停擺
- 推播出現非詐騙新聞：description 含 HTML 圖檔名 `c8838165.jpg` 被「165」誤判；「詐」單字誤中「詐領」

**結果**：由 cron-job.org 定時呼叫外部端點，同時喚醒服務並執行任務。過濾修正後待推播佇列 9 篇全為真詐騙案。

**事故**：用未驗證的 `is_scam_article()` 直接 DELETE 全庫，誤刪約 10 篇「防詐宣導」類合格新聞，永久損失。

---

## 2026-07-19｜feat(crawler): 改用台灣媒體 RSS + 推播去重（階段六）

**做了什麼**：
1. 爬蟲改用台灣媒體 RSS（中央社/自由/ETtoday），用關鍵字過濾
2. 推播去重：articles 新增 `broadcasted_at` 欄位
3. 舊文標記為已推播，本機跑一次爬蟲種入 9 篇新鮮文章
4. 修正過時測試

**為什麼**：每日推播內容一直重複。根因：「推播只挑已解碼文章」+ Render 無法解碼 Google 連結 → 推播永遠卡舊文。
**結果**：徹底擺脫 Google 解碼依賴。來源直接提供真實網址。

---

## 2026-07-14｜feat(db): Supabase 遷移（階段五）

**做了什麼**：
- 選 Supabase（免費無期限），區域 Northeast Asia (Tokyo)
- 安全設定：關閉 Data API + 自動暴露新 table
- 連線用 Session pooler（IPv4，Render 相容）
- 遷移腳本搬完自動筆數核對（articles 267 / users 2 / conversations 40 一致）

**為什麼**：Render 免費 PostgreSQL 2026-07-28 到期刪庫。
**結果**：切換完成，機器人讀寫正常。

---

## 2026-07-14｜fix(crawler): Google News 連結解碼修復（階段四）

**做了什麼**：`resolve_url` 改用 Google 內部 batchexecute API 解碼。
**為什麼**：推播連結持續損壞。Google News 回 200 JS 頁，舊 `requests.get(allow_redirects=True)` 從未真正解出網址。
**結果**：實測 3/3 成功。同批加 `fetch_article_text` stream 讀取上限 2MB 防巨型回應。

> ⚠️ 此功能已於階段六（改用台灣媒體 RSS）後不再需要，相關程式碼已於階段九清除。

---

## 2026-07-13｜refactor: 全面檢視修正（階段三，Fable 5 檢視）

**做了什麼**：
- 六項修正：爬蟲對重複文章白呼叫 AI、群組 user_id=None crash、單一事件失敗拖垮整批、ADMIN_KEY 空字串通過、統計時間 UTC、群組 @TAG 誤判
- 四項改善：關鍵字萃取搜尋、對話 30 天清理、safe_reply、移除未用套件
- 三項架構升級：防濫用限額(30/24hr)、推播每篇一則訊息、爬蟲抓內文全文寫摘要
- 容量保護：DB ≥400MB 自動刪最舊 20%
- 資安檢視：.env 未進版控、SQL 參數化、webhook 簽章驗證、ADMIN_KEY 改 hmac.compare_digest

**為什麼**：首次全面體檢，修正功能缺陷與安全問題。
**結果**：省 ~150 次/日 AI API 呼叫、防止多種 crash。

---

## 2026-06 底 ~ 07 初｜建置與部署 + 體驗優化（階段一、二）

**做了什麼**：
- 完成八大模組開發、部署 Render、串接 LINE + Anthropic API
- 排錯：requests 版本衝突、proxies 錯誤、psycopg2 改 psycopg3
- SQLite → PostgreSQL、Google News RSS
- 體驗優化：AI 回覆截斷修正、訊息拆分、對話歷史、AI 生成標題、群組支援、統計指令

**結果**：基礎功能完成上線。

---

## 經驗教訓（完整版）

1. **DELETE 前必須人工驗證**：用未驗證過濾條件直接 DELETE 全庫，永久誤刪約 10 篇合格文章。
2. **免費服務連鎖故障**：GitHub Actions 停用 → 爬蟲停 → Supabase 暫停 → 全掛。
3. **改連結格式前先實測**：fallback 把 Google 連結轉成必 400 的死連結。
4. **安全網修法先想「條件長期不成立會怎樣」**：推播過濾卡舊文。
5. **中文關鍵字用完整詞彙**：「詐」單字誤中「詐領」。排除詞不可無條件套用。
6. **不碰含 HTML 欄位比對**：RSS description 圖檔名 `c8838165.jpg` 讓「165」誤命中。
7. **本機正常 ≠ 線上正常**：resolve_url 本機成功但 Render 失敗（IP 被擋）。
8. **已送出的 LINE 訊息無法追改**：推播類功能，資料要在發送前就正確。
9. **驗證要看真實產出**：多次「以為修好」其實沒生效。交付前查實際 DB 與連結。

---

## 重要決策紀錄

| 決策 | 原因 |
|---|---|
| Python + Render（非 GAS）| 功能複雜度（AI/圖片/PostgreSQL）超出 GAS 能力 |
| PostgreSQL（非 Notion）| API 速率限制與查詢能力 |
| 台灣媒體 RSS（非 Google News）| Google 解碼不穩定，台灣 RSS 直接提供真實網址 |
| Claude Haiku | 成本低、速度快（webhook 1 分鐘 reply token 限制）|
| GitHub Actions 排程（非 cron-job/APScheduler）| Render 休眠導致排程停擺，已發生 4-5 次 |
| 群組圖片不處理 | 圖片無法 @TAG，避免干擾群組聊天 |
| 費用結構 | 預付制無自動扣款；估 5 人使用約 NT$82/月 |
| 否決方案 B（Render 付費 $7/月）| 用戶要免費 |
| 否決方案 C（繼續修 cron-job）| 治標不治本，同問題已發生 4-5 次 |
| 暫緩方案 D（Oracle Cloud VM）| 用戶認同但說「下次再做」（2026-07-25）|

---

## 待決策備忘（歷史參考）

**Oracle Cloud Always Free VM（方案 D）**：唯一同時滿足免費＋永不休眠＋互動秒回。
實作要點：ARM/AMD VM → Python → Flask + systemd → APScheduler 直接可靠運作 →
LINE Webhook 指向公開 IP（Caddy/nginx + Let's Encrypt）→ DB 維持 Supabase。
代價：要自管伺服器（更新/安全/SSH）。

---

## 已知風險

### RSS 來源風險
若某媒體改版或 RSS 失效，爬蟲印出「[來源名] 爬取失敗」並跳過，其他來源照常。
應對：在 `crawler/base.py` 的 `TAIWAN_FEEDS` 增減來源。
已知不可用：中時、三立、公視(SSL)、NOWnews、鏡週刊。

### Google News 解碼（已解除）
改用台灣媒體 RSS 後不再依賴 Google News。相關程式碼已於階段九清除。
