"""
ZIYARA - Espace agent (PC), relie en direct a l'application mobile Stouchi
==========================================================================
Le telephone de Khalti Baya envoie sa demande -> le dossier apparait ici
automatiquement (rafraichissement toutes les 3 secondes).

Lancement : voir lancer_demo.sh (ou : streamlit run agent.py)
"""

import html
import io
import json
import os
import time
from datetime import datetime, time as heure_t

import bcrypt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as stc

import marques as mq
import parcours as pc
import partenaires as pt
import securite as sec
import store
import train_model as tm
import vision_audit as va

_MARQUE = mq.actif()
st.set_page_config(page_title=f"{_MARQUE['noms']['service']} · Espace agent", page_icon="🟢", layout="wide")
VERT, VERT_FONCE, ANTHRACITE, ORANGE, ROUGE = "#7FA05A", "#4A6B3A", "#2B2B24", "#C98A2B", "#9A5B13"
DECISIONS = {"valide": ("Approuvé", VERT_FONCE), "refuse": ("Refusé par l'agent", ROUGE),
             "visite": ("Visite demandée", ORANGE)}
STATUTS = {"chez_agent": "📥 À traiter", "verification": "🔎 À vérifier", "credit": "✅ Crédit versé"}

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

# --------------------------------------------------------------------------
# Connexion obligatoire de l'agent (rien de l'espace agent n'apparait avant)
#   - mot de passe : UNIQUEMENT son hash bcrypt, lu dans .env (AGENT_MOT_DE_PASSE_HASH)
#   - 5 essais rates -> blocage 5 min ; bouton « Se deconnecter » ; 30 min d'inactivite -> deconnexion
# --------------------------------------------------------------------------
DUREE_SESSION_S = 30 * 60
MAX_ESSAIS = 5
BLOCAGE_S = 5 * 60
_HASH_AGENT = os.environ.get("AGENT_MOT_DE_PASSE_HASH", "").strip()


def _deconnecter():
    for cle in ("auth_ok", "agent_connecte", "derniere_activite"):
        st.session_state.pop(cle, None)


def _connexion_agent():
    """Portail de connexion : bloque toute la suite tant que l'agent n'est pas identifie."""
    ss = st.session_state
    ss.setdefault("echecs", 0)
    reste = ss.get("blocage_jusqua", 0) - time.time()
    if reste > 0:
        st.error(f"🔒 Trop d'essais ratés. Nouvel essai possible dans {int(reste) // 60 + 1} minute(s).")
        st.stop()
    if ss.get("auth_ok") and time.time() - ss.get("derniere_activite", 0) > DUREE_SESSION_S:
        _deconnecter()
        ss["fin_session"] = True
    if not ss.get("auth_ok"):
        if ss.pop("fin_session", False):
            st.info("Session fermée après 30 minutes d'inactivité. Reconnecte-toi.")
        st.markdown("## 🔐 Espace agent — connexion")
        st.caption("Accès réservé aux conseillers habilités.")
        if not _HASH_AGENT:
            st.error("Espace agent non configuré : ajoute `AGENT_MOT_DE_PASSE_HASH` dans le fichier `.env` "
                     "(voir `.env.exemple`). Rien ne s'affiche sans connexion.")
            st.stop()
        with st.form("connexion_agent", clear_on_submit=False):
            identifiant = st.text_input("Identifiant")
            motdepasse = st.text_input("Mot de passe", type="password")
            valider = st.form_submit_button("Se connecter")
        if valider:
            bon = False
            try:
                bon = bool(identifiant.strip()) and bcrypt.checkpw(motdepasse.encode("utf-8"), _HASH_AGENT.encode("ascii"))
            except (ValueError, TypeError):
                bon = False
            if bon:
                ss["auth_ok"] = True
                ss["agent_connecte"] = identifiant.strip()
                ss["echecs"] = 0
                ss["derniere_activite"] = time.time()
                st.rerun()
            else:
                ss["echecs"] = ss.get("echecs", 0) + 1
                if ss["echecs"] >= MAX_ESSAIS:
                    ss["blocage_jusqua"] = time.time() + BLOCAGE_S
                    ss["echecs"] = 0
                    st.error("🔒 Trop d'essais ratés. Espace agent bloqué 5 minutes.")
                else:
                    st.error(f"Identifiant ou mot de passe incorrect ({ss['echecs']}/{MAX_ESSAIS}).")
        st.stop()
    ss["derniere_activite"] = time.time()      # activite reelle (les fragments auto ne passent pas ici)


_connexion_agent()

if not os.path.exists(tm.MODEL_PATH):
    st.error("Lancez d'abord : `python generate_data.py` puis `python train_model.py`")
    st.stop()

ss = st.session_state
ss.setdefault("selection", None)


