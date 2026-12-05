"""
ZIYARA - Espace agent (PC), relie en direct a l'application mobile Stouchi
==========================================================================
Le telephone de Khalti Baya envoie sa demande -> le dossier apparait ici
automatiquement (rafraichissement toutes les 3 secondes).

Lancement : voir lancer_demo.sh (ou : streamlit run agent.py)
"""

import html
import json
import os
from datetime import datetime

import pandas as pd
import streamlit as st

import parcours as pc
import store
import train_model as tm
import vision_audit as va

st.set_page_config(page_title="ZIYARA · Espace agent", page_icon="🟢", layout="wide")
VERT, VERT_FONCE, ANTHRACITE, ORANGE, ROUGE = "#7FA05A", "#4A6B3A", "#2B2B24", "#C98A2B", "#9A5B13"
DECISIONS = {"valide": ("Approuvé", VERT_FONCE), "refuse": ("Refusé par l'agent", ROUGE),
             "visite": ("Visite demandée", ORANGE)}
STATUTS = {"attente_consentement": "⏳ Baya lit son offre", "chez_agent": "📥 À traiter",
           "verification": "🔎 À vérifier"}

st.markdown(f"""
<style>
  [data-testid="stHeader"] {{ display:none; }}
  .stApp {{ background:#FAF6EC; }}
  .block-container {{ padding-top:1.4rem; max-width:1250px; }}
  div.stButton > button, div.stDownloadButton > button {{ background:{VERT_FONCE}; color:#fff; border:none;
      border-radius:12px; font-weight:700; padding:.6rem 1rem; }}
  div.stButton > button:hover {{ background:#34502A; color:#fff; }}
  div.stButton > button:disabled {{ background:#D1D5DB; color:#6B7280; }}
  .carte {{ background:#fff; border:1px solid #E5E7EB; border-radius:14px; padding:13px 16px; margin-bottom:8px; }}
  .badge {{ display:inline-block; padding:4px 12px; border-radius:999px; font-weight:800; color:#fff; font-size:.85rem; }}
  .score {{ font-size:3.4rem; font-weight:900; color:{ANTHRACITE}; line-height:1; }}
  .muted {{ color:#6B7280; font-size:.9rem; }}
  .check {{ padding:4px 0; }}
  .st-key-panneau {{ background:#fff; border-radius:18px; padding:20px 22px; box-shadow:0 6px 24px rgba(0,0,0,.06); }}
</style>
""", unsafe_allow_html=True)

if not os.path.exists(tm.MODEL_PATH):
    st.error("Lancez d'abord : `python generate_data.py` puis `python train_model.py`")
    st.stop()

ss = st.session_state
ss.setdefault("selection", None)


def note_comite(d):
    a, ap, o = d["audit"], d["apres"], d["offre"]
    lignes = "".join(f"<tr><td>{html.escape(str(i.get('article')))}</td><td>{i.get('quantite_estimee')}</td>"
                     f"<td>{i.get('etat')}</td><td>{i.get('valeur_totale_tnd')}</td>"
                     f"<td>{float(i.get('confiance') or 0):.0%}</td></tr>" for i in a["inventaire"])
    li = lambda xs: "".join(f"<li>{html.escape(x)}</li>" for x in xs) or "<li>Aucune</li>"  # noqa: E731
    lo, hi = a["fourchette_stock_tnd"]
    return f"""<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>Note de comité {a['audit_id']}</title>
<style>body{{font-family:Arial,sans-serif;max-width:800px;margin:28px auto;color:#2B2B24}}h1{{color:#4A6B3A}}
h2{{color:#4A6B3A;border-bottom:2px solid #E6DDC6;font-size:1.1rem}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #D1D5DB;padding:5px 7px;text-align:left}}th{{background:#EEF3E6}}
.box{{background:#EEF3E6;border-radius:10px;padding:10px 14px}}</style></head><body>
<h1>Note de comité de crédit</h1><p><b>{html.escape(d['nom'])}</b> · dossier {a['audit_id']} · {datetime.now():%d/%m/%Y %H:%M}</p>
<div class="box"><b>Montant demandé :</b> {int(d['row']['montant_credit_demande'])} DT · <b>recommandé :</b>
{o['montant'] if d['eligible'] else '— (vérification sur place)'} DT · {o['duree']} mois · ≈ {o['mensualite']} DT/mois (taux indicatif)<br>
<b>Score :</b> {pc.sur100(ap['score_sanad'])}/100 · <b>IA :</b> {'validable à distance' if d['eligible'] else 'visite nécessaire'}
· <b>Consentement :</b> {d['consentement'] or 'en attente'} · <b>Décision :</b> agent</div>
<h2>Fiche de visite (photos)</h2><table><tr><th>Équipement / stock</th><th>Qté</th><th>État</th><th>Valeur (DT)</th><th>Confiance</th></tr>{lignes}</table>
<p>Valeur estimée : <b>{lo:.0f} – {hi:.0f} DT</b> (confiance {a['confiance_vision']:.0%}) · déclaré : {a['valeur_stock_declaree_tnd']:.0f} DT</p>
<h2>Score expliqué</h2><b>Points forts</b><ul>{li([i['libelle'] for i in ap['explications']['forces']])}</ul>
<b>Points de vigilance</b><ul>{li([i['libelle'] for i in ap['explications']['freins']])}</ul>
<h2>Contrôles anti-fraude</h2><ul>{li(a['anti_fraude']['alertes'])}</ul>
<p style="color:#6B7280;font-size:.85rem">Prototype · données synthétiques · l'IA prépare, l'humain décide.</p></body></html>"""


