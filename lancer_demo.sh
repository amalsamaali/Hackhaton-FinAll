#!/bin/bash
# ============================================================
# ZIYARA - lance la demo "vraie application"
#   - l'application mobile Stouchi (a ouvrir sur le telephone)
#   - l'espace agent (s'ouvre sur le PC)
# Usage :  bash lancer_demo.sh
# Arret :  Ctrl + C
# ============================================================
cd "$(dirname "$0")"
[ -f .venv/bin/activate ] && source .venv/bin/activate

# Cle API (fichier .env : ANTHROPIC_API_KEY=sk-ant-...)
if [ -f .env ]; then set -a; source .env; set +a; fi
if [ -n "$GEMINI_API_KEY" ] && [[ "$GEMINI_API_KEY" != *REMPLACEZ* ]]; then IA="✅ IA réelle Gemini (vision + agent Rafi9a)"; elif [ -n "$ANTHROPIC_API_KEY" ] && [[ "$ANTHROPIC_API_KEY" != *REMPLACEZ* ]]; then IA="✅ IA réelle Claude (vision + agent Rafi9a)"; else IA="⚠️  Pas de clé API : mode démo (créez le fichier .env)"; fi

if [ ! -f models/lgbm_sanad.pkl ]; then
  echo "Premiere fois : preparation des donnees et du modele..."
  python generate_data.py && python train_model.py
fi

IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | awk '{print $1}')

python -m uvicorn api:app --host 0.0.0.0 --port 8000 > /tmp/ziyara_api.log 2>&1 &
API_PID=$!
TUNNEL_PID=""
trap 'kill $API_PID $TUNNEL_PID 2>/dev/null' EXIT
sleep 3

# Adresse https pour le telephone (micro + GPS exigent https) via un tunnel Cloudflare gratuit
URL_HTTPS=""
if command -v cloudflared >/dev/null 2>&1; then
  cloudflared tunnel --url http://localhost:8000 --no-autoupdate > /tmp/ziyara_tunnel.log 2>&1 &
  TUNNEL_PID=$!
  for i in $(seq 1 20); do
    URL_HTTPS=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' /tmp/ziyara_tunnel.log | head -1)
    [ -n "$URL_HTTPS" ] && break
    sleep 1
  done
fi

echo ""
echo "=============================================================="
echo "  $IA"
if [ -n "$URL_HTTPS" ]; then
echo "  📱 SUR LE TELEPHONE (micro + GPS) :  $URL_HTTPS"
else
echo "  📱 SUR LE TELEPHONE :  http://$IP:8000"
echo "     (sans https : micro et GPS bloqués -> installez cloudflared :"
echo "      brew install cloudflared   puis relancez ce script)"
fi
echo "  💻 SUR LE PC, l'espace agent s'ouvre tout seul (sinon http://localhost:8600)"
echo "  🧪 Test complet sur le PC (micro + GPS OK) :  http://localhost:8000"
echo "=============================================================="
echo ""
python -m streamlit run agent.py --server.port 8600
