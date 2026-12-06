"""
ZIYARA API - infrastructure d'IA pour la finance inclusive (propulsee par SANAD)
================================================================================
API "white-label" qu'un wallet mobile, une EMF ou un assureur appelle depuis
sa propre application. Une seule capture photo -> deux decisions (credit + assurance).

Lancement :
    uvicorn api:app --reload --port 8000
Documentation interactive (a montrer au jury) :
    http://localhost:8000/docs

Endpoints :
    GET  /v1/health
    GET  /v1/score/{wallet_user_id}          -> pre-eligibilite SANAD (wallet seul)
    POST /v1/evaluate-merchant               -> SANAD + audit photo ZIYARA + Twin-Decision
"""

import asyncio
import io
import json
import logging
import os
import re
import secrets
import tempfile
import time
from typing import List, Optional


def _charger_env(chemin=".env"):
    """Lit les lignes CLE=valeur du fichier .env (cle API...) sans dependance externe."""
    if os.path.exists(chemin):
        for ligne in open(chemin, encoding="utf-8"):
            ligne = ligne.strip()
            if ligne and not ligne.startswith("#") and "=" in ligne:
                k, v = ligne.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_charger_env()

import bcrypt
import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from PIL import Image
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address

import marques as _marques
import securite as _sec
import train_model as tm
import vision_audit as va

API_VERSION = "1.2.0"
TAUX_ANNUEL_DEMO = 0.20   # taux INDICATIF de demonstration : fixe en realite par la banque / EMF
PRODUCTION = os.environ.get("ZIYARA_ENV", "").strip().lower() == "production"
ORIGINES = [o.strip() for o in os.environ.get(
    "ZIYARA_ORIGINES", "http://localhost:8000,http://127.0.0.1:8000,http://localhost:8600"
).split(",") if o.strip()]

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("ziyara")

# Limite de requetes par adresse (60/min par defaut ; limites plus strictes sur les routes sensibles).
limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])


def mensualite(montant, duree_mois, taux_annuel=TAUX_ANNUEL_DEMO):
    """Mensualite constante (formule d'annuite)."""
    r = taux_annuel / 12
    if r == 0:
        return round(montant / duree_mois, 2)
    return round(montant * r / (1 - (1 + r) ** -duree_mois), 2)

app = FastAPI(
    title="ZIYARA API",
    version=API_VERSION,
    description="Infrastructure d'IA pour la finance inclusive : scoring comportemental (SANAD) "
                "+ audit d'actifs par photo (ZIYARA). Integrable en marque blanche dans tout wallet mobile.",
    docs_url=None if PRODUCTION else "/docs",
    redoc_url=None if PRODUCTION else "/redoc",
    openapi_url=None if PRODUCTION else "/openapi.json",
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)

# CORS : uniquement l'origine de l'application (jamais "*").
app.add_middleware(
    CORSMiddleware,
    allow_origins=ORIGINES,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
    allow_credentials=False,
)

# Aucun CDN externe : l'application est autonome (self + data: pour les images/audio du telephone).
_CSP = ("default-src 'self'; img-src 'self' data: blob:; media-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'; "
        "font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'")


@app.middleware("http")
async def _entetes_securite(request, call_next):
    """En-tetes de securite sur TOUTES les reponses."""
    reponse = await call_next(request)
    reponse.headers["Content-Security-Policy"] = _CSP
    reponse.headers["X-Content-Type-Options"] = "nosniff"
    reponse.headers["Referrer-Policy"] = "no-referrer"
    reponse.headers["Permissions-Policy"] = ("camera=(self), microphone=(self), geolocation=(self), "
                                             "publickey-credentials-get=(self), publickey-credentials-create=(self)")
    reponse.headers["X-Frame-Options"] = "SAMEORIGIN"
    return reponse


@app.exception_handler(Exception)
async def _erreur_generique(request, exc):
    """Erreur inattendue : message generique pour la cliente, detail SEULEMENT dans les logs serveur."""
    log.exception("Erreur interne sur %s", request.url.path)      # le detail reste cote serveur
    return JSONResponse(status_code=500, content={
        "detail": "Une erreur est survenue. Réessaie dans un instant. "
                  "صار خطأ، عاود المحاولة بعد شوي."})


# ==========================================================================
# Sessions, jetons et controles d'entree
# ==========================================================================
DUREE_JETON_S = 30 * 60          # un jeton de session vit 30 minutes
MAX_PIN = 5                      # 5 codes faux -> blocage
BLOCAGE_PIN_S = 10 * 60          # blocage du compte 10 minutes

