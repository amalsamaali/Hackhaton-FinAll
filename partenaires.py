"""
ZIYARA - Partenaires (personnalisation par institution)
=======================================================
ZIYARA ne recoit JAMAIS le jeu de donnees d'une institution. Elle publie un
"contrat de champs" (config/contrat_champs.json). L'institution dit quels champs
elle possede et le NOM DE SES COLONNES. Le score SANAD s'adapte ensuite aux
champs disponibles : les variables non fournies prennent une valeur PRUDENTE.

Aucun vrai nom d'institution : uniquement des noms de demonstration
(« Banque Demo », « Wallet Demo », « Microfinance Demo », « Assurance Demo »).
"""

import json
import os
import re
import unicodedata

import train_model as tm

CONFIG_DIR = "config"
CONTRAT_PATH = os.path.join(CONFIG_DIR, "contrat_champs.json")
PRESETS_PATH = os.path.join(CONFIG_DIR, "presets.json")
PARTENAIRES_DIR = os.path.join(CONFIG_DIR, "partenaires")
ACTIF_PATH = os.path.join(CONFIG_DIR, "partenaire_actif.json")
EXEMPLES_DIR = os.path.join(CONFIG_DIR, "exemples")

# Valeurs PRUDENTES des variables de comportement (SANAD) non fournies par
# l'institution : ni bonus ni penalite. Les variables photo (ZIYARA) prennent
# les valeurs PRE_AUDIT_DEFAULTS de train_model.
DEFAUTS_SANAD = {
    "anciennete_wallet_mois": 0, "nb_encaissements_mois": 0, "montant_moyen_encaissement": 0.0,
    "revenu_mensuel_wallet": 0.0, "cv_encaissements": 0.8, "ratio_retrait_cash": 0.7,
    "nb_factures_payees_6m": 0, "taux_factures_a_temps": 0.5, "a_objectif_epargne": 0,
    "epargne_mensuelle_moy": 0.0, "regularite_epargne": 0.0, "nb_contreparties_uniques": 0,
    "recoit_diaspora": 0, "nb_parrainages_actifs": 0, "micro_assurance_active": 0,
    "indice_eveil_financier": 0.0, "montant_credit_demande": 500.0, "duree_mois": 12,
}

# Deux fichiers d'exemple (config/exemples/) et le mapping d'exemple associe :
# {cle du contrat ZIYARA : nom de colonne de l'institution}.
EXEMPLES = {
    "banque": {
        "nom": "Banque Demo", "type": "banque", "csv": "exemple_banque.csv",
        "colonnes": {
            "identite.id_client_pseudonyme": "ID_CLIENT",
            "identite.date_ouverture_compte": "ANCIENNETE_MOIS",
            "transactions.date": "DATE_DERNIERE_OP",
            "transactions.montant_millimes": "MONTANT_MOY_MILLIMES",
            "transactions.sens": "PART_RETRAIT_CASH",
            "transactions.type": "NB_OPERATIONS_MOIS",
            "credits_passes.montant_millimes": "MONTANT_CREDIT_PASSE_MILLIMES",
        },
    },
    "wallet": {
        "nom": "Wallet Demo", "type": "wallet", "csv": "exemple_wallet.csv",
        "colonnes": {
            "identite.id_client_pseudonyme": "ID_PORTEUR",
            "transactions.date": "DATE_DERNIERE_OP",
            "transactions.montant_millimes": "MONTANT_MOY_ENCAISSEMENT_MILLIMES",
            "transactions.sens": "PART_RETRAIT_CASH",
            "transactions.type": "NB_ENCAISSEMENTS_MOIS",
            "factures.date_paiement": "TAUX_FACTURES_A_TEMPS",
            "epargne.solde_millimes": "EPARGNE_MOY_MILLIMES",
            "epargne.epargne_automatique": "EPARGNE_AUTO",
        },
    },
}

_cache = {}


def _lire_json(chemin, defaut=None):
    if not os.path.exists(chemin):
        return defaut
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


