"""
Logique metier partagee par l'application mobile (api.py) et l'espace agent (agent.py).
Le moteur reste le meme : score SANAD + audit photo ZIYARA.
"""

import os
import uuid
from datetime import datetime

import pandas as pd
from PIL import Image, ImageDraw

import darija
import securite as sec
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


def score_dossier(audit):
    """Score du dossier /100 : fiabilite des PHOTOS (moteur ZIYARA).
    On part de 100 et on retire des points pour chaque anomalie constatee par l'audit photo.
    Renvoie {"score": int, "details": [{"libelle", "points"}]} — detail ligne par ligne. Plancher 0."""
    score = 100
    details = []
    a = audit or {}
    photos = (a.get("anti_fraude") or {}).get("photos") or []
    simple = (a.get("piste_audit") or {}).get("mode_vision") == "simple"   # defi et confiance IA non mesures

    def retire(points, libelle):
        nonlocal score
        if points <= 0:
            return
        score = max(0, score - points)
        details.append({"libelle": libelle, "points": -points})

    for h in a.get("photos_hors_sujet") or []:                          # -20 par photo sans rapport
        retire(20, f"photo « {h} » sans rapport avec l'atelier")
    defi = a.get("defi_photo")                                          # -25 code defi absent/illisible
    if not simple and not (defi and defi.get("reussi")):
        retire(25, "code défi absent ou illisible")
    if photos:                                                          # -15 position absente ou trop loin
        dists = [p.get("distance_adresse_m") for p in photos]
        if any(x is None for x in dists):
            retire(15, "position absente sur au moins une photo")
        elif any(x > va.SEUIL_DISTANCE_GPS_M for x in dists):
            retire(15, f"position loin de l'atelier (> {va.SEUIL_DISTANCE_GPS_M} m)")
    else:
        retire(15, "position des photos non disponible")
    if any(p.get("doublon_de") for p in photos):                        # -40 photo dupliquee
        retire(40, "photo déjà utilisée dans un autre dossier")
    if any(p.get("capture_ecran_probable") for p in photos):            # -15 capture d'ecran probable
        retire(15, "capture d'écran probable")
    det = a.get("detection_ia_generee")                                 # -30 image IA suspecte
    if det and det.get("suspectes"):
        retire(30, "photo probablement créée par une IA")
    cp = a.get("comptage_produits")                                     # -15 ecart produits declares/vus
    if cp and not cp.get("ok"):
        retire(15, f"écart produits déclarés ({cp.get('declares')}) / vus ({cp.get('vus')})")
    if not simple and (a.get("confiance_vision") or 0) < va.SEUIL_CONFIANCE_VISION:   # -10 confiance vision faible
        retire(10, "confiance de l'IA faible sur les photos")
    return {"score": score, "details": details}


