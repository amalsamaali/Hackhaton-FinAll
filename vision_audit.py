"""
ZIYARA - Audit photo (Moteur 2)
=====================================
Parcours dans l'app du wallet partenaire :
  1. L'utilisatrice est eligible (Moteur 1 - comportement wallet).
  2. Elle photographie son atelier / stock depuis l'app du wallet partenaire.
  3. Ce script :
       a. controle l'anti-fraude (doublon par hash perceptuel, EXIF, GPS, fraicheur)
       b. appelle un LLM de vision -> inventaire en JSON strict
       c. calcule ecart stock declare / observe, coherence d'activite
       d. propose une micro-assurance du stock, prelevee de facon fractionnee sur le wallet
       e. produit une recommandation pour le comite (l'humain decide) + piste d'audit
  4. Sortie : audits/<audit_id>.json

Lancement (exemples) :
    # Mode demo SANS cle API (resultat simule, ideal pour tester / plan B de la demo)
    python vision_audit.py photos/*.jpg --user USR-BAYA --activite broderie_couture --stock-declare 2600 --mock

    # Mode reel avec Claude (cle dans la variable d'environnement ANTHROPIC_API_KEY)
    python vision_audit.py photos/*.jpg --user USR-BAYA --activite broderie_couture \
        --stock-declare 2600 --lat 36.7256 --lon 9.1817
"""

import argparse
import base64
import glob
import hashlib
import io
import json
import math
import os
import re
import sys
import uuid
from datetime import datetime, timezone

import imagehash
from PIL import ExifTags, Image

# --------------------------------------------------------------------------
# Parametres
# --------------------------------------------------------------------------
PROMPT_VERSION = "ziyara-v1.0"
VISION_MODEL = os.environ.get("VISION_MODEL", "claude-sonnet-5-5")
HASH_REGISTRY = "data/hash_registry.json"     # registre des photos deja vues (tous dossiers)
AUDIT_DIR = "audits"

SEUIL_DOUBLON_HAMMING = 6        # distance pHash <= 6 => meme photo (meme recadree / recompressee)
SEUIL_DISTANCE_GPS_M = 500       # photo prise a plus de 500 m de l'adresse declaree => alerte
SEUIL_FRAICHEUR_HEURES = 72      # photo plus vieille que 72 h => alerte
SEUIL_ECART_STOCK_PCT = 40       # declaration > observe de plus de 40 % => alerte
SEUIL_MOIS_REVENU_STOCK = 6      # stock declare > 6 mois de rentrees wallet => incoherent
SEUIL_MEME_LIEU_M = 30           # deux demandeurs differents photographiant au meme endroit
SEUIL_CONFIANCE_VISION = 0.6    # confiance moyenne de la vision < 60 % => visite physique
HEURES_NORMALES = (6, 22)        # capture hors 6h-22h => verification (protection seniors)

# Taux annuels INDICATIFS de micro-assurance stock (illustration, a remplacer
# par la tarification actuarielle du partenaire assureur)
TAUX_ASSURANCE_ANNUEL = {
    "broderie_couture": 0.020,
    "patisserie_maison": 0.025,
    "epicerie_proximite": 0.030,
    "artisanat_poterie": 0.028,
    "vente_instagram": 0.022,
    "cosmetique_naturelle": 0.024,
}