def note_comite(d):
    a, ap, o = d["audit"], d["apres"], d["offre"]
    sd = pc.score_dossier(a)
    sanad100 = pc.sur100(ap["score_sanad"])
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
<b>Score SANAD (wallet) :</b> {sanad100}/100 · <b>Score du dossier (photos) :</b> {sd['score']}/100 ·
<b>Recommandation :</b> {pc.recommandation_dossier(sanad100, sd['score'])}<br>
<b>Consentement :</b> {d['consentement'] or 'en attente'} · <b>Décision :</b> agent</div>
<h2>Fiche de visite (photos)</h2><table><tr><th>Équipement / stock</th><th>Qté</th><th>État</th><th>Valeur (DT)</th><th>Confiance</th></tr>{lignes}</table>
<p>Valeur estimée : <b>{lo:.0f} – {hi:.0f} DT</b> (confiance {a['confiance_vision']:.0%}) · déclaré : {a['valeur_stock_declaree_tnd']:.0f} DT</p>
<h2>Score expliqué</h2><b>Points forts</b><ul>{li([i['libelle'] for i in ap['explications']['forces']])}</ul>
<b>Points de vigilance</b><ul>{li([i['libelle'] for i in ap['explications']['freins']])}</ul>
<h2>Contrôles anti-fraude</h2><ul>{li(a['anti_fraude']['alertes'])}</ul>
<p style="color:#6B7280;font-size:.85rem">Prototype · données synthétiques · l'IA prépare, l'humain décide.</p></body></html>"""


# --------------------------------------------------------------------------
# En-tete
# --------------------------------------------------------------------------
h1, h2, h3, h4 = st.columns([4, 1.3, 1, 1])
_n = _MARQUE["noms"]
h1.markdown(f"<h2 style='margin-bottom:0'>{html.escape(_n['service'])} "
            f"<span style='color:{VERT_FONCE}'>·</span> Espace agent</h2>"
            f"<div class='muted'>{html.escape(_n['institution'])} · les dossiers arrivent en direct "
            f"depuis l'application {html.escape(_n['app_hote'])} · connecté : "
            f"<b>{html.escape(str(ss.get('agent_connecte', '')))}</b></div>", unsafe_allow_html=True)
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
h4.button("🚪 Se déconnecter", width="stretch", on_click=_deconnecter)

_journal_ok, _journal_msg = sec.verifier_journal()
st.markdown(
    f"<div class='carte'>{'🔒 <b>Journal intègre</b> — chaîne de hash vérifiée' if _journal_ok else
    '⚠️ <b>Journal modifié</b> — ' + html.escape(_journal_msg)}</div>", unsafe_allow_html=True)


def _vider_dossiers():
    """Masque les dossiers de test : on efface la file (le compte de la cliente est conserve)."""
    store.maj(lambda data: data.__setitem__("dossiers", {}))
    if os.path.exists(va.HASH_REGISTRY):
        os.remove(va.HASH_REGISTRY)
    ss.selection = None


def _fraude_bloquee(d):
    """Vrai si l'audit a detecte une fraude (photo reutilisee, capture d'ecran, image IA, hors sujet...)."""
    a = d.get("audit") or {}
    if a.get("photos_hors_sujet"):
        return True
    photos = (a.get("anti_fraude") or {}).get("photos") or []
    if any(p.get("doublon_de") or p.get("capture_ecran_probable") for p in photos):
        return True
    det = a.get("detection_ia_generee")
    if det and det.get("suspectes"):
        return True
    return (a.get("anti_fraude", {}).get("score_risque_fraude") or 0) >= 0.5


def _delai_moyen(dossiers):
    """Delai moyen (minutes) entre la reception d'un dossier et la decision de l'agent."""
    ecarts = []
    for d in dossiers.values():
        r, dec = d.get("recu_iso"), d.get("decision_iso")
        if not (r and dec):
            continue
        try:
            ecarts.append((datetime.fromisoformat(dec) - datetime.fromisoformat(r)).total_seconds() / 60)
        except ValueError:
            pass
    return round(sum(ecarts) / len(ecarts)) if ecarts else None


def _timeline(d):
    """Historique d'un dossier (reception -> decision de l'agent -> acceptation cliente)."""
    t = [f"Dossier reçu à {d['recu']}"]
    if d.get("decision"):
        ligne = f"Décision : {DECISIONS[d['decision']][0]} à {d['decision_heure']}"
        if d.get("motif"):
            ligne += f" — motif : {d['motif']}"
        if d.get("date_visite"):
            ligne += f" — visite le {d['date_visite']}"
        t.append(ligne)
    if d.get("consentement"):
        t.append(f"Offre acceptée et signée par la cliente à {d['consentement']}")
    return t


def _journal_csv(dossiers):
    """Journal d'audit complet, pret a exporter en CSV."""
    rows = []
    for d in dossiers.values():
        a = d.get("audit") or {}
        sd = pc.score_dossier(a)
        sanad100 = pc.sur100(d["apres"]["score_sanad"])
        rows.append({
            "audit_id": d["audit_id"], "nom": d["nom"], "recu": d["recu"],
            "montant_demande": int(d["row"]["montant_credit_demande"]),
            "score_sanad": sanad100, "score_dossier": sd["score"],
            "recommandation": pc.recommandation_dossier(sanad100, sd["score"]),
            "statut": d["statut"], "decision_heure": d.get("decision_heure") or "",
            "decision": DECISIONS[d["decision"]][0] if d.get("decision") else "",
            "motif": d.get("motif", ""), "date_visite": d.get("date_visite", ""),
        })
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------
# Onglet « Configuration institution » : contrat de champs + bac a sable
# --------------------------------------------------------------------------
NOUVELLE = "＋ Nouvelle institution"


def _df_contrat(partenaire):
    """Tableau du contrat de champs : une ligne par champ ZIYARA."""
    dispo = partenaire.get("champs_disponibles") or {}
    cat = pt.catalogue()
    lignes = [{"Groupe": i["libelle_groupe"], "Champ": i["libelle_fr"],
               "Obligatoire": "oui" if i.get("obligatoire") else "",
               "Nous l'avons": cle in dispo,
               "Nom de la colonne chez nous": dispo.get(cle, "")}
              for cle, i in cat.items()]
    return pd.DataFrame(lignes, index=list(cat.keys()))


def _depuis_editeur(edite):
    champs = {}
    for cle, row in edite.iterrows():
        if bool(row.get("Nous l'avons")):
            champs[cle] = str(row.get("Nom de la colonne chez nous") or "").strip()
    return champs