_SESSIONS = {}                   # jeton -> {"uid": ..., "expire": timestamp}
_TENTATIVES_PIN = {}             # uid -> nombre d'echecs consecutifs
_BLOCAGES_PIN = {}               # uid -> timestamp de fin de blocage

RE_IDENT = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_PHOTO_OCTETS = 8 * 1024 * 1024      # 8 Mo par photo
MAX_AUDIO_OCTETS = 2 * 1024 * 1024      # 2 Mo pour la signature vocale
MAX_VIDEO_OCTETS = 25 * 1024 * 1024     # 25 Mo pour la video de l'atelier
MAX_PHOTOS = 3


def _identifiant_sain(valeur, nom="identifiant"):
    """Un identifiant utilise dans un chemin ne peut contenir que [A-Za-z0-9_-] (anti « ../../ »)."""
    if not isinstance(valeur, str) or not RE_IDENT.match(valeur):
        raise HTTPException(400, f"{nom} invalide")
    return valeur


def _nouveau_jeton(uid):
    jeton = secrets.token_urlsafe(32)
    _SESSIONS[jeton] = {"uid": uid, "expire": time.time() + DUREE_JETON_S}
    return jeton


def _jeton_uid(jeton):
    """Renvoie l'uid associe a un jeton valide, sinon None."""
    s = _SESSIONS.get(jeton)
    if not s:
        return None
    if s["expire"] < time.time():
        _SESSIONS.pop(jeton, None)
        return None
    return s["uid"]


def _exige_jeton(request, uid):
    """Exige « Authorization: Bearer <jeton> » et verifie que le jeton appartient a cet uid."""
    entete = request.headers.get("Authorization", "")
    if not entete.startswith("Bearer "):
        raise HTTPException(401, "Authentification requise")
    jeton = entete[7:].strip()
    proprietaire = _jeton_uid(jeton)
    if proprietaire is None or proprietaire != uid:
        raise HTTPException(401, "Session invalide ou expirée")
    _SESSIONS[jeton]["expire"] = time.time() + DUREE_JETON_S    # prolonge la session active
    return jeton


def _valide_image(contenu, nom="photo"):
    """Verifie qu'un flux d'octets est une VRAIE image (JPEG / PNG / WEBP / HEIC) et sa taille."""
    if not contenu:
        raise HTTPException(400, f"{nom} vide")
    if len(contenu) > MAX_PHOTO_OCTETS:
        raise HTTPException(400, f"{nom} trop lourde (maximum 8 Mo)")
    tete = contenu[:12]
    heic = tete[4:8] == b"ftyp" and tete[8:12] in (b"heic", b"heix", b"hevc", b"mif1", b"msf1")
    if not heic:
        try:
            im = Image.open(io.BytesIO(contenu))
            im.verify()
            fmt = (im.format or "").upper()
        except Exception:  # noqa: BLE001  (fichier corrompu ou renomme)
            raise HTTPException(400, f"{nom} : ce n'est pas une image valide")
        if fmt not in ("JPEG", "PNG", "WEBP"):
            raise HTTPException(400, f"{nom} : format non accepté (JPEG, PNG ou HEIC)")
    return True


def _uid_du_dossier(audit_id):
    """uid proprietaire d'un dossier (pour proteger /v1/demande/{id} et /accepter)."""
    d = _store.lire()["dossiers"].get(audit_id)
    if not d:
        raise HTTPException(404, "Demande inconnue")
    return d["uid"]


_bundle = tm.load_bundle()
_df = pd.read_csv(tm.DATA_PATH)


def _wallet_row(user_id):
    rows = _df[_df["wallet_user_id"] == user_id]
    if rows.empty:
        raise HTTPException(status_code=404, detail=f"Utilisateur {user_id} inconnu du wallet")
    return rows.iloc[0].to_dict()


def _compact_score(res):
    return {
        "score_sanad": res["score_sanad"],
        "proba_defaut": res["proba_defaut"],
        "palier": res["palier"],
        "plafond_tnd": res["plafond_tnd"],
        "forces": [i["libelle"] for i in res["explications"]["forces"]],
        "freins": [i["libelle"] for i in res["explications"]["freins"]],
        "prochain_palier": res["contrefactuels"]["palier_cible"],
        "plan_action": [s["action"] for s in res["contrefactuels"]["plan"]],
    }


def evaluate(user_id, paths, activite, stock_declare, lat=None, lon=None, mock=True):
    """Coeur du Twin-Decision Engine (utilise par l'API et par l'interface)."""
    row = _wallet_row(user_id)
    audit = va.run_audit(paths, user_id, activite, stock_declare,
                         revenu_mensuel=row["revenu_mensuel_wallet"],
                         lat=lat, lon=lon, mock=mock, register=True)
    pre = tm.score_profile(_bundle, tm.without_audit(row))
    post = tm.score_profile(_bundle, tm.with_audit(row, audit["features_moteur_scoring"]))
    return build_response(user_id, row, audit, pre, post)