SYSTEM_PROMPT = """Tu es l'auditeur visuel de ZIYARA, une infrastructure de micro-credit integree aux wallets mobiles (Tunisie).
On te montre des photos prises par une micro-entrepreneure de son atelier, de son stock et de ses produits.
Ta mission : produire un inventaire PRUDENT et VERIFIABLE pour un comite de credit humain.

Regles :
- Decris uniquement ce qui est visible. Si tu n'es pas sur, baisse "confiance".
- Valeurs en dinars tunisiens (TND), prix de marche tunisiens realistes, estimation prudente (plutot basse).
- Ignore les personnes : ne decris jamais un visage ni une personne.
- Ne decris pas les pieces privees du domicile, uniquement l'activite professionnelle.
- Le NOM de chaque photo indique ce qu'elle DOIT montrer : "machine" = l'equipement de travail,
  "tissus" = la matiere premiere, "produits" = les produits finis a vendre.
  Pour CHAQUE photo, dis si elle montre vraiment cela ("pertinente"). Une photo sans rapport (bureau,
  paysage, ecran, objet du quotidien, image floue ou noire, photo d'une autre photo) => pertinente = false.
- Si une photo semble etre la photo d'un ECRAN ou d'une image IMPRIMEE (pixels, reflets, bords d'ecran,
  moire), ou une image creee par ordinateur, ajoute-le dans "signaux_suspects" et mets pertinente = false.
- N'ajoute a l'inventaire QUE des objets reellement visibles sur une photo pertinente.
- Reponds UNIQUEMENT avec un objet JSON valide, sans texte autour, sans balises markdown.

Schema JSON exact :
{
  "inventaire": [
    {"article": str, "categorie": "equipement" | "matiere_premiere" | "produit_fini" | "autre",
     "quantite_estimee": number, "etat": "neuf" | "bon" | "use" | "abime",
     "valeur_unitaire_tnd": number, "valeur_totale_tnd": number,
     "confiance": number entre 0 et 1, "photo_source": str}
  ],
  "valeur_stock_observee_tnd": number,
  "activite_detectee": str,
  "coherence_activite": {"score": number entre 0 et 1, "justification": str},
  "signaux_suspects": [str],
  "qualite_photos": {"score": number entre 0 et 1, "commentaire": str},
  "codes_visibles": [str],
  "photos": [{"photo": str, "contenu": str, "pertinente": true|false}]
}

"codes_visibles" : liste de TOUS les nombres ou codes ecrits a la main ou affiches sur un papier / un ecran
visibles sur les photos (ex. "472"), chiffres seulement, sans espaces. Liste vide si aucun.
N'invente et ne devine JAMAIS un code : ne l'ajoute que si tu lis clairement CHAQUE chiffre sur un papier
ou un ecran. Les prix, etiquettes imprimees, tailles ou numeros de produits ne comptent pas."""


# --------------------------------------------------------------------------
# Outils image / EXIF
# --------------------------------------------------------------------------
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_degrees(value):
    d, m, s = [float(x) for x in value]
    return d + m / 60.0 + s / 3600.0


def read_exif(img):
    """Retourne (date_prise: datetime|None, lat: float|None, lon: float|None)."""
    try:
        exif = img.getexif()
    except Exception:
        return None, None, None
    if not exif:
        return None, None, None

    date_prise = None
    # DateTimeOriginal est dans le sous-IFD Exif (0x8769)
    try:
        sub = exif.get_ifd(0x8769)
        raw = sub.get(36867) or exif.get(306)  # DateTimeOriginal ou DateTime
        if raw:
            date_prise = datetime.strptime(str(raw), "%Y:%m:%d %H:%M:%S")
    except Exception:
        pass

    lat = lon = None
    try:
        gps = exif.get_ifd(0x8825)
        if gps:
            gps_named = {ExifTags.GPSTAGS.get(k, k): v for k, v in gps.items()}
            if "GPSLatitude" in gps_named and "GPSLongitude" in gps_named:
                lat = _to_degrees(gps_named["GPSLatitude"])
                lon = _to_degrees(gps_named["GPSLongitude"])
                if gps_named.get("GPSLatitudeRef") == "S":
                    lat = -lat
                if gps_named.get("GPSLongitudeRef") == "W":
                    lon = -lon
    except Exception:
        pass
    return date_prise, lat, lon


def haversine_m(lat1, lon1, lat2, lon2):
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def load_registry():
    if os.path.exists(HASH_REGISTRY):
        with open(HASH_REGISTRY, encoding="utf-8") as f:
            return json.load(f)
    return []


def save_registry(registry):
    os.makedirs(os.path.dirname(HASH_REGISTRY), exist_ok=True)
    with open(HASH_REGISTRY, "w", encoding="utf-8") as f:
        json.dump(registry, f, ensure_ascii=False, indent=2)


def image_to_b64_jpeg(img, max_side=1568):
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.standard_b64encode(buf.getvalue()).decode("ascii")


