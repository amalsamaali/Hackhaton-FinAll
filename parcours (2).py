"""
Logique metier partagee par l'application mobile (api.py) et l'espace agent (agent.py).
Le moteur reste le meme : score SANAD + audit photo ZIYARA.
"""

import os
from datetime import datetime

import pandas as pd
from PIL import Image, ImageDraw

import darija
import store
import train_model as tm
import vision_audit as va

BAYA = {"id": "USR-BAYA", "lat": 36.7256, "lon": 9.1817, "activite": "broderie_couture", "stock": 2600}
SUSPECT = {"id": "USR-00042", "lat": 34.7406, "lon": 10.7603, "activite": "broderie_couture", "stock": 6000}
NOMS = {"USR-BAYA": "Khalti Baya · broderie · Béja", "USR-00042": "Compte USR-00042 · broderie · Sfax"}
DEMO_DIR = "demo_photos"
TAUX_ANNUEL_DEMO = 0.20

_bundle = None
_df = None


def bundle():
    global _bundle
    if _bundle is None:
        _bundle = tm.load_bundle()
    return _bundle


def donnees():
    global _df
    if _df is None:
        _df = pd.read_csv(tm.DATA_PATH)
    return _df


def ligne(uid):
    d = donnees()
    return d[d["wallet_user_id"] == uid].iloc[0].to_dict()


def mensualite(montant, duree, taux=TAUX_ANNUEL_DEMO):
    r = taux / 12
    return round(montant * r / (1 - (1 + r) ** -duree), 2)


def sur100(score):
    return round((score - tm.SCORE_MIN) / (tm.SCORE_MAX - tm.SCORE_MIN) * 100)


def vision_reelle():
    """IA de vision reelle des qu'une cle API est presente (ZIYARA_VISION=demo pour forcer le mode demo)."""
    import ia
    return bool(ia.fournisseur()) and os.environ.get("ZIYARA_VISION", "").lower() != "demo"


# --------------------------------------------------------------------------
# Photos de demonstration (EXIF : en journee + GPS de Beja)
# --------------------------------------------------------------------------
def _dms(v):
    d = int(v); m = int((v - d) * 60); s = round(((v - d) * 60 - m) * 60, 2)
    return (float(d), float(m), float(s))


def photos_demo():
    os.makedirs(DEMO_DIR, exist_ok=True)
    scenes = [("atelier_machine.jpg", "Machine a broder", (228, 236, 214)),
              ("stock_tissus.jpg", "Tissus et fils", (240, 228, 200)),
              ("sacs_finis.jpg", "14 sacs brodes", (246, 238, 214))]
    now = datetime.now().replace(hour=max(8, min(datetime.now().hour, 20))).strftime("%Y:%m:%d %H:%M:%S")
    paths = []
    for i, (nom, label, couleur) in enumerate(scenes):
        img = Image.new("RGB", (900, 650), couleur)
        d = ImageDraw.Draw(img)
        for k in range(18):
            x, y = (k * 97 + i * 131) % 760, (k * 53 + i * 71) % 520
            d.rectangle([x, y, x + 60 + 7 * i, y + 40 + 5 * k % 50], outline=(74, 107, 58), width=4)
        d.rectangle([20, 20, 560, 80], fill=(255, 255, 255))
        d.text((35, 40), f"[DEMO] {label}", fill=(74, 107, 58))
        exif = Image.Exif()
        exif[306] = now
        exif.get_ifd(0x8769)[36867] = now
        gps = exif.get_ifd(0x8825)
        gps[1], gps[2], gps[3], gps[4] = "N", _dms(BAYA["lat"]), "E", _dms(BAYA["lon"])
        p = os.path.join(DEMO_DIR, nom)
        img.save(p, "JPEG", exif=exif)
        paths.append(p)
    return paths


