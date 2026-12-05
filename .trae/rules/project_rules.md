# Règles du projet ZIYARA — Hackathon FinAll 2026 (à respecter à chaque demande)

## 1. Le projet en 3 phrases
- **Problème** : une femme qui gagne sa vie (ex. Khalti Baya, 62 ans, brodeuse à Béja) ne peut pas obtenir un petit
  crédit, car personne ne peut vérifier son activité sans se déplacer chez elle.
- **Solution** : ZIYARA est une **extension d'IA intégrée dans un wallet mobile** (le wallet de démo s'appelle
  **« Stouchi »**). Avec son téléphone, elle prouve son activité (historique de paiements + 3 photos de son atelier) ;
  l'institution reçoit un dossier vérifié, **sans visite**.
- **Deux moteurs** : **SANAD** (score comportemental à partir du wallet, LightGBM + SHAP) et **ZIYARA** (audit photo :
  inventaire par IA de vision, anti-fraude par empreinte d'image, date/GPS, écart stock déclaré/observé).

## 2. Règles de communication (OBLIGATOIRES)
- Répondre **en français**, étape par étape, sans supposer de connaissances (l'utilisatrice est sur Mac).
- **Avant de modifier quoi que ce soit : expliquer l'idée et attendre la validation.**
- **Ne jamais écrire le nom d'un sponsor ou d'une vraie marque** (banque, wallet, assureur, EMF) dans le code,
  l'interface ou les textes. Utiliser « wallet partenaire », « banque / EMF partenaire », « assureur partenaire ».
- **Ne jamais copier la charte graphique d'une vraie marque.**
- Ne jamais dire « zéro biais » : dire « équité mesurée ». Toute donnée inventée est présentée comme
  **synthétique** ou **indicative**.

## 3. Choix produit déjà tranchés (ne pas revenir dessus sans accord)
- **Cible unique : les personnes âgées / non-lectrices.** Les modes aveugle / sourde ont été retirés (focus).
- **Pas de marque blanche** (idée refusée).
- **Application SIMPLE** : un écran = une action = une phrase en français (grand) + la même en darija (petit).
  Le détail passe par l'audio (bouton 🔊). Pas de longs paragraphes.
- **L'extension ZIYARA doit être visible** : carte dorée « ✦ ZIYARA · Crédit sans visite » sur le compte, badge
  doré ZIYARA en haut de chaque écran du parcours.
- **Charte graphique « Olivier et lumière »** :
  olive `#4A6B3A` (confiance, boutons), olive clair `#7FA05A`, olive foncé `#34502A`, or `#A67C1A` / or clair
  `#E8C766` (l'extension ZIYARA, la valeur), fond crème `#FAF6EC`, sable `#E6DDC6`, encre `#2B2B24`,
  ambre `#C98A2B` pour les alertes (**jamais de rouge** côté utilisatrice). Formes très arrondies,
  animations lentes (0,6–0,8 s).
- **Humain dans la boucle** : l'IA ne refuse jamais ; une anomalie => « visite nécessaire / un conseiller va
  t'appeler ». Seul l'agent peut refuser.
- Si un proche aide Baya (relais), **c'est elle qui confirme** ; l'argent va uniquement sur **son** wallet.

## 4. Architecture (ne pas casser)
| Fichier | Rôle |
|---|---|
| `mobile/index.html` | **L'application mobile Stouchi** (HTML/CSS/JS), servie par l'API : connexion, compte, carte ZIYARA, besoin (voix), atelier (vraie caméra), vérification animée, offre, attente, succès (mélodie, vibration, confettis) |
| `api.py` | FastAPI (port 8000) : sert l'app mobile + routes `/v1/compte`, `/v1/demande`, `/v1/demande/{id}/accepter`, `/v1/demande/{id}`, `/v1/demo/reset` ; routes API B2B `/v1/health`, `/v1/score/{id}`, `/v1/evaluate-merchant` |
| `agent.py` | **Espace agent** Streamlit (port 8600), relié en direct au téléphone (rafraîchissement 3 s) : file triée, score /100, fiche de visite, anti-fraude, Approuver / Refuser / Visite, note de comité, journal d'audit |
| `parcours.py` | Logique commune téléphone / agent (création de dossier, offre + rythme des ventes, contrôles, décision) |
| `mobile/app.js` | Logique de l'app mobile : vrai micro, chat Rafi9a, GPS, défi photo, signature vocale |
| `rafiqa.py` + `donnees_agent/faq_darija.json` | Agent Rafi9a (Claude, darija) ancré sur 25 questions-réponses validées ; mode secours sans clé |
| `.env` | Clé `GEMINI_API_KEY` (gratuite) ou `ANTHROPIC_API_KEY` — ia.py choisit tout seul (NE JAMAIS la partager ni l'afficher) ; modèle : `.env.exemple` |
| `store.py` | Stockage partagé `data/demo_store.json` (compte de Baya, dossiers) |
| `train_model.py` | LightGBM (contraintes monotones) + SHAP + contrefactuels + audit d'équité → `models/lgbm_sanad.pkl` |
| `vision_audit.py` | `run_audit(...)` : anti-fraude + vision (mode démo ou Claude) + micro-assurance + recommandation |
| `generate_data.py` | 2 000 utilisateurs synthétiques → `data/wallet_users.csv` (personas `USR-BAYA`, `USR-AMINE`) |
| `darija.py` | Messages darija `{ar, tr, fr}` ; `generate_voices.py` crée les voix (`audio/<cle>.mp3`) sans écraser les existantes |
| `lancer_demo.sh` | Lance l'API + l'espace agent et affiche l'adresse à ouvrir sur le téléphone |
| `app.py` | Ancienne démo simple sur PC (plan B) ; `app_complet.py` : très ancienne version (secours) |
| `check_demo.py` | Vérification automatique complète |

**Lancement** : `source .venv/bin/activate` puis `bash lancer_demo.sh` (charge `.env`, ouvre un tunnel https si
`cloudflared` est installé : micro et GPS du téléphone exigent https).
- Rafi9a ne promet jamais un crédit, ne demande jamais de code secret, ne cite que des chiffres du contexte.

## 5. Règles techniques
- Les noms de colonnes sont partagés entre `generate_data.py`, `vision_audit.py` et `train_model.py` (`FEATURES`).
  `genre`, `zone`, `gouvernorat`, `age` ne doivent **jamais** entrer dans `FEATURES`.
- Le mode démo doit **toujours** marcher sans clé API ; seule `generate_voices.py` a besoin d'Internet.
- Ne pas lancer `generate_voices.py --force` (écraserait les voix enregistrées).
- Streamlit : `width="stretch"` (pas `use_container_width`).
- Modifications **minimales et ciblées** ; ne pas réécrire un fichier entier sans raison.
- Après chaque modification : `python check_demo.py` doit afficher « DEMO PRETE », puis tester
  `bash lancer_demo.sh` (téléphone `localhost:8000` + agent `localhost:8600`).