# --------------------------------------------------------------------------
# 1. Anti-fraude
# --------------------------------------------------------------------------
def anti_fraude(paths, user_id, lat_decl, lon_decl, registry, gps_appareil=None, heure_capture=None):
    now = datetime.now()
    photos, alertes = [], []
    nb_doublons = nb_sans_exif = nb_gps_loin = nb_perimees = 0

    for p in paths:
        img = Image.open(p)
        ph = str(imagehash.phash(img))
        date_prise, lat, lon = read_exif(img)
        source = "exif" if (date_prise or lat is not None) else None
        # Les navigateurs effacent souvent l'EXIF : on utilise alors la position GPS et
        # l'heure mesurees PAR LE TELEPHONE au moment de la prise de vue.
        if lat is None and gps_appareil:
            lat, lon = gps_appareil
            source = "appareil"
        if date_prise is None and heure_capture:
            date_prise = heure_capture
            source = source or "appareil"

        # Meme lieu qu'un autre demandeur (boutique "empruntee")
        meme_lieu_que = None
        if lat is not None:
            for entry in registry:
                if (entry.get("lat") is not None and entry["wallet_user_id"] != user_id
                        and haversine_m(lat, lon, entry["lat"], entry["lon"]) <= SEUIL_MEME_LIEU_M):
                    meme_lieu_que = entry["wallet_user_id"]
                    break

        # Doublon : photo deja soumise dans un AUTRE dossier
        doublon_de = None
        for entry in registry:
            dist = imagehash.hex_to_hash(entry["phash"]) - imagehash.hex_to_hash(ph)
            if dist <= SEUIL_DOUBLON_HAMMING and entry["wallet_user_id"] != user_id:
                doublon_de = entry["wallet_user_id"]
                break
        if doublon_de:
            nb_doublons += 1
            alertes.append(f"{os.path.basename(p)} : photo déjà utilisée par {doublon_de}")

        if meme_lieu_que and not doublon_de:
            alertes.append(f"{os.path.basename(p)} : prise au même endroit qu'un autre demandeur ({meme_lieu_que})")
        heure_inhabituelle = bool(date_prise and not (HEURES_NORMALES[0] <= date_prise.hour < HEURES_NORMALES[1]))
        if heure_inhabituelle:
            alertes.append(f"{os.path.basename(p)} : photo prise à {date_prise:%H:%M} (horaire inhabituel)")
        exif_present = date_prise is not None
        if not exif_present:
            nb_sans_exif += 1

        fraicheur_ok = None
        if date_prise:
            age_h = (now - date_prise).total_seconds() / 3600
            fraicheur_ok = age_h <= SEUIL_FRAICHEUR_HEURES
            if not fraicheur_ok:
                nb_perimees += 1
                alertes.append(f"{os.path.basename(p)} : photo prise il y a {age_h/24:.0f} jours")

        distance_m = None
        if lat is not None and lat_decl is not None:
            distance_m = round(haversine_m(lat, lon, lat_decl, lon_decl))
            if distance_m > SEUIL_DISTANCE_GPS_M:
                nb_gps_loin += 1
                dist_txt = f"{distance_m / 1000:.0f} km" if distance_m >= 1000 else f"{distance_m} m"
                alertes.append(f"{os.path.basename(p)} : prise à {dist_txt} de l'adresse déclarée")

        photos.append({
            "fichier": os.path.basename(p),
            "sha256": sha256_file(p),
            "phash": ph,
            "doublon_de": doublon_de,
            "exif_present": exif_present,
            "date_prise": date_prise.isoformat() if date_prise else None,
            "gps": {"lat": lat, "lon": lon} if lat is not None else None,
            "distance_adresse_m": distance_m,
            "fraicheur_ok": fraicheur_ok,
            "meme_lieu_que": meme_lieu_que,
            "heure_inhabituelle": heure_inhabituelle,
            "source_position": source,
        })

    n = max(len(paths), 1)
    if nb_sans_exif:
        alertes.append(f"{nb_sans_exif}/{len(paths)} photo(s) sans date ni position vérifiable")

    score = min(1.0,
                0.45 * (nb_doublons / n)
                + 0.15 * (nb_sans_exif / n)
                + 0.25 * (nb_gps_loin / n)
                + 0.15 * (nb_perimees / n))
    return photos, round(score, 3), alertes


