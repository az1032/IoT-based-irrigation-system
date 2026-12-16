#!/usr/bin/env bash
set -euo pipefail

# IoT Sulama - Ubuntu/Debian VPS Tek Komutla Kurulum Betigi
# Kullanim:
#   sudo bash deploy/setup_ubuntu.sh                 (Sadece IP uzerinden kurulum)
#   sudo bash deploy/setup_ubuntu.sh alanadiniz.com  (Alan adi + ucretsiz HTTPS SSL kurulumu)

if [ "$(id -u)" -ne 0 ]; then
  echo "Lutfen bu betigi root olarak (sudo bash deploy/setup_ubuntu.sh) calistirin."
  exit 1
fi

DOMAIN="${1:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="/opt/iotsulama"

echo "=== [1/6] Paketler kuruluyor (python3, nginx, fail2ban, ufw) ==="
apt-get update -y
apt-get install -y python3 nginx fail2ban ufw curl
if [ -n "$DOMAIN" ]; then
  apt-get install -y certbot python3-certbot-nginx
fi

SERVER_IP="$(curl -4 -fsS https://api.ipify.org || hostname -I | awk '{print $1}')"
SERVER_NAME="${DOMAIN:-$SERVER_IP}"

echo "=== [2/6] Uygulama dosyalari $APP_DIR dizinine kopyalaniyor ==="
mkdir -p "$APP_DIR/public"
cp -f "$REPO_DIR/server.py" "$REPO_DIR/database.py" "$REPO_DIR/sms_service.py" "$APP_DIR/"
cp -rf "$REPO_DIR/public/." "$APP_DIR/public/"

echo "=== [3/6] Veritabani ve guvenlik anahtarlari baslatiliyor ==="
cd "$APP_DIR"
SERVER_PUBLIC_IP="$SERVER_IP" python3 "$APP_DIR/server.py" --show-keys > /tmp/iotsulama_keys.txt
chmod 600 "$APP_DIR/kuyu_veritabani.db" 2>/dev/null || true

echo "=== [4/6] Nginx, Beyaz Liste ve DDoS Limitleri ayarlaniyor ==="
mkdir -p /etc/nginx/snippets
cat > /etc/nginx/snippets/admin-whitelist.conf <<EOF
# IoT Sulama Yonetici & Envanter API IP Beyaz Listesi
allow $SERVER_IP;
allow 127.0.0.1;
allow ::1;
deny all;
EOF

cp -f "$SCRIPT_DIR/ddos-limits.conf" /etc/nginx/conf.d/ddos-limits.conf
sed "s/YOUR_DOMAIN_OR_IP/$SERVER_NAME/g" "$SCRIPT_DIR/nginx-site.conf.example" > /etc/nginx/sites-available/iotsulama
ln -sf /etc/nginx/sites-available/iotsulama /etc/nginx/sites-enabled/iotsulama
rm -f /etc/nginx/sites-enabled/default
sed -i 's/server_tokens build;/server_tokens off;/g' /etc/nginx/nginx.conf || true
nginx -t
systemctl enable --now nginx
systemctl reload nginx

echo "=== [5/6] Systemd servisi, UFW ve Fail2Ban etkinlestiriliyor ==="
sed "s/YOUR_SERVER_PUBLIC_IP/$SERVER_IP/g" "$SCRIPT_DIR/iotsulama.service.example" > /etc/systemd/system/iotsulama.service
systemctl daemon-reload
systemctl enable --now iotsulama

cat > /etc/fail2ban/jail.local <<EOF
[DEFAULT]
ignoreip = 127.0.0.1/8 ::1 $SERVER_IP
bantime = -1
findtime = 10m
maxretry = 5
backend = systemd

[sshd]
enabled = true
port = 22
maxretry = 5
bantime = -1

[nginx-limit-req]
enabled = true
port = http,https
filter = nginx-limit-req
logpath = /var/log/nginx/error.log
backend = auto
maxretry = 10
findtime = 2m
bantime = -1
EOF
systemctl enable --now fail2ban
systemctl restart fail2ban

ufw allow 22/tcp
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable

if [ -n "$DOMAIN" ]; then
  echo "=== [6/6] Certbot HTTPS SSL sertifikasi aliniyor ($DOMAIN) ==="
  certbot --nginx -d "$DOMAIN" --non-interactive --agree-tos --register-unsafely-without-email --redirect || \
    echo "UYARI: Certbot basarisiz oldu (DNS A kaydinin $SERVER_IP adresine yonlendigini kontrol edin)."
else
  echo "=== [6/6] Alan adi verilmedigi icin HTTPS atlandi (HTTP aktif) ==="
fi

echo ""
echo "================================================================"
echo "KURULUM TAMAMLANDI! Web Adresi: ${DOMAIN:+https://$DOMAIN}${DOMAIN:-http://$SERVER_IP}"
cat /tmp/iotsulama_keys.txt
rm -f /tmp/iotsulama_keys.txt
echo "================================================================"
echo "Masaustu panelini acip 'Ayarlar' sekmesine yukaridaki"
echo "sunucu adresini ve anahtarlari girmeniz yeterlidir."