def _charger_institution():
    """Change l'institution courante et reinitialise les champs de saisie."""
    choix = st.session_state.get("inst_choix")
    for k in ("p_nom", "p_couleur", "p_logo", "p_score_min", "p_montant_max", "p_editor"):
        st.session_state.pop(k, None)
    if choix and choix != NOUVELLE:
        st.session_state.inst_courant = pt.charger(choix.rsplit("(", 1)[-1].rstrip(")"))
    else:
        st.session_state.inst_courant = None


def configuration_institution():
    st.markdown("#### ⚙️ Configuration institution")
    st.caption("ZIYARA publie un contrat de champs. Vous cochez ce que vous possédez et donnez le nom de VOS "
               "colonnes. Aucune donnée brute ne sort de chez vous : ZIYARA ne calcule que des indicateurs.")

    existants = pt.lister()
    options = [NOUVELLE] + [f"{p['nom']} ({p['id']})" for p in existants]
    st.selectbox("Institution", options, key="inst_choix", on_change=_charger_institution)
    if "inst_courant" not in st.session_state:
        st.session_state.inst_courant = None

    # ---- a. Choisir ou creer ----
    if st.session_state.inst_courant is None:
        st.divider()
        st.markdown("**Créer une institution**")
        c = st.columns(4)
        nom = c[0].text_input("Nom", "Institution Démo", key="nv_nom")
        type_ = c[1].selectbox("Type", list(pt.presets()["types"].keys()), key="nv_type")
        preset = pt.presets()["types"][type_]
        couleur = c[2].color_picker("Couleur", preset["couleur_principale"], key="nv_couleur")
        logo = c[3].text_input("Logo (emoji ou URL)", preset["logo"], key="nv_logo")
        st.caption(f"Produit : **{preset['produit']}** · {preset['description']} · visite virtuelle "
                   f"{'obligatoire' if preset['visite_virtuelle_obligatoire'] else 'optionnelle'}.")
        if st.button(f"Créer avec le préréglage « {type_} »", key="nv_creer"):
            p = pt.nouveau(type_, nom, pt.slug(nom))
            p["couleur_principale"], p["logo"] = couleur, logo
            st.session_state.inst_courant = p
            st.rerun()
        return

    partenaire = st.session_state.inst_courant
    c = st.columns([2, 1, 1, 1])
    partenaire["nom"] = c[0].text_input("Nom de l'institution", partenaire["nom"], key="p_nom")
    partenaire["couleur_principale"] = c[1].color_picker("Couleur", partenaire["couleur_principale"],
                                                         key="p_couleur")
    partenaire["logo"] = c[2].text_input("Logo", partenaire["logo"], key="p_logo")
    c[3].markdown(f"<div class='muted'>Type</div><b>{partenaire['type']}</b>"
                  f"<div class='muted'>Produit</div><b>{partenaire.get('produit')}</b>", unsafe_allow_html=True)

    seuils = partenaire.setdefault("seuils", {})
    s1, s2 = st.columns(2)
    seuils["score_min"] = int(s1.number_input("Score minimum", 0, 850, int(seuils.get("score_min", 0)),
                                              key="p_score_min"))
    seuils["montant_max"] = int(s2.number_input("Montant maximum (DT)", 0, 100000,
                                                int(seuils.get("montant_max", 0)), key="p_montant_max"))

    # ---- b. Contrat de champs : cocher + nom de la colonne ----
    st.markdown("**Contrat de champs** — cochez ce que vous possédez et nommez vos colonnes")
    edite = st.data_editor(
        _df_contrat(partenaire), key="p_editor", hide_index=True, width="stretch", num_rows="fixed",
        column_config={
            "Groupe": st.column_config.TextColumn(disabled=True),
            "Champ": st.column_config.TextColumn(disabled=True),
            "Obligatoire": st.column_config.TextColumn(disabled=True),
            "Nous l'avons": st.column_config.CheckboxColumn(),
            "Nom de la colonne chez nous": st.column_config.TextColumn("Nom de la colonne chez nous"),
        })
    partenaire["champs_disponibles"] = _depuis_editeur(edite)

    # ---- c. Jauge de couverture + variables estimees ----
    couv = pt.couverture(partenaire)
    st.markdown(f"#### Couverture des données : {couv} %")
    st.progress(couv)
    estimees = pt.variables_estimees(partenaire)
    if estimees:
        st.caption("Variables estimées par défaut (contexte prudent) : " +
                   ", ".join(tm.LIBELLES.get(v, v) for v in estimees) + ".")
    else:
        st.caption("Toutes les variables de comportement sont alimentées par vos champs.")
    st.caption(f"ZIYARA apporte en plus {len(tm.FEATURES_ZIYARA)} variables d'audit photo via la visite virtuelle.")

    # ---- d. Bac a sable : CSV d'exemple -> mapping -> score ----
    st.divider()
    st.markdown("**🧪 Bac à sable** — importez un petit CSV (les colonnes de votre institution)")
    sb = st.radio("Fichier d'exemple", ["Format banque", "Format wallet"], horizontal=True, key="sb_choix")
    cle = "banque" if "banque" in sb else "wallet"
    exemple = pt.EXEMPLES[cle]
    df_csv = pd.read_csv(os.path.join(pt.EXEMPLES_DIR, exemple["csv"]))
    importe = st.file_uploader("… ou importez votre CSV", type=["csv"], key="sb_up")
    if importe is not None:
        try:
            df_csv = pd.read_csv(importe)
        except Exception as e:  # noqa: BLE001
            st.error(f"CSV illisible : {e}")
    st.caption("Colonnes du fichier : " + ", ".join(str(x) for x in df_csv.columns))
    p_ex = pt.partenaire_exemple(cle)
    ligne = df_csv.iloc[0].to_dict()
    mappe = pt.mapper(p_ex, ligne)
    apercu = pd.DataFrame([{"Champ ZIYARA": k, "Colonne chez vous": p_ex["champs_disponibles"][k],
                            "Valeur (1er client)": str(ligne.get(p_ex["champs_disponibles"][k], "—"))}
                           for k in p_ex["champs_disponibles"]])
    st.dataframe(apercu, hide_index=True, width="stretch")
    res = pt.scorer(p_ex, mappe)
    r1, r2 = st.columns(2)
    r1.metric("Score SANAD (1er client)", res["score_sanad"])
    r2.metric("Couverture des données", f"{res['couverture']} %")
    st.caption(f"Palier : {res['palier']} · plafond {res['plafond_tnd']} DT · "
               f"{len(res['imputees'])} variable(s) estimée(s) par défaut.")

    # ---- e. Phrase rassurante + f. Activer ----
    st.divider()
    st.info("Vos données restent chez vous : ZIYARA n'utilise que les champs cochés, transformés en indicateurs.")
    if st.button("✅ Activer pour l'app cliente", key="p_activer", type="primary"):
        pt.activer(partenaire)
        st.success(f"« {partenaire['nom']} » est maintenant l'institution active de ZIYARA.")