# --------------------------------------------------------------------------
# 2. Vision (LLM) -> inventaire JSON
# --------------------------------------------------------------------------
def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("Pas de JSON dans la reponse du modele")
    return json.loads(text[start:end + 1])


def vision_claude(paths, activite):
    """Vision reelle : Gemini (gratuit) ou Claude selon la cle presente dans .env (voir ia.py)."""
    import ia
    images = [(os.path.basename(p), Image.open(p)) for p in paths]
    consigne = (f"Activite declaree par l'utilisatrice : {activite}. "
                "Produis l'inventaire JSON selon le schema.")
    last_err = None
    for _ in range(2):  # 1 nouvel essai si le JSON est invalide
        text = ia.voir(SYSTEM_PROMPT, images, consigne, max_tokens=2500, modele_claude=VISION_MODEL)
        try:
            return extract_json(text)
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError(f"JSON invalide renvoye par le modele : {last_err}")


def vision_mock(paths, activite, code_defi=None):
    """Resultat simule realiste (demo hors-ligne / plan B)."""
    src = [os.path.basename(p) for p in paths] or ["photo_1.jpg"]
    pick = lambda i: src[i % len(src)]  # noqa: E731
    inventaire = [
        {"article": "Machine à coudre et broder", "categorie": "equipement",
         "quantite_estimee": 1, "etat": "bon", "valeur_unitaire_tnd": 900, "valeur_totale_tnd": 900,
         "confiance": 0.9, "photo_source": pick(0)},
        {"article": "Rouleaux de tissu (lin, coton)", "categorie": "matiere_premiere",
         "quantite_estimee": 12, "etat": "neuf", "valeur_unitaire_tnd": 45, "valeur_totale_tnd": 540,
         "confiance": 0.75, "photo_source": pick(1)},
        {"article": "Bobines de fil à broder", "categorie": "matiere_premiere",
         "quantite_estimee": 80, "etat": "neuf", "valeur_unitaire_tnd": 2.5, "valeur_totale_tnd": 200,
         "confiance": 0.7, "photo_source": pick(1)},
        {"article": "Sacs brodés finis", "categorie": "produit_fini",
         "quantite_estimee": 14, "etat": "neuf", "valeur_unitaire_tnd": 55, "valeur_totale_tnd": 770,
         "confiance": 0.85, "photo_source": pick(2)},
    ]
    return {
        "inventaire": inventaire,
        "valeur_stock_observee_tnd": sum(i["valeur_totale_tnd"] for i in inventaire),
        "activite_detectee": "broderie et confection de sacs",
        "coherence_activite": {"score": 0.93 if "brod" in activite or "cout" in activite else 0.4,
                               "justification": "Machine, tissus, fils et produits finis coherents avec la broderie."},
        "signaux_suspects": [],
        "qualite_photos": {"score": 0.8, "commentaire": "Photos nettes, eclairage correct."},
        "codes_visibles": [str(code_defi)] if code_defi else [],
        "photos": [{"photo": s, "contenu": "atelier de broderie", "pertinente": True} for s in src],
    }


# --------------------------------------------------------------------------
# 3. Micro-assurance stock prelevee sur le wallet
# --------------------------------------------------------------------------
def micro_assurance(valeur_observee, activite, score_fraude, revenu_mensuel=None):
    taux = TAUX_ASSURANCE_ANNUEL.get(activite, 0.025)
    valeur_assuree = round(valeur_observee * 0.8, 0)          # on assure 80 % du stock observe
    surprime = score_fraude if score_fraude >= 0.3 else 0.0   # surprime seulement si risque reel
    prime_annuelle = round(valeur_assuree * taux * (1 + surprime), 2)
    prime_mensuelle = round(prime_annuelle / 12, 2)
    offre = {
        "eligible": score_fraude < 0.4,
        "partenaire": "Assureur partenaire (via API)",
        "valeur_assuree_tnd": valeur_assuree,
        "taux_annuel_indicatif": taux,
        "prime_annuelle_tnd": prime_annuelle,
        "prime_mensuelle_tnd": prime_mensuelle,
        "prelevement_wallet": {
            "mode_recommande": "pourcentage_des_encaissements",
            "option_mensuelle_fixe_tnd": prime_mensuelle,
            "option_pourcentage_encaissements": None,
            "explication": "Prelevement automatique sur le wallet : la prime suit les rentrees "
                           "d'argent (adapte aux revenus irreguliers).",
        },
        "mention": "Tarif indicatif de demonstration - tarification actuarielle a fournir par l'assureur.",
    }
    if revenu_mensuel:
        offre["prelevement_wallet"]["option_pourcentage_encaissements"] = round(
            prime_mensuelle / revenu_mensuel * 100, 2)
    return offre


