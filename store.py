"""
Stockage partage de la demo "vraie application" (telephone <-> espace agent).
Un simple fichier JSON, ecrit de facon atomique : l'API (telephone) et
l'espace agent (Streamlit) le lisent et l'ecrivent tous les deux.
"""

import json
import os
import tempfile

PATH = "data/demo_store.json"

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


def vide():
    return {"comptes": {"USR-BAYA": json.loads(json.dumps(COMPTE_BAYA))}, "dossiers": {}}


def lire():
    if not os.path.exists(PATH):
        return vide()
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return vide()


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