# --------------------------------------------------------------------------
# Section « Marque » : pack de marque (marque blanche totale) + apercu en direct
# --------------------------------------------------------------------------
def _apercu_marque(pack):
    """Faux telephone : apercu en direct de l'ecran que verra la cliente (marque blanche)."""
    n, t, a = pack["noms"], pack["theme"], pack["assistante"]
    credit = mq.vocabulaire(pack).get("credit", "credit")
    try:
        nom_client = store.lire()["comptes"].get("USR-BAYA", {}).get("nom", "Cliente Demo")
    except Exception:  # noqa: BLE001
        nom_client = "Cliente Demo"
    rtl = str(pack.get("langue_defaut", "fr")).startswith("ar")
    direction = "rtl" if rtl else "ltr"
    salutation = (a.get("salutation_ar") if rtl else a.get("salutation_fr")) or a.get("salutation_fr", "")
    stc.html(
        f"""<div style="display:flex;justify-content:center">
        <div style="width:290px;border:10px solid #1B2430;border-radius:40px;background:{t['fond']};
                    box-shadow:0 10px 30px rgba(0,0,0,.25);overflow:hidden;font-family:{t['police']}">
          <div style="background:{t['primaire']};color:#fff;padding:12px 16px;font-weight:800;font-size:.95rem;
                      display:flex;justify-content:space-between;align-items:center" dir="{direction}">
            <span>{html.escape(str(t.get('logo', '')))} {html.escape(str(n['app_hote']))}</span><span>▮▮▯</span></div>
          <div style="padding:14px;color:{t['texte']}" dir="{direction}">
            <div style="font-size:1.05rem;font-weight:800;margin-bottom:8px">👵 {html.escape(str(nom_client))}</div>
            <div style="background:#fff;border-radius:{t['rayon']};padding:12px;margin-bottom:12px">
              <div style="font-size:.72rem;opacity:.6">Solde</div>
              <div style="font-size:1.35rem;font-weight:900">312,50 DT</div></div>
            <div style="background:linear-gradient(135deg,{t['primaire']},{t['accent']});color:#fff;
                        border-radius:{t['rayon']};padding:12px;margin-bottom:12px">
              <div style="font-weight:900">{html.escape(str(t.get('emoji_service', '✦')))} {html.escape(str(n['service']))}</div>
              <div style="font-size:.82rem;opacity:.92">{html.escape(str(credit))} sans visite</div></div>
            <div style="background:#fff;border-radius:{t['rayon']};padding:12px;font-size:.82rem">
              <b>💬 {html.escape(str(n['assistante']))}</b><br>{html.escape(str(salutation)[:90])}</div>
          </div>
        </div></div>""", height=430, scrolling=False)


