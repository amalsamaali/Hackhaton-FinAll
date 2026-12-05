"""
ZIYARA - Generateur de donnees synthetiques
==================================================
Genere 2 000 utilisatrices/utilisateurs de wallet synthetiques avec :
  - le profil (secteur, zone, gouvernorat...)
  - l'historique comportemental du wallet (Moteur 1)
  - les resultats d'audit photo Ziyara (Moteur 2)
  - la variable cible `defaut` (1 = defaut de remboursement)

IMPORTANT (a dire au jury) :
  - Donnees 100 % synthetiques, calibrees sur des hypotheses explicites
    (voir HYPOTHESES ci-dessous). A recalibrer avec les vraies
    distributions reelles du wallet partenaire lors du pilote.
  - Le genre et la zone NE SONT PAS utilises pour generer le defaut :
    on pourra ensuite prouver que le modele n'introduit pas de biais.

Lancement :
    python generate_data.py
    python generate_data.py --n 5000 --seed 7 --out data/wallet_users.csv
"""

import argparse
import os

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------
# HYPOTHESES DE CALIBRATION (a afficher sur une slide "Donnees")
# --------------------------------------------------------------------------
HYPOTHESES = {
    "taux_defaut_cible": 0.12,          # ~12 % de defaut sur micro-credit
    "part_femmes": 0.65,                # cible prioritaire : femmes micro-entrepreneures
    "part_rural": 0.35,
    "part_dossiers_fraude_photo": 0.04,  # ~4 % de dossiers avec photos suspectes
}

SECTEURS = {
    # secteur : (part, encaissement moyen TND, stock moyen TND)
    "broderie_couture": (0.25, 45, 2500),
    "patisserie_maison": (0.20, 30, 1200),
    "epicerie_proximite": (0.20, 60, 6000),
    "artisanat_poterie": (0.10, 50, 3000),
    "vente_instagram": (0.15, 55, 3500),
    "cosmetique_naturelle": (0.10, 40, 1800),
}

GOUVERNORATS = ["Tunis", "Ariana", "Ben Arous", "Sfax", "Sousse", "Nabeul",
                "Kairouan", "Jendouba", "Beja", "Gafsa", "Medenine", "Siliana"]


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-x))