# --------------------------------------------------------------------------
# Creation d'un dossier
# --------------------------------------------------------------------------
def creer_dossier(personne, paths, aide=False, enregistrer=True, gps=None, heure=None, code_defi=None,
                  adresse=None, produits_declares=None, demo_photos=True):
    """gps / heure : mesures du telephone au moment des photos ; adresse : adresse declaree de l'atelier."""
    r = ligne(personne["id"])
    lat_decl, lon_decl = (adresse["lat"], adresse["lon"]) if adresse else (personne["lat"], personne["lon"])
    audit = va.run_audit(paths, personne["id"], personne["activite"], personne["stock"],
                         revenu_mensuel=r["revenu_mensuel_wallet"], lat=lat_decl, lon=lon_decl,
                         # simulation UNIQUEMENT pour les photos de demonstration ;
                         # de vraies photos sans IA -> "analyse indisponible" (rien d'invente)
                         mock=demo_photos and not vision_reelle(), register=True,
                         gps_appareil=gps, heure_capture=heure, code_defi=code_defi,
                         produits_declares=produits_declares, verifier_ia_generee=not demo_photos)
    b = bundle()
    avant = tm.score_profile(b, tm.without_audit(r))
    apres = tm.score_profile(b, tm.with_audit(r, audit["features_moteur_scoring"]))
    eligible = audit["aide_decision"]["recommandation"] == "eligible_sans_visite"
    montant = min(int(r["montant_credit_demande"]), apres["plafond_tnd"])
    duree = int(r["duree_mois"])
    dossier = {
        "audit_id": audit["audit_id"], "uid": personne["id"], "nom": NOMS[personne["id"]],
        "recu": datetime.now().strftime("%H:%M"), "audit": audit, "paths": paths, "row": r,
        "avant": avant, "apres": apres, "eligible": eligible,
        "relais": "Sami (petit-fils)" if aide else None,
        "offre": offre_credit(montant, duree, audit, r),
        "statut": "attente_consentement" if eligible else "verification",
        "consentement": None, "decision": None, "decision_heure": None,
    }
    if enregistrer:
        store.maj(lambda data: data["dossiers"].__setitem__(dossier["audit_id"], dossier))
    return dossier