def slug(txt):
    """« Banque Demo » -> « banque_demo » (identifiant de fichier sur)."""
    t = unicodedata.normalize("NFKD", txt or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-zA-Z0-9]+", "_", t).strip("_").lower() or "institution"


def contrat():
    """Catalogue complet des champs ZIYARA (config/contrat_champs.json)."""
    if "contrat" not in _cache:
        _cache["contrat"] = _lire_json(CONTRAT_PATH, {"groupes": {}})
    return _cache["contrat"]


def presets():
    """Prereglages par type d'institution (config/presets.json)."""
    if "presets" not in _cache:
        _cache["presets"] = _lire_json(PRESETS_PATH, {"types": {}})
    return _cache["presets"]


def catalogue():
    """{ « groupe.champ » : {..info du champ..} } (cle complete et unique)."""
    out = {}
    for g, bloc in contrat().get("groupes", {}).items():
        for c, info in bloc.get("champs", {}).items():
            out[f"{g}.{c}"] = {**info, "groupe": g, "champ": c,
                               "libelle_groupe": bloc.get("libelle_fr", g)}
    return out


# --------------------------------------------------------------------------
# Institution : creation / lecture / ecriture
# --------------------------------------------------------------------------
def nouveau(type_, nom=None, id_partenaire=None):
    """Construit une institution a partir du prereglage de son type."""
    p = presets()["types"][type_]
    return {
        "id": id_partenaire or slug(nom or p["nom"]),
        "nom": nom or p["nom"],
        "type": type_,
        "couleur_principale": p["couleur_principale"],
        "logo": p["logo"],
        "champs_disponibles": {c: "" for c in p["champs"]},
        "produit": p["produit"],
        "visite_virtuelle_obligatoire": p.get("visite_virtuelle_obligatoire", False),
        "seuils": dict(p["seuils"]),
    }


def chemin_partenaire(pid):
    return os.path.join(PARTENAIRES_DIR, f"{pid}.json")


def charger(pid):
    return _lire_json(chemin_partenaire(pid))


def sauver(partenaire):
    os.makedirs(PARTENAIRES_DIR, exist_ok=True)
    with open(chemin_partenaire(partenaire["id"]), "w", encoding="utf-8") as f:
        json.dump(partenaire, f, ensure_ascii=False, indent=2)
    return partenaire


def lister():
    if not os.path.isdir(PARTENAIRES_DIR):
        return []
    out = []
    for nom in sorted(os.listdir(PARTENAIRES_DIR)):
        if nom.endswith(".json"):
            p = _lire_json(os.path.join(PARTENAIRES_DIR, nom))
            if p:
                out.append(p)
    return out


def activer(partenaire):
    """Enregistre l'institution et la rend active pour l'app cliente."""
    sauver(partenaire)
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(ACTIF_PATH, "w", encoding="utf-8") as f:
        json.dump({"id": partenaire["id"]}, f, ensure_ascii=False)
    return partenaire


def active():
    ref = _lire_json(ACTIF_PATH)
    if not ref or not ref.get("id"):
        return None
    return charger(ref["id"])


def config_active():
    """Resume de l'institution active pour /v1/config (None si aucune)."""
    p = active()
    if not p:
        return None
    return {"id": p["id"], "nom": p["nom"], "type": p["type"],
            "couleur_principale": p["couleur_principale"], "logo": p["logo"],
            "produit": p["produit"], "seuils": p.get("seuils", {})}


def partenaire_exemple(cle):
    """Institution d'exemple (prereglage du type + mapping des colonnes d'exemple)."""
    e = EXEMPLES[cle]
    p = nouveau(e["type"], e["nom"], id_partenaire=f"exemple_{cle}")
    p["champs_disponibles"] = dict(e["colonnes"])
    return p


# --------------------------------------------------------------------------
# Couverture des donnees
# --------------------------------------------------------------------------
def variables_alimentees(partenaire):
    """Variables du modele alimentees par les champs coches (union des « alimente »)."""
    cat = catalogue()
    fournies = set()
    for cle in (partenaire.get("champs_disponibles") or {}):
        info = cat.get(cle)
        if info:
            fournies.update(info.get("alimente") or [])
    return sorted(v for v in fournies if v in tm.FEATURES)


