"""
ZIYARA - Demo simple
====================
Le probleme : une femme qui gagne sa vie ne peut pas obtenir un petit credit,
parce que personne ne peut verifier son activite sans se deplacer chez elle.

La solution : avec son telephone, elle prouve son activite (historique de
paiements + 3 photos de son atelier) et l'institution recoit un dossier
verifie, sans visite.

Ecran de gauche : le telephone de Khalti Baya.
Ecran de droite : l'espace de l'agent de credit.

Lancement :
    python generate_data.py
    python train_model.py
    streamlit run app.py
(La version complete precedente est conservee dans app_complet.py)
"""

import html
import json
import os
from datetime import datetime

import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw

import api
import darija
import train_model as tm
import vision_audit as va

st.set_page_config(page_title="ZIYARA", page_icon="🟢", layout="wide")

VERT, VERT_FONCE, ANTHRACITE = "#7FA05A", "#4A6B3A", "#2B2B24"
ORANGE, ROUGE = "#C98A2B", "#9A5B13"
DEMO_DIR = "demo_photos"
DECISIONS_LOG = os.path.join(va.AUDIT_DIR, "decisions.jsonl")
BAYA = {"id": "USR-BAYA", "lat": 36.7256, "lon": 9.1817, "activite": "broderie_couture", "stock": 2600}
SUSPECT = {"id": "USR-00042", "lat": 34.7406, "lon": 10.7603, "activite": "broderie_couture", "stock": 6000}

# --------------------------------------------------------------------------
# Style : un vrai cadre de telephone a gauche, un tableau de bord epure a droite
# --------------------------------------------------------------------------
st.markdown(f"""
<style>
  .stApp {{ background: #FAF6EC; }}
  [data-testid="stHeader"] {{ display: none; }}
  .block-container {{ padding-top: 1.6rem; max-width: 1350px; }}
  h1, h2, h3, h4 {{ color: {ANTHRACITE}; }}
  div.stButton > button, div.stDownloadButton > button {{
      background: {VERT_FONCE}; color: #fff; border: none; border-radius: 14px;
      font-weight: 700; padding: .7rem 1rem; font-size: 1rem; }}
  div.stButton > button:hover {{ background: #34502A; color: #fff; }}
  div.stButton > button:disabled {{ background: #D1D5DB; color: #6B7280; }}

  .st-key-telephone {{
      background: #fff; border: 12px solid #111827; border-radius: 42px;
      padding: 22px 18px 26px 18px; max-width: 410px; margin: 0 auto;
      box-shadow: 0 20px 45px rgba(0,0,0,.18); }}
  .st-key-agent {{
      background: #fff; border-radius: 18px; padding: 22px 24px;
      box-shadow: 0 6px 24px rgba(0,0,0,.07); }}

  .notch {{ width: 120px; height: 22px; background: #111827; border-radius: 0 0 14px 14px;
            margin: -22px auto 12px auto; }}
  .appbar {{ display:flex; justify-content:space-between; align-items:center; margin-bottom: 6px; }}
  .logo {{ font-weight: 900; font-size: 1.25rem; color: {VERT_FONCE}; letter-spacing: .5px; }}
  .ar {{ direction: rtl; text-align: right; font-size: 1.45rem; line-height: 2.05rem;
         font-weight: 600; color: {ANTHRACITE}; }}
  .fr {{ color: #4B5563; font-size: .9rem; margin-top: 4px; }}
  .bulle {{ background: #EEF3E6; border-radius: 18px 18px 18px 4px; padding: 12px 14px; margin: 8px 0; }}
  .bulle-moi {{ background: #F6EBCB; border-radius: 18px 18px 4px 18px; padding: 12px 14px; margin: 8px 0; }}
  .gros {{ font-size: 2.8rem; font-weight: 900; color: {VERT_FONCE}; line-height: 1; }}
  .ligne {{ display:flex; justify-content:space-between; padding: 7px 0; border-bottom: 1px solid #F3F4F6; }}
  .muted {{ color: #6B7280; font-size: .88rem; }}
  .badge {{ display:inline-block; padding: 5px 14px; border-radius: 999px; font-weight: 800; color:#fff; }}
  .carte {{ border: 1px solid #E5E7EB; border-radius: 14px; padding: 14px 16px; margin-bottom: 10px; }}
  .score {{ font-size: 3.4rem; font-weight: 900; color: {ANTHRACITE}; line-height: 1; }}
  .check {{ padding: 5px 0; font-size: 1rem; }}
</style>
""", unsafe_allow_html=True)

