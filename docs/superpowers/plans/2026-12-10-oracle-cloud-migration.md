# Oracle Cloud Always Free VM 遷移 — 執行計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 將防詐小幫手 LINE Bot 從 Render + GitHub Actions 遷移到 Oracle Cloud Always Free VM，消除免費服務連鎖故障。

**Architecture:** 單台 Oracle ARM A1 VM 跑 gunicorn（Flask webhook）+ APScheduler（排程），Caddy + DuckDNS 做 HTTPS 反向代理，systemd 常駐。DB 維持 Supabase 不動。

**Tech Stack:** Python 3.12, Flask, gunicorn, APScheduler, Caddy, systemd, DuckDNS, Ubuntu 24.04

**Spec:** `docs/superpowers/specs/2026-12-10-oracle-cloud-migration-design.md`

## Global Constraints

- Oracle Always Free ARM A1：1 OCPU / 6GB RAM（或 AMD 1/8 OCPU / 1GB RAM 備選）
- gunicorn 必須 `--workers 1`：APScheduler 在進程內，多 worker 會產生重複排程
- LINE webhook 必須 HTTPS（DuckDNS 免費子網域 + Caddy 自動憑證）
- 所有密鑰放 .env（權限 600），不進版控
- psycopg[binary] 在 ARM64 有 manylinux wheel，若安裝失敗需改裝 libpq-dev + psycopg（無 binary）

## Review Focus

1. **gunicorn workers > 1 導致 APScheduler 重複排程**：systemd unit 必須指定 `--workers 1`；驗證排程只跑一份
2. **Oracle Security List 與 UFW 雙層防火牆**：兩邊都要開 22/80/443，漏一層就連不上
3. **DuckDNS IP 未更新**：VM 重開機後 IP 可能變（Always Free 一般不變，但需確認固定公網 IP）
4. **Supabase 連線從新 IP**：Supabase Session pooler 不限 IP，但若未來改成 direct connection 需加白名單
5. **.env 缺少變數導致 gunicorn 啟動失敗**：systemd 會 crash loop；驗證所有 5 個環境變數存在

---

### Task 1: 準備程式碼 — 加入 gunicorn 與部署設定

**Files:**
- Modify: `requirements.txt` — 新增 gunicorn
- Modify: `main.py:46-49` — 更新註解（GitHub Actions → APScheduler on VM）
- Create: `deploy/scam-bot.service` — systemd unit 範本
- Create: `deploy/Caddyfile` — Caddy 設定範本
- Create: `deploy/setup.sh` — VM 一鍵設定腳本
- Test: 本地 `pytest` 確認不壞既有功能

**Interfaces:**
- Consumes: 無（首個 task）
- Produces: 可直接部署到 VM 的 codebase + 部署設定檔

- [ ] **Step 1: 在 `requirements.txt` 末尾加入 `gunicorn==22.0.0`**

- [ ] **Step 2: 更新 `main.py` 第 46-49 行註解**

```python
# --- 管理端點（需 Authorization: Bearer <ADMIN_KEY>）---
# 排程由 APScheduler 在 VM 上直接運行（scheduler/daily_job.py）。
# 以下端點為手動觸發備用，呼叫方式：
#   curl -H "Authorization: Bearer $ADMIN_KEY" https://<domain>/tasks/broadcast
```

- [ ] **Step 3: 建立 `deploy/scam-bot.service`**

