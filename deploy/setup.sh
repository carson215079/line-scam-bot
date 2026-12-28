#!/usr/bin/env bash
set -euo pipefail

DUCKDNS_DOMAIN="${1:?Usage: $0 <subdomain>.duckdns.org}"

echo "=== Oracle VM setup for Anti-Scam LINE Bot ==="
echo "Domain: $DUCKDNS_DOMAIN"

# --- System ---
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3.12 python3.12-venv python3-pip git curl

# --- App ---
cd /home/ubuntu
if [ ! -d line-scam-bot ]; then
    git clone https://github.com/carson215079/line-scam-bot.git
fi
cd line-scam-bot
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

if [ ! -f .env ]; then
    echo "WARNING: .env not found. Create it manually before starting the service."
    echo "Required vars: see .env.example"
else
    chmod 600 .env   # 只有服務帳號能讀取密鑰
fi

# --- Caddy ---
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install -y caddy

sudo tee /etc/caddy/Caddyfile > /dev/null << EOF
${DUCKDNS_DOMAIN} {
    reverse_proxy localhost:5000
}
EOF
sudo systemctl restart caddy

# --- systemd ---
sudo cp /home/ubuntu/line-scam-bot/deploy/scam-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable scam-bot

# --- Firewall ---
# Oracle 的 Ubuntu 映像檔內建 iptables 規則：只開放 22，其餘拒絕。這裡只加開 80 / 443。
# 不要改用 UFW：兩套混用可能讓網站或 SSH 連不上。（Oracle 後台的 Security List 也要開放 80 / 443）
for port in 80 443; do
    rule=(INPUT -p tcp -m state --state NEW -m tcp --dport "$port" -j ACCEPT)
    sudo iptables -C "${rule[@]}" 2>/dev/null || sudo iptables -I "${rule[@]}"
done
if ! sudo iptables -C INPUT -j REJECT --reject-with icmp-host-prohibited 2>/dev/null; then
    echo "WARNING: 找不到 Oracle 預設的「其餘拒絕」規則，防火牆可能沒有擋下其他連線，請手動檢查"
fi
sudo netfilter-persistent save   # 存檔，重開機後才會保留

# --- SSH hardening ---
# sshd 以「先讀到的值」為準，且會先載入 sshd_config.d/；用 00- 開頭才不會被雲端映像檔的預設蓋過
sudo tee /etc/ssh/sshd_config.d/00-hardening.conf > /dev/null << 'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
EOF
sudo sshd -t                  # 設定有誤就中止，避免把自己鎖在外面
sudo systemctl restart ssh    # Ubuntu 24.04 的服務名稱是 ssh，不是 sshd

# --- Auto security updates ---
sudo apt install -y unattended-upgrades
echo 'Unattended-Upgrade::Automatic-Reboot "false";' | sudo tee /etc/apt/apt.conf.d/51auto-reboot

echo ""
echo "=== Setup complete ==="
echo "Next steps:"
echo "  1. Create .env with required vars, then: chmod 600 .env"
echo "  2. sudo systemctl start scam-bot"
echo "  3. curl https://${DUCKDNS_DOMAIN}/"
echo "  4. Update LINE webhook to https://${DUCKDNS_DOMAIN}/callback"
