"""
ZIYARA - Moteur de scoring SANAD (wallet) + ZIYARA (photos)
================================================
- Entraine un LightGBM qui predit `defaut` a partir :
    * du comportement wallet (Moteur 1 - SANAD)
    * des resultats de l'audit photo (Moteur 2 - ZIYARA)
- Explique chaque decision (valeurs SHAP calculees par LightGBM, TreeSHAP exact)
- Propose des actions concretes pour monter de palier (contrefactuels)
- Audite l'equite par genre et par zone
- Sauvegarde : models/lgbm_sanad.pkl, reports/metrics.json, reports/fairness.json

USR-BAYA est exclue de l'entrainement : c'est notre cas de demo "vierge".

Lancement :
    python train_model.py
Les fonctions (load_bundle, score_profile, ...) sont aussi importees par app.py.
"""

import json
import os
import pickle
import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

DATA_PATH = "data/wallet_users.csv"
MODEL_PATH = "models/lgbm_sanad.pkl"
REPORT_DIR = "reports"
DEMO_USER = "USR-BAYA"
DEMO_USERS = ["USR-BAYA", "USR-AMINE"]   # personas de demo, jamais vues a l'entrainement

# --------------------------------------------------------------------------
# Variables du modele
# genre, zone, gouvernorat : VOLONTAIREMENT EXCLUES (variables sensibles,
# utilisees uniquement pour l'audit d'equite)
# --------------------------------------------------------------------------
FEATURES_SANAD = [
    "anciennete_wallet_mois", "nb_encaissements_mois", "montant_moyen_encaissement",
    "revenu_mensuel_wallet", "cv_encaissements", "ratio_retrait_cash",
    "nb_factures_payees_6m", "taux_factures_a_temps", "a_objectif_epargne",
    "epargne_mensuelle_moy", "regularite_epargne", "nb_contreparties_uniques",
    "recoit_diaspora", "nb_parrainages_actifs", "micro_assurance_active",
    "indice_eveil_financier", "montant_credit_demande", "duree_mois",
]
FEATURES_ZIYARA = [
    "valeur_stock_observee", "ecart_stock_pct", "coherence_activite",
    "photo_dupliquee", "exif_coherent", "distance_gps_m", "score_fraude_photo",
]
FEATURES = FEATURES_SANAD + FEATURES_ZIYARA

# Contraintes monotones : garantissent un comportement logique et defendable
#  -1 = plus la valeur monte, plus le risque BAISSE ; +1 = plus le risque MONTE
MONOTONE = {
    "anciennete_wallet_mois": -1, "cv_encaissements": +1, "ratio_retrait_cash": +1,
    "taux_factures_a_temps": -1, "regularite_epargne": -1, "epargne_mensuelle_moy": -1,
    "micro_assurance_active": -1, "indice_eveil_financier": -1, "a_objectif_epargne": -1,
    "nb_parrainages_actifs": -1, "nb_factures_payees_6m": -1, "nb_contreparties_uniques": -1,
    "ecart_stock_pct": +1, "coherence_activite": -1,
    "photo_dupliquee": +1, "exif_coherent": -1, "distance_gps_m": +1,
    "score_fraude_photo": +1, "montant_credit_demande": +1,
}

LIBELLES = {
    "anciennete_wallet_mois": "Ancienneté du wallet",
    "nb_encaissements_mois": "Nombre d'encaissements par mois",
    "montant_moyen_encaissement": "Montant moyen encaissé",
    "revenu_mensuel_wallet": "Revenu mensuel via le wallet",
    "cv_encaissements": "Irrégularité des rentrées d'argent",
    "ratio_retrait_cash": "Part retirée en espèces",
    "nb_factures_payees_6m": "Factures payées via le wallet",
    "taux_factures_a_temps": "Factures payées à temps",
    "a_objectif_epargne": "Objectif d'épargne actif",
    "epargne_mensuelle_moy": "Épargne mensuelle",
    "regularite_epargne": "Régularité de l'épargne",
    "nb_contreparties_uniques": "Diversité des clients",
    "recoit_diaspora": "Reçoit des transferts de la diaspora",
    "nb_parrainages_actifs": "Parrainages actifs",
    "micro_assurance_active": "Micro-assurance active",
    "indice_eveil_financier": "Éveil financier (épargne, assurance, parrainage)",
    "montant_credit_demande": "Montant demandé",
    "duree_mois": "Durée du crédit",
    "valeur_stock_observee": "Stock vu sur les photos",
    "ecart_stock_pct": "Écart stock déclaré / observé",
    "coherence_activite": "Activité cohérente sur les photos",
    "photo_dupliquee": "Photo déjà utilisée ailleurs",
    "exif_coherent": "Date et lieu des photos vérifiables",
    "distance_gps_m": "Distance photo / adresse",
    "score_fraude_photo": "Risque de fraude photo",
}