def build_response(user_id, row, audit, pre, post):
    """Format de reponse de l'API (reutilise par l'interface de demo)."""
    montant = float(row["montant_credit_demande"])
    sans_visite = audit["aide_decision"]["recommandation"] == "eligible_sans_visite"
    return {
        "api_version": API_VERSION,
        "audit_id": audit["audit_id"],
        "wallet_user_id": user_id,
        "sanad": {"avant_photos": _compact_score(pre), "apres_photos": _compact_score(post)},
        "ziyara": {
            "valeur_stock_observee_tnd": audit["valeur_stock_observee_tnd"],
            "ecart_stock_pct": audit["ecart_stock_pct"],
            "coherence_activite": audit["coherence_activite"],
            "score_risque_fraude": audit["anti_fraude"]["score_risque_fraude"],
            "alertes": audit["anti_fraude"]["alertes"],
            "inventaire": audit["inventaire"],
        },
        "twin_decision": {
            "credit": {
                "destinataire": "banque / EMF partenaire",
                "montant_demande_tnd": montant,
                "plafond_palier_tnd": post["plafond_tnd"],
                "montant_finançable_tnd": min(montant, post["plafond_tnd"]),
                "duree_mois": int(row["duree_mois"]),
                "mensualite_indicative_tnd": mensualite(min(montant, post["plafond_tnd"]),
                                                        int(row["duree_mois"])),
                "taux_annuel_indicatif": TAUX_ANNUEL_DEMO,
                "recommandation": audit["aide_decision"]["recommandation"],
                "raisons": audit["aide_decision"]["raisons"],
                "decision_finale": "comite humain du partenaire",
            },
            "assurance": {
                "destinataire": "assureur partenaire",
                **audit["micro_assurance"],
            },
            "eligible_sans_visite": sans_visite,
        },
        "piste_audit": audit["piste_audit"],
    }


@app.get("/v1/health")
def health():
    return {"status": "ok", "version": API_VERSION, "auc_modele": _bundle["auc_test"]}


@app.get("/v1/score/{wallet_user_id}")
def score(wallet_user_id: str):
    """Pre-eligibilite SANAD a partir du seul comportement wallet (avant photos)."""
    row = _wallet_row(wallet_user_id)
    return {"wallet_user_id": wallet_user_id,
            **_compact_score(tm.score_profile(_bundle, tm.without_audit(row)))}


@app.post("/v1/evaluate-merchant")
async def evaluate_merchant(
    wallet_user_id: str = Form(...),
    activite: str = Form("broderie_couture"),
    stock_declare_tnd: float = Form(...),
    lat: Optional[float] = Form(None),
    lon: Optional[float] = Form(None),
    mode_demo: bool = Form(True),
    photos: List[UploadFile] = File(...),
):
    """1 capture = 2 produits : evalue la commercante (wallet + photos) et renvoie
    la recommandation credit ET l'offre de micro-assurance du stock."""
    if activite not in va.TAUX_ASSURANCE_ANNUEL:
        raise HTTPException(422, f"activite inconnue, valeurs possibles : {list(va.TAUX_ASSURANCE_ANNUEL)}")
    tmpdir = tempfile.mkdtemp(prefix="ziyara_api_")
    paths = []
    for f in photos:
        p = os.path.join(tmpdir, os.path.basename(f.filename or "photo.jpg"))
        with open(p, "wb") as out:
            out.write(await f.read())
        paths.append(p)
    return evaluate(wallet_user_id, paths, activite, stock_declare_tnd, lat, lon, mock=mode_demo)


# ==========================================================================
# APPLICATION MOBILE "STOUCHI" (demo du wallet partenaire qui appelle ZIYARA)
#   GET  /                         -> l'application mobile (a ouvrir sur le telephone)
#   GET  /v1/messages              -> messages darija
#   GET  /v1/compte/{uid}          -> solde + operations
#   POST /v1/demande               -> photos (camera ou demo) -> offre
#   POST /v1/demande/{id}/accepter -> consentement
#   GET  /v1/demande/{id}          -> statut (l'agent a-t-il decide ?)
#   POST /v1/demo/reset            -> remet la demo a zero
# ==========================================================================
import uuid as _uuid                                    # noqa: E402

from fastapi.responses import FileResponse              # noqa: E402
from fastapi.staticfiles import StaticFiles             # noqa: E402

