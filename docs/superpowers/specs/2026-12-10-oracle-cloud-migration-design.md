# 設計：Oracle Cloud Always Free VM 遷移

## 目的
消除免費服務連鎖故障（已發生 5 次），達成免費 + 永不休眠 + 互動秒回。

## 為什麼
Render 休眠 + GitHub Actions 60 天停用 + Supabase 7 天暫停，三者互相連鎖，任何一個斷就全倒。根因是排程器綁在會睡著的服務上。

## 目標
- 機器人 24/7 在線，webhook 秒回
- 排程（爬蟲/推播/清理）不再依賴外部 cron
- 免費，無月費
- DB 不動（Supabase 維持）

## 非目標
- 不做高可用/負載均衡（單台 VM 足夠）
- 不遷移 DB（Supabase 夠用且穩定）
- 不做 CI/CD 自動部署（手動 git pull 即可，使用頻率低）

## 反目標（做了算失敗）
- 引入需要持續維護的複雜度（Docker、K8s、Terraform）
- 產生月費
- 遷移過程丟資料

## 限制
- Oracle Always Free ARM A1 熱門區域常缺貨，可能要選 Osaka 或用 AMD
- LINE webhook 必須 HTTPS
- 用戶需自行註冊 Oracle Cloud（需信用卡驗證，不扣款）

## 做法選擇

| 方案 | 秒回 | 免費 | 簡單 | 結果 |
|---|---|---|---|---|
| **A. 全遷 Oracle VM** | ✅ | ✅ | ✅ | ← 選這個 |
| B. VM 排程 + Render webhook | ❌ | ✅ | ✅ | Render 仍休眠 |
| C. Docker 容器化 | ✅ | ✅ | ❌ | 多餘複雜度 |

選 A：一台 VM 跑所有東西，最簡單且唯一同時滿足三個目標。

## 架構

```
Oracle Cloud VM (ARM A1, 1 OCPU / 6GB RAM, Ubuntu 24.04)
├── Caddy（反向代理 + DuckDNS HTTPS 自動續證）
│   └── :443 → localhost:5000
├── gunicorn + Flask（webhook，systemd 常駐）
├── APScheduler（進程內排程）
│   ├── 每 3 小時：爬蟲
│   ├── 08:00/08:30/09:00：推播
│   └── 04:00：清理
└── 連線 Supabase（DB 不動）
```

## 程式碼改動
- **不改**：bot/、ai/、db/、crawler/、scheduler/ 全部照搬
- **main.py**：移除 Render 專用邏輯（如有），確認 gunicorn 相容
- **新增**：VM 部署設定檔（systemd unit、Caddyfile、.env）
- **可選清理**：移除 GitHub Actions workflow（daily.yml、keepalive.yml）和 scripts/run_tasks.py

## 安全
- UFW 防火牆：只開 22（SSH）、80、443
- SSH key-only 認證，關閉密碼登入
- unattended-upgrades 自動安全更新
- .env 權限 600，owned by 服務帳號
- Oracle Cloud Security List 也鎖同樣的 port

## 部署流程（一次性）
1. 用戶：開 Oracle 帳號 + 開 VM + SSH key
2. VM 上：裝 Python 3.12 + pip + 專案依賴
3. VM 上：git clone、建 .env
4. VM 上：裝 Caddy + 設 DuckDNS
5. VM 上：建 systemd service（gunicorn）
6. VM 上：UFW + SSH 加固
7. LINE Developers：webhook URL 改指新域名
8. 驗證全部功能
9. 停用 Render + GitHub Actions 排程

## 日後更新方式
SSH 進 VM → git pull → sudo systemctl restart scam-bot

## 留給執行階段決定的
- Oracle 區域（看 ARM 有沒有貨）
- DuckDNS 子網域名稱
- gunicorn worker 數量（1-2 個就夠）