```ini
[Unit]
Description=Anti-Scam LINE Bot
After=network.target

[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/line-scam-bot
EnvironmentFile=/home/ubuntu/line-scam-bot/.env
ExecStart=/home/ubuntu/line-scam-bot/venv/bin/gunicorn \
    --workers 1 \
    --threads 4 \
    --bind 127.0.0.1:5000 \
    --timeout 120 \
    --access-logfile - \
    --error-logfile - \
    main:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 4: 建立 `deploy/Caddyfile`**

```
{$DUCKDNS_DOMAIN} {
    reverse_proxy localhost:5000
}
```

- [ ] **Step 5: 建立 `deploy/setup.sh`**

VM 一鍵設定腳本，包含：安裝 Python 3.12 + pip、建立 venv、安裝依賴、
安裝 Caddy、設定 systemd、設定 UFW、啟用 unattended-upgrades。
腳本需要 sudo 權限，接受 DUCKDNS_DOMAIN 參數。

- [ ] **Step 6: 跑 `pytest` 確認無破壞**

Run: `pytest -v`
Expected: 全部 PASS（新增的檔案不影響既有功能）

- [ ] **Step 7: Commit**

```bash
git add requirements.txt main.py deploy/
git commit -m "feat(deploy): add Oracle Cloud VM deployment configs (gunicorn + Caddy + systemd)"
```

---

### Task 2: Oracle Cloud 帳號與 VM 開通（用戶手動）

**Interfaces:**
- Consumes: 無
- Produces: 一台可 SSH 的 VM，公網 IP，Security List 開 22/80/443

- [ ] **Step 1: 註冊 Oracle Cloud 帳號**

前往 https://cloud.oracle.com 註冊。選 Home Region：**Japan East (Tokyo)** 或 **Japan Central (Osaka)**。
需要信用卡驗證（不會扣款，Always Free 永久免費）。

- [ ] **Step 2: 建立 VM Instance**

Compute → Instances → Create Instance：
- Name: `scam-bot`
- Image: Ubuntu 24.04（Canonical）
- Shape: **VM.Standard.A1.Flex**（ARM），1 OCPU / 6 GB RAM
  - 若 ARM 無貨：改用 **VM.Standard.E2.1.Micro**（AMD），1/8 OCPU / 1 GB RAM
- Networking: Create new VCN + subnet（預設即可）
- SSH key: 上傳你的公鑰（或讓 Oracle 產生，下載 private key）

- [ ] **Step 3: 記下 VM 公網 IP**

Instance 建好後，在 Instance Details 頁面記下 **Public IP Address**。

- [ ] **Step 4: 設定 Security List（Oracle 防火牆）**

Networking → Virtual Cloud Networks → 點進剛建的 VCN → Security Lists → Default：
新增 3 條 Ingress Rules：

| Source CIDR | Protocol | Dest Port | 說明 |
|---|---|---|---|
| 0.0.0.0/0 | TCP | 80 | HTTP（Caddy / Let's Encrypt） |
| 0.0.0.0/0 | TCP | 443 | HTTPS（LINE webhook） |
| 0.0.0.0/0 | TCP | 22 | SSH（已有預設規則） |

- [ ] **Step 5: 驗證 SSH 連線**

```bash
ssh -i <private_key> ubuntu@<VM_PUBLIC_IP>
```

Expected: 成功登入 Ubuntu shell。

---

### Task 3: VM 軟體安裝與應用部署

**Interfaces:**
- Consumes: Task 2 的 VM（可 SSH）
- Produces: Flask app 可在 localhost:5000 回應

以下所有指令在 VM 上（SSH 進去後）執行。

- [ ] **Step 1: 系統更新 + 安裝 Python**

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3.12 python3.12-venv python3-pip git
```

- [ ] **Step 2: Clone repo + 建立 venv**

```bash
cd /home/ubuntu
git clone https://github.com/carson215079/line-scam-bot.git
cd line-scam-bot
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

若 `psycopg[binary]` 在 ARM 安裝失敗：
```bash
sudo apt install -y libpq-dev
pip install psycopg
```

- [ ] **Step 3: 建立 `.env`**

```bash
cat > .env << 'EOF'
LINE_CHANNEL_ACCESS_TOKEN=<你的 token>
LINE_CHANNEL_SECRET=<你的 secret>
ANTHROPIC_API_KEY=<你的 key>
DATABASE_URL=<你的 Supabase connection string>
ADMIN_KEY=<你的 admin key>
EOF
chmod 600 .env
```

- [ ] **Step 4: 驗證 app 能啟動**

```bash
source venv/bin/activate
python main.py &
curl http://localhost:5000/
kill %1
```

Expected: 回傳 `OK`，無 DB 連線錯誤（若 Supabase 暫停中，先到 Dashboard Resume）。

---

### Task 4: DuckDNS + Caddy HTTPS

**Interfaces:**
- Consumes: Task 3 的 app 在 localhost:5000 + Task 2 的公網 IP
- Produces: `https://<subdomain>.duckdns.org` 可存取，自動 HTTPS

- [ ] **Step 1: 註冊 DuckDNS 子網域**

前往 https://www.duckdns.org，用 GitHub 帳號登入。
新增一個 subdomain（如 `scam-bot-tw`），指向 VM 的公網 IP。
記下頁面上的 **token**（稍後 cron 更新 IP 用）。

- [ ] **Step 2: 設定 DuckDNS IP 自動更新（防 IP 變動）**

```bash
mkdir -p ~/duckdns
cat > ~/duckdns/duck.sh << 'EOF'
#!/bin/bash
echo url="https://www.duckdns.org/update?domains=<SUBDOMAIN>&token=<TOKEN>&ip=" | curl -k -o ~/duckdns/duck.log -K -
EOF
chmod 700 ~/duckdns/duck.sh
(crontab -l 2>/dev/null; echo "*/5 * * * * ~/duckdns/duck.sh >/dev/null 2>&1") | crontab -
~/duckdns/duck.sh
cat ~/duckdns/duck.log
```

Expected: `OK`