def section_marque():
    """Pack de marque : tout ce que la cliente voit et entend. Apercu telephone en direct."""
    st.divider()
    st.markdown("#### 🎨 Marque — ce que la cliente voit et entend")
    st.caption("Tout ce que voit ou entend la cliente (noms, couleurs, logo, textes, langue) vient de ce pack. "
               "Aucun nom n'est écrit en dur dans l'application. Aucun vrai nom de banque, wallet, assureur ou "
               "sponsor : uniquement des packs de démonstration.")
    packs = mq.lister()
    ids = [p["id"] for p in packs]
    etiq = {p["id"]: f"{p['noms']['app_hote']} — {p['noms']['institution']}" for p in packs}
    actuel = mq.id_actif()
    id_choix = st.selectbox("Pack de marque", ids, index=ids.index(actuel) if actuel in ids else 0,
                            format_func=lambda i: etiq.get(i, i), key="mq_pack")
    pack = mq.charger(id_choix)
    noms, theme, a = pack["noms"], pack["theme"], pack["assistante"]
    regles = pack.setdefault("regles", {})
    legaux = pack.setdefault("textes_legaux", {})

    st.markdown("**Noms**")
    c = st.columns(3)
    noms["service"] = c[0].text_input("Nom du service (IA)", noms["service"], key="mq_service")
    noms["assistante"] = c[1].text_input("Nom de l'assistante", noms["assistante"], key="mq_assistante")
    noms["score"] = c[2].text_input("Nom du score", noms["score"], key="mq_score")
    c = st.columns(3)
    noms["institution"] = c[0].text_input("Institution (qui achète)", noms["institution"], key="mq_inst")
    noms["app_hote"] = c[1].text_input("Application hôte (wallet)", noms["app_hote"], key="mq_hote")
    niveaux = ["co-branding", "marque_blanche"]
    pack["niveau"] = c[2].selectbox("Niveau", niveaux,
                                    index=niveaux.index(pack.get("niveau", "co-branding")), key="mq_niveau")

    st.markdown("**Charte graphique**")
    c = st.columns(4)
    theme["primaire"] = c[0].color_picker("Couleur principale", theme["primaire"], key="mq_primaire")
    theme["accent"] = c[1].color_picker("Couleur d'accent", theme["accent"], key="mq_accent")
    theme["fond"] = c[2].color_picker("Fond", theme["fond"], key="mq_fond")
    theme["texte"] = c[3].color_picker("Encre (texte)", theme["texte"], key="mq_texte")
    c = st.columns(4)
    theme["logo"] = c[0].text_input("Logo (emoji)", str(theme.get("logo", "")), key="mq_logo")
    theme["emoji_service"] = c[1].text_input("Emoji du service", str(theme.get("emoji_service", "✦")), key="mq_emoji")
    theme["rayon"] = c[2].text_input("Arrondi des formes", str(theme.get("rayon", "20px")), key="mq_rayon")
    theme["police"] = c[3].text_input("Police", str(theme.get("police", "")), key="mq_police")

    st.markdown("**Assistante**")
    c = st.columns(3)
    genres = ["f", "m"]
    a["genre"] = c[0].selectbox("Genre", genres, index=genres.index(a.get("genre", "f")), key="mq_genre")
    tons = ["chaleureux", "professionnel"]
    a["ton"] = c[1].selectbox("Ton", tons, index=tons.index(a.get("ton", "chaleureux")), key="mq_ton")
    a["voix_tts"] = c[2].text_input("Voix TTS", str(a.get("voix_tts", "ar-TN-ReemNeural")), key="mq_voix")
    a["salutation_fr"] = st.text_input("Salutation (français)", str(a.get("salutation_fr", "")), key="mq_sal_fr")
    a["salutation_ar"] = st.text_input("Salutation (darija)", str(a.get("salutation_ar", "")), key="mq_sal_ar")

    st.markdown("**Langue, vocabulaire et métiers**")
    c = st.columns(3)
    vocabs = list(mq.vocabulaires().keys())
    pack["vocabulaire"] = c[0].selectbox("Vocabulaire", vocabs,
                                         index=vocabs.index(pack.get("vocabulaire", "classique")), key="mq_vocab")
    pack["langues"] = c[1].multiselect("Langues disponibles", list(mq.LANGUES),
                                       default=pack.get("langues", list(mq.LANGUES)), key="mq_langues")
    pack["langue_defaut"] = c[2].selectbox("Langue par défaut", list(mq.LANGUES),
                                           index=list(mq.LANGUES).index(pack.get("langue_defaut", "fr")),
                                           key="mq_langue")
    pack["metiers"] = st.multiselect("Métiers autorisés", list(mq.metiers().keys()),
                                     default=pack.get("metiers", list(mq.metiers().keys())), key="mq_metiers")

    st.markdown("**Règles (seuils, montants, durées)**")
    c = st.columns(4)
    regles["score_min"] = int(c[0].number_input("Score minimum", 0, 850, int(regles.get("score_min", 0)),
                                                key="mq_smin"))
    regles["montant_max"] = int(c[1].number_input("Montant maximum (DT)", 0, 100000,
                                                  int(regles.get("montant_max", 0)), key="mq_mmax"))
    regles["montant_defaut"] = int(c[2].number_input("Montant par défaut (DT)", 0, 100000,
                                                     int(regles.get("montant_defaut", 0)), key="mq_mdef"))
    regles["duree_mois"] = int(c[3].number_input("Durée (mois)", 1, 120, int(regles.get("duree_mois", 12)),
                                                 key="mq_duree"))
    c = st.columns(2)
    regles["remboursement_pourcentage"] = c[0].checkbox("Remboursement au % des ventes",
                                                        bool(regles.get("remboursement_pourcentage")), key="mq_remb")
    regles["visite_obligatoire"] = c[1].checkbox("Visite obligatoire", bool(regles.get("visite_obligatoire")),
                                                 key="mq_visite")

    st.markdown("**Textes légaux**")
    legaux["consentement_fr"] = st.text_input("Consentement (français)", str(legaux.get("consentement_fr", "")),
                                              key="mq_cons_fr")
    legaux["consentement_ar"] = st.text_input("Consentement (darija)", str(legaux.get("consentement_ar", "")),
                                              key="mq_cons_ar")
    legaux["phrase_signature_ar"] = st.text_input("Phrase de signature (darija)",
                                                  str(legaux.get("phrase_signature_ar", "")), key="mq_sign_ar")

    c = st.columns(2)
    pack["notifications"] = c[0].multiselect("Notifications", ["app", "sms"],
                                             default=pack.get("notifications", ["app"]), key="mq_notifs")
    pack["mention_ziyara"] = c[1].checkbox("Mentionner le nom du service d'origine",
                                           bool(pack.get("mention_ziyara", True)), key="mq_mention")

    st.markdown("**📱 Aperçu en direct**")
    _apercu_marque(pack)

    b1, b2 = st.columns(2)
    if b1.button("💾 Enregistrer ce pack", key="mq_save", width="stretch"):
        mq.sauver(pack)
        st.success(f"Pack « {pack['noms']['app_hote']} » enregistré.")
    if b2.button("✅ Activer ce pack", key="mq_activer", type="primary", width="stretch"):
        mq.activer(pack)
        st.success(f"« {pack['noms']['app_hote']} » est maintenant la marque active de l'application.")
        st.rerun()


