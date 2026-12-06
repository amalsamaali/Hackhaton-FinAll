"""
ZIYARA - Securite : chiffrement au repos (Fernet) + journal d'audit infalsifiable
==================================================================================
Deux protections, sans jamais afficher la cle :

1. CHIFFREMENT AU REPOS
   Les photos de l'atelier (data/uploads) et les signatures vocales (data/signatures)
   sont chiffrees sur le disque juste APRES l'analyse (les controles GPS / EXIF / hash
   se font toujours sur le fichier en clair). Le fichier en clair est remplace par
   « <nom>.enc ». L'espace agent les dechiffre en memoire uniquement pour l'affichage.
   La cle est lue dans .env sous ZIYARA_CLE_CHIFFREMENT. Si la cle est perdue, les
   fichiers .enc sont definitivement illisibles : en garder une copie hors du projet.

2. JOURNAL D'AUDIT INFALSIFIABLE
   Chaque ligne de audits/decisions.jsonl porte « hash_precedent » et « hash »
   (sha256 du contenu de la ligne + hash de la ligne precedente). Modifier une ligne
   rompt la chaine : verifier_journal() le detecte et indique le numero de ligne.
"""

import hashlib
import json
import os

from cryptography.fernet import Fernet, InvalidToken

ENV_PATH = ".env"
CLE_ENV = "ZIYARA_CLE_CHIFFREMENT"
JOURNAL = os.path.join("audits", "decisions.jsonl")
GENESE = "GENESE"                                  # ancre de la chaine (1re ligne)
DOSSIERS_SENSIBLES = ("data/uploads", "data/signatures", "data/videos")


# --------------------------------------------------------------------------
# Cle de chiffrement
# --------------------------------------------------------------------------
def _cle_depuis_env():
    """Lit la cle depuis l'environnement, sinon depuis le fichier .env (jamais affichee)."""
    cle = os.environ.get(CLE_ENV)
    if cle:
        return cle.strip()
    if os.path.exists(ENV_PATH):
        for ligne in open(ENV_PATH, encoding="utf-8"):
            ligne = ligne.strip()
            if ligne.startswith(CLE_ENV + "="):
                return ligne.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def cle_presente():
    """Vrai si la cle de chiffrement existe (sans jamais la reveler)."""
    return bool(_cle_depuis_env())


def _fernet():
    cle = _cle_depuis_env()
    if not cle:
        raise RuntimeError(f"Cle absente : ajouter {CLE_ENV}=... dans .env")
    return Fernet(cle.encode("ascii"))


def chiffrer_octets(donnees):
    """Renvoie le jeton Fernet (octets) correspondant aux donnees."""
    return _fernet().encrypt(donnees)


def dechiffrer_jeton(jeton):
    """Dechiffre un jeton Fernet ; leve InvalidToken si la cle est mauvaise."""
    return _fernet().decrypt(jeton)


# --------------------------------------------------------------------------
# Fichiers chiffres (.enc)
# --------------------------------------------------------------------------
def est_chiffre(chemin):
    return bool(chemin) and chemin.endswith(".enc")


def _sous_dossier_sensible(chemin):
    p = os.path.normpath(os.path.abspath(chemin))
    for d in DOSSIERS_SENSIBLES:
        base = os.path.normpath(os.path.abspath(d))
        if p == base or p.startswith(base + os.sep):
            return True
    return False


def chemin_fichier(chemin):
    """Chemin reel d'un fichier (en clair ou chiffre), ou None s'il n'existe pas."""
    if not chemin:
        return None
    if os.path.exists(chemin):
        return chemin
    if os.path.exists(chemin + ".enc"):
        return chemin + ".enc"
    return None


def chiffrer_fichier(chemin):
    """Chiffre un fichier sensible sur place -> « chemin.enc », puis supprime le clair.
    Ne fait rien (renvoie None) si le fichier est absent, deja chiffre, hors des dossiers
    sensibles (data/uploads, data/signatures) ou si la cle est absente."""
    if not chemin or not os.path.exists(chemin) or est_chiffre(chemin):
        return None
    if not _sous_dossier_sensible(chemin) or not cle_presente():
        return None
    with open(chemin, "rb") as f:
        donnees = f.read()
    cible = chemin + ".enc"
    with open(cible, "wb") as f:
        f.write(chiffrer_octets(donnees))
    os.remove(chemin)
    return cible