def couverture(partenaire):
    """% des variables de COMPORTEMENT (SANAD) alimentees par les champs coches.

    Les 7 variables d'audit photo (ZIYARA) ne viennent pas de l'institution mais
    de la visite virtuelle : elles sont donc comptees a part.
    """
    fournies = [v for v in variables_alimentees(partenaire) if v in tm.FEATURES_SANAD]
    return round(100 * len(fournies) / len(tm.FEATURES_SANAD))


def variables_estimees(partenaire):
    """Variables de comportement (SANAD) non fournies -> estimees par defaut."""
    fournies = set(variables_alimentees(partenaire))
    return [v for v in tm.FEATURES_SANAD if v not in fournies]


# --------------------------------------------------------------------------
# Mapping et scoring
# --------------------------------------------------------------------------
def mapper(partenaire, ligne):
    """ligne : dict d'une ligne CSV (colonnes de l'institution) -> {champ ZIYARA: valeur}."""
    out = {}
    for cle, colonne in (partenaire.get("champs_disponibles") or {}).items():
        if colonne and colonne in ligne:
            out[cle] = ligne[colonne]
    return out


def _nombre(s):
    try:
        return float(str(s).replace(",", ".").replace(" ", "").strip())
    except (TypeError, ValueError):
        return None


def _vide(v):
    if v is None:
        return True
    if isinstance(v, float) and v != v:      # NaN
        return True
    return str(v).strip() == ""


def _convertir(cle, valeur):
    """Convertit une valeur brute selon le type declare dans le contrat."""
    if _vide(valeur):
        return None
    t = (catalogue().get(cle) or {}).get("type")
    s = str(valeur).strip()
    if t == "montant_millimes":              # millimes -> DT (le modele est en DT)
        n = _nombre(s)
        return n / 1000.0 if n is not None else None
    if t == "booleen":
        return 1 if s.lower() in ("1", "true", "vrai", "oui", "yes", "نعم") else 0
    n = _nombre(s)
    return n if n is not None else s


def variables_modele(donnees_mappees, partenaire=None):
    """Transforme les donnees mappees au format ZIYARA en variables du modele.

    Champs absents -> valeurs PRUDENTES par defaut (DEFAUTS_SANAD + PRE_AUDIT_DEFAULTS).
    Renvoie {variables, fournies, imputees}.
    """
    variables = dict(DEFAUTS_SANAD)
    variables.update(tm.PRE_AUDIT_DEFAULTS)
    cat = catalogue()
    fournies = set()
    for cle, valeur in (donnees_mappees or {}).items():
        info = cat.get(cle)
        if not info:
            continue
        val = _convertir(cle, valeur)
        if val is None:
            continue
        for v in (info.get("alimente") or []):
            if v in variables:
                variables[v] = val
                fournies.add(v)
    # Le revenu mensuel est derive : nb d'encaissements x montant moyen.
    if {"nb_encaissements_mois", "montant_moyen_encaissement"} <= fournies:
        variables["revenu_mensuel_wallet"] = round(
            variables["nb_encaissements_mois"] * variables["montant_moyen_encaissement"], 1)
    return {"variables": variables, "fournies": sorted(fournies),
            "imputees": [v for v in tm.FEATURES if v not in fournies]}


_bundle = None


def _bundle_modele():
    global _bundle
    if _bundle is None:
        _bundle = tm.load_bundle()
    return _bundle


def scorer(partenaire, donnees_mappees):
    """Pre-eligibilite SANAD d'UN client a partir des seuls champs disponibles."""
    vm = variables_modele(donnees_mappees, partenaire)
    res = tm.score_profile(_bundle_modele(), tm.without_audit(vm["variables"]))
    return {"score_sanad": res["score_sanad"], "proba_defaut": res["proba_defaut"],
            "palier": res["palier"], "plafond_tnd": res["plafond_tnd"],
            "couverture": couverture(partenaire),
            "fournies": vm["fournies"], "imputees": vm["imputees"]}