# --------------------------------------------------------------------------
# Corps rafraichi automatiquement
# --------------------------------------------------------------------------
@st.fragment(run_every="3s")
def panneau():
    data = store.lire()
    dossiers = data["dossiers"]

    # ---- Indicateurs du jour ----
    n_recu = len(dossiers)
    n_app = sum(1 for x in dossiers.values() if x.get("decision") == "valide")
    n_vis = sum(1 for x in dossiers.values() if x.get("decision") == "visite")
    n_ref = sum(1 for x in dossiers.values() if x.get("decision") == "refuse")
    n_fra = sum(1 for x in dossiers.values() if _fraude_bloquee(x))
    delai = _delai_moyen(dossiers)
    m = st.columns(6)
    m[0].metric("Dossiers reçus", n_recu)
    m[1].metric("Approuvés", n_app)
    m[2].metric("Visites", n_vis)
    m[3].metric("Refusés", n_ref)
    m[4].metric("Fraudes bloquées", n_fra)
    m[5].metric("Délai moyen", f"{delai} min" if delai is not None else "—")

    gauche, droite = st.columns([1, 1.6], gap="large")

    with gauche:
        st.markdown("#### 📥 Dossiers")
        f1, f2 = st.columns([1.6, 1])
        filtre = f1.radio("Filtre", ["À traiter", "Approuvés", "Visites", "Refusés", "Tous"],
                          horizontal=True, label_visibility="collapsed", key="filtre")
        q = f2.text_input("Rechercher", key="recherche", label_visibility="collapsed", placeholder="🔎 Nom…")

        def _match(x):
            if filtre == "À traiter":
                return not x.get("decision")
            if filtre == "Approuvés":
                return x.get("decision") == "valide"
            if filtre == "Visites":
                return x.get("decision") == "visite"
            if filtre == "Refusés":
                return x.get("decision") == "refuse"
            return True

        liste = [x for x in dossiers.values() if _match(x)]
        if q.strip():
            liste = [x for x in liste if q.strip().lower() in x["nom"].lower()]
        liste = sorted(liste, key=lambda x: x.get("recu_iso") or "", reverse=True)

        if not dossiers:
            st.markdown("<div class='carte muted' style='text-align:center;padding:36px'>En attente d'une demande…<br>"
                        "📱 Faites la demande sur le téléphone</div>", unsafe_allow_html=True)
        elif not liste:
            st.markdown("<div class='carte muted' style='text-align:center;padding:24px'>"
                        "Aucun dossier ne correspond au filtre.</div>", unsafe_allow_html=True)
        for x in liste:
            if x["decision"]:
                lab, c = DECISIONS[x["decision"]]
            else:
                lab, c = STATUTS.get(x["statut"], x["statut"]), (VERT_FONCE if x["eligible"] else ROUGE)
            sd_x = pc.score_dossier(x["audit"])["score"]
            st.markdown(f"<div class='carte'><b>{x['nom']}</b><br>{int(x['row']['montant_credit_demande'])} DT · "
                        f"SANAD {pc.sur100(x['apres']['score_sanad'])} · dossier {sd_x} · reçu à {x['recu']}<br>"
                        f"<span class='badge' style='background:{c}'>{lab}</span></div>", unsafe_allow_html=True)
            if st.button("Ouvrir", key=f"o_{x['audit_id']}", width="stretch"):
                ss.selection = x["audit_id"]
                st.rerun(scope="fragment")

        if dossiers:
            st.button("🧹 Vider les dossiers de démo", width="stretch", key="vider", on_click=_vider_dossiers)

    with droite:
        if not dossiers:
            return
        if ss.selection in dossiers:
            sel = ss.selection
        elif liste:
            sel = liste[0]["audit_id"]
        else:
            sel = sorted(dossiers.values(), key=lambda x: x.get("recu_iso") or "")[-1]["audit_id"]
        d = dossiers[sel]
        a, avant, apres = d["audit"], d["avant"], d["apres"]
        sd = pc.score_dossier(a)
        sanad100 = pc.sur100(apres["score_sanad"])
        reco = pc.recommandation_dossier(sanad100, sd["score"])
        simple = (a.get("piste_audit") or {}).get("mode_vision") == "simple"
        with st.container(key="panneau"):
            st.markdown(f"#### 📂 {d['nom']}")
            if simple:
                st.info("🔎 **Vérification simple** : regardez les 3 photos avant d'approuver. "
                        "Aucune IA de vision n'a analysé les photos.")

            # ---- 1. Deux scores distincts ----
            c1, c2 = st.columns(2)
            c1.markdown(f"<div class='muted'>Score SANAD · comportement du wallet</div>"
                        f"<div class='score'>{sanad100}<span style='font-size:1.3rem;color:#6B7280'>/100</span></div>"
                        "<div class='muted'>Mesure le comportement du wallet sur 12 mois.</div>", unsafe_allow_html=True)
            c2.markdown(f"<div class='muted'>Score du dossier · fiabilité des photos</div>"
                        f"<div class='score'>{sd['score']}<span style='font-size:1.3rem;color:#6B7280'>/100</span></div>"
                        "<div class='muted'>Part de 100 moins chaque anomalie détectée.</div>", unsafe_allow_html=True)
            if sd["details"]:
                st.markdown("".join(f"<div class='check'>➖ {t['points']} · {html.escape(t['libelle'])}</div>"
                                    for t in sd["details"]), unsafe_allow_html=True)
            else:
                st.markdown("<div class='check'>✅ Aucune anomalie photo : 100/100</div>", unsafe_allow_html=True)
            if reco == "Peut être approuvé":
                st.success(f"**Recommandation : {reco} — pas besoin de visite.**  \nGrâce aux photos : "
                           f"{pc.sur100(avant['score_sanad'])} → {sanad100}/100 "
                           f"(plafond {avant['plafond_tnd']} → {apres['plafond_tnd']} DT).")
            elif reco == "Visite nécessaire":
                st.warning(f"**Recommandation : {reco}.**  \nL'IA ne refuse jamais : c'est l'agent qui décide.")
            else:
                st.info(f"**Recommandation : {reco}.**")

            p1, p2 = st.columns(2)
            p1.markdown("**👍 Points forts**" + "".join(f"<div class='check'>✅ {i['libelle']}</div>"
                                                     for i in apres["explications"]["forces"]), unsafe_allow_html=True)
            p2.markdown("**👀 Points de vigilance**" + "".join(f"<div class='check'>➖ {i['libelle']}</div>"
                                                             for i in apres["explications"]["freins"]), unsafe_allow_html=True)

            # ---- 4. Photos avec rôle + verdict IA ----
            if simple:
                # Mode simple : l'agent regarde lui-même les 3 photos, affichées en grand (machine / tissus / produits).
                st.markdown("**📸 Les 3 photos de l'atelier — à regarder avant d'approuver**")
                for p in d["paths"]:
                    chemin = sec.chemin_fichier(p)
                    if chemin:
                        role = os.path.splitext(os.path.basename(p))[0]
                        st.markdown(f"<div class='muted'>Photo : <b>{html.escape(role)}</b></div>",
                                    unsafe_allow_html=True)
                        st.image(sec.dechiffrer_octets(chemin), width="stretch",
                                 alt=f"Photo de l'atelier ({role})")
            else:
                st.markdown("**📸 Photos envoyées par la cliente**")
                visions = {str(v.get("photo")): v for v in (a.get("photos_vision") or [])}
                cols = st.columns(max(1, min(len(d["paths"]), 4)))
                for c, p in zip(cols, d["paths"]):
                    chemin = sec.chemin_fichier(p)
                    if chemin:
                        c.image(sec.dechiffrer_octets(chemin), width="stretch",
                                alt=f"Photo de l'atelier : {os.path.basename(p)}")
                        nom = os.path.basename(p)
                        v = visions.get(nom) or visions.get(os.path.splitext(nom)[0]) or {}
                        role = os.path.splitext(nom)[0]
                        pert = v.get("pertinente")
                        verdict = "✅ pertinente" if pert else ("⚠️ hors sujet" if pert is False else "— non évaluée")
                        c.markdown(f"<div class='muted'>Rôle : <b>{html.escape(role)}</b> · {verdict}</div>"
                                   f"<div class='check'>{html.escape(str(v.get('contenu') or '—'))}</div>"
                                   f"<div class='muted'>{html.escape(str(v.get('raison') or ''))}</div>",
                                   unsafe_allow_html=True)

            # ---- Vidéo de l'atelier : regardée par le conseiller, aucune analyse automatique ----
            vid = d.get("video_preuve")
            if vid:
                fichier = sec.chemin_fichier(vid.get("fichier"))
                if fichier:
                    st.markdown("**🎥 Vidéo de l'atelier — ajoutée par la cliente**")
                    st.video(sec.dechiffrer_octets(fichier))     # dechiffre en memoire pour la lecture
                    st.caption("Regardée par le conseiller uniquement · aucune analyse automatique.")

            # ---- Carte : atelier + position des photos ----
            pts = []
            at = d.get("atelier") or {}
            if at.get("lat") is not None:
                pts.append({"lat": at["lat"], "lon": at["lon"], "couleur": "#4A6B3A"})
            for p in a["anti_fraude"]["photos"]:
                g = p.get("gps") or {}
                if g.get("lat") is not None:
                    pts.append({"lat": g["lat"], "lon": g["lon"], "couleur": "#A67C1A"})
            if pts:
                st.markdown("**🗺️ Position de l'atelier et des photos**")
                st.map(pd.DataFrame(pts), latitude="lat", longitude="lon", color="couleur", size=70)
                st.caption("🟢 Atelier déclaré · 🟡 Lieu de prise des photos (GPS du téléphone, marge d'erreur possible)")

            inv = pd.DataFrame(a["inventaire"])
            if not inv.empty:
                inv = inv.rename(columns={"article": "Ce que l'IA voit", "quantite_estimee": "Qté", "etat": "État",
                                          "valeur_totale_tnd": "Valeur (DT)", "confiance": "Confiance"})
                inv["Confiance"] = (inv["Confiance"].astype(float) * 100).round().astype(int).astype(str) + " %"
                st.dataframe(inv[["Ce que l'IA voit", "Qté", "État", "Valeur (DT)", "Confiance"]], hide_index=True,
                             width="stretch", alt="Inventaire vu par l'IA")

            cp = a.get("comptage_produits")
            if cp:
                st.markdown(f"<div class='carte'>{'✅' if cp['ok'] else '⚠️'} <b>Produits finis :</b> "
                            f"{cp['declares']} déclarés · <b>{cp['vus']}</b> vus sur les photos "
                            f"(≈ {cp['prix_unitaire_tnd']:.0f} DT pièce)</div>", unsafe_allow_html=True)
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

            # ---- Acceptation de la cliente (apres la decision de l'agent) ----
            if d.get("consentement"):
                info = f"✅ **Offre acceptée et signée par la cliente à {d['consentement']}**"
            elif d.get("decision") == "valide":
                info = "✍️ Offre chez la cliente : elle peut l'accepter sur son téléphone (l'argent arrivera à ce moment-là)."
            elif d.get("decision"):
                info = ""
            else:
                info = "✍️ En attente de votre décision."
            if info:
                st.markdown(info)
            sig = d.get("signature_vocale")
            if sig:
                st.markdown(f"**🎙️ Signature vocale** · {sig.get('heure', '')} · empreinte "
                            f"`{(sig.get('sha256') or '')[:12]}…`")
                if sig.get("transcription"):
                    st.caption("« " + sig["transcription"] + " »")
                fichier = sec.chemin_fichier(sig.get("fichier"))
                if fichier:
                    st.audio(sec.dechiffrer_octets(fichier))   # dechiffre en memoire pour l'ecoute

            # ---- Historique des décisions ----
            with st.expander("🕓 Historique des décisions", expanded=True):
                st.markdown("".join(f"<div class='check'>• {html.escape(t)}</div>" for t in _timeline(d)),
                            unsafe_allow_html=True)

            # ---- 5. Décision : motif obligatoire + date de visite ----
            st.markdown("**Votre décision**")
            motif = st.text_input("Motif (obligatoire pour Refuser / Visite)", key=f"mot_{sel}",
                                  placeholder="Ex. : photos cohérentes, cliente connue de l'agence")
            dc1, dc2 = st.columns(2)
            dv = dc1.date_input("Date de la visite", key=f"date_{sel}")
            hv = dc2.time_input("Heure de la visite", value=heure_t(10, 0), key=f"heure_{sel}")
            date_visite = f"{dv.strftime('%d/%m')} à {hv.strftime('%Hh')}"
            motif_ok = bool(motif.strip())
            b1, b2, b3 = st.columns(3)
            pas_pret = bool(d["decision"])            # l'agent décide librement : pas besoin d'attendre l'acceptation de la cliente
            choix = None
            if b1.button("✅ Approuver", key=f"v_{sel}", width="stretch", disabled=pas_pret):
                choix = "valide"
            if b2.button("❌ Refuser", key=f"r_{sel}", width="stretch",
                         disabled=bool(d["decision"]) or not motif_ok):
                choix = "refuse"
            if b3.button("🚗 Demander une visite", key=f"a_{sel}", width="stretch",
                         disabled=bool(d["decision"]) or not motif_ok):
                choix = "visite"
            if not motif_ok and not d["decision"]:
                st.caption("Le motif est obligatoire pour refuser ou demander une visite.")
            if not d["decision"]:
                st.caption("Après votre approbation, l'offre s'affiche sur le téléphone de la cliente : "
                           "elle l'accepte et signe, et l'argent est versé à ce moment-là.")
            if choix:
                pc.decider(sel, choix, motif=motif.strip() or None,
                           date_visite=date_visite if choix == "visite" else None)
                # Journal d'audit infalsifiable : chaque ligne porte hash_precedent + hash.
                sec.ajouter_decision({"heure": datetime.now().isoformat(timespec="seconds"), "dossier": sel,
                                      "decision": choix, "motif": motif.strip() or None,
                                      "date_visite": date_visite if choix == "visite" else None,
                                      "par": ss.get("agent_connecte") or "agent"})
                st.rerun(scope="fragment")
            if d["decision"]:
                extra = (" — l'offre s'affiche sur le téléphone de la cliente ; l'argent sera versé dès qu'elle l'acceptera."
                         if d["decision"] == "valide" else ".")
                if d["consentement"]:
                    extra = " — la cliente a accepté et signé : l'argent est sur son wallet."
                if d["decision"] == "visite" and d.get("date_visite"):
                    extra = f" — visite prévue le {d['date_visite']} (la cliente est notifiée)."
                st.success(f"Décision : **{DECISIONS[d['decision']][0]}** à {d['decision_heure']}" + extra)
            st.download_button("📄 Note de comité (à imprimer en PDF)", note_comite(d),
                               file_name=f"note_comite_{sel}.html", mime="text/html", width="stretch", key=f"n_{sel}")
            with st.expander("🧾 Journal d'audit"):
                st.markdown(
                    f"- **Dossier :** {sel} · reçu à {d['recu']}\n"
                    f"- **Empreintes des photos :** " + ", ".join(f"`{p['sha256'][:12]}…`" for p in a["anti_fraude"]["photos"]) + "\n"
                    f"- **Modèle :** LightGBM · prompt {a['piste_audit']['version_prompt']} ({a['piste_audit']['mode_vision']})\n"
                    f"- **Recommandation IA :** {a['aide_decision']['recommandation'].replace('_', ' ')}\n"
                    f"- **Décision :** {DECISIONS[d['decision']][0] + ' à ' + d['decision_heure'] if d['decision'] else 'en attente'}")

    # ---- 6. Journal d'audit exportable en CSV ----
    if dossiers:
        st.download_button("⬇️ Exporter le journal d'audit (CSV)", _journal_csv(dossiers).to_csv(index=False).encode("utf-8"),
                           file_name="journal_audit_ziyara.csv", mime="text/csv", width="stretch", key="csv")


onglet_config, onglet_dossiers = st.tabs(["⚙️ Configuration institution", "📥 Dossiers"])
with onglet_config:
    configuration_institution()
    section_marque()
with onglet_dossiers:
    panneau()
st.caption("Prototype FinAll 2026 · données synthétiques · l'IA recommande, l'humain décide.")