# Echelle de credit : palier atteint selon la probabilite de defaut (PD).
# Les seuils ci-dessous sont des valeurs par defaut ; a l'entrainement ils sont
# recalcules sur la distribution des risques (Pro = 20 % les moins risques,
# Micro = 20-50 %, Nano = 50-75 %, au-dela = non eligible) puis sauvegardes.
PALIER_QUANTILES = {"Pro": 0.20, "Micro": 0.50, "Nano": 0.75}
PALIERS = [
    # nom, PD max, plafond TND
    ("Pro", 0.03, 5000),
    ("Micro", 0.07, 1500),
    ("Nano", 0.15, 500),
]


# --------------------------------------------------------------------------
# Outils de scoring (utilises aussi par app.py)
# --------------------------------------------------------------------------
# Avant l'audit photo, les variables ZIYARA sont inconnues : on applique des
# valeurs PRUDENTES (ni bonus ni fraude). C'est la "pre-eligibilite SANAD".
PRE_AUDIT_DEFAULTS = {
    "valeur_stock_observee": 0.0, "ecart_stock_pct": 0.0, "coherence_activite": 0.5,
    "photo_dupliquee": 0, "exif_coherent": 0, "distance_gps_m": 0.0, "score_fraude_photo": 0.2,
}


def without_audit(row):
    r = dict(row)
    r.update(PRE_AUDIT_DEFAULTS)
    return r


def with_audit(row, audit_features):
    r = dict(row)
    for k in FEATURES_ZIYARA:
        if k in audit_features and audit_features[k] is not None:
            r[k] = audit_features[k]
    return r


SCORE_MIN, SCORE_MAX = 300, 850


def pd_to_score(p):
    """Score SANAD facon 'scorecard' bancaire, de 300 a 850.
    600 points = cote 20:1 (5 % de risque) ; +40 points = risque divise par 2."""
    p = min(max(float(p), 1e-4), 1 - 1e-4)
    score = 600 + 40 * np.log2(((1 - p) / p) / 20)
    return int(round(min(max(score, SCORE_MIN), SCORE_MAX)))


def palier_from_pd(p):
    for nom, pd_max, plafond in PALIERS:
        if p <= pd_max:
            return {"palier": nom, "plafond_tnd": plafond, "pd_max": pd_max}
    return {"palier": "Non eligible", "plafond_tnd": 0, "pd_max": None}


def next_palier(p):
    """Palier immediatement superieur a atteindre (ou None si deja Pro)."""
    current = palier_from_pd(p)["palier"]
    ordre = ["Non eligible", "Nano", "Micro", "Pro"]
    idx = ordre.index(current)
    if idx == len(ordre) - 1:
        return None
    cible = ordre[idx + 1]
    for nom, pd_max, plafond in PALIERS:
        if nom == cible:
            return {"palier": nom, "pd_max": pd_max, "plafond_tnd": plafond}
    return None


def recompute_eveil(row):
    """L'indice d'eveil est derive : on le recalcule apres une action simulee."""
    return round(
        35 * row["regularite_epargne"]
        + 20 * row["micro_assurance_active"]
        + 15 * min(row["nb_parrainages_actifs"] / 3, 1)
        + 30 * (1 - row["ratio_retrait_cash"]), 1)


def predict_pd(bundle, row):
    X = pd.DataFrame([row])[bundle["features"]].astype(float)
    return float(bundle["model"].predict_proba(X)[0, 1])