import darija as _darija                                # noqa: E402
import parcours as _parcours                            # noqa: E402
import store as _store                                  # noqa: E402

os.makedirs("audio", exist_ok=True)
app.mount("/audio", StaticFiles(directory="audio"), name="audio")


@app.get("/", include_in_schema=False)
def application_mobile():
    return FileResponse("mobile/index.html")


@app.get("/app.js", include_in_schema=False)
def script_mobile():
    return FileResponse("mobile/app.js", media_type="application/javascript")


@app.get("/v1/messages", include_in_schema=False)
def messages():
    return _darija.MESSAGES


@app.post("/v1/connexion", include_in_schema=False)
@limiter.limit("5/minute")
async def connexion(request: Request, requete: dict):
    """Connexion du telephone : {uid, pin} -> jeton de session (30 min). Le PIN n'est JAMAIS en clair."""
    uid = _identifiant_sain(requete.get("uid", ""), "compte")
    pin = str(requete.get("pin", ""))
    reste = _BLOCAGES_PIN.get(uid, 0) - time.time()
    if reste > 0:
        raise HTTPException(429, "Trop d'essais. Compte bloqué 10 minutes. "
                                 "الحساب محجوب 10 دقائق، عاود جرّب بعد شوي.")
    c = _store.lire()["comptes"].get(uid)
    if not c or not c.get("pin_hash"):
        raise HTTPException(404, "Compte inconnu. الحساب ما موجودش.")
    bon = False
    try:
        # bcrypt est lourd : on le fait hors du fil principal pour ne pas geler le serveur pendant ~1 s.
        bon = await asyncio.to_thread(bcrypt.checkpw, pin.encode("utf-8"), c["pin_hash"].encode("ascii"))
    except (ValueError, TypeError):
        bon = False
    if not bon:
        _TENTATIVES_PIN[uid] = _TENTATIVES_PIN.get(uid, 0) + 1
        if _TENTATIVES_PIN[uid] >= MAX_PIN:
            _BLOCAGES_PIN[uid] = time.time() + BLOCAGE_PIN_S
            _TENTATIVES_PIN[uid] = 0
            raise HTTPException(429, "Trop d'essais. Compte bloqué 10 minutes. "
                                     "الحساب محجوب 10 دقائق، عاود جرّب بعد شوي.")
        raise HTTPException(401, f"Code secret incorrect ({_TENTATIVES_PIN[uid]}/{MAX_PIN}). الرمز غالط، عاود.")
    _TENTATIVES_PIN[uid] = 0
    return {"jeton": _nouveau_jeton(uid), "expire_dans_s": DUREE_JETON_S}


@app.get("/v1/compte/{uid}", include_in_schema=False)
def compte(request: Request, uid: str):
    uid = _identifiant_sain(uid, "compte")
    _exige_jeton(request, uid)
    data = _store.lire()
    if uid not in data["comptes"]:
        raise HTTPException(404, "Compte inconnu")
    c = dict(data["comptes"][uid])
    c.pop("pin_hash", None)                 # le hash du code secret ne sort JAMAIS du serveur
    c.setdefault("notifications", [])
    c["non_lues"] = sum(1 for n in c["notifications"] if not n.get("lue"))
    return c


@app.post("/v1/compte/{uid}/notifications/lues", include_in_schema=False)
def notifications_lues(request: Request, uid: str):
    """Marque toutes les notifications du compte comme lues."""
    uid = _identifiant_sain(uid, "compte")
    _exige_jeton(request, uid)

    def f(data):
        c = data["comptes"].get(uid)
        if c is None:
            return
        for n in c.get("notifications", []):
            n["lue"] = True
    _store.maj(f)
    return {"ok": True}


@app.get("/v1/marque", include_in_schema=False)
def marque(langue: Optional[str] = None):
    """Pack de marque actif + textes resolus dans la langue demandee (fr / ar / ar-TN).
    TOUT ce que la cliente voit ou entend vient d'ici : aucun nom en dur cote application."""
    return _marques.config_marque(langue)


@app.get("/v1/config", include_in_schema=False)
def config():
    import partenaires as _partenaires
    return {"vision_reelle": _parcours.vision_reelle(), "agent_reel": bool(__import__("ia").fournisseur()),
            "ia": __import__("ia").nom(), "verification": va.mode_verification(),
            "institution": _partenaires.config_active()}


