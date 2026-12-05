"""
ZIYARA - Marques (marque blanche totale)
========================================
TOUT ce que la cliente voit ou entend vient d'un « pack de marque »
(config/marques/{id}.json) choisi par l'institution qui achete l'extension.

Un pack decrit : les noms (service, assistante, score, institution, app hote),
la charte (couleurs, logo, police, rayon), l'assistante (genre, voix, salutations,
ton, FAQ), le vocabulaire, les langues, les metiers autorises, les regles
(seuils, montants, durees, remboursement, visite), les textes legaux et les
notifications. Plus aucun nom n'est ecrit en dur dans l'interface.

Aucun vrai nom de banque, wallet, assureur ou sponsor : uniquement des packs
de demonstration (« Banque Demo », « Banque Islamique Demo », « Assurance Demo »,
« Wallet Demo »).
"""

import json
import os
import re

CONFIG_DIR = "config"
MARQUES_DIR = os.path.join(CONFIG_DIR, "marques")
TEXTES_DIR = os.path.join(CONFIG_DIR, "textes")
VOCAB_PATH = os.path.join(CONFIG_DIR, "vocabulaire.json")
METIERS_PATH = os.path.join(CONFIG_DIR, "metiers.json")
ACTIF_PATH = os.path.join(CONFIG_DIR, "marque_active.json")

MARQUE_DEFAUT = "wallet_demo"
LANGUES = ("fr", "ar", "ar-TN")

# Variables de marque remplacees dans les textes (le reste est laisse a l'app :
# {nom}, {n}, {pct}, {code}, {objet}, {icone}, {libelle}, {phrase_signature}).
def _variables(pack, vocab):
    n, t = pack["noms"], pack["theme"]
    v = {"service": n["service"], "assistante": n["assistante"], "score": n["score"],
         "institution": n["institution"], "app_hote": n["app_hote"],
         "emoji_service": t.get("emoji_service", "✦")}
    v.update(vocab)
    return v


def _remplir(texte, variables):
    if not isinstance(texte, str):
        return texte
    for k, val in variables.items():
        texte = texte.replace("{" + k + "}", str(val))
    return texte


def _lire_json(chemin, defaut=None):
    if not os.path.exists(chemin):
        return defaut
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------
# Packs de marque : lecture / ecriture / activation
# --------------------------------------------------------------------------
def lister():
    """Tous les packs de marque disponibles (tries par identifiant)."""
    if not os.path.isdir(MARQUES_DIR):
        return []
    out = []
    for nom in sorted(os.listdir(MARQUES_DIR)):
        if nom.endswith(".json"):
            p = _lire_json(os.path.join(MARQUES_DIR, nom))
            if p:
                out.append(p)
    return out


def charger(id_marque):
    return _lire_json(os.path.join(MARQUES_DIR, f"{id_marque}.json"))