def explain(bundle, row, top_n=3):
    """Contributions SHAP (en log-odds) : >0 augmente le risque, <0 le diminue."""
    X = pd.DataFrame([row])[bundle["features"]].astype(float)
    contrib = bundle["model"].booster_.predict(X, pred_contrib=True)[0]
    shap_vals = dict(zip(bundle["features"], contrib[:-1]))
    items = [{"variable": k, "libelle": LIBELLES.get(k, k), "valeur": row[k],
              "impact": round(float(v), 4)} for k, v in shap_vals.items()]
    forces = sorted([i for i in items if i["impact"] < 0], key=lambda i: i["impact"])[:top_n]
    freins = sorted([i for i in items if i["impact"] > 0], key=lambda i: -i["impact"])[:top_n]
    return {"forces": forces, "freins": freins, "toutes": items, "base": float(contrib[-1])}


# Actions concretes que l'utilisatrice peut faire elle-meme (jamais : age, genre, zone...)
def _actions(row):
    acts = []
    if row["epargne_mensuelle_moy"] < 200:
        def a(r):
            r = dict(r); r["a_objectif_epargne"] = 1
            r["epargne_mensuelle_moy"] = r["epargne_mensuelle_moy"] + 15
            r["regularite_epargne"] = min(1.0, max(r["regularite_epargne"], 0.5) + 0.2)
            return r
        acts.append(("epargne", "Épargner 15 DT de plus par mois sur ton objectif d'épargne", a))
    if row["ratio_retrait_cash"] > 0.15:
        def b(r):
            r = dict(r); r["ratio_retrait_cash"] = max(0.0, r["ratio_retrait_cash"] - 0.15); return r
        acts.append(("cash", "Payer tes fournisseurs depuis ton wallet au lieu de retirer en espèces", b))
    if (pd.isna(row["taux_factures_a_temps"]) or row["taux_factures_a_temps"] < 0.95):
        def c(r):
            r = dict(r); r["taux_factures_a_temps"] = 1.0
            r["nb_factures_payees_6m"] = max(r["nb_factures_payees_6m"], 6); return r
        acts.append(("factures", "Payer toutes tes factures (STEG, SONEDE, téléphone) à temps via le wallet", c))
    if row["micro_assurance_active"] == 0:
        def d(r):
            r = dict(r); r["micro_assurance_active"] = 1; return r
        acts.append(("assurance", "Activer l'assurance de ton stock (quelques DT par mois)", d))
    if row["nb_parrainages_actifs"] < 3:
        def e(r):
            r = dict(r); r["nb_parrainages_actifs"] = r["nb_parrainages_actifs"] + 1; return r
        acts.append(("parrainage", "Parrainer une cliente ou une voisine qui utilise vraiment le wallet", e))
    return acts


def counterfactuals(bundle, row, max_actions=3):
    """Recherche gloutonne : a chaque etape, l'action qui baisse le plus le risque."""
    p0 = predict_pd(bundle, row)
    cible = next_palier(p0)
    if cible is None:  # deja au palier maximal
        return {"score_actuel": pd_to_score(p0), "palier_actuel": palier_from_pd(p0)["palier"],
                "palier_cible": None, "plafond_cible_tnd": None, "plan": [], "objectif_atteint": True}
    current = dict(row)
    plan, p_cur, used = [], p0, set()
    for _ in range(max_actions):
        best = None
        for key, texte, f in _actions(current):
            if key in used:
                continue
            cand = f(current)
            cand["indice_eveil_financier"] = recompute_eveil(cand)
            p = predict_pd(bundle, cand)
            if best is None or p < best[0]:
                best = (p, key, texte, cand)
        if best is None or best[0] >= p_cur - 1e-4:
            break
        p_cur, key, texte, current = best
        used.add(key)
        plan.append({"action": texte, "score_apres": pd_to_score(p_cur),
                     "palier_apres": palier_from_pd(p_cur)["palier"]})
        if cible and p_cur <= cible["pd_max"]:
            break
    return {
        "score_actuel": pd_to_score(p0),
        "palier_actuel": palier_from_pd(p0)["palier"],
        "palier_cible": cible["palier"] if cible else None,
        "plafond_cible_tnd": cible["plafond_tnd"] if cible else None,
        "plan": plan,
        "objectif_atteint": bool(cible and p_cur <= cible["pd_max"]),
    }