# --------------------------------------------------------------------------
# 4. Recommandation pour le comite (l'humain decide)
# --------------------------------------------------------------------------
def recommandation(score_fraude, ecart_pct, coherence, alertes_vision, alertes_metier=()):
    raisons = []
    visite = False
    for a in alertes_metier:
        visite = True
        raisons.append(a)
    if score_fraude >= 0.4:
        visite = True
        raisons.append(f"Risque de fraude photo élevé ({score_fraude:.2f})")
    if ecart_pct is not None and ecart_pct > SEUIL_ECART_STOCK_PCT:
        visite = True
        raisons.append(f"Stock déclaré supérieur de {ecart_pct:.0f} % au stock vu sur les photos")
    if coherence < 0.6:
        visite = True
        raisons.append(f"Cohérence de l'activité faible ({coherence:.2f})")
    if alertes_vision:
        raisons.append("Signaux suspects détectés par la vision : " + "; ".join(alertes_vision))
    if not visite:
        raisons.append("Actifs cohérents avec l'activité déclarée, aucun signal de fraude")
    return {
        "recommandation": "visite_terrain_requise" if visite else "eligible_sans_visite",
        "raisons": raisons,
        "decision_finale": "A valider par le comite de credit du partenaire (humain dans la boucle)",
    }


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="ZIYARA - audit photo")
    ap.add_argument("photos", nargs="+", help="chemins des photos (jpg/png), wildcards acceptes")
    ap.add_argument("--user", default="USR-BAYA", help="identifiant wallet de l'utilisatrice")
    ap.add_argument("--activite", default="broderie_couture", choices=list(TAUX_ASSURANCE_ANNUEL))
    ap.add_argument("--stock-declare", type=float, required=True, help="valeur de stock declaree (TND)")
    ap.add_argument("--revenu-mensuel", type=float, default=None, help="revenu mensuel wallet (TND), optionnel")
    ap.add_argument("--lat", type=float, default=None, help="latitude de l'adresse declaree")
    ap.add_argument("--lon", type=float, default=None, help="longitude de l'adresse declaree")
    ap.add_argument("--mock", action="store_true", help="vision simulee (sans cle API)")
    ap.add_argument("--no-register", action="store_true", help="ne pas enregistrer les hash (tests)")
    args = ap.parse_args()

    paths = []
    for pattern in args.photos:
        paths.extend(sorted(glob.glob(pattern)) or [pattern])
    paths = [p for p in paths if os.path.isfile(p)]
    if not paths:
        sys.exit("[ERREUR] Aucune photo trouvee.")

    result = run_audit(paths, args.user, args.activite, args.stock_declare,
                       revenu_mensuel=args.revenu_mensuel, lat=args.lat, lon=args.lon,
                       mock=args.mock, register=not args.no_register)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"\n[OK] Audit enregistre -> {os.path.join(AUDIT_DIR, result['audit_id'] + '.json')}",
          file=sys.stderr)


