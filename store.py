"""
Stockage partage de la demo "vraie application" (telephone <-> espace agent).
Un simple fichier JSON, ecrit de facon atomique : l'API (telephone) et
l'espace agent (Streamlit) le lisent et l'ecrivent tous les deux.
"""

import json
import os
import tempfile

import bcrypt

PATH = "data/demo_store.json"
PIN_DEMO = "1234"          # code de demonstration ; JAMAIS stocke en clair (uniquement son hash bcrypt)
ROUNDS = 10                # tours bcrypt : sur cette machine 12 tours = ~3 s, 10 tours = ~0,8 s
_HASH_PIN = {}             # cache : un meme code ne se recalcule pas

COMPTE_BAYA = {
    "nom": "Khalti Baya",
    "solde": 312.5,
    "operations": [
        {"date": "Aujourd'hui", "libelle": "Paiement reçu · Salma (2 sacs)", "montant": 90.0},
        {"date": "Hier", "libelle": "Facture STEG", "montant": -38.4},
        {"date": "Hier", "libelle": "Paiement reçu · Boutique Dar Sonia", "montant": 135.0},
        {"date": "Lun.", "libelle": "Épargne · objectif « tissus »", "montant": -15.0},
        {"date": "Lun.", "libelle": "Paiement reçu · Amel", "montant": 45.0},
        {"date": "Sam.", "libelle": "Recharge téléphone", "montant": -5.0},
    ],
    "notifications": [],
}


def _propre(o):
    """Convertit les types numpy en types Python simples (pour JSON)."""
    if isinstance(o, dict):
        return {str(k): _propre(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_propre(v) for v in o]
    if hasattr(o, "item"):
        try:
            return o.item()
        except Exception:  # noqa: BLE001
            return str(o)
    if isinstance(o, float) and o != o:      # NaN
        return None
    return o


def pin_hash(pin):
    """Hash bcrypt (jamais le code en clair, jamais le meme hash deux fois)."""
    if pin not in _HASH_PIN:
        _HASH_PIN[pin] = bcrypt.hashpw(pin.encode("utf-8"), bcrypt.gensalt(rounds=ROUNDS)).decode("ascii")
    return _HASH_PIN[pin]


def _cout(h):
    """Nombre de tours d'un hash bcrypt ('$2b$10$...' -> 10), ou None si illisible."""
    try:
        return int(str(h).split("$")[2])
    except (IndexError, ValueError):
        return None


def vide():
    compte = json.loads(json.dumps(COMPTE_BAYA))
    compte["pin_hash"] = pin_hash(PIN_DEMO)      # le PIN de demo n'existe qu'en hash
    return {"comptes": {"USR-BAYA": compte}, "dossiers": {}}


def lire():
    if not os.path.exists(PATH):
        return vide()
    try:
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return vide()
    for c in (data.get("comptes") or {}).values():     # migration : store sans pin_hash, ou hash a l'ancien cout de calcul
        if isinstance(c, dict) and _cout(c.get("pin_hash")) != ROUNDS:
            c["pin_hash"] = pin_hash(PIN_DEMO)          # demo : un seul compte, son code est PIN_DEMO
    return data


def ecrire(data):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PATH), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(_propre(data), f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def maj(fonction):
    """Lit, modifie avec `fonction(data)`, puis reecrit."""
    data = lire()
    resultat = fonction(data)
    ecrire(data)
    return resultat


def reinitialiser():
    ecrire(vide())