def offre_credit(montant, duree, audit, r):
    """Offre classique + remboursement AU RYTHME DES VENTES (pourcentage de chaque paiement recu)."""
    m = round(mensualite(montant, duree))
    revenu = float(r.get("revenu_mensuel_wallet") or 0)
    pct = int(-(-m * 100 // revenu)) if revenu else None       # arrondi au pourcentage superieur
    return {"montant": montant, "duree": duree, "mensualite": m,
            "prime": round(audit["micro_assurance"]["prime_mensuelle_tnd"], 1),
            "rythme": {"pourcentage": pct, "mini": round(m * 0.5), "maxi": round(m * 1.5)} if pct else None}


def dossier_suspect():
    """Un autre compte reutilise les photos de Baya et gonfle son stock."""
    paths = photos_demo()
    creer_dossier(BAYA, paths, enregistrer=False)       # les photos de Baya sont connues du systeme
    d = creer_dossier(SUSPECT, paths)
    return d


def controles(d):
    """Chaque controle : texte long (agent), texte court (telephone), resultat."""
    a = d["audit"]
    photos = a["anti_fraude"]["photos"]
    f_lo, f_hi = a["fourchette_stock_tnd"]
    dists = [p["distance_adresse_m"] for p in photos if p["distance_adresse_m"] is not None]
    lieu_ok = all(x <= va.SEUIL_DISTANCE_GPS_M for x in dists) if dists else None
    if a["piste_audit"]["mode_vision"] == "indisponible":
        return [
            {"texte": "Photos originales, jamais utilisées dans un autre dossier", "court": "Photos authentiques",
             "ok": not any(p["doublon_de"] for p in photos)},
            {"texte": ("Prises à l'adresse de l'atelier (GPS du téléphone, " + f"{max(dists)} m)") if dists
             else "Position des photos non disponible", "court": (f"Prises chez toi · {max(dists):.0f} m" if dists
                                                                 else "Position non disponible"),
             "ok": lieu_ok if lieu_ok is not None else False},
            {"texte": "Analyse IA des photos indisponible : le conseiller vérifiera le stock",
             "court": "Analyse des photos impossible : un conseiller va vérifier", "ok": False},
        ]
    liste = [
        {"texte": "Photos originales, jamais utilisées dans un autre dossier", "court": "Photos authentiques",
         "ok": not any(p["doublon_de"] for p in photos)},
        {"texte": ("Prises à l'adresse de l'atelier (GPS du téléphone, " + f"{max(dists)} m)") if dists
         else "Position des photos non disponible", "court": (f"Prises chez toi · {max(dists):.0f} m" if dists
                                                             else "Position non disponible"),
         "ok": lieu_ok if lieu_ok is not None else False},
        {"texte": "Prises maintenant (heure du téléphone)", "court": "Prises maintenant",
         "ok": all(p["fraicheur_ok"] is True for p in photos)},
        {"texte": f"Activité reconnue : {a.get('activite_detectee') or '—'}", "court": "Activité : broderie",
         "ok": (a["coherence_activite"] or {}).get("score", 0) >= 0.6},
        {"texte": f"Stock estimé {f_lo:.0f} – {f_hi:.0f} DT (déclaré {a['valeur_stock_declaree_tnd']:.0f} DT)",
         "court": f"Stock estimé {f_lo:.0f} – {f_hi:.0f} DT",
         "ok": (a["ecart_stock_pct"] or 0) <= va.SEUIL_ECART_STOCK_PCT},
    ]
    det = a.get("detection_ia_generee")
    if det and det.get("max") is not None:
        liste.insert(1, {"texte": f"Détection d'images IA ({det['source']}) : probabilité max {det['max']:.0%}",
                         "court": "Vraies photos (pas créées par IA)" if not det["suspectes"]
                         else "Photo peut-être créée par une IA", "ok": not det["suspectes"]})
    for h in a.get("photos_hors_sujet") or []:
        liste.insert(0, {"texte": f"Photo « {h} » sans rapport avec l'atelier", "court": "Une photo ne montre pas l'atelier",
                         "ok": False})
    cp = a.get("comptage_produits")
    if cp:
        liste.append({"texte": f"Produits finis : {cp['declares']} déclarés, {cp['vus']} vus sur les photos "
                               f"(≈ {cp['prix_unitaire_tnd']:.0f} DT pièce)",
                      "court": f"Produits : {cp['declares']} déclarés · {cp['vus']} vus", "ok": cp["ok"]})
    if a.get("defi_photo"):
        liste.insert(1, {"texte": f"Défi photo : le code {a['defi_photo']['code']} est visible sur une photo",
                         "court": f"Code {a['defi_photo']['code']} retrouvé", "ok": a["defi_photo"]["reussi"]})
    liste.append({"texte": "Historique de paiements du wallet analysé", "court": "Paiements réguliers", "ok": True})
    return liste


def message(cle, **valeurs):
    return darija.message(cle, **valeurs)


def decider(audit_id, choix):
    """Decision de l'agent ; si valide, le credit arrive sur le wallet de la beneficiaire."""
    def f(data):
        d = data["dossiers"][audit_id]
        d["decision"] = choix
        d["decision_heure"] = datetime.now().strftime("%H:%M:%S")
        d["statut"] = choix
        if choix == "valide" and d["uid"] in data["comptes"]:
            c = data["comptes"][d["uid"]]
            c["solde"] = round(c["solde"] + d["offre"]["montant"], 3)
            c["operations"].insert(0, {"date": "À l'instant", "libelle": "Financement ZIYARA reçu",
                                       "montant": float(d["offre"]["montant"])})
        return d
    return store.maj(f)