if not os.path.exists(tm.MODEL_PATH) or not os.path.exists(tm.DATA_PATH):
    st.error("Lancez d'abord : `python generate_data.py` puis `python train_model.py`")
    st.stop()


@st.cache_resource
def load_model():
    return tm.load_bundle()


@st.cache_data
def load_data():
    return pd.read_csv(tm.DATA_PATH)


bundle, df = load_model(), load_data()
ss = st.session_state
for k, v in {"etape": 0, "dossiers": {}, "selection": None, "aide": False}.items():
    ss.setdefault(k, v)


def row(uid):
    return df[df["wallet_user_id"] == uid].iloc[0].to_dict()


# --------------------------------------------------------------------------
# Moteur (inchange) : photos de demo, audit, score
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


def evaluer(personne, paths, enregistrer=True):
    r = row(personne["id"])
    audit = va.run_audit(paths, personne["id"], personne["activite"], personne["stock"],
                         revenu_mensuel=r["revenu_mensuel_wallet"], lat=personne["lat"],
                         lon=personne["lon"], mock=True, register=True)
    dossier = {"audit": audit, "paths": paths, "row": r,
               "avant": tm.score_profile(bundle, tm.without_audit(r)),
               "apres": tm.score_profile(bundle, tm.with_audit(r, audit["features_moteur_scoring"])),
               "relais": "Sami (petit-fils)" if (personne is BAYA and ss.aide) else None,
               "consentement": None, "decision": None,
               "recu": datetime.now().strftime("%H:%M")}
    if enregistrer:
        ss.dossiers[personne["id"]] = dossier
    return dossier


def offre(d):
    montant = min(int(d["row"]["montant_credit_demande"]), d["apres"]["plafond_tnd"])
    duree = int(d["row"]["duree_mois"])
    return {"montant": montant, "duree": duree, "mensualite": round(api.mensualite(montant, duree)),
            "prime": round(d["audit"]["micro_assurance"]["prime_mensuelle_tnd"], 1)}


def eligible(d):
    return d["audit"]["aide_decision"]["recommandation"] == "eligible_sans_visite"


def recommencer():
    for k in ["etape", "dossiers", "selection", "aide", "relais_cb", "confirme"]:
        ss.pop(k, None)
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)


# --------------------------------------------------------------------------
# Elements d'interface
# --------------------------------------------------------------------------
def message(cle, valeurs=None, moi=False):
    m = darija.message(cle, **(valeurs or {}))
    st.markdown(f"<div class='{'bulle-moi' if moi else 'bulle'}'><div class='ar' lang='ar'>"
                f"{html.escape(m['ar'])}</div><div class='fr'>{html.escape(m['fr'])}</div></div>",
                unsafe_allow_html=True)
    if not moi:
        chemin = darija.audio_file(cle, m["ar"], essayer_gtts=False)
        if chemin:
            st.audio(chemin, alt=f"Message vocal en darija : {cle}")


def badge(d):
    if d["decision"]:
        txt, c = ("Validé", VERT_FONCE) if d["decision"] == "valide" else ("Agent envoyé", ORANGE)
    elif eligible(d):
        txt, c = "Vérifié · sans visite", VERT_FONCE
    else:
        txt, c = "À vérifier", ROUGE
    return f"<span class='badge' style='background:{c}'>{txt}</span>"


# --------------------------------------------------------------------------
# En-tete
# --------------------------------------------------------------------------
h1, h2 = st.columns([5, 1])
with h1:
    st.markdown(f"<h2 style='margin-bottom:0'>ZIYARA <span style='color:{VERT_FONCE}'>·</span> "
                "le crédit sans visite</h2><div class='muted'>Elle prouve son activité avec son téléphone. "
                "L'institution reçoit un dossier vérifié.</div>", unsafe_allow_html=True)
with h2:
    st.button("↺ Recommencer", on_click=recommencer, width="stretch")
st.write("")

gauche, droite = st.columns([1, 1.25], gap="large")