- [ ] **Step 3: 安裝 Caddy**

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy
```

- [ ] **Step 4: 設定 Caddyfile**

```bash
sudo tee /etc/caddy/Caddyfile << 'EOF'
<SUBDOMAIN>.duckdns.org {
    reverse_proxy localhost:5000
}
EOF
sudo systemctl restart caddy
```

- [ ] **Step 5: 驗證 HTTPS**

```bash
curl -I https://<SUBDOMAIN>.duckdns.org/
```

Expected: `HTTP/2 200`，回傳 `OK`。
（首次可能需 30 秒等 Let's Encrypt 簽發憑證。若 Caddy 報錯，查 `sudo journalctl -u caddy --no-pager -n 50`。）

---

### Task 5: systemd 常駐服務

**Interfaces:**
- Consumes: Task 3 的 app + Task 4 的 Caddy
- Produces: gunicorn 以 systemd 常駐，開機自啟，crash 自動重啟

- [ ] **Step 1: 安裝 systemd unit**

```bash
sudo cp /home/ubuntu/line-scam-bot/deploy/scam-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable scam-bot
sudo systemctl start scam-bot
```

- [ ] **Step 2: 驗證服務運行**

```bash
sudo systemctl status scam-bot
```

Expected: `active (running)`

```bash
curl https://<SUBDOMAIN>.duckdns.org/
```

Expected: `OK`

- [ ] **Step 3: 驗證 APScheduler 排程已註冊**

```bash
sudo journalctl -u scam-bot --no-pager -n 30 | grep -i "scheduler\|crawl\|job"
```

Expected: 看到 scheduler 啟動日誌和初始爬蟲執行。

---

### Task 6: 安全加固

**Interfaces:**
- Consumes: Task 5 的運行中服務
- Produces: SSH 僅限 key 認證、防火牆鎖定、自動安全更新

- [ ] **Step 1: 設定 UFW 防火牆**

```bash
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable
sudo ufw status
```

Expected: 顯示 22, 80, 443 為 ALLOW，其餘 deny。

- [ ] **Step 2: SSH 關閉密碼登入**

```bash
sudo sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo sed -i 's/^#*ChallengeResponseAuthentication.*/ChallengeResponseAuthentication no/' /etc/ssh/sshd_config
sudo systemctl restart sshd
```

⚠️ 執行前確認你的 SSH key 認證可用（不要把自己鎖在外面）。

- [ ] **Step 3: 啟用自動安全更新**

```bash
sudo apt install -y unattended-upgrades
sudo dpkg-reconfigure -plow unattended-upgrades
```

選 Yes 啟用自動安全更新。

- [ ] **Step 4: 從外部驗證安全**

```bash
# 從你的電腦（非 VM）執行
curl https://<SUBDOMAIN>.duckdns.org/
```

Expected: `OK`（確認 UFW 沒有擋到正常流量）。

---

### Task 7: LINE Webhook 切換與完整驗證

**Interfaces:**
- Consumes: Task 5 的服務 + Task 6 的安全設定
- Produces: 機器人完全在 Oracle VM 上運作

- [ ] **Step 1: 更新 LINE webhook URL**

前往 LINE Developers Console → 你的 Bot → Messaging API：
- Webhook URL 改為 `https://<SUBDOMAIN>.duckdns.org/callback`
- 點 Verify → 應回傳 success

- [ ] **Step 2: 驗證互動功能**

在 LINE 上測試：
1. 傳「統計」→ 應回傳文章數、用戶數、DB 容量
2. 傳「投資詐騙」→ 應回傳 AI 整理的相關新聞
3. 傳一張可疑截圖（私訊）→ 應回傳圖片分析

- [ ] **Step 3: 驗證排程功能**

手動觸發測試：
```bash
# 在 VM 上
curl -H "Authorization: Bearer <ADMIN_KEY>" https://<SUBDOMAIN>.duckdns.org/tasks/crawl
```

Expected: `{"status":"crawl started"}`

檢查日誌：
```bash
sudo journalctl -u scam-bot --no-pager -n 20 | grep crawler
```

Expected: 看到爬蟲執行紀錄。

- [ ] **Step 4: 確認回應速度**

從 LINE 傳訊息，回覆應在 **2-3 秒內**（不再有 Render 冷啟動延遲）。

---

### Task 8: 清理舊基礎設施 + 更新文件

**Interfaces:**
- Consumes: Task 7 驗證通過
- Produces: 專案文件與程式碼反映新架構

- [ ] **Step 1: 停用 GitHub Actions 排程**

到 GitHub repo → Actions → Daily Tasks → "..." → Disable workflow。
Keep Alive workflow 也 Disable。

（workflow 檔案留在 repo 做歷史參考，不刪除。）

- [ ] **Step 2: 決定 Render 服務處置**

選項：
- A. 停掉 Render 服務（Dashboard → Settings → Delete Service）
- B. 保留但不用（免費方案不收費，留著當緊急備援）

⚠️ 若選 B，確保 Render 上的 webhook URL 不再是 LINE 的 active webhook，避免請求打到舊服務。

- [ ] **Step 3: 更新 `CLAUDE.md` 目前狀態**

覆蓋「目前狀態」和「注意事項」段落，反映新架構（Oracle VM）。
刪除 GitHub Actions 相關注意事項，新增 VM 維護注意事項。

- [ ] **Step 4: 在 `docs/PROGRESS.md` 附加遷移紀錄**

記錄日期、做了什麼（遷移到 Oracle VM）、為什麼（連鎖故障 5 次）、結果。

- [ ] **Step 5: Commit + Push**

```bash
git add CLAUDE.md docs/PROGRESS.md
git commit -m "docs: record Oracle Cloud VM migration (stage 13)"
git push origin master
```

在 VM 上也 pull 最新版：
```bash
cd /home/ubuntu/line-scam-bot && git pull && sudo systemctl restart scam-bot
```
