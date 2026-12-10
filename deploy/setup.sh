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
    echo "Required vars: LINE_CHANNEL_ACCESS_TOKEN, LINE_CHANNEL_SECRET, ANTHROPIC_API_KEY, DATABASE_URL, ADMIN_KEY"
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

# --- UFW ---
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw --force enable

# --- SSH hardening ---
sudo sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo sed -i 's/^#*ChallengeResponseAuthentication.*/ChallengeResponseAuthentication no/' /etc/ssh/sshd_config
sudo systemctl restart sshd

# --- Auto security updates ---
sudo apt install -y unattended-upgrades
echo 'Unattended-Upgrade::Automatic-Reboot "false";' | sudo tee /etc/apt/apt.conf.d/51auto-reboot

echo ""
echo "=== Setup complete ==="
echo "Next steps:"
echo "  1. Create .env with required vars (if not done)"
echo "  2. sudo systemctl start scam-bot"
echo "  3. curl https://${DUCKDNS_DOMAIN}/"
echo "  4. Update LINE webhook to https://${DUCKDNS_DOMAIN}/callback"