# ==========================================================================
# TELEPHONE DE KHALTI BAYA
# ==========================================================================
with gauche:
    st.markdown("<div class='muted' style='text-align:center'>📱 Le téléphone de Khalti Baya, 62 ans, "
                "brodeuse à Béja</div>", unsafe_allow_html=True)
    with st.container(key="telephone"):
        st.markdown("<div class='notch'></div><div class='appbar'><span class='logo'>wallet</span>"
                    "<span class='muted'>Khalti Baya 👵</span></div>", unsafe_allow_html=True)
        e = ss.etape
        d = ss.dossiers.get(BAYA["id"])

        if e == 0:
            message("accueil")
            st.checkbox("🤝 Mon petit-fils m'aide", key="relais_cb")
            if st.button("🎙️  Parler", width="stretch"):
                ss.aide = bool(ss.get("relais_cb"))
                ss.etape = 1
                st.rerun()

        elif e == 1:
            message("demande", moi=True)
            message("photo")
            if st.button("📸  Prendre les 3 photos", width="stretch"):
                with st.spinner("Vérification de l'atelier…"):
                    if os.path.exists(va.HASH_REGISTRY):
                        os.remove(va.HASH_REGISTRY)
                    evaluer(BAYA, photos_demo())
                ss.etape = 2
                ss.selection = BAYA["id"]
                st.rerun()
            with st.expander("📷 Ou envoyer de vraies photos"):
                vraies = st.file_uploader("Photos de l'atelier", type=["jpg", "jpeg", "png"],
                                          accept_multiple_files=True, label_visibility="collapsed")
                if st.button("Envoyer ces photos", disabled=not vraies, width="stretch"):
                    os.makedirs(DEMO_DIR, exist_ok=True)
                    paths = []
                    for f in vraies[:6]:
                        p = os.path.join(DEMO_DIR, "reel_" + os.path.basename(f.name))
                        with open(p, "wb") as out:
                            out.write(f.getbuffer())
                        paths.append(p)
                    with st.spinner("Vérification de l'atelier…"):
                        if os.path.exists(va.HASH_REGISTRY):
                            os.remove(va.HASH_REGISTRY)
                        evaluer(BAYA, paths)
                    ss.etape = 2
                    ss.selection = BAYA["id"]
                    st.rerun()

        elif e == 2 and d:
            if eligible(d):
                o = offre(d)
                st.markdown(f"<div style='text-align:center;margin:6px 0 2px 0' class='muted'>Tu peux recevoir</div>"
                            f"<div class='gros' style='text-align:center'>{o['montant']} DT</div>",
                            unsafe_allow_html=True)
                st.markdown(f"""<div style='margin:12px 0'>
                  <div class='ligne'><span>Remboursement</span><b>{o['duree']} mois</b></div>
                  <div class='ligne'><span>Chaque mois</span><b>≈ {o['mensualite']} DT</b></div>
                  <div class='ligne'><span>Ton stock assuré</span><b>{o['prime']} DT / mois</b></div>
                  <div class='ligne'><span>Frais cachés</span><b>0</b></div></div>""", unsafe_allow_html=True)
                message("resume", o)
                confirme = True
                if d["relais"]:
                    message("relais")
                    confirme = st.checkbox("C'est moi, Baya, qui confirme", key="confirme")
                if st.button("✅  نعم — J'accepte", width="stretch", disabled=not confirme):
                    d["consentement"] = datetime.now().strftime("%H:%M")
                    ss.etape = 3
                    st.rerun()
                st.caption(f"Montant et mensualité indicatifs (taux de démo {api.TAUX_ANNUEL_DEMO:.0%}) — "
                           "confirmés par l'institution.")
            else:
                message("verification")

        elif e == 3 and d:
            st.markdown("<div style='text-align:center;font-size:3rem'>✅</div>"
                        "<div style='text-align:center;font-weight:800;font-size:1.2rem'>Ta demande est envoyée</div>"
                        "<div class='muted' style='text-align:center'>L'agent te répond aujourd'hui.</div>",
                        unsafe_allow_html=True)
            if d["decision"] == "valide":
                st.success(f"💸 {offre(d)['montant']} DT sont arrivés sur ton wallet.")
                message("encouragement")
            elif d["decision"] in ("refuse", "visite"):
                message("verification")
            else:
                message("encouragement")

# ==========================================================================
# ESPACE DE L'AGENT DE CREDIT
# ==========================================================================
NOMS = {BAYA["id"]: "Khalti Baya · broderie · Béja", SUSPECT["id"]: "Compte USR-00042 · broderie · Sfax"}
DECISIONS = {"valide": ("Approuvé", VERT_FONCE), "refuse": ("Refusé par l'agent", ROUGE),
             "visite": ("Visite demandée", ORANGE)}


def sur100(score):
    return round((score - tm.SCORE_MIN) / (tm.SCORE_MAX - tm.SCORE_MIN) * 100)