# --------------------------------------------------------------------------
# En-tete
# --------------------------------------------------------------------------
h1, h2, h3 = st.columns([4, 1.3, 1])
h1.markdown(f"<h2 style='margin-bottom:0'>ZIYARA <span style='color:{VERT_FONCE}'>·</span> Espace agent</h2>"
            "<div class='muted'>Institution de microfinance · les dossiers arrivent en direct depuis le wallet Stouchi</div>",
            unsafe_allow_html=True)
if h2.button("＋ Dossier suspect (démo)", width="stretch"):
    with st.spinner("Réception…"):
        d = pc.dossier_suspect()
    ss.selection = d["audit_id"]
    st.rerun()
def _remettre_a_zero():
    store.reinitialiser()
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    ss.selection = None


h3.button("↺ Remettre à zéro", width="stretch", on_click=_remettre_a_zero)


# --------------------------------------------------------------------------
# Corps rafraichi automatiquement
# --------------------------------------------------------------------------
@st.fragment(run_every="3s")
def panneau():
    data = store.lire()
    dossiers = data["dossiers"]
    gauche, droite = st.columns([1, 1.6], gap="large")

    with gauche:
        st.markdown("#### 📥 Dossiers reçus")
        if not dossiers:
            st.markdown("<div class='carte muted' style='text-align:center;padding:36px'>En attente d'une demande…<br>"
                        "📱 Faites la demande sur le téléphone</div>", unsafe_allow_html=True)
        groupes = [("✅ Validables à distance", [x for x in dossiers.values() if x["eligible"]]),
                   ("🔎 Visite nécessaire", [x for x in dossiers.values() if not x["eligible"]])]
        for titre, liste in groupes:
            if not liste:
                continue
            st.markdown(f"<div class='muted' style='margin:8px 0 4px'><b>{titre}</b></div>", unsafe_allow_html=True)
            for d in sorted(liste, key=lambda x: x["recu"], reverse=True):
                if d["decision"]:
                    lab, c = DECISIONS[d["decision"]]
                else:
                    lab, c = STATUTS.get(d["statut"], d["statut"]), (VERT_FONCE if d["eligible"] else ROUGE)
                st.markdown(f"<div class='carte'><b>{d['nom']}</b><br>{int(d['row']['montant_credit_demande'])} DT · "
                            f"score {pc.sur100(d['apres']['score_sanad'])}/100 · reçu à {d['recu']}<br>"
                            f"<span class='badge' style='background:{c}'>{lab}</span></div>", unsafe_allow_html=True)
                if st.button("Ouvrir", key=f"o_{d['audit_id']}", width="stretch"):
                    ss.selection = d["audit_id"]
                    st.rerun(scope="fragment")

    with droite:
        if not dossiers:
            return
        sel = ss.selection if ss.selection in dossiers else sorted(dossiers.values(), key=lambda x: x["recu"])[-1]["audit_id"]
        d = dossiers[sel]
        a, avant, apres = d["audit"], d["avant"], d["apres"]
        with st.container(key="panneau"):
            st.markdown(f"#### 📂 {d['nom']}")
            s1, s2 = st.columns([1, 2])
            s1.markdown(f"<div class='muted'>Score de confiance</div><div class='score'>{pc.sur100(apres['score_sanad'])}"
                        f"<span style='font-size:1.3rem;color:#6B7280'>/100</span></div>"
                        f"<div class='muted'>montant max : <b>{apres['plafond_tnd']} DT</b></div>", unsafe_allow_html=True)
            if d["eligible"]:
                s2.success(f"**Validable à distance — pas besoin de visite.**  \nGrâce aux photos : "
                           f"{pc.sur100(avant['score_sanad'])} → {pc.sur100(apres['score_sanad'])}/100 "
                           f"(plafond {avant['plafond_tnd']} → {apres['plafond_tnd']} DT).")
            else:
                s2.warning("**Visite nécessaire.**  \nL'IA ne refuse jamais : c'est l'agent qui décide.")

            p1, p2 = st.columns(2)
            p1.markdown("**👍 Points forts**" + "".join(f"<div class='check'>✅ {i['libelle']}</div>"
                                                     for i in apres["explications"]["forces"]), unsafe_allow_html=True)
            p2.markdown("**👀 Points de vigilance**" + "".join(f"<div class='check'>➖ {i['libelle']}</div>"
                                                             for i in apres["explications"]["freins"]), unsafe_allow_html=True)

            st.markdown("**📸 Fiche de visite — photos prises par Baya**")
            cols = st.columns(max(1, min(len(d["paths"]), 4)))
            for c, p in zip(cols, d["paths"]):
                if os.path.exists(p):
                    c.image(p, width="stretch", alt=f"Photo de l'atelier : {os.path.basename(p)}")
            inv = pd.DataFrame(a["inventaire"])
            if not inv.empty:
                inv = inv.rename(columns={"article": "Ce que l'IA voit", "quantite_estimee": "Qté", "etat": "État",
                                          "valeur_totale_tnd": "Valeur (DT)", "confiance": "Confiance"})
                inv["Confiance"] = (inv["Confiance"].astype(float) * 100).round().astype(int).astype(str) + " %"
                st.dataframe(inv[["Ce que l'IA voit", "Qté", "État", "Valeur (DT)", "Confiance"]], hide_index=True,
                             width="stretch", alt="Inventaire vu par l'IA")
            lo, hi = a["fourchette_stock_tnd"]
            st.markdown(f"<div class='carte'>Stock estimé : <b>{lo:.0f} – {hi:.0f} DT</b> · confiance "
                        f"<b>{a['confiance_vision']:.0%}</b> · déclaré : {a['valeur_stock_declaree_tnd']:.0f} DT</div>",
                        unsafe_allow_html=True)
            st.markdown("**🛡️ Contrôles anti-fraude**" + "".join(
                f"<div class='check'>{'✅' if c['ok'] else '⚠️'} {c['texte']}</div>" for c in pc.controles(d)),
                unsafe_allow_html=True)
            if not d["eligible"]:
                for x in a["anti_fraude"]["alertes"][:3]:
                    st.warning(x)
            ma = a["micro_assurance"]
            if ma["eligible"]:
                st.markdown(f"<div class='carte'>🛡️ <b>Assurance du stock</b> (mêmes photos) : {ma['valeur_assuree_tnd']:.0f} DT "
                            f"couverts · <b>{ma['prime_mensuelle_tnd']:.2f} DT/mois</b> · tarif indicatif</div>",
                            unsafe_allow_html=True)
            info = f"✍️ Consentement de Baya : **{d['consentement'] or 'en attente'}**"
            if d["relais"]:
                info += f" · 🤝 aidée par {d['relais']} (c'est elle qui a confirmé)"
            st.markdown(info)

            st.markdown("**Votre décision**")
            b1, b2, b3 = st.columns(3)
            pas_pret = bool(d["decision"]) or (d["eligible"] and not d["consentement"])
            choix = None
            if b1.button("✅ Approuver", key=f"v_{sel}", width="stretch", disabled=pas_pret):
                choix = "valide"
            if b2.button("❌ Refuser", key=f"r_{sel}", width="stretch", disabled=bool(d["decision"])):
                choix = "refuse"
            if b3.button("🚗 Demander une visite", key=f"a_{sel}", width="stretch", disabled=bool(d["decision"])):
                choix = "visite"
            if d["eligible"] and not d["consentement"] and not d["decision"]:
                st.caption("Le bouton « Approuver » s'active dès que Baya a accepté son offre sur son téléphone.")
            if choix:
                pc.decider(sel, choix)
                os.makedirs(va.AUDIT_DIR, exist_ok=True)
                with open(os.path.join(va.AUDIT_DIR, "decisions.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps({"heure": datetime.now().isoformat(timespec="seconds"), "dossier": sel,
                                        "decision": choix, "par": "agent (démo)"}, ensure_ascii=False) + "\n")
                st.rerun(scope="fragment")
            if d["decision"]:
                st.success(f"Décision : **{DECISIONS[d['decision']][0]}** à {d['decision_heure']}"
                           + (" — l'argent est parti sur le wallet de Baya." if d["decision"] == "valide" else "."))
            st.download_button("📄 Note de comité (à imprimer en PDF)", note_comite(d),
                               file_name=f"note_comite_{sel}.html", mime="text/html", width="stretch", key=f"n_{sel}")
            with st.expander("🧾 Journal d'audit"):
                st.markdown(
                    f"- **Dossier :** {sel} · reçu à {d['recu']}\n"
                    f"- **Empreintes des photos :** " + ", ".join(f"`{p['sha256'][:12]}…`" for p in a["anti_fraude"]["photos"]) + "\n"
                    f"- **Modèle :** LightGBM · prompt {a['piste_audit']['version_prompt']} ({a['piste_audit']['mode_vision']})\n"
                    f"- **Recommandation IA :** {a['aide_decision']['recommandation'].replace('_', ' ')}\n"
                    f"- **Décision :** {DECISIONS[d['decision']][0] + ' à ' + d['decision_heure'] if d['decision'] else 'en attente'}")


panneau()
st.caption("Prototype FinAll 2026 · données synthétiques · l'IA recommande, l'humain décide.")