def _enregistre_adresse(uid, lat, lon):
    """Enregistre l'adresse de l'atelier (la 1re fois, comme une adresse declaree a l'inscription)."""
    from datetime import datetime as _dt

    def f(data):
        c = data["comptes"].setdefault(uid, {})
        if not c.get("adresse"):
            c["adresse"] = {"lat": lat, "lon": lon, "enregistree": _dt.now().strftime("%d/%m/%Y %H:%M")}
        return c["adresse"]
    return _store.maj(f)


@app.post("/v1/compte/{uid}/adresse", include_in_schema=False)
def adresse_atelier(request: Request, uid: str, lat: float = Form(...), lon: float = Form(...)):
    uid = _identifiant_sain(uid, "compte")
    _exige_jeton(request, uid)
    return _enregistre_adresse(uid, lat, lon)


@app.get("/v1/defi/{uid}", include_in_schema=False)
def defi_photo(request: Request, uid: str):
    """Code aleatoire que l'utilisatrice doit faire apparaitre sur une photo (anti-triche)."""
    uid = _identifiant_sain(uid, "compte")
    _exige_jeton(request, uid)
    import random
    code = f"{random.randint(100, 999)}"
    _store.maj(lambda data: data["comptes"].setdefault(uid, {}).__setitem__("defi", code))
    return {"code": code}


@app.post("/v1/demande", include_in_schema=False)
@limiter.limit("10/minute")
async def demande(request: Request, uid: str = Form("USR-BAYA"), demo: bool = Form(False),
                  lat: Optional[float] = Form(None), lon: Optional[float] = Form(None),
                  heure_ms: Optional[float] = Form(None), produits: Optional[int] = Form(None),
                  besoin: str = Form(""),
                  photos: Optional[List[UploadFile]] = File(None),
                  video: Optional[UploadFile] = File(None)):
    uid = _identifiant_sain(uid, "compte")
    _exige_jeton(request, uid)
    from datetime import datetime as _dt
    compte_data = _store.lire()["comptes"].get(uid, {})
    if demo or not photos:
        paths = _parcours.photos_demo()
        gps, heure, code = None, None, None
    else:
        if len(photos) > MAX_PHOTOS:
            raise HTTPException(400, f"{MAX_PHOTOS} photos au maximum")
        dossier_photos = os.path.join("data", "uploads", _uuid.uuid4().hex[:8])
        os.makedirs(dossier_photos, exist_ok=True)
        roles_valides = {r["role"] for r in _marques.roles(_marques.metier_pour_pack(_marques.actif()))}
        paths = []
        for i, f in enumerate(photos):
            role = os.path.splitext(os.path.basename(f.filename or ""))[0]
            role = role if role in roles_valides else f"photo_{i + 1}"
            contenu = await f.read()
            _valide_image(contenu, role)                    # vraie image (JPEG/PNG/HEIC) + taille <= 8 Mo
            p = os.path.join(dossier_photos, f"{role}.jpg")  # nom de fichier GENERE par le serveur
            with open(p, "wb") as out:
                out.write(contenu)
            paths.append(p)
        gps = (lat, lon) if lat is not None and lon is not None else None
        heure = _dt.fromtimestamp(heure_ms / 1000) if heure_ms else _dt.now()
        code = compte_data.get("defi")
        if gps and not compte_data.get("adresse"):          # 1re demande : la position de l'atelier est enregistree
            _enregistre_adresse(uid, gps[0], gps[1])
            compte_data = _store.lire()["comptes"].get(uid, {})
    if os.path.exists(va.HASH_REGISTRY) and demo:      # demo rejouable avec les memes photos
        os.remove(va.HASH_REGISTRY)
    video_chemin = None
    if video is not None and not demo:                 # video de l'atelier : le conseiller la regarde (aucune analyse IA)
        contenu = await video.read()
        if contenu:
            if len(contenu) > MAX_VIDEO_OCTETS:
                raise HTTPException(400, "Vidéo trop lourde (maximum 25 Mo)")
            ext = ".mp4" if "mp4" in (video.content_type or "") else ".webm"
            os.makedirs(os.path.join("data", "videos"), exist_ok=True)
            video_chemin = os.path.join("data", "videos", _uuid.uuid4().hex[:8] + ext)   # nom generee par le serveur
            with open(video_chemin, "wb") as out:
                out.write(contenu)
    d = _parcours.creer_dossier(_parcours.BAYA, paths, gps=gps, heure=heure, code_defi=code,
                                adresse=compte_data.get("adresse") if not demo else None,
                                produits_declares=produits, demo_photos=bool(demo or not photos),
                                besoin=besoin, video_chemin=video_chemin)
    # La verification des photos a echoue : on ne transmet AUCUN dossier a l'agent.
    # Le telephone demande soit de reprendre la photo concernee, soit de reessayer.
    if d.get("bloque"):
        return {
            "a_reprendre": d["a_reprendre"], "indisponible": d["indisponible"],
            "mode_vision": d["audit"]["piste_audit"]["mode_vision"],
            "erreur_vision": d["audit"]["piste_audit"].get("erreur_vision"),
            "photos_demo": False,
        }
    o = d["offre"]
    return {
        "audit_id": d["audit_id"], "eligible": d["eligible"], "offre": o,
        "score": _parcours.sur100(d["apres"]["score_sanad"]),
        "controles": _parcours.controles(d),
        "resume": _parcours.message("resume", **{k: o[k] for k in ("montant", "duree", "mensualite", "prime")}),
        "verification": _parcours.message("verification"),
        "photos_demo": demo or not photos,
        "mode_vision": d["audit"]["piste_audit"]["mode_vision"],
        "erreur_vision": d["audit"]["piste_audit"].get("erreur_vision"),
        "stock_estime": round(d["audit"]["valeur_stock_observee_tnd"], -1),
        "fourchette": d["audit"]["fourchette_stock_tnd"],
        "inventaire": ([] if d["audit"].get("photos_hors_sujet") else
                       [{"article": i.get("article"), "quantite": i.get("quantite_estimee")}
                        for i in d["audit"].get("inventaire", [])][:6]),
        "comptage": d["audit"].get("comptage_produits"),
        "defi": d["audit"].get("defi_photo"),
    }