def sauver(pack):
    os.makedirs(MARQUES_DIR, exist_ok=True)
    with open(os.path.join(MARQUES_DIR, f"{pack['id']}.json"), "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=2)
    return pack


def activer(pack):
    """Enregistre le pack et le rend actif pour l'app cliente."""
    if isinstance(pack, str):
        pack = charger(pack)
    sauver(pack)
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(ACTIF_PATH, "w", encoding="utf-8") as f:
        json.dump({"id": pack["id"]}, f, ensure_ascii=False)
    return pack


def actif():
    """Pack de marque actif (Wallet Demo par defaut)."""
    ref = _lire_json(ACTIF_PATH) or {}
    return charger(ref.get("id") or MARQUE_DEFAUT) or charger(MARQUE_DEFAUT)


def id_actif():
    ref = _lire_json(ACTIF_PATH) or {}
    return ref.get("id") or MARQUE_DEFAUT


# --------------------------------------------------------------------------
# Vocabulaire et metiers
# --------------------------------------------------------------------------
def vocabulaires():
    return _lire_json(VOCAB_PATH, {})


def vocabulaire(pack):
    """Mots affiches pour le vocabulaire du pack (credit, taux, mensualite...)."""
    return dict(vocabulaires().get(pack.get("vocabulaire", "classique"), {}))


def metiers():
    return _lire_json(METIERS_PATH, {})


def metier(id_metier):
    """Fiche complete d'un metier : libelles, activite, compteur, 3 roles photo."""
    return metiers().get(id_metier)


def metier_pour_pack(pack):
    """Metier actif : premier metier autorise par le pack (l'app peut en changer)."""
    dispo = pack.get("metiers") or list(metiers().keys())
    return dispo[0] if dispo else None


def metier_pour_activite(activite):
    """Retrouve le metier dont l'ACTIVITE (ex. « broderie_couture ») correspond,
    pour fournir les bons roles photo (audit vision). Repli : broderie."""
    for m, fiche in metiers().items():
        if fiche.get("activite") == activite:
            return m
    return "broderie"


def roles(id_metier):
    """Les 3 roles de photo du metier : [{role, icone, libelle_fr, libelle_ar, consigne_vision}]."""
    m = metier(id_metier) or {}
    return m.get("roles", [])


def consignes_vision(id_metier):
    """Texte « role = consigne » a injecter dans le prompt de vision (par metier)."""
    lignes = []
    for r in roles(id_metier):
        lignes.append(f'    "{r["role"]}.jpg"  = {r["consigne_vision"]} ;')
    return "\n".join(lignes)


def activite_metier(id_metier):
    """Activite (taux d'assurance) associee au metier."""
    m = metier(id_metier) or {}
    return m.get("activite", "broderie_couture")


# --------------------------------------------------------------------------
# Textes de l'interface (resolus dans une langue)
# --------------------------------------------------------------------------
def _textes_langue(langue, pack, vocab):
    brut = _lire_json(os.path.join(TEXTES_DIR, f"{langue}.json"), {}) or {}
    variables = _variables(pack, vocab)
    return {k: _remplir(v, variables) for k, v in brut.items() if k != "note"}


def secondaire_de(langue):
    return "fr" if str(langue).startswith("ar") else "ar-TN"


def config_marque(langue=None):
    """Pack actif + textes resolus (langue demandee) -> reponse de GET /v1/marque."""
    pack = actif()
    vocab = vocabulaire(pack)
    langues = pack.get("langues") or list(LANGUES)
    langue = langue if langue in langues else pack.get("langue_defaut", "fr")
    secondaire = secondaire_de(langue)
    dispo = [m for m in (pack.get("metiers") or list(metiers().keys())) if m in metiers()]
    metier_id = metier_pour_pack(pack)
    return {
        "id": pack["id"],
        "niveau": pack.get("niveau", "co-branding"),
        "noms": pack["noms"],
        "assistante": {"nom": pack["noms"]["assistante"], "genre": pack["assistante"].get("genre", "f"),
                       "ton": pack["assistante"].get("ton", "chaleureux"),
                       "salutation_ar": pack["assistante"].get("salutation_ar", ""),
                       "salutation_fr": pack["assistante"].get("salutation_fr", "")},
        "theme": pack["theme"],
        "vocabulaire": pack.get("vocabulaire", "classique"),
        "mots": vocab,
        "langues": langues, "langue": langue, "langue_defaut": pack.get("langue_defaut", "fr"),
        "rtl": str(langue).startswith("ar"), "rtl_secondaire": str(secondaire).startswith("ar"),
        "textes": _textes_langue(langue, pack, vocab),
        "textes_secondaires": _textes_langue(secondaire, pack, vocab),
        "metiers": [{"id": m, **(metier(m) or {})} for m in dispo],
        "metier": metier_id,
        "regles": pack.get("regles", {}),
        "textes_legaux": pack.get("textes_legaux", {}),
        "notifications": pack.get("notifications", ["app"]),
        "mention_ziyara": bool(pack.get("mention_ziyara", True)),
        "voix_tts": pack["assistante"].get("voix_tts", "ar-TN-ReemNeural"),
    }


def textes_affiches(pack=None, langue="fr"):
    """Tous les textes affiches en FRANCAIS pour un pack (pour le test de vocabulaire)."""
    pack = pack or actif()
    vocab = vocabulaire(pack)
    textes = list(_textes_langue(langue, pack, vocab).values())
    textes += list((pack.get("textes_legaux") or {}).values())
    textes += list(vocab.values())
    textes += [pack["noms"].get("service", ""), pack["noms"].get("assistante", "")]
    textes += [pack["assistante"].get("salutation_fr", "")]
    return [t for t in textes if isinstance(t, str)]


def mots_interdits(pack=None, mots=("intérêt", "taux d'intérêt", "interets")):
    """Renvoie les textes affiches qui contiennent un mot interdit (ex. mode islamique)."""
    trouves = []
    for t in textes_affiches(pack):
        bas = t.lower()
        for m in mots:
            if m.lower() in bas:
                trouves.append(t)
                break
    return trouves


def slug(txt):
    t = re.sub(r"[^a-zA-Z0-9]+", "_", (txt or "").strip().lower()).strip("_")
    return t or "marque"