def chiffrer_paths(paths):
    """Chiffre une liste de photos (ignore les fichiers hors dossiers sensibles)."""
    return [cible for p in paths or [] if (cible := chiffrer_fichier(p))]


def dechiffrer_octets(chemin):
    """Renvoie les octets en clair d'un fichier (dechiffre s'il est .enc), ou None."""
    p = chemin_fichier(chemin)
    if not p:
        return None
    with open(p, "rb") as f:
        donnees = f.read()
    if p.endswith(".enc"):
        try:
            return dechiffrer_jeton(donnees)
        except InvalidToken:
            return None                            # cle differente : illisible
    return donnees


# --------------------------------------------------------------------------
# Journal d'audit infalsifiable (chaine de hash)
# --------------------------------------------------------------------------
def _hash_ligne(entree, hash_precedent):
    """sha256(contenu de la ligne + hash precedent). Deterministe (cles triees)."""
    corps = {k: v for k, v in entree.items() if k != "hash"}
    texte = json.dumps(corps, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256((texte + hash_precedent).encode("utf-8")).hexdigest()


def _dernier_hash(chemin=JOURNAL):
    """Hash de la derniere ligne du journal (ancre GENESE si le journal est vide)."""
    if not os.path.exists(chemin):
        return GENESE
    dernier = GENESE
    for ligne in open(chemin, encoding="utf-8"):
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            dernier = json.loads(ligne).get("hash") or dernier
        except json.JSONDecodeError:
            pass
    return dernier


def ajouter_decision(entree, chemin=JOURNAL):
    """Ajoute une decision au journal avec hash_precedent + hash. Renvoie le hash ecrit."""
    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    precedent = _dernier_hash(chemin)
    entree = dict(entree)
    entree["hash_precedent"] = precedent
    entree["hash"] = _hash_ligne(entree, precedent)
    with open(chemin, "a", encoding="utf-8") as f:
        f.write(json.dumps(entree, ensure_ascii=False) + "\n")
    return entree["hash"]


def verifier_journal(chemin=JOURNAL):
    """Verifie la chaine du journal. Renvoie (ok, message) ; message = « ligne N modifiee » si altere."""
    if not os.path.exists(chemin):
        return True, "journal absent"
    precedent = GENESE
    with open(chemin, encoding="utf-8") as f:
        for n, ligne in enumerate(f, 1):
            ligne = ligne.strip()
            if not ligne:
                continue
            try:
                e = json.loads(ligne)
            except json.JSONDecodeError:
                return False, f"ligne {n} illisible"
            if "hash" not in e or "hash_precedent" not in e:
                return False, f"ligne {n} modifiee (sans empreinte)"
            if e["hash_precedent"] != precedent:
                return False, f"ligne {n} modifiee (chaine rompue)"
            if e["hash"] != _hash_ligne(e, precedent):
                return False, f"ligne {n} modifiee"
            precedent = e["hash"]
    return True, "OK"


def migrer_journal(chemin=JOURNAL):
    """Ajoute une empreinte aux lignes existantes (une seule fois). Ne retouche rien si
    le journal est deja entierement enchainee. Renvoie le nombre de lignes traitees."""
    if not os.path.exists(chemin):
        return 0
    with open(chemin, encoding="utf-8") as f:
        lignes = [json.loads(l) for l in f if l.strip()]
    if not lignes or any("hash" in e for e in lignes):
        return 0                                   # deja migre (ou vide)
    import shutil
    shutil.copyfile(chemin, chemin + ".avant_hash")     # filet de securite
    precedent = GENESE
    with open(chemin, "w", encoding="utf-8") as f:
        for e in lignes:
            e = {k: v for k, v in e.items() if k not in ("hash", "hash_precedent")}
            e["hash_precedent"] = precedent
            e["hash"] = _hash_ligne(e, precedent)
            precedent = e["hash"]
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return len(lignes)