@app.post("/v1/demande/{audit_id}/accepter", include_in_schema=False)
async def accepter(request: Request, audit_id: str, transcription: str = Form(""),
                   signature: Optional[UploadFile] = File(None)):
    """Consentement ; avec SIGNATURE VOCALE (enregistrement horodate + empreinte) si fournie."""
    audit_id = _identifiant_sain(audit_id, "dossier")
    _exige_jeton(request, _uid_du_dossier(audit_id))
    import hashlib as _hl
    from datetime import datetime as _dt
    sig = None
    if signature is not None:
        contenu = await signature.read()
        if len(contenu) > MAX_AUDIO_OCTETS:
            raise HTTPException(400, "Signature vocale trop lourde (maximum 2 Mo)")
        if contenu:
            ext = ".mp4" if "mp4" in (signature.content_type or "") else ".webm"
            os.makedirs(os.path.join("data", "signatures"), exist_ok=True)
            chemin = os.path.join("data", "signatures", audit_id + ext)   # audit_id deja nettoye
            with open(chemin, "wb") as out:
                out.write(contenu)
            sig = {"fichier": chemin, "sha256": _hl.sha256(contenu).hexdigest(),
                   "transcription": transcription, "heure": _dt.now().strftime("%H:%M:%S")}
            _sec.chiffrer_fichier(chemin)   # l'empreinte est calculee : on chiffre sur le disque (.enc)

    def f(data):
        d = data["dossiers"].get(audit_id)
        if not d:
            raise HTTPException(404, "Demande inconnue")
        if d.get("decision") != "valide":
            # Aucune acceptation tant que le conseiller n'a pas approuvé le dossier.
            raise HTTPException(409, "Ton offre doit d'abord être approuvée par un conseiller")
        d["consentement"] = _dt.now().strftime("%H:%M")
        d["signature_vocale"] = sig
        d["statut"] = "credit"
        c = data["comptes"].get(d["uid"])
        if c is not None:
            # L'argent n'arrive QU'APRES l'acceptation (et la signature) de la cliente.
            c["solde"] = round(c["solde"] + d["offre"]["montant"], 3)
            c["operations"].insert(0, {"date": "À l'instant", "libelle": "Financement ZIYARA reçu",
                                       "montant": float(d["offre"]["montant"])})
            montant = int(d["offre"]["montant"])
            _parcours.notifier(data, d["uid"], "valide", f"✅ Ton crédit de {montant} DT est arrivé",
                               "وصلك الكريدي", f"Ton crédit de {montant} DT est sur ton wallet.")
        return {"statut": d["statut"], "signature": bool(sig),
                "montant": d["offre"]["montant"], "solde": (c or {}).get("solde")}
    return _store.maj(f)


