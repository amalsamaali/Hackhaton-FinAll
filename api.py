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

import os
import tempfile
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

import pandas as pd
from fastapi import FastAPI, File, Form, HTTPException, UploadFile

import train_model as tm
import vision_audit as va

API_VERSION = "1.1.0"
TAUX_ANNUEL_DEMO = 0.20   # taux INDICATIF de demonstration : fixe en realite par la banque / EMF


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
)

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


@app.get("/v1/compte/{uid}", include_in_schema=False)
def compte(uid: str):
    data = _store.lire()
    if uid not in data["comptes"]:
        raise HTTPException(404, "Compte inconnu")
    return data["comptes"][uid]


@app.get("/v1/config", include_in_schema=False)
def config():
    return {"vision_reelle": _parcours.vision_reelle(), "agent_reel": bool(__import__("ia").fournisseur()), "ia": __import__("ia").nom()}


@app.post("/v1/compte/{uid}/adresse", include_in_schema=False)
def adresse_atelier(uid: str, lat: float = Form(...), lon: float = Form(...)):
    """Enregistre l'adresse de l'atelier (la 1re fois, comme une adresse declaree a l'inscription)."""
    from datetime import datetime as _dt

    def f(data):
        c = data["comptes"].setdefault(uid, {})
        if not c.get("adresse"):
            c["adresse"] = {"lat": lat, "lon": lon, "enregistree": _dt.now().strftime("%d/%m/%Y %H:%M")}
        return c["adresse"]
    return _store.maj(f)


@app.get("/v1/defi/{uid}", include_in_schema=False)
def defi_photo(uid: str):
    """Code aleatoire que l'utilisatrice doit faire apparaitre sur une photo (anti-triche)."""
    import random
    code = f"{random.randint(100, 999)}"
    _store.maj(lambda data: data["comptes"].setdefault(uid, {}).__setitem__("defi", code))
    return {"code": code}


@app.post("/v1/demande", include_in_schema=False)
async def demande(uid: str = Form("USR-BAYA"), aide: bool = Form(False), demo: bool = Form(False),
                  lat: Optional[float] = Form(None), lon: Optional[float] = Form(None),
                  heure_ms: Optional[float] = Form(None), produits: Optional[int] = Form(None),
                  photos: Optional[List[UploadFile]] = File(None)):
    from datetime import datetime as _dt
    compte_data = _store.lire()["comptes"].get(uid, {})
    if demo or not photos:
        paths = _parcours.photos_demo()
        gps, heure, code = None, None, None
    else:
        dossier_photos = os.path.join("data", "uploads", _uuid.uuid4().hex[:8])
        os.makedirs(dossier_photos, exist_ok=True)
        paths = []
        for i, f in enumerate(photos[:6]):
            role = os.path.splitext(os.path.basename(f.filename or ""))[0]
            role = role if role in ("machine", "tissus", "produits") else f"photo_{i + 1}"
            p = os.path.join(dossier_photos, f"{role}.jpg")
            with open(p, "wb") as out:
                out.write(await f.read())
            paths.append(p)
        gps = (lat, lon) if lat is not None and lon is not None else None
        heure = _dt.fromtimestamp(heure_ms / 1000) if heure_ms else _dt.now()
        code = compte_data.get("defi")
        if gps and not compte_data.get("adresse"):          # 1re demande : la position de l'atelier est enregistree
            adresse_atelier(uid, lat=gps[0], lon=gps[1])
            compte_data = _store.lire()["comptes"].get(uid, {})
    if os.path.exists(va.HASH_REGISTRY) and demo:      # demo rejouable avec les memes photos
        os.remove(va.HASH_REGISTRY)
    d = _parcours.creer_dossier(_parcours.BAYA, paths, aide=aide, gps=gps, heure=heure, code_defi=code,
                                adresse=compte_data.get("adresse") if not demo else None,
                                produits_declares=produits, demo_photos=bool(demo or not photos))
    o = d["offre"]
    return {
        "audit_id": d["audit_id"], "eligible": d["eligible"], "offre": o,
        "score": _parcours.sur100(d["apres"]["score_sanad"]),
        "controles": _parcours.controles(d),
        "resume": _parcours.message("resume", **{k: o[k] for k in ("montant", "duree", "mensualite", "prime")}),
        "relais": _parcours.message("relais") if aide else None,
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
async def accepter(audit_id: str, transcription: str = Form(""),
                   signature: Optional[UploadFile] = File(None)):
    """Consentement ; avec SIGNATURE VOCALE (enregistrement horodate + empreinte) si fournie."""
    import hashlib as _hl
    from datetime import datetime as _dt
    sig = None
    if signature is not None:
        contenu = await signature.read()
        if contenu:
            ext = ".mp4" if "mp4" in (signature.content_type or "") else ".webm"
            os.makedirs(os.path.join("data", "signatures"), exist_ok=True)
            chemin = os.path.join("data", "signatures", audit_id + ext)
            with open(chemin, "wb") as out:
                out.write(contenu)
            sig = {"fichier": chemin, "sha256": _hl.sha256(contenu).hexdigest(),
                   "transcription": transcription, "heure": _dt.now().strftime("%H:%M:%S")}

    def f(data):
        d = data["dossiers"].get(audit_id)
        if not d:
            raise HTTPException(404, "Demande inconnue")
        d["consentement"] = _dt.now().strftime("%H:%M")
        d["signature_vocale"] = sig
        d["statut"] = "chez_agent"
        return {"statut": d["statut"], "signature": bool(sig)}
    return _store.maj(f)


@app.post("/v1/agent", include_in_schema=False)
async def agent(requete: dict):
    """Rafi9a : {uid, message, historique, etape, audit_id} -> {ar, fr, humain, action, source}."""
    import rafiqa as _rafiqa
    uid = requete.get("uid", "USR-BAYA")
    data = _store.lire()
    ctx = {"nom": "Khalti Baya", "solde": data["comptes"].get(uid, {}).get("solde"), "etape": requete.get("etape")}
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
    nom = _hl.md5(texte.encode("utf-8")).hexdigest()[:12] + ".mp3"
    dossier = os.path.join("audio", "dyn")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, nom)
    if not os.path.exists(chemin):
        try:
            import edge_tts
            await _aio.wait_for(edge_tts.Communicate(texte, "ar-TN-ReemNeural", rate="-10%").save(chemin), 12)
        except Exception:  # noqa: BLE001
            if os.path.exists(chemin):
                os.remove(chemin)
            return {"url": None}
    return {"url": "/audio/dyn/" + nom}


@app.get("/v1/demande/{audit_id}", include_in_schema=False)
def statut(audit_id: str):
    data = _store.lire()
    d = data["dossiers"].get(audit_id)
    if not d:
        raise HTTPException(404, "Demande inconnue")
    return {"statut": d["statut"], "decision": d["decision"], "montant": d["offre"]["montant"],
            "solde": data["comptes"].get(d["uid"], {}).get("solde")}


@app.post("/v1/demo/reset", include_in_schema=False)
def reset_demo():
    _store.reinitialiser()
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    return {"ok": True}
