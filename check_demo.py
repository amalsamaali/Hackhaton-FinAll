"""
ZIYARA - Verification complete avant la demo
=============================================
Lance :  python check_demo.py
Resultat : une liste de controles OK / ECHEC / ATTENTION, puis un verdict final.
Ne modifie aucun fichier du projet (sauf data/, models/, reports/, audits/ regeneres).
"""

import glob
import os
import py_compile
import re
import subprocess
import sys
import warnings

warnings.filterwarnings("ignore")
RESULTATS = []


def ok(nom, detail=""):
    RESULTATS.append(("OK", nom, detail))


def echec(nom, detail=""):
    RESULTATS.append(("ECHEC", nom, detail))


def attention(nom, detail=""):
    RESULTATS.append(("ATTENTION", nom, detail))


def controle(nom):
    """Decorateur : un controle qui plante = ECHEC avec le message d'erreur."""
    def deco(f):
        def run():
            try:
                f()
            except Exception as e:  # noqa: BLE001
                echec(nom, f"{type(e).__name__}: {e}")
        return run
    return deco


FICHIERS = ["generate_data.py", "train_model.py", "vision_audit.py", "api.py", "darija.py",
            "generate_voices.py", "app.py", "requirements.txt"]


@controle("1. Fichiers presents")
def c_fichiers():
    manquants = [f for f in FICHIERS if not os.path.exists(f)]
    (echec if manquants else ok)("1. Fichiers presents", f"manquants : {manquants}" if manquants else "")


@controle("2. Syntaxe Python")
def c_syntaxe():
    erreurs = []
    for f in [f for f in FICHIERS if f.endswith(".py")]:
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            erreurs.append(str(e))
    (echec if erreurs else ok)("2. Syntaxe Python", "; ".join(erreurs))


@controle("3. Aucun nom de sponsor")
def c_marques():
    motif = re.compile(r"\b(kashy|biat|lloyd|enda|finlogik|injez|viamobile)\b", re.I)
    trouves = []
    for f in [f for f in FICHIERS if f.endswith(".py")]:
        for i, ligne in enumerate(open(f, encoding="utf-8"), 1):
            if motif.search(ligne):
                trouves.append(f"{f}:{i}")
    (echec if trouves else ok)("3. Aucun nom de sponsor dans le code", ", ".join(trouves))


@controle("4. Generation des donnees")
def c_data():
    r = subprocess.run([sys.executable, "generate_data.py"], capture_output=True, text=True)
    if r.returncode != 0:
        return echec("4. Generation des donnees", r.stderr[-300:])
    import pandas as pd
    df = pd.read_csv("data/wallet_users.csv")
    personas = {"USR-BAYA", "USR-AMINE"} <= set(df["wallet_user_id"])
    (ok if len(df) == 2000 and personas else echec)(
        "4. Generation des donnees", f"{len(df)} lignes, personas presentes = {personas}")


@controle("5. Entrainement du modele")
def c_train():
    r = subprocess.run([sys.executable, "train_model.py"], capture_output=True, text=True)
    if r.returncode != 0:
        return echec("5. Entrainement du modele", r.stderr[-300:])
    import train_model as tm
    b = tm.load_bundle()
    (ok if b["auc_test"] >= 0.65 else attention)("5. Entrainement du modele", f"AUC test = {b['auc_test']}")


@controle("6. Coherence des variables")
def c_features():
    import pandas as pd
    import train_model as tm
    cols = set(pd.read_csv(tm.DATA_PATH).columns)
    manquantes = [f for f in tm.FEATURES if f not in cols]
    sans_libelle = [f for f in tm.FEATURES if f not in tm.LIBELLES]
    sensibles = [f for f in tm.FEATURES if f in ("genre", "zone", "gouvernorat", "age")]
    pb = manquantes or sans_libelle or sensibles
    (echec if pb else ok)("6. Variables coherentes et sans variable sensible",
                          f"absentes des donnees {manquantes} ; sans libelle {sans_libelle} ; "
                          f"sensibles {sensibles}" if pb else "")


@controle("7. Equite")
def c_equite():
    import json
    r = json.load(open("reports/fairness.json", encoding="utf-8"))
    details = {k: v["ratio_impact_disparate"] for k, v in r.items()}
    conforme = all(v["conforme_regle_4_5"] for v in r.values())
    (ok if conforme else echec)("7. Equite (regle des 4/5)", f"ratios {details}")


@controle("8. Scenario Baya")
def c_baya():
    import pandas as pd
    import train_model as tm
    import vision_audit as va
    b = tm.load_bundle()
    row = pd.read_csv(tm.DATA_PATH).query("wallet_user_id == 'USR-BAYA'").iloc[0].to_dict()
    pre = tm.score_profile(b, tm.without_audit(row))
    photos = sorted(glob.glob("demo_photos/*.jpg"))
    if not photos:
        from PIL import Image
        os.makedirs("demo_photos", exist_ok=True)
        for i in range(3):
            p = f"demo_photos/test_{i}.jpg"
            Image.new("RGB", (400, 300), (40 * i, 120, 90)).save(p)
            photos.append(p)
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    audit = va.run_audit(photos, "USR-BAYA", "broderie_couture", 2600,
                         revenu_mensuel=row["revenu_mensuel_wallet"], mock=True, register=False)
    post = tm.score_profile(b, tm.with_audit(row, audit["features_moteur_scoring"]))
    bon = pre["palier"] == "Nano" and post["palier"] in ("Micro", "Pro")
    (ok if bon else attention)("8. Baya : Nano avant photos -> Micro apres",
                               f"{pre['score_sanad']} {pre['palier']} -> {post['score_sanad']} {post['palier']}")


