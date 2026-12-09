#!/bin/bash
# Instala o Robô da Pesquisa Automática no servidor (Ubuntu 24.04)
set -e
BASE=https://raw.githubusercontent.com/diego7327-sys/atpv-sistema/main/robo_vps
echo "== 1/4 pacotes do sistema =="
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3-venv python3-pip curl
timedatectl set-timezone America/Sao_Paulo || true
echo "== 2/4 arquivos do robô =="
mkdir -p /opt/robo && cd /opt/robo
for f in robo_local.py consulta_protocolo.py resumo_processo.py ajuste_expresso.js extrator.js; do
  curl -fsSL "$BASE/$f" -o "$f"
done
echo "== 3/4 navegador do robô (demora uns minutos) =="
python3 -m venv venv
venv/bin/pip install -q --upgrade pip
venv/bin/pip install -q "playwright==1.49.1"
venv/bin/python -m playwright install --with-deps chromium
echo "== 4/4 serviço que liga sozinho =="
cat > /etc/systemd/system/robo-pesquisa.service <<'UNIT'
[Unit]
Description=Robo da Pesquisa Automatica (processos DETRAN)
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/robo
ExecStart=/opt/robo/venv/bin/python /opt/robo/robo_local.py
Restart=always
RestartSec=30
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
echo
echo "INSTALADO. Agora configure com:"
echo "  cd /opt/robo && venv/bin/python robo_local.py --configurar"