@app.post("/v1/agent", include_in_schema=False)
async def agent(request: Request, requete: dict):
    """Rafi9a : {uid, message, historique, etape, audit_id} -> {ar, fr, humain, action, source}."""
    import rafiqa as _rafiqa
    uid = _identifiant_sain(requete.get("uid", "USR-BAYA"), "compte")
    _exige_jeton(request, uid)
    data = _store.lire()
    c = data["comptes"].get(uid, {})
    ctx = {"nom": c.get("nom", ""), "solde": c.get("solde"), "etape": requete.get("etape")}
    d = data["dossiers"].get(requete.get("audit_id") or "")
    if d:
        ctx["offre"], ctx["statut"] = d["offre"], d["statut"]
    rep_ = _rafiqa.repondre(requete.get("message", ""), requete.get("historique"), ctx)
    if rep_.get("humain"):
        from datetime import datetime as _dt
        _store.maj(lambda data: data.setdefault("alertes_agent", []).append(
            {"heure": _dt.now().strftime("%H:%M"), "uid": uid, "message": requete.get("message", "")}))
    return rep_


@app.post("/v1/tts", include_in_schema=False)
async def tts(requete: dict):
    """Voix tunisienne (Reem) pour un texte libre ; renvoie l'URL d'un MP3 ou null."""
    import asyncio as _aio
    import hashlib as _hl
    texte = (requete.get("texte") or "").strip()[:600]
    if not texte:
        return {"url": None}
    nom = _hl.md5(texte.encode("utf-8"), usedforsecurity=False).hexdigest()[:12] + ".mp3"
    dossier = os.path.join("audio", "dyn")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, nom)
    if not os.path.exists(chemin):
        try:
            import edge_tts
            voix = _marques.actif()["assistante"].get("voix_tts", "ar-TN-ReemNeural")
            await _aio.wait_for(edge_tts.Communicate(texte, voix, rate="-10%").save(chemin), 12)
        except Exception:  # noqa: BLE001
            if os.path.exists(chemin):
                os.remove(chemin)
            return {"url": None}
    return {"url": "/audio/dyn/" + nom}


@app.get("/v1/demande/{audit_id}", include_in_schema=False)
def statut(request: Request, audit_id: str):
    audit_id = _identifiant_sain(audit_id, "dossier")
    _exige_jeton(request, _uid_du_dossier(audit_id))
    data = _store.lire()
    d = data["dossiers"][audit_id]
    return {"statut": d["statut"], "decision": d["decision"], "montant": d["offre"]["montant"],
            "solde": data["comptes"].get(d["uid"], {}).get("solde")}


@app.post("/v1/demo/reset", include_in_schema=False)
def reset_demo():
    _store.reinitialiser()
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    return {"ok": True}


# ==========================================================================
# CONNEXION PAR EMPREINTE (WebAuthn / passkeys)
#   La cle privee ne quitte JAMAIS le telephone : le serveur ne garde qu'une cle
#   publique, donc un vol du fichier demo_store.json ne permet PAS de se connecter.
# ==========================================================================
import base64 as _b64                                                    # noqa: E402

from webauthn import (generate_authentication_options,                  # noqa: E402
                      generate_registration_options,
                      verify_authentication_response,
                      verify_registration_response)
from webauthn.helpers import options_to_json as _options_to_json        # noqa: E402
from webauthn.helpers.structs import (AuthenticatorSelectionCriteria,   # noqa: E402
                                      PublicKeyCredentialDescriptor,
                                      UserVerificationRequirement)

_CHALLENGES = {}        # uid -> {"challenge": octets, "type": "register" | "login"}


def _b64_url(octets):
    """Octets -> chaine base64url sans remplissage (format attendu par le navigateur)."""
    return _b64.urlsafe_b64encode(octets).rstrip(b"=").decode("ascii")


def _octets_b64(txt):
    """Chaine base64url -> octets."""
    txt = str(txt).replace("-", "+").replace("_", "/")
    return _b64.urlsafe_b64decode(txt + "=" * (-len(txt) % 4))


def _contexte_webauthn(request):
    """(rp_id, origine) deduits de l'hote reel : marche en local comme derriere un tunnel https."""
    hote = request.headers.get("host") or "localhost:8000"
    nom = hote.split(":")[0]
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
    log.info("webauthn : host=%s rp_id=%s origine=%s://%s", hote, nom, proto, hote)
    return nom, f"{proto}://{hote}"


def _empreintes(uid):
    return _store.lire().get("comptes", {}).get(uid, {}).get("webauthn") or []


@app.get("/v1/webauthn/etat/{uid}", include_in_schema=False)
def webauthn_etat(uid: str):
    """Une empreinte est-elle deja enregistree pour ce compte ? (pour afficher les boutons)."""
    uid = _identifiant_sain(uid, "compte")
    return {"active": bool(_empreintes(uid))}