def note_comite(uid, d):
    a, ap, o = d["audit"], d["apres"], offre(d)
    lignes_inv = "".join(f"<tr><td>{html.escape(str(i.get('article')))}</td><td>{i.get('quantite_estimee')}</td>"
                         f"<td>{i.get('etat')}</td><td>{i.get('valeur_totale_tnd')}</td>"
                         f"<td>{float(i.get('confiance') or 0):.0%}</td></tr>" for i in a["inventaire"])
    li = lambda xs: "".join(f"<li>{html.escape(x)}</li>" for x in xs) or "<li>Aucune</li>"  # noqa: E731
    f_lo, f_hi = a["fourchette_stock_tnd"]
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Note de comité {a['audit_id']}</title>
<style>body{{font-family:Arial,sans-serif;max-width:800px;margin:28px auto;color:#2B2B24}}h1{{color:#4A6B3A}}
h2{{color:#4A6B3A;border-bottom:2px solid #E6DDC6;font-size:1.1rem}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #D1D5DB;padding:5px 7px;text-align:left}}th{{background:#EEF3E6}}
.box{{background:#EEF3E6;border-radius:10px;padding:10px 14px}}</style></head><body>
<h1>Note de comité de crédit</h1>
<p><b>{html.escape(NOMS[uid])}</b> · dossier {a['audit_id']} · {datetime.now():%d/%m/%Y %H:%M}</p>
<div class="box"><b>Montant demandé :</b> {int(d['row']['montant_credit_demande'])} DT · <b>montant recommandé :</b>
{o['montant'] if eligible(d) else '— (vérification sur place)'} DT · {o['duree']} mois · ≈ {o['mensualite']} DT/mois
(taux indicatif)<br><b>Score :</b> {sur100(ap['score_sanad'])}/100 · <b>Recommandation de l'IA :</b>
{'validable à distance' if eligible(d) else 'visite nécessaire'} · <b>Décision :</b> comité / agent</div>
<h2>Profil</h2><p>Activité : broderie · {d['row']['nb_encaissements_mois']} encaissements par mois sur le wallet ·
wallet ouvert depuis {d['row']['anciennete_wallet_mois']} mois · relais : {html.escape(d['relais'] or 'aucun')}</p>
<h2>Fiche de visite (photos)</h2><table><tr><th>Équipement / stock</th><th>Qté</th><th>État</th><th>Valeur (DT)</th>
<th>Confiance</th></tr>{lignes_inv}</table>
<p>Valeur estimée : <b>{f_lo:.0f} – {f_hi:.0f} DT</b> (confiance {a['confiance_vision']:.0%}) · déclaré :
{a['valeur_stock_declaree_tnd']:.0f} DT</p>
<h2>Score expliqué</h2><b>Points forts</b><ul>{li([i['libelle'] for i in ap['explications']['forces']])}</ul>
<b>Points de vigilance</b><ul>{li([i['libelle'] for i in ap['explications']['freins']])}</ul>
<h2>Contrôles anti-fraude</h2><ul>{li(a['anti_fraude']['alertes'])}</ul>
<h2>Assurance du stock proposée</h2><p>{'Valeur assurée ' + format(a['micro_assurance']['valeur_assuree_tnd'], '.0f') + ' DT · ' + format(a['micro_assurance']['prime_mensuelle_tnd'], '.2f') + ' DT/mois, ajoutés au remboursement (tarif indicatif)' if a['micro_assurance']['eligible'] else 'Suspendue jusqu’à vérification'}</p>
<p style="color:#6B7280;font-size:.85rem">Prototype · données synthétiques · l'IA prépare, l'humain décide.</p></body></html>"""


with droite:
    st.markdown("<div class='muted' style='text-align:center'>💻 L'espace de l'agent de crédit "
                "(institution de microfinance)</div>", unsafe_allow_html=True)
    with st.container(key="agent"):
        t1, t2 = st.columns([3, 2])
        t1.markdown("#### 📥 Dossiers reçus")
        if t2.button("＋ Recevoir un dossier suspect (démo)", width="stretch"):
            with st.spinner("Réception…"):
                if BAYA["id"] not in ss.dossiers:      # les photos de Baya existent deja dans le systeme
                    evaluer(BAYA, photos_demo(), enregistrer=False)
                evaluer(SUSPECT, photos_demo())
            ss.selection = SUSPECT["id"]
            st.rerun()

        if not ss.dossiers:
            st.markdown("<div class='carte muted' style='text-align:center;padding:40px'>Aucun dossier pour "
                        "l'instant.<br>Faites la demande sur le téléphone de Khalti Baya ←</div>",
                        unsafe_allow_html=True)
        else:
            # File triee par l'IA
            for titre, groupe in [("✅ Validables à distance", [u for u, x in ss.dossiers.items() if eligible(x)]),
                                  ("🔎 Visite nécessaire", [u for u, x in ss.dossiers.items() if not eligible(x)])]:
                if not groupe:
                    continue
                st.markdown(f"<div class='muted' style='margin:6px 0 4px 0'><b>{titre}</b></div>",
                            unsafe_allow_html=True)
                for uid in groupe:
                    dd = ss.dossiers[uid]
                    statut = (f"<span class='badge' style='background:{DECISIONS[dd['decision']][1]}'>"
                              f"{DECISIONS[dd['decision']][0]}</span>") if dd["decision"] else ""
                    c1, c2 = st.columns([4, 1])
                    c1.markdown(f"<div class='carte' style='margin:0'><b>{NOMS[uid]}</b> — "
                                f"{int(dd['row']['montant_credit_demande'])} DT · score "
                                f"{sur100(dd['apres']['score_sanad'])}/100 · reçu à {dd['recu']} &nbsp; {statut}"
                                f"</div>", unsafe_allow_html=True)
                    if c2.button("Ouvrir", key=f"ouvrir_{uid}", width="stretch"):
                        ss.selection = uid
                        st.rerun()

            uid = ss.selection if ss.selection in ss.dossiers else list(ss.dossiers)[0]
            d = ss.dossiers[uid]
            a, avant, apres = d["audit"], d["avant"], d["apres"]
            st.markdown("---")
            st.markdown(f"#### 📂 {NOMS[uid]}")

            s1, s2 = st.columns([1, 2])
            with s1:
                st.markdown(f"<div class='muted'>Score de confiance</div><div class='score'>"
                            f"{sur100(apres['score_sanad'])}<span style='font-size:1.4rem;color:#6B7280'>/100</span>"
                            f"</div><div class='muted'>montant max : <b>{apres['plafond_tnd']} DT</b></div>",
                            unsafe_allow_html=True)
            with s2:
                if eligible(d):
                    st.success(f"**Validable à distance — pas besoin de visite.**  \nGrâce aux photos, le score "
                               f"passe de {sur100(avant['score_sanad'])} à {sur100(apres['score_sanad'])}/100 "
                               f"(plafond {avant['plafond_tnd']} → {apres['plafond_tnd']} DT).")
                else:
                    st.warning("**Visite nécessaire.**  \nL'IA ne refuse jamais : c'est l'agent qui décide.")

            p1, p2 = st.columns(2)
            with p1:
                st.markdown("**👍 Points forts**")
                for i in apres["explications"]["forces"]:
                    st.markdown(f"<div class='check'>✅ {i['libelle']}</div>", unsafe_allow_html=True)
            with p2:
                st.markdown("**👀 Points de vigilance**")
                for i in apres["explications"]["freins"]:
                    st.markdown(f"<div class='check'>➖ {i['libelle']}</div>", unsafe_allow_html=True)

            st.markdown("**📸 Fiche de visite — l'IA a regardé les photos à la place de l'agent**")
            cols = st.columns(3)
            for c, pth in zip(cols, d["paths"]):
                c.image(pth, width="stretch", alt=f"Photo de l'atelier : {os.path.basename(pth)}")
            inv = pd.DataFrame(a["inventaire"])
            if not inv.empty:
                inv = inv.rename(columns={"article": "Ce que l'IA voit", "quantite_estimee": "Qté", "etat": "État",
                                          "valeur_totale_tnd": "Valeur (DT)", "confiance": "Confiance"})
                inv["Confiance"] = (inv["Confiance"].astype(float) * 100).round().astype(int).astype(str) + " %"
                st.dataframe(inv[["Ce que l'IA voit", "Qté", "État", "Valeur (DT)", "Confiance"]], hide_index=True,
                             width="stretch", alt="Inventaire vu par l'IA sur les photos")
            f_lo, f_hi = a["fourchette_stock_tnd"]
            st.markdown(f"<div class='carte'>Valeur estimée du stock : <b>{f_lo:.0f} – {f_hi:.0f} DT</b> · "
                        f"confiance de l'IA <b>{a['confiance_vision']:.0%}</b> · déclaré : "
                        f"{a['valeur_stock_declaree_tnd']:.0f} DT</div>", unsafe_allow_html=True)

            photos = a["anti_fraude"]["photos"]
            controles = [
                ("Photos originales, jamais utilisées dans un autre dossier", not any(p["doublon_de"] for p in photos)),
                ("Prises récemment, à son adresse (quand la date et la position existent)",
                 all((p["distance_adresse_m"] or 0) <= va.SEUIL_DISTANCE_GPS_M for p in photos)
                 and all(p["fraicheur_ok"] is not False for p in photos)),
                ("Stock déclaré cohérent avec le stock vu", (a["ecart_stock_pct"] or 0) <= va.SEUIL_ECART_STOCK_PCT),
                ("L'activité correspond à ce qu'elle déclare", (a["coherence_activite"] or {}).get("score", 0) >= 0.6),
            ]
            st.markdown("**🛡️ Contrôles anti-fraude**" + "".join(
                f"<div class='check'>{'✅' if ok else '⚠️'} {txt}</div>" for txt, ok in controles),
                unsafe_allow_html=True)
            if not eligible(d):
                for x in a["anti_fraude"]["alertes"][:3]:
                    st.warning(x)

            ma = a["micro_assurance"]
            if ma["eligible"]:
                st.markdown(f"<div class='carte'>🛡️ <b>Assurance du stock</b> (mêmes photos) : "
                            f"{ma['valeur_assuree_tnd']:.0f} DT couverts · <b>{ma['prime_mensuelle_tnd']:.2f} DT/mois</b>"
                            f" ajoutés au remboursement · tarif indicatif</div>", unsafe_allow_html=True)
            if d["relais"]:
                st.caption(f"🤝 Aidée par un proche ({d['relais']}) — consentement donné par Baya elle-même"
                           + (f" à {d['consentement']}" if d["consentement"] else " : en attente"))

            st.markdown("**Votre décision**")
            b1, b2, b3 = st.columns(3)
            choix = None
            if b1.button("✅ Approuver", key=f"valider_{uid}", width="stretch", disabled=bool(d["decision"])):
                choix = "valide"
            if b2.button("❌ Refuser", key=f"refuser_{uid}", width="stretch", disabled=bool(d["decision"])):
                choix = "refuse"
            if b3.button("🚗 Demander une visite", key=f"agent_{uid}", width="stretch", disabled=bool(d["decision"])):
                choix = "visite"
            if choix:
                d["decision"] = choix
                d["decision_heure"] = datetime.now().strftime("%H:%M:%S")
                os.makedirs(va.AUDIT_DIR, exist_ok=True)
                with open(DECISIONS_LOG, "a", encoding="utf-8") as f:
                    f.write(json.dumps({"heure": datetime.now().isoformat(timespec="seconds"), "dossier": uid,
                                        "audit_id": a["audit_id"], "decision": choix, "par": "agent (démo)",
                                        "recommandation_ia": a["aide_decision"]["recommandation"]},
                                       ensure_ascii=False) + "\n")
                st.rerun()
            if d["decision"]:
                st.success(f"Décision enregistrée : **{DECISIONS[d['decision']][0]}** à {d['decision_heure']}.")
            st.download_button("📄 Note de comité (à imprimer en PDF)", note_comite(uid, d),
                               file_name=f"note_comite_{a['audit_id']}.html", mime="text/html",
                               width="stretch", key=f"note_{uid}")

            with st.expander("🧾 Journal d'audit"):
                st.markdown(
                    f"- **Dossier :** {a['audit_id']} · reçu à {d['recu']}\n"
                    f"- **Empreintes des photos (SHA-256) :** "
                    + ", ".join(f"`{p['sha256'][:12]}…`" for p in photos) + "\n"
                    f"- **Modèle :** LightGBM · AUC test {bundle['auc_test']} · prompt vision "
                    f"{a['piste_audit']['version_prompt']} ({a['piste_audit']['mode_vision']})\n"
                    f"- **Recommandation de l'IA :** {a['aide_decision']['recommandation'].replace('_', ' ')}\n"
                    f"- **Consentement :** {d['consentement'] or 'en attente'} · **relais :** {d['relais'] or 'aucun'}\n"
                    f"- **Décision :** {DECISIONS[d['decision']][0] + ' à ' + d['decision_heure'] + ' par agent (démo)' if d['decision'] else 'en attente'}")

st.caption("Prototype FinAll 2026 · données synthétiques · l'IA recommande, l'humain décide.")