def recommandation_dossier(sanad100, dossier100):
    """Recommandation = combinaison du comportement wallet (SANAD) et de la fiabilite des photos."""
    if sanad100 >= 60 and dossier100 >= 70:
        return "Peut être approuvé"
    if sanad100 < 40 or dossier100 < 40:
        return "Visite nécessaire"
    return "Vérification conseillée"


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
def creer_dossier(personne, paths, enregistrer=True, gps=None, heure=None, code_defi=None,
                  adresse=None, produits_declares=None, demo_photos=True, besoin="", video_chemin=None):
    """gps / heure : mesures du telephone au moment des photos ; adresse : adresse declaree de l'atelier.
    video_chemin : video de l'atelier tournee par la cliente (regardee par le conseiller, sans analyse IA)."""
    r = ligne(personne["id"])
    lat_decl, lon_decl = (adresse["lat"], adresse["lon"]) if adresse else (personne["lat"], personne["lon"])
    audit = va.run_audit(paths, personne["id"], personne["activite"], personne["stock"],
                         revenu_mensuel=r["revenu_mensuel_wallet"], lat=lat_decl, lon=lon_decl,
                         # simulation UNIQUEMENT pour les photos de demonstration ;
                         # de vraies photos sans IA -> "analyse indisponible" (rien d'invente)
                         mock=demo_photos and not vision_reelle(), register=True,
                         gps_appareil=gps, heure_capture=heure, code_defi=code_defi,
                         produits_declares=produits_declares, verifier_ia_generee=not demo_photos,
                         besoin=besoin)
    # Analyse terminee (GPS / EXIF / hash faits en clair) : on chiffre les photos
    # sur le disque (uniquement celles de data/uploads ; les photos de demo restent en clair).
    sec.chiffrer_paths(paths)
    sec.chiffrer_fichier(video_chemin)          # la video de l'atelier est chiffree comme les photos
    # Controle AVANT d'envoyer le dossier a l'agent : on ne cree AUCUN dossier si une photo ne montre pas
    # ce que la cliente demande, ou si l'analyse IA est indisponible (le telephone proposera de reprendre).
    # Uniquement pour les VRAIES photos : le mode demo (photos simulees) doit toujours fonctionner.
    vp = audit.get("verification_photos") or {}
    if not demo_photos and (vp.get("a_reprendre") or vp.get("indisponible")):
        return {"bloque": True, "audit": audit, "paths": paths,
                "a_reprendre": vp.get("a_reprendre") or [], "indisponible": bool(vp.get("indisponible"))}
    b = bundle()
    avant = tm.score_profile(b, tm.without_audit(r))
    apres = tm.score_profile(b, tm.with_audit(r, audit["features_moteur_scoring"]))
    if va.mode_verification() == "simple":
        # Mode simple : le montant ne depend PAS du stock vu par l'IA ; il vient du palier du score SANAD
        # (comportement du wallet). Une offre est proposee seulement si les photos sont saines.
        ph = audit["anti_fraude"]["photos"]
        dists = [p["distance_adresse_m"] for p in ph if p["distance_adresse_m"] is not None]
        authentiques = not any(p["doublon_de"] for p in ph)
        position_ok = bool(dists) and all(x <= va.SEUIL_DISTANCE_GPS_M for x in dists)
        pas_capture = not any(p.get("capture_ecran_probable") for p in ph)
        eligible = authentiques and position_ok and pas_capture
        montant = min(int(r["montant_credit_demande"]), avant["plafond_tnd"])
    else:
        eligible = audit["aide_decision"]["recommandation"] == "eligible_sans_visite"
        montant = min(int(r["montant_credit_demande"]), apres["plafond_tnd"])
    duree = int(r["duree_mois"])
    dossier = {
        "audit_id": audit["audit_id"], "uid": personne["id"], "nom": NOMS[personne["id"]],
        "recu": datetime.now().strftime("%H:%M"), "recu_iso": datetime.now().isoformat(timespec="seconds"),
        "audit": audit, "paths": paths, "row": r, "atelier": {"lat": lat_decl, "lon": lon_decl},
        "video_preuve": ({"fichier": video_chemin} if video_chemin else None),
        "avant": avant, "apres": apres, "eligible": eligible,
        "offre": offre_credit(montant, duree, audit, r),
        "statut": "attente_consentement" if eligible else "verification",
        "consentement": None, "decision": None, "decision_heure": None,
    }
    if enregistrer:
        def _enregistrer(data):
            data["dossiers"][dossier["audit_id"]] = dossier
            if not eligible:      # le dossier part chez le conseiller : la beneficiaire est notifiee
                notifier(data, personne["id"], "conseiller", "📨 Ta demande est chez le conseiller",
                         "الملف متاعك عند المستشار", "Un conseiller va étudier ton dossier.")
        store.maj(_enregistrer)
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
    # Mode SIMPLE : pas d'IA de vision. On ne montre que les faits verifiables (authenticite, position,
    # fraicheur) + l'historique du wallet. Le reste (activite, stock, produits, IA) n'est pas mesure.
    if va.mode_verification() == "simple":
        dists_s = [p["distance_adresse_m"] for p in photos if p["distance_adresse_m"] is not None]
        liste_simple = [
            {"texte": "Photos originales, jamais utilisées dans un autre dossier", "court": "Photos authentiques",
             "ok": not any(p["doublon_de"] for p in photos)},
            {"texte": ("Prises à l'adresse de l'atelier (GPS du téléphone, " + f"{max(dists_s)} m)") if dists_s
             else "Position des photos non disponible",
             "court": (f"Prises chez toi · {max(dists_s):.0f} m" if dists_s else "Position non disponible"),
             "ok": all(x <= va.SEUIL_DISTANCE_GPS_M for x in dists_s) if dists_s else False},
            {"texte": "Prises maintenant (heure du téléphone)", "court": "Prises maintenant",
             "ok": all(p["fraicheur_ok"] is True for p in photos)},
        ]
        if any(p.get("capture_ecran_probable") for p in photos):
            liste_simple.append({"texte": "Une photo ressemble à une capture d'écran : un conseiller vérifiera",
                                 "court": "Ressemble à une capture d'écran", "ok": False})
        liste_simple.append({"texte": "Historique de paiements du wallet analysé", "court": "Paiements réguliers",
                             "ok": True})
        return liste_simple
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


