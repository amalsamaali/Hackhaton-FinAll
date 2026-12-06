"""
ZIYARA - Conservation des donnees sensibles
============================================
Deux usages :

1. Nettoyage (par defaut) : supprime les photos (data/uploads) et les signatures vocales
   (data/signatures) des dossiers CLOS (une decision a ete prise) de plus de 90 jours.
   Les dossiers en cours ne sont JAMAIS touches.

    python nettoyage.py                 # supprime (90 jours par defaut)
    python nettoyage.py --jours 90 --essai   # affiche ce qui serait supprime, sans rien effacer

2. Migration : chiffre les fichiers deja presents en clair sur le disque (a lancer une fois
   apres l'activation du chiffrement).

    python nettoyage.py --migrer
"""

import argparse
import os
from datetime import datetime, timedelta

import securite as sec
import store

JOURS = 90
DOSSIERS_SENSIBLES = ("data/uploads", "data/signatures")


def _fichiers_du_dossier(d):
    """Chemins reels (clair ou .enc) des photos et de la signature d'un dossier."""
    for p in d.get("paths") or []:
        for c in (p, p + ".enc"):
            if os.path.exists(c):
                yield c
    sig = d.get("signature_vocale") or {}
    f = sig.get("fichier")
    if f:
        for c in (f, f + ".enc"):
            if os.path.exists(c):
                yield c


def supprimer_vieux(jours=JOURS, essai=False):
    """Supprime les fichiers des dossiers clos plus vieux que `jours`. Renvoie le nombre."""
    data = store.lire()
    limite = datetime.now() - timedelta(days=jours)
    total = 0
    for aid, d in (data.get("dossiers") or {}).items():
        if not d.get("decision"):                          # dossier non clos : on conserve
            continue
        date = d.get("decision_iso") or d.get("recu_iso")
        if not date:
            continue
        try:
            quand = datetime.fromisoformat(date)
        except ValueError:
            continue
        if quand >= limite:
            continue
        for chemin in _fichiers_du_dossier(d):
            if essai:
                print(f"  [essai] a supprimer : {chemin} (dossier {aid}, clos le {date})")
            else:
                try:
                    os.remove(chemin)
                except OSError as e:
                    print(f"  impossible de supprimer {chemin} : {e}")
                    continue
            total += 1
    return total


def migrer():
    """Chiffre les fichiers en clair des dossiers sensibles. Renvoie le nombre chiffre."""
    total = 0
    for racine in DOSSIERS_SENSIBLES:
        if not os.path.isdir(racine):
            continue
        for dossier, _, fichiers in os.walk(racine):
            for nom in fichiers:
                if nom.endswith(".enc"):
                    continue
                if sec.chiffrer_fichier(os.path.join(dossier, nom)):
                    total += 1
    return total


def main():
    p = argparse.ArgumentParser(description="Conservation des donnees sensibles ZIYARA.")
    p.add_argument("--jours", type=int, default=JOURS, help="age (jours) au-dela duquel on supprime (defaut 90)")
    p.add_argument("--essai", action="store_true", help="affiche sans supprimer")
    p.add_argument("--migrer", action="store_true", help="chiffre les fichiers existants en clair, puis quitte")
    a = p.parse_args()

    if a.migrer:
        n = migrer()
        print(f"Migration : {n} fichier(s) chiffre(s) sur le disque (.enc).")
        return

    n = supprimer_vieux(jours=a.jours, essai=a.essai)
    action = "seraient supprimes" if a.essai else "supprimes"
    print(f"Conservation ({a.jours} jours, dossiers clos) : {n} fichier(s) {action}.")


if __name__ == "__main__":
    main()
