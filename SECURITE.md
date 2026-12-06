# ZIYARA — Sécurité des données

Ce document décrit les protections **en place** dans le prototype, et ce qui **reste à faire**
avant une mise en production réelle. Il ne montre ni clé, ni contenu de `.env`.

---

## 1. Protections en place

### 1.1 Chiffrement au repos (module `securite.py`, Fernet / `cryptography`)
- Une clé secrète est stockée dans `.env` (`ZIYARA_CLE_CHIFFREMENT`), **jamais affichée ni versionnée**.
- **Photos de l'atelier** (`data/uploads/**`) et **signatures vocales** (`data/signatures/**`) sont
  chiffrées **sur le disque** : le fichier en clair est remplacé par `<nom>.enc`.
- Le chiffrement a lieu **juste après l'analyse** : les contrôles GPS / EXIF / empreinte SHA-256 se font
  toujours sur le fichier **en clair** (`vision_audit.anti_fraude`), puis on chiffre.
- L'espace agent déchiffre **en mémoire uniquement**, pour l'affichage de la photo ou l'écoute de la
  signature vocale (`agent.py`). Rien n'est réécrit en clair sur le disque.
- Les photos de **démonstration** (`demo_photos/`) ne sont pas concernées : elles ne sont pas des données personnelles.

> ⚠️ **Si la clé est perdue, les fichiers `.enc` sont définitivement illisibles.**
> Garder une copie de sauvegarde de la clé **hors du projet** (gestionnaire de secrets / coffre).

### 1.2 Journal d'audit infalsifiable (`audits/decisions.jsonl`)
- Chaque ligne porte `hash_precedent` et `hash` :
  `hash = sha256(contenu de la ligne + hash de la ligne précédente)` (chaîne de hachage).
- `verifier_journal()` renvoie `OK` ou `« ligne N modifiée »`.
- L'espace agent affiche un badge : **🔒 Journal intègre** ou **⚠️ Journal modifié**.
- Modifier, insérer ou réordonner une ligne **rompt la chaîne** et est détecté.
- Les lignes historiques (avant activation) ont été enchaînées une fois via `migrer_journal()`
  (copie de sécurité : `audits/decisions.jsonl.avant_hash`).

### 1.3 Conservation (script `nettoyage.py`)
- Supprime photos et signatures des **dossiers clos** (décision prise) de **plus de 90 jours**.
- Les dossiers en cours ne sont **jamais** touchés.
- `python nettoyage.py --essai` montre ce qui serait supprimé, sans rien effacer.

### 1.4 Permissions et dépôt Git
- `.env` en `600` (lecture/écriture propriétaire uniquement) ; `data/` en `600` (fichiers) / `700` (dossiers).
- `.gitignore` couvre `.env*`, `data/`, `audits/`, `*.enc` : aucune donnée sensible ne part dans Git.

### 1.5 Sécurité applicative (déjà en place, session précédente)
- Mots de passe / PIN **hachés (bcrypt)**, jamais en clair.
- Jetons Bearer par session, CORS limité aux origines de l'app, limitation de débit (slowapi).
- Aucun nom de sponsor dans le code ; mode démo fonctionnel **sans clé API**.

---

## 2. Audit du code (bandit + pip-audit)

### 2.1 Analyse statique — `bandit -r . -x ./.venv,./_archive`
| Gravité | Avant | Après |
|---|---|---|
| HIGH | 2 | **0** |
| MEDIUM | 1 | **0** |
| LOW | 10 | 10 |

Corrections appliquées :
- **HIGH (B324, MD5)** dans `api.py` et `darija.py` : ces MD5 ne servent qu'à **nommer un fichier de cache**
  audio (jamais à de la sécurité) → `usedforsecurity=False`.
- **MEDIUM (B301, pickle)** dans `train_model.py` : `pickle.load` d'un modèle **produit localement**
  (`models/lgbm_sanad.pkl`), jamais d'un fichier externe → `# nosec B301` justifié.

### 2.2 Ce qui reste (LOW — non bloquant)
| Code | Occurrences | Nature | Décision |
|---|---|---|---|
| B110 | 5 | `try/except: pass` | Volontaire (robustesse démo, ex. lecture `.env`) |
| B603 | 2 | `subprocess` sans shell | `sys.executable` uniquement (pas d'entrée utilisateur) |
| B404 | 1 | `import subprocess` | Idem |
| B403 | 1 | `import pickle` | Modèle local, voir 2.1 |
| B311 | 1 | `random` non cryptographique | Code du défi photo (démo, pas un secret) |

### 2.3 Dépendances — `pip-audit`
| Paquet | Version | Vulnérabilités connues | Correctif |
|---|---|---|---|
| cryptography | 48.0.1 | 6 avis (PYSEC-2026-3552/3553/3554) | ≥ 49.0.0 / 50.0.0 |

- **Statut** : l'environnement de démo n'a **pas de wheel précompilé** pour `cryptography ≥ 49`
  (compilation Rust indisponible) → l'upgrade échoue. La version reste donc 48.0.1.
- **À faire en production** : installer `cryptography ≥ 50.0.0` dans un build maîtrisé.

### 2.4 Recherche de secrets oubliés
`grep -rnE "AIza|sk-ant|api_secret" --include=*.py --include=*.js .` (hors `.env`) :
- 1 seule correspondance — `detection_ia.py` lit `os.environ["SIGHTENGINE_API_SECRET"]`
  (lecture d'une **variable d'environnement**, pas une valeur écrite dans le code).
- **Aucune clé en dur** dans le code ou le JavaScript.

---

## 3. Ce qui reste à faire pour la production

1. **Base de données chiffrée + isolation par institution**
   Remplacer le fichier JSON partagé par **PostgreSQL** (chiffrement au repos, TLS en transit) avec
   **isolation par tenant** (chaque institution ne voit que ses dossiers) et *row-level security*.
2. **HTTPS obligatoire**
   Servir l'application **exclusivement en https** (le micro et le GPS du téléphone l'exigent déjà),
   HSTS, redirection http→https, certificats gérés.
3. **Rotation des clés**
   Procédure de **rotation** de `ZIYARA_CLE_CHIFFREMENT` (re-chiffrement progressif) et de la clé de
   signature du journal ; stockage des clés dans un **coffre** (KMS / gestionnaire de secrets), hors du dépôt.
4. **Test d'intrusion**
   AUDIT externe (pentest) de l'API, des routes authentifiées et du parcours mobile avant ouverture au public.
5. **Conformité réglementaire (Tunisie)**
   - **Déclaration INPDP** (Instance Nationale de Protection des Données Personnelles) pour le traitement
     de données personnelles (photos, voix, position).
   - **Loi n° 2004-63** relative à la protection des données à caractère personnel : base légale,
     consentement explicite, durée de conservation, droits d'accès et de suppression.
   - Registre des traitements, analyse d'impact (AIPD), et information claire de la bénéficiaire.

---

*Prototype FinAll 2026 · données synthétiques · l'IA recommande, l'humain décide.*