def score_profile(bundle, row):
    """Tout-en-un pour l'app : score, palier, explications, plan d'action."""
    p = predict_pd(bundle, row)
    return {
        "proba_defaut": round(p, 4),
        "score_sanad": pd_to_score(p),
        **palier_from_pd(p),
        "explications": explain(bundle, row),
        "contrefactuels": counterfactuals(bundle, row),
    }


def load_bundle(path=MODEL_PATH):
    global PALIERS
    # Modele produit localement (models/lgbm_sanad.pkl) : jamais un fichier externe.
    with open(path, "rb") as f:
        bundle = pickle.load(f)   # nosec B301
    PALIERS = bundle["paliers"]
    return bundle


# --------------------------------------------------------------------------
# Audit d'equite
# --------------------------------------------------------------------------
def fairness_report(df_test, proba, seuil_pd):
    df = df_test.copy()
    df["proba"] = proba
    df["approuve"] = (df["proba"] <= seuil_pd).astype(int)
    out = {}
    for col in ["genre", "zone"]:
        groupes = {}
        for g, sub in df.groupby(col):
            bons = sub[sub["defaut"] == 0]
            groupes[str(g)] = {
                "effectif": int(len(sub)),
                "taux_defaut_reel": round(float(sub["defaut"].mean()), 4),
                "taux_defaut_predit_moyen": round(float(sub["proba"].mean()), 4),
                "auc": round(float(roc_auc_score(sub["defaut"], sub["proba"])), 4)
                if sub["defaut"].nunique() > 1 else None,
                "taux_approbation": round(float(sub["approuve"].mean()), 4),
                # Egalite des chances : parmi les bons payeurs, quelle part est approuvee ?
                "taux_approbation_bons_payeurs": round(float(bons["approuve"].mean()), 4)
                if len(bons) else None,
            }
        taux = [v["taux_approbation"] for v in groupes.values()]
        eo = [v["taux_approbation_bons_payeurs"] for v in groupes.values()
              if v["taux_approbation_bons_payeurs"] is not None]
        ratio_di = round(min(taux) / max(taux), 3) if max(taux) > 0 else None
        out[col] = {
            "groupes": groupes,
            "ratio_impact_disparate": ratio_di,          # regle des 4/5 : >= 0.8 = OK
            "ecart_egalite_chances": round(max(eo) - min(eo), 4) if eo else None,  # < 0.05 = OK
            "conforme_regle_4_5": bool(ratio_di is not None and ratio_di >= 0.8),
        }
    return out