def generate(n=2000, seed=42):
    rng = np.random.default_rng(seed)

    # ------------------------------------------------------------------
    # 1. Profil
    # ------------------------------------------------------------------
    secteur_noms = list(SECTEURS.keys())
    secteur_probs = [v[0] for v in SECTEURS.values()]
    secteur = rng.choice(secteur_noms, size=n, p=secteur_probs)

    genre = np.where(rng.random(n) < HYPOTHESES["part_femmes"], "F", "H")
    zone = np.where(rng.random(n) < HYPOTHESES["part_rural"], "rural", "urbain")
    gouvernorat = rng.choice(GOUVERNORATS, size=n)
    age = rng.integers(19, 61, size=n)

    # ------------------------------------------------------------------
    # 2. Moteur 1 : comportement wallet (6 derniers mois)
    # ------------------------------------------------------------------
    # "Qualite comportementale" latente (non observee) qui pilote tout
    qualite = rng.normal(0, 1, n)

    anciennete_wallet_mois = np.clip(rng.gamma(2.0, 3.0, n), 1, 9).round().astype(int)

    enc_moyen_base = np.array([SECTEURS[s][1] for s in secteur])
    nb_encaissements_mois = np.clip(
        rng.poisson(np.exp(2.6 + 0.25 * qualite)), 1, 120)
    montant_moyen_encaissement = np.clip(
        enc_moyen_base * rng.lognormal(0, 0.35, n), 5, 500).round(1)
    revenu_mensuel_wallet = (nb_encaissements_mois * montant_moyen_encaissement).round(0)

    # Irregularite des encaissements (coefficient de variation) : plus bas = plus regulier
    cv_encaissements = np.clip(0.55 - 0.15 * qualite + rng.normal(0, 0.12, n), 0.05, 1.5).round(3)

    # Part de l'argent recu immediatement retiree en cash (cf. "75 DT sur 100 retires")
    ratio_retrait_cash = np.clip(0.70 - 0.10 * qualite + rng.normal(0, 0.12, n), 0.0, 1.0).round(3)

    # Factures (STEG / SONEDE / telecom) payees a temps via le wallet
    nb_factures_payees_6m = rng.integers(0, 19, n)
    taux_factures_a_temps = np.clip(0.75 + 0.12 * qualite + rng.normal(0, 0.10, n), 0, 1).round(3)
    taux_factures_a_temps = np.where(nb_factures_payees_6m == 0, np.nan, taux_factures_a_temps)

    # Epargne (objectif d'epargne dans l'app : "velo", "matieres premieres"...)
    a_objectif_epargne = (rng.random(n) < sigmoid(-0.3 + 0.8 * qualite)).astype(int)
    epargne_mensuelle_moy = np.where(
        a_objectif_epargne == 1,
        np.clip(rng.lognormal(3.0 + 0.3 * qualite, 0.5), 5, 400), 0).round(1)
    regularite_epargne = np.where(
        a_objectif_epargne == 1,
        np.clip(0.6 + 0.15 * qualite + rng.normal(0, 0.12, n), 0, 1), 0).round(3)

    nb_contreparties_uniques = np.clip(
        rng.poisson(np.exp(2.3 + 0.2 * qualite)), 1, 200)
    recoit_diaspora = (rng.random(n) < 0.18).astype(int)
    nb_parrainages_actifs = rng.poisson(np.clip(0.8 + 0.4 * qualite, 0.05, None))
    micro_assurance_active = (rng.random(n) < sigmoid(-2.0 + 0.6 * qualite)).astype(int)

    # Indice d'eveil financier (0-100) : epargne + assurance + parrainage + usage digital
    indice_eveil_financier = (
        35 * regularite_epargne
        + 20 * micro_assurance_active
        + 15 * np.clip(nb_parrainages_actifs / 3, 0, 1)
        + 30 * (1 - ratio_retrait_cash)
    ).round(1)

    # ------------------------------------------------------------------
    # 3. Demande de credit
    # ------------------------------------------------------------------
    montant_credit_demande = np.clip(
        (revenu_mensuel_wallet * rng.uniform(1.0, 4.0, n)) // 50 * 50, 300, 10000).astype(int)
    duree_mois = rng.choice([6, 12, 18, 24], size=n, p=[0.25, 0.4, 0.2, 0.15])

    # ------------------------------------------------------------------
    # 4. Moteur 2 : audit photo Ziyara
    # ------------------------------------------------------------------
    stock_base = np.array([SECTEURS[s][2] for s in secteur])
    valeur_stock_observee = np.clip(
        stock_base * rng.lognormal(0.1 * qualite, 0.4), 100, 50000).round(0)

    fraude_photo = rng.random(n) < HYPOTHESES["part_dossiers_fraude_photo"]

    # Les fraudeurs gonflent la declaration de stock
    surdeclaration = np.where(fraude_photo, rng.uniform(1.6, 3.5, n), rng.normal(1.05, 0.15, n))
    valeur_stock_declaree = np.clip(valeur_stock_observee * surdeclaration, 100, None).round(0)
    ecart_stock_pct = ((valeur_stock_declaree - valeur_stock_observee)
                       / valeur_stock_observee * 100).round(1)

    coherence_activite = np.clip(
        np.where(fraude_photo, rng.uniform(0.1, 0.55, n), rng.normal(0.85, 0.08, n)), 0, 1).round(3)
    nb_photos = rng.integers(5, 9, n)
    photo_dupliquee = (fraude_photo & (rng.random(n) < 0.6)).astype(int)
    exif_coherent = np.where(fraude_photo, rng.random(n) < 0.3, rng.random(n) < 0.97).astype(int)
    distance_gps_m = np.where(
        fraude_photo, rng.uniform(800, 25000, n), rng.exponential(60, n)).round(0)

    score_fraude_photo = np.clip(
        0.35 * photo_dupliquee
        + 0.20 * (1 - exif_coherent)
        + 0.20 * (distance_gps_m > 500)
        + 0.15 * (np.abs(ecart_stock_pct) > 40)
        + 0.10 * (coherence_activite < 0.6)
        + rng.normal(0, 0.03, n), 0, 1).round(3)

    # ------------------------------------------------------------------
    # 5. Variable cible : defaut
    #    NB : genre et zone ne sont PAS dans la formule (equite par construction)
    # ------------------------------------------------------------------
    ratio_endettement = montant_credit_demande / np.maximum(duree_mois, 1) / np.maximum(revenu_mensuel_wallet, 1)

    logit = (
        -2.9
        - 0.55 * qualite
        + 1.6 * (cv_encaissements - 0.55)
        + 0.9 * (ratio_retrait_cash - 0.7)
        - 1.2 * (np.nan_to_num(taux_factures_a_temps, nan=0.7) - 0.75)
        - 0.9 * regularite_epargne
        - 0.08 * (anciennete_wallet_mois - 4)
        - 0.20 * micro_assurance_active
        + 2.2 * np.clip(ratio_endettement - 0.25, 0, None)
        + 2.5 * score_fraude_photo
        - 0.8 * (coherence_activite - 0.85)
    )
    # Ajustement automatique de l'intercept pour viser le taux de defaut cible
    cible = HYPOTHESES["taux_defaut_cible"]
    lo, hi = -10.0, 10.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if sigmoid(logit + mid).mean() > cible:
            hi = mid
        else:
            lo = mid
    p_defaut = sigmoid(logit + (lo + hi) / 2)
    defaut = (rng.random(n) < p_defaut).astype(int)

    df = pd.DataFrame({
        "wallet_user_id": [f"USR-{i:05d}" for i in range(1, n + 1)],
        # Profil
        "genre": genre, "age": age, "zone": zone, "gouvernorat": gouvernorat, "secteur": secteur,
        # Moteur 1 - wallet
        "anciennete_wallet_mois": anciennete_wallet_mois,
        "nb_encaissements_mois": nb_encaissements_mois,
        "montant_moyen_encaissement": montant_moyen_encaissement,
        "revenu_mensuel_wallet": revenu_mensuel_wallet,
        "cv_encaissements": cv_encaissements,
        "ratio_retrait_cash": ratio_retrait_cash,
        "nb_factures_payees_6m": nb_factures_payees_6m,
        "taux_factures_a_temps": taux_factures_a_temps,
        "a_objectif_epargne": a_objectif_epargne,
        "epargne_mensuelle_moy": epargne_mensuelle_moy,
        "regularite_epargne": regularite_epargne,
        "nb_contreparties_uniques": nb_contreparties_uniques,
        "recoit_diaspora": recoit_diaspora,
        "nb_parrainages_actifs": nb_parrainages_actifs,
        "micro_assurance_active": micro_assurance_active,
        "indice_eveil_financier": indice_eveil_financier,
        # Demande
        "montant_credit_demande": montant_credit_demande,
        "duree_mois": duree_mois,
        # Moteur 2 - audit Ziyara
        "nb_photos": nb_photos,
        "valeur_stock_declaree": valeur_stock_declaree,
        "valeur_stock_observee": valeur_stock_observee,
        "ecart_stock_pct": ecart_stock_pct,
        "coherence_activite": coherence_activite,
        "photo_dupliquee": photo_dupliquee,
        "exif_coherent": exif_coherent,
        "distance_gps_m": distance_gps_m,
        "score_fraude_photo": score_fraude_photo,
        # Cible
        "defaut": defaut,
    })

    # Persona de demo : Baya (toujours la ligne 1, profil "bonne payeuse sans garantie")
    baya = {
        "wallet_user_id": "USR-BAYA", "genre": "F", "age": 62, "zone": "rural",
        "gouvernorat": "Beja", "secteur": "broderie_couture",
        "anciennete_wallet_mois": 5, "nb_encaissements_mois": 18,
        "montant_moyen_encaissement": 48.0, "revenu_mensuel_wallet": 864.0,
        "cv_encaissements": 0.78, "ratio_retrait_cash": 0.72,
        "nb_factures_payees_6m": 6, "taux_factures_a_temps": 0.9,
        "a_objectif_epargne": 1, "epargne_mensuelle_moy": 15.0, "regularite_epargne": 0.6,
        "nb_contreparties_uniques": 22, "recoit_diaspora": 0, "nb_parrainages_actifs": 2,
        "micro_assurance_active": 0, "indice_eveil_financier": 39.4,
        "montant_credit_demande": 1500, "duree_mois": 12,
        "nb_photos": 6, "valeur_stock_declaree": 2600.0, "valeur_stock_observee": 2450.0,
        "ecart_stock_pct": 6.1, "coherence_activite": 0.93, "photo_dupliquee": 0,
        "exif_coherent": 1, "distance_gps_m": 35.0, "score_fraude_photo": 0.02, "defaut": 0,
    }
    # Persona 2 : Amine, jeune vendeur en ligne, sans historique bancaire classique
    amine = {
        "wallet_user_id": "USR-AMINE", "genre": "H", "age": 24, "zone": "urbain",
        "gouvernorat": "Tunis", "secteur": "vente_instagram",
        "anciennete_wallet_mois": 2, "nb_encaissements_mois": 25,
        "montant_moyen_encaissement": 35.0, "revenu_mensuel_wallet": 875.0,
        "cv_encaissements": 0.75, "ratio_retrait_cash": 0.65,
        "nb_factures_payees_6m": 1, "taux_factures_a_temps": 0.7,
        "a_objectif_epargne": 0, "epargne_mensuelle_moy": 0.0, "regularite_epargne": 0.0,
        "nb_contreparties_uniques": 30, "recoit_diaspora": 0, "nb_parrainages_actifs": 1,
        "micro_assurance_active": 0, "indice_eveil_financier": 15.5,
        "montant_credit_demande": 1000, "duree_mois": 12,
        "nb_photos": 0, "valeur_stock_declaree": 0.0, "valeur_stock_observee": 0.0,
        "ecart_stock_pct": 0.0, "coherence_activite": 0.5, "photo_dupliquee": 0,
        "exif_coherent": 0, "distance_gps_m": 0.0, "score_fraude_photo": 0.2, "defaut": 0,
    }
    df = pd.concat([pd.DataFrame([baya, amine]), df.iloc[:-2]], ignore_index=True)
    return df


def main():
    parser = argparse.ArgumentParser(description="Genere les donnees synthetiques ZIYARA")
    parser.add_argument("--n", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default="data/wallet_users.csv")
    args = parser.parse_args()

    df = generate(args.n, args.seed)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    df.to_csv(args.out, index=False, encoding="utf-8")

    print(f"[OK] {len(df)} utilisateurs de wallet generes -> {args.out}")
    print(f"     Taux de defaut global      : {df['defaut'].mean():.1%}")
    print(f"     Taux de defaut femmes      : {df.loc[df.genre == 'F', 'defaut'].mean():.1%}")
    print(f"     Taux de defaut hommes      : {df.loc[df.genre == 'H', 'defaut'].mean():.1%}")
    print(f"     Taux de defaut rural       : {df.loc[df.zone == 'rural', 'defaut'].mean():.1%}")
    print(f"     Dossiers photo suspects    : {(df['score_fraude_photo'] > 0.4).mean():.1%}")
    print(f"     Defaut si fraude photo>0.4 : {df.loc[df.score_fraude_photo > 0.4, 'defaut'].mean():.1%}")
    print("     Hypotheses :", HYPOTHESES)


if __name__ == "__main__":
    main()