@app.post("/v1/webauthn/register/options", include_in_schema=False)
def webauthn_register_options(request: Request, requete: dict):
    """Prepare l'enregistrement d'une empreinte (necessite d'etre connectee)."""
    uid = _identifiant_sain(requete.get("uid", ""), "compte")
    _exige_jeton(request, uid)
    rp_id, _ = _contexte_webauthn(request)
    c = _store.lire()["comptes"].get(uid, {})
    nom = c.get("nom", uid)
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=_marques.actif().get("noms", {}).get("service", "Wallet partenaire"),
        user_id=uid.encode("utf-8"), user_name=uid, user_display_name=nom,
        exclude_credentials=[PublicKeyCredentialDescriptor(id=_octets_b64(e["id"])) for e in _empreintes(uid)],
        authenticator_selection=AuthenticatorSelectionCriteria(
            user_verification=UserVerificationRequirement.PREFERRED))
    _CHALLENGES[uid] = {"challenge": opts.challenge, "type": "register"}
    return json.loads(_options_to_json(opts))


@app.post("/v1/webauthn/register/verify", include_in_schema=False)
async def webauthn_register_verify(request: Request, requete: dict):
    """Verifie la reponse du telephone et enregistre la CLE PUBLIQUE (jamais la privee)."""
    uid = _identifiant_sain(requete.get("uid", ""), "compte")
    _exige_jeton(request, uid)
    attendu = _CHALLENGES.pop(uid, None)
    if not attendu or attendu.get("type") != "register":
        raise HTTPException(400, "Demande d'empreinte expirée, recommence.")
    rp_id, origine = _contexte_webauthn(request)
    try:
        v = verify_registration_response(credential=json.dumps(requete), expected_challenge=attendu["challenge"],
                                         expected_rp_id=rp_id, expected_origin=origine,
                                         require_user_presence=True, require_user_verification=False)
    except Exception:  # noqa: BLE001  (reponse invalide ou tentative de fraude)
        raise HTTPException(400, "Empreinte non reconnue. Réessaie. البصمة ما تعرّفتش، عاود.")
    enr = {"id": _b64_url(v.credential_id), "cle_publique": _b64_url(v.credential_public_key),
           "sign_count": int(v.sign_count or 0)}

    def f(data):
        c = data["comptes"].setdefault(uid, {})
        c["webauthn"] = [e for e in (c.get("webauthn") or []) if e.get("id") != enr["id"]] + [enr]
    _store.maj(f)
    return {"ok": True}


@app.post("/v1/webauthn/login/options", include_in_schema=False)
@limiter.limit("10/minute")
def webauthn_login_options(request: Request, requete: dict):
    """Prepare la connexion par empreinte pour un compte qui en a enregistre une."""
    uid = _identifiant_sain(requete.get("uid", ""), "compte")
    empreintes = _empreintes(uid)
    if not empreintes:
        raise HTTPException(404, "Aucune empreinte enregistrée. Utilise ton code secret.")
    rp_id, _ = _contexte_webauthn(request)
    opts = generate_authentication_options(
        rp_id=rp_id, allow_credentials=[PublicKeyCredentialDescriptor(id=_octets_b64(e["id"])) for e in empreintes])
    _CHALLENGES[uid] = {"challenge": opts.challenge, "type": "login"}
    return json.loads(_options_to_json(opts))


@app.post("/v1/webauthn/login/verify", include_in_schema=False)
@limiter.limit("10/minute")
async def webauthn_login_verify(request: Request, requete: dict):
    """Verifie la signature du telephone ; si elle est bonne, ouvre une session (jeton)."""
    uid = _identifiant_sain(requete.get("uid", ""), "compte")
    attendu = _CHALLENGES.pop(uid, None)
    if not attendu or attendu.get("type") != "login":
        raise HTTPException(400, "Empreinte expirée, recommence.")
    e = {x["id"]: x for x in _empreintes(uid)}.get(requete.get("id", ""))
    if not e:
        raise HTTPException(404, "Empreinte inconnue.")
    rp_id, origine = _contexte_webauthn(request)
    try:
        v = verify_authentication_response(credential=json.dumps(requete), expected_challenge=attendu["challenge"],
                                           expected_rp_id=rp_id, expected_origin=origine,
                                           credential_public_key=_octets_b64(e["cle_publique"]),
                                           credential_current_sign_count=int(e.get("sign_count") or 0),
                                           require_user_verification=False)
    except Exception:  # noqa: BLE001
        raise HTTPException(401, "Empreinte non reconnue. البصمة ما تعرّفتش.")

    def f(data):
        for x in data["comptes"].get(uid, {}).get("webauthn") or []:
            if x.get("id") == e["id"]:
                x["sign_count"] = int(v.new_sign_count or 0)
    _store.maj(f)
    return {"jeton": _nouveau_jeton(uid), "expire_dans_s": DUREE_JETON_S}