def notifier(data, uid, type_, titre_fr, titre_ar, texte_fr):
    """Ajoute une notification au compte d'une beneficiaire (la plus recente en premier)."""
    c = data["comptes"].get(uid)
    if c is None:
        return
    c.setdefault("notifications", [])
    c["notifications"].insert(0, {
        "id": uuid.uuid4().hex[:8],
        "type": type_,
        "titre_fr": titre_fr,
        "titre_ar": titre_ar,
        "texte_fr": texte_fr,
        "heure": datetime.now().strftime("%H:%M"),
        "lue": False,
    })


def decider(audit_id, choix, motif=None, date_visite=None):
    """Decision de l'agent ; si valide, le credit arrive sur le wallet de la beneficiaire.
    motif : obligatoire cote agent pour Refuser / Visite. date_visite : « 07/12 à 10h » pour une visite."""
    def f(data):
        d = data["dossiers"][audit_id]
        d["decision"] = choix
        d["decision_heure"] = datetime.now().strftime("%H:%M:%S")
        d["decision_iso"] = datetime.now().isoformat(timespec="seconds")
        d["statut"] = choix
        if motif:
            d["motif"] = motif
        if choix == "visite" and date_visite:
            d["date_visite"] = date_visite
        if choix == "valide" and d["uid"] in data["comptes"]:
            c = data["comptes"][d["uid"]]
            c["solde"] = round(c["solde"] + d["offre"]["montant"], 3)
            c["operations"].insert(0, {"date": "À l'instant", "libelle": "Financement ZIYARA reçu",
                                       "montant": float(d["offre"]["montant"])})
        if d["uid"] in data["comptes"]:
            if choix == "valide":
                montant = int(d["offre"]["montant"])
                notifier(data, d["uid"], "valide", f"✅ Ton crédit de {montant} DT est arrivé",
                         "وصلك الكريدي", f"Ton crédit de {montant} DT est sur ton wallet.")
            elif choix == "visite":
                quand = f"Visite le {date_visite}." if date_visite else "Un conseiller va venir voir ton atelier."
                notifier(data, d["uid"], "visite", "🚗 Un conseiller va venir voir ton atelier",
                         "مستشار باش يجي يشوف بلاصة خدمتك", quand + " Il t'appellera avant.")
            elif choix == "refuse":
                notifier(data, d["uid"], "refuse", "Ta demande n'est pas acceptée pour le moment",
                         "الطلب متاعك ما تقبلش توّا", "Le conseiller va t'appeler pour t'expliquer.")
        return d
    return store.maj(f)