# --------------------------------------------------------------------------
# Entrainement
# --------------------------------------------------------------------------
def main():
    warnings.filterwarnings("ignore")
    df = pd.read_csv(DATA_PATH)
    demo = df[df["wallet_user_id"] == DEMO_USER]
    train_df = df[~df["wallet_user_id"].isin(DEMO_USERS)].reset_index(drop=True)
    print(f"[1/5] Donnees : {len(train_df)} profils pour l'entrainement "
          f"(personas de demo exclues : {DEMO_USERS})")

    X = train_df[FEATURES].astype(float)
    y = train_df["defaut"].astype(int)
    X_tr, X_te, y_tr, y_te, idx_tr, idx_te = train_test_split(
        X, y, train_df.index, test_size=0.25, stratify=y, random_state=42)

    model = lgb.LGBMClassifier(
        n_estimators=150, learning_rate=0.03, num_leaves=15, min_child_samples=40,
        subsample=0.8, subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
        monotone_constraints=[MONOTONE.get(f, 0) for f in FEATURES],
        random_state=42, verbose=-1)
    model.fit(X_tr, y_tr)

    proba_te = model.predict_proba(X_te)[:, 1]
    auc = roc_auc_score(y_te, proba_te)

    # Seuils des paliers calibres sur la distribution des risques
    global PALIERS
    plafonds = {nom: plafond for nom, _, plafond in PALIERS}
    PALIERS = [(nom, round(float(np.quantile(proba_te, q)), 4), plafonds[nom])
               for nom, q in PALIER_QUANTILES.items()]
    print("      Seuils de PD par palier :", PALIERS)
    print(f"[2/5] LightGBM entraine - AUC test = {auc:.3f} "
          f"({model.n_estimators} arbres, contraintes monotones actives)")

    # Importance globale (SHAP moyen absolu)
    contrib = model.booster_.predict(X_te, pred_contrib=True)[:, :-1]
    importance = sorted(
        [{"variable": f, "libelle": LIBELLES[f], "shap_moyen_abs": round(float(v), 4),
          "moteur": "SANAD (wallet)" if f in FEATURES_SANAD else "ZIYARA (photos)"}
         for f, v in zip(FEATURES, np.abs(contrib).mean(axis=0))],
        key=lambda d: -d["shap_moyen_abs"])

    # Distribution des paliers sur le test
    paliers = pd.Series([palier_from_pd(p)["palier"] for p in proba_te]).value_counts().to_dict()
    print(f"[3/5] Repartition des paliers (test) : {paliers}")

    # Equite (seuil d'approbation = palier Nano)
    seuil_nano = PALIERS[-1][1]
    fairness = fairness_report(train_df.loc[idx_te], proba_te, seuil_nano)
    print("[4/5] Audit d'equite :")
    for col, r in fairness.items():
        g = {k: (v["taux_approbation"], v["auc"]) for k, v in r["groupes"].items()}
        print(f"      {col:6s} -> (approbation, AUC) par groupe {g} | ratio 4/5 = "
              f"{r['ratio_impact_disparate']} | ecart egalite des chances = {r['ecart_egalite_chances']}")

    bundle = {
        "model": model, "features": FEATURES, "features_sanad": FEATURES_SANAD,
        "features_ziyara": FEATURES_ZIYARA, "libelles": LIBELLES, "paliers": PALIERS,
        "monotone": MONOTONE, "auc_test": round(float(auc), 4),
    }
    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    with open(MODEL_PATH, "wb") as f:
        pickle.dump(bundle, f)

    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(os.path.join(REPORT_DIR, "metrics.json"), "w", encoding="utf-8") as f:
        json.dump({"auc_test": round(float(auc), 4), "n_train": int(len(X_tr)),
                   "n_test": int(len(X_te)), "taux_defaut": round(float(y.mean()), 4),
                   "paliers_test": paliers, "importance_globale": importance,
                   "variables_exclues": ["genre", "zone", "gouvernorat"]},
                  f, ensure_ascii=False, indent=2)
    with open(os.path.join(REPORT_DIR, "fairness.json"), "w", encoding="utf-8") as f:
        json.dump(fairness, f, ensure_ascii=False, indent=2)
    print(f"[5/5] Modele sauvegarde -> {MODEL_PATH} ; rapports -> {REPORT_DIR}/")

    # Demonstration sur Baya : avant puis apres l'audit photo
    if len(demo):
        row = demo.iloc[0].to_dict()
        pre = score_profile(bundle, without_audit(row))
        print(f"\n=== {DEMO_USER} AVANT photos (SANAD seul) : score {pre['score_sanad']}/850 - "
              f"palier {pre['palier']} (plafond {pre['plafond_tnd']} DT) ===")
        res = score_profile(bundle, row)
        print(f"=== {DEMO_USER} APRES audit Ziyara : score {res['score_sanad']}/850 - palier {res['palier']} "
              f"(plafond {res['plafond_tnd']} DT, PD {res['proba_defaut']:.1%}) ===")
        print("  Forces :", [f"{i['libelle']}" for i in res["explications"]["forces"]])
        print("  Freins :", [f"{i['libelle']}" for i in res["explications"]["freins"]])
        cf = res["contrefactuels"]
        if cf["palier_cible"]:
            print(f"  Pour passer {cf['palier_cible']} ({cf['plafond_cible_tnd']} DT) :")
        else:
            print("  Deja au palier maximal.")
        for step in cf["plan"]:
            print(f"    -> {step['action']}  => score {step['score_apres']} ({step['palier_apres']})")


if __name__ == "__main__":
    main()
