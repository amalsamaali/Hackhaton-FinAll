# ZIYARA · le crédit sans visite

**Hackathon FinAll 2026 — IA et inclusion financière**

Khalti Baya, 62 ans, brode des sacs à Béja. Elle a des clientes et une commande, mais aucune fiche de paie ni
garantie : la banque dit non, et une institution de microfinance devrait envoyer un agent chez elle.

**ZIYARA** est une extension d'IA intégrée dans son wallet mobile (« Stouchi » dans la démo) :
1. elle demande un financement **à la voix, en darija** ;
2. elle **photographie son atelier** ;
3. l'IA vérifie son activité (photos + historique de paiements) et prépare un **dossier vérifié** ;
4. l'agent de crédit le reçoit **en direct** et décide — **sans se déplacer** ;
5. l'argent arrive sur son wallet, avec une **assurance du stock** prélevée au fil de ses rentrées.

---

## Lancer la démo (Mac)

```bash
cd ~/Desktop/finAll
source .venv/bin/activate
bash lancer_demo.sh
```

- 💻 **Espace agent** : s'ouvre tout seul (sinon `http://localhost:8600`)
- 📱 **Téléphone** : ouvrir l'adresse affichée dans le Terminal (`http://<ip>:8000`), même Wi-Fi
  (ou partage de connexion du téléphone)
- 🧪 **Test sur le PC** : `http://localhost:8000`
- Entre deux démos : **↺ Remettre à zéro** dans l'espace agent, puis recharger la page du téléphone
- Arrêt : **Ctrl + C**

**Activer l'IA réelle (vision des photos + agent Rafi9a)** : copiez `.env.exemple` en `.env` et collez-y votre
clé `GEMINI_API_KEY=...` (gratuite, aistudio.google.com/apikey) ou `ANTHROPIC_API_KEY=sk-ant-...`. Sans clé, tout fonctionne en mode démo.

**Micro et GPS sur le téléphone** : ils exigent une adresse `https`. Installez une fois
`brew install cloudflared` : `lancer_demo.sh` affichera alors une adresse `https://….trycloudflare.com`.

**Première installation** (une seule fois) :
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python generate_data.py
python train_model.py
python generate_voices.py      # voix tunisiennes, nécessite Internet
python check_demo.py           # doit afficher : DEMO PRETE
```

---

## Le parcours de démonstration

| # | Téléphone (Khalti Baya) | Espace agent (PC) |
|---|---|---|
| 1 | Code à 4 chiffres → son compte (312,500 DT) | — |
| 2 | Carte dorée **✦ ZIYARA · Crédit sans visite** → Commencer | — |
| 3 | 🎙️ Elle dit son besoin (1 500 DT pour du tissu) | — |
| 4 | 📸 3 photos de l'atelier (vraie caméra) | — |
| 5 | Vérification animée (5 coches) | Le dossier arrive tout seul |
| 6 | Offre : 1 500 DT, ≈ 139 DT/mois, stock assuré, 🔊 contrat → J'accepte | « À traiter » |
| 7 | « Ta demande est chez l'agent » | ✅ **Approuver** |
| 8 | 🎉 +1 500 DT, mélodie, nouveau solde 1 812,500 DT | Décision journalisée |

**Scénario fraude** : bouton « ＋ Dossier suspect (démo) » dans l'espace agent → photos réutilisées, prises à
263 km, stock gonflé → « Visite nécessaire » (l'IA ne refuse jamais, l'agent décide).

---

## Ce qui est réel
- 🎙️ **Micro** : reconnaissance vocale du navigateur (arabe de Tunisie), saisie de secours si indisponible
- 💬 **Rafi9a** (`rafiqa.py`) : agent IA en darija (Claude) ancré sur le contexte réel de Baya et sur
  `donnees_agent/faq_darija.json` (25 questions-réponses validées) ; passage à un humain sur les sujets à risque ;
  sans clé : réponses de la base validée
- 🔊 **Voix** : voix tunisienne neuronale générée à la volée (`/v1/tts`)
- 📸 **Photos réelles** + **défi photo** (code aléatoire à faire apparaître) + **GPS et heure du téléphone**
  comparés à l'adresse de l'atelier
- 🧠 **IA de vision** (Claude) : inventaire, valeur, cohérence, lecture du code du défi ; mode démo de secours
- ✍️ **Signature vocale** : « أنا بيّة، موافقة » enregistrée, horodatée, empreinte SHA-256
- 📈 **Remboursement au rythme des ventes** : % de chaque paiement reçu (mini / maxi)

## Architecture

```
📱 mobile/index.html  ──HTTP──▶  api.py (FastAPI, port 8000)
                                   ├── parcours.py ── vision_audit.py (photos)
                                   │               └─ train_model.py (score SANAD)
                                   └── store.py  ◀──▶  data/demo_store.json
💻 agent.py (Streamlit, port 8600) ─────────────────────────┘
```

- **Score SANAD** : LightGBM avec contraintes monotones (épargner ou payer ses factures ne fait jamais baisser le
  score), valeurs SHAP exactes, plan d'action (contrefactuels), audit d'équité (genre, zone).
- **Audit photo ZIYARA** : inventaire par IA de vision (mode démo hors-ligne, ou Claude avec clé API),
  empreinte perceptuelle (doublons), date/GPS, même lieu qu'un autre demandeur, stock incohérent avec les rentrées,
  fourchette de valeur + niveau de confiance.
- **API B2B** : `GET /v1/score/{id}`, `POST /v1/evaluate-merchant` (documentation : `http://localhost:8000/docs`).

## Garde-fous
- L'IA recommande, **l'humain décide** ; aucune décision de refus automatique.
- Genre, âge, zone et gouvernorat **exclus** du modèle ; équité mesurée (règle des 4/5).
- Le relais (proche) peut aider, mais **c'est la bénéficiaire qui confirme** ; l'argent ne va que sur son wallet.
- Piste d'audit : empreintes SHA-256 des photos, version du modèle, consentement et décision horodatés.
- **Données 100 % synthétiques**, taux et primes **indicatifs** (fixés en réalité par les partenaires).