def run_audit(paths, user, activite, stock_declare, revenu_mensuel=None,
              lat=None, lon=None, mock=False, register=True,
              gps_appareil=None, heure_capture=None, code_defi=None, produits_declares=None,
              verifier_ia_generee=False):
    """Audit complet (utilise par la ligne de commande, app.py et l'application mobile)."""
    registry = load_registry()

    # 1. Anti-fraude
    photos, score_fraude, alertes = anti_fraude(paths, user, lat, lon, registry,
                                                gps_appareil=gps_appareil, heure_capture=heure_capture)

    # 2. Vision : IA reelle si possible, sinon mode demo (le parcours ne se bloque jamais)
    mode_vision = "demo"
    erreur_vision = None
    if mock:
        vision = vision_mock(paths, activite, code_defi)
    else:
        try:
            vision = vision_claude(paths, activite)
            mode_vision = "reelle"
        except Exception as e:  # noqa: BLE001  (pas de reseau, cle invalide...)
            print(f"[vision] IA indisponible ({e}) -> verification par le conseiller", file=sys.stderr)
            erreur_vision = f"{type(e).__name__} : {str(e)[:160]}"
            # On n'invente RIEN : inventaire vide, aucun code lu -> le dossier part chez le conseiller
            vision = {"inventaire": [], "valeur_stock_observee_tnd": 0, "activite_detectee": None,
                      "coherence_activite": {"score": 0, "justification": "Analyse IA indisponible"},
                      "signaux_suspects": [], "qualite_photos": {"score": 0, "commentaire": ""},
                      "codes_visibles": []}
            mode_vision = "indisponible"

    valeur_obs = float(vision.get("valeur_stock_observee_tnd") or 0)
    # Comptage : produits finis declares par la personne vs produits vus par l'IA
    comptage = None
    if produits_declares is not None:
        finis = [i for i in vision.get("inventaire", []) if i.get("categorie") == "produit_fini"]
        vus = int(round(sum(float(i.get("quantite_estimee") or 0) for i in finis)))
        qte = sum(float(i.get("quantite_estimee") or 0) for i in finis)
        prix = (sum(float(i.get("valeur_totale_tnd") or 0) for i in finis) / qte) if qte else 55.0
        tolerance = max(2, round(0.3 * vus))                     # l'IA ne voit pas tout : marge prudente
        comptage = {"declares": int(produits_declares), "vus": vus, "prix_unitaire_tnd": round(prix, 1),
                    "ok": int(produits_declares) <= vus + tolerance}
        # Le stock declare devient : ce que l'IA a vu + la difference de produits declares
        stock_declare = max(0.0, valeur_obs + (int(produits_declares) - vus) * prix)
    ecart_pct = round((stock_declare - valeur_obs) / valeur_obs * 100, 1) if valeur_obs else None
    coherence = float(vision.get("coherence_activite", {}).get("score", 0))

    # La vision peut aussi signaler des incoherences : elles s'ajoutent au score
    if vision.get("signaux_suspects"):
        score_fraude = round(min(1.0, score_fraude + 0.1 * len(vision["signaux_suspects"])), 3)

    # Niveau de confiance de la vision + fourchette de valeur (jamais un chiffre unique)
    inv = vision.get("inventaire", [])
    poids = sum(float(i.get("valeur_totale_tnd") or 0) for i in inv) or 1.0
    confiance = round(sum(float(i.get("confiance") or 0) * float(i.get("valeur_totale_tnd") or 0)
                          for i in inv) / poids, 2) if inv else 0.0
    marge = 0.15 + 0.35 * (1 - confiance)          # moins l'IA est sure, plus la fourchette est large
    fourchette = [round(valeur_obs * (1 - marge), -1), round(valeur_obs * (1 + marge), -1)]

    # Controles metier anti "stock emprunte" / protection des personnes vulnerables
    alertes_metier = []
    # Photos generees par IA ? (Sightengine, uniquement sur de vraies photos)
    detection = None
    if verifier_ia_generee:
        import detection_ia
        detection = detection_ia.analyser(paths)
        if detection and detection["suspectes"]:
            alertes_metier.append("Photo(s) probablement créée(s) par une IA : " + ", ".join(detection["suspectes"]))
    hors_sujet = [p.get("photo") for p in vision.get("photos", []) if p.get("pertinente") is False]
    if hors_sujet:
        alertes_metier.append("Photo(s) sans rapport avec l'atelier : " + ", ".join(str(h) for h in hors_sujet))
    if mode_vision == "indisponible":
        alertes_metier.append("Analyse IA des photos indisponible : vérification par le conseiller")
    if inv and confiance < SEUIL_CONFIANCE_VISION:
        alertes_metier.append(f"Confiance de l'IA faible sur les photos ({confiance:.0%}) : visite recommandée")
    if revenu_mensuel and stock_declare > SEUIL_MOIS_REVENU_STOCK * revenu_mensuel:
        alertes_metier.append(f"Stock déclaré ({stock_declare:.0f} DT) incohérent avec les rentrées du wallet "
                              f"({revenu_mensuel:.0f} DT/mois)")
    if any(p["meme_lieu_que"] for p in photos):
        alertes_metier.append("Lieu déjà photographié par un autre demandeur (boutique possiblement empruntée)")
    if any(p["heure_inhabituelle"] for p in photos):
        alertes_metier.append("Capture à un horaire inhabituel : vérification humaine (protection des personnes vulnérables)")
    # Defi photo : le code aleatoire demande a l'ecran doit apparaitre sur une photo
    defi = None
    if code_defi:
        lus = [re.sub(r"\D", "", str(c)) for c in vision.get("codes_visibles", [])]
        reussi = str(code_defi) in lus
        defi = {"code": str(code_defi), "codes_lus": lus, "reussi": reussi}
        if not reussi:
            alertes_metier.append(f"Défi photo non réussi : le code {code_defi} n'apparaît sur aucune photo")
    alertes = alertes + [a for a in alertes_metier if a not in alertes]

    audit_id = f"ZYR-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"
    result = {
        "audit_id": audit_id,
        "wallet_user_id": user,
        "horodatage_utc": datetime.now(timezone.utc).isoformat(),
        "activite_declaree": activite,
        "inventaire": vision.get("inventaire", []),
        "activite_detectee": vision.get("activite_detectee"),
        "valeur_stock_declaree_tnd": stock_declare,
        "valeur_stock_observee_tnd": valeur_obs,
        "fourchette_stock_tnd": fourchette,
        "confiance_vision": confiance,
        "ecart_stock_pct": ecart_pct,
        "comptage_produits": comptage,
        "photos_vision": vision.get("photos", []),
        "photos_hors_sujet": hors_sujet,
        "detection_ia_generee": detection,
        "coherence_activite": vision.get("coherence_activite"),
        "qualite_photos": vision.get("qualite_photos"),
        "anti_fraude": {
            "score_risque_fraude": score_fraude,
            "alertes": alertes + [f"Vision : {s}" for s in vision.get("signaux_suspects", [])],
            "photos": photos,
        },
        "micro_assurance": micro_assurance(valeur_obs, activite, score_fraude, revenu_mensuel),
        "aide_decision": recommandation(score_fraude, ecart_pct, coherence, vision.get("signaux_suspects", []),
                                        alertes_metier),
        "features_moteur_scoring": {   # colonnes identiques a generate_data.py -> pretes pour le modele
            "nb_photos": len(paths),
            "valeur_stock_declaree": stock_declare,
            "valeur_stock_observee": valeur_obs,
            "ecart_stock_pct": ecart_pct,
            "coherence_activite": coherence,
            "photo_dupliquee": int(any(p["doublon_de"] for p in photos)),
            "exif_coherent": int(all(p["exif_present"] for p in photos)),
            "distance_gps_m": max([p["distance_adresse_m"] or 0 for p in photos]),
            "score_fraude_photo": score_fraude,
        },
        "defi_photo": defi,
        "piste_audit": {
            "mode_vision": mode_vision,
            "erreur_vision": erreur_vision,
            "modele_vision": (__import__("ia").nom()) if mode_vision == "reelle" else None,
            "version_prompt": PROMPT_VERSION,
            "sha256_photos": [p["sha256"] for p in photos],
            "protection_donnees": "Personnes ignorees par la vision ; consentement requis ; "
                                  "photos limitees a l'espace professionnel.",
        },
    }

    os.makedirs(AUDIT_DIR, exist_ok=True)
    out = os.path.join(AUDIT_DIR, f"{audit_id}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    if register:
        for p in photos:
            registry.append({"phash": p["phash"], "wallet_user_id": user,
                             "audit_id": audit_id, "fichier": p["fichier"],
                             "lat": (p["gps"] or {}).get("lat"), "lon": (p["gps"] or {}).get("lon")})
        save_registry(registry)

    return result


if __name__ == "__main__":
    main()
