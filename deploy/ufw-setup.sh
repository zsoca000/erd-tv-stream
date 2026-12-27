#!/usr/bin/env bash
# ERD TV gép: tűzfal + alvó mód tiltása. Futtatás: sudo bash deploy/ufw-setup.sh
# Többször is futtatható. Alapból minden bejövő tiltva, kimenő (az adás is) engedve.
# Az enp2s0 (DIGI) portra nincs engedő szabály.
set -euo pipefail

LAN_IF="${LAN_IF:-enx00e04c680d29}"   # USB-Ethernet (LAN); kártyacsere esetén átírni
WEB_PORT=8080                         # = config.toml [web] port

ip link show "$LAN_IF" >/dev/null     # elgépelt / hiányzó kártyánál itt megáll

ufw default deny incoming
ufw default allow outgoing

# Tailscale: minden (SSH, web, RDP)
ufw allow in on tailscale0 comment 'Tailscale'
# LAN: csak SSH és web, plusz a Tailscale közvetlen kapcsolata
ufw allow in on "$LAN_IF" to any port 22 proto tcp comment 'SSH LAN'
ufw allow in on "$LAN_IF" to any port "$WEB_PORT" proto tcp comment 'ERD TV web LAN'
ufw allow in on "$LAN_IF" to any port 41641 proto udp comment 'Tailscale direct'

ufw --force enable

# A gép soha ne aludjon el (az asztali környezet 15 perc tétlenség utáni altatását is felülírja)
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

ufw status verbose