@controle("9. Scenario fraude")
def c_fraude():
    import vision_audit as va
    from PIL import Image
    os.makedirs("demo_photos", exist_ok=True)
    p = "demo_photos/_check_fraude.jpg"
    Image.new("RGB", (400, 300), (10, 200, 30)).save(p)
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    va.run_audit([p], "USR-BAYA", "broderie_couture", 2600, revenu_mensuel=864, mock=True)
    a = va.run_audit([p], "USR-00042", "broderie_couture", 6000, revenu_mensuel=500, mock=True)
    os.remove(p)
    os.remove(va.HASH_REGISTRY)
    doublon = any(x["doublon_de"] for x in a["anti_fraude"]["photos"])
    visite = a["aide_decision"]["recommandation"] == "visite_terrain_requise"
    (ok if doublon and visite else echec)("9. Fraude : doublon detecte -> verification humaine",
                                          f"doublon={doublon}, visite={visite}")


@controle("10. API")
def c_api():
    from fastapi.testclient import TestClient
    import api
    c = TestClient(api.app)
    h = c.get("/v1/health").status_code
    s = c.get("/v1/score/USR-BAYA").status_code
    n = c.get("/v1/score/INCONNU").status_code
    (ok if (h, s, n) == (200, 200, 404) else echec)("10. API (health, score, 404)", f"{h} {s} {n}")


@controle("11. Messages darija")
def c_darija():
    import darija
    incomplets = [k for k, m in darija.MESSAGES.items() if not all(m.get(x) for x in ("ar", "tr", "fr"))]
    (echec if incomplets else ok)("11. Messages darija complets (ar / tr / fr)",
                                  f"incomplets : {incomplets}" if incomplets else f"{len(darija.MESSAGES)} messages")


@controle("12. Voix generees")
def c_voix():
    import darija
    presentes = [k for k in darija.MESSAGES if os.path.exists(f"audio/{k}.mp3")
                 and os.path.getsize(f"audio/{k}.mp3") > 0]
    if len(presentes) == len(darija.MESSAGES):
        ok("12. Voix generees", f"{len(presentes)} fichiers MP3")
    else:
        attention("12. Voix generees", f"{len(presentes)}/{len(darija.MESSAGES)} : lancez "
                                       "python generate_voices.py (avec Internet)")


@controle("13. Interface (telephone + espace agent)")
def c_app():
    from streamlit.testing.v1 import AppTest
    import vision_audit as va
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    at = AppTest.from_file("app.py", default_timeout=90).run()

    def clic(label):
        [b for b in at.button if b.label.startswith(label)][0].click().run()

    at.checkbox(key="relais_cb").check().run()
    clic("🎙️")
    clic("📸")
    at.checkbox(key="confirme").check().run()
    clic("✅  نعم")
    clic("✅ Approuver")
    clic("＋ Recevoir un dossier suspect")
    erreurs = [e.value for e in at.exception]
    d = at.session_state.dossiers
    baya_ok = d["USR-BAYA"]["consentement"] and d["USR-BAYA"]["decision"] == "valide"
    suspect_ok = d["USR-00042"]["audit"]["aide_decision"]["recommandation"] == "visite_terrain_requise"
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    if erreurs or not baya_ok or not suspect_ok:
        echec("13. Interface : Baya (avec relais) + dossier suspect",
              f"erreurs={erreurs} baya_ok={bool(baya_ok)} suspect_ok={suspect_ok}")
    else:
        ok("13. Interface : Baya (avec relais) + dossier suspect",
           f"Baya {d['USR-BAYA']['apres']['score_sanad']} valide ; suspect -> verification sur place")


if __name__ == "__main__":
    for c in [c_fichiers, c_syntaxe, c_marques, c_data, c_train, c_features, c_equite,
              c_baya, c_fraude, c_api, c_darija, c_voix, c_app]:
        c()
        statut, nom, detail = RESULTATS[-1]
        icone = {"OK": "✅", "ECHEC": "❌", "ATTENTION": "⚠️ "}[statut]
        print(f"{icone} {nom}" + (f"  —  {detail}" if detail else ""))
    n_echec = sum(1 for r in RESULTATS if r[0] == "ECHEC")
    n_att = sum(1 for r in RESULTATS if r[0] == "ATTENTION")
    print("\n" + ("🎉 VERDICT : DEMO PRETE" if n_echec == 0 else f"🚨 VERDICT : {n_echec} ECHEC(S) A CORRIGER")
          + (f" ({n_att} point(s) d'attention)" if n_att else ""))
    sys.exit(1 if n_echec else 0)
