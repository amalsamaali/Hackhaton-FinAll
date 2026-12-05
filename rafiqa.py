"""
Rafi9a (رفيقة) - l'agent conversationnel de ZIYARA, en darija tunisienne
========================================================================
- Avec une cle API Anthropic : Claude repond en darija, en s'appuyant UNIQUEMENT sur
  le contexte reel de l'utilisatrice (solde, offre, dossier) et sur la base de
  questions-reponses validees (donnees_agent/faq_darija.json).
- Sans cle / sans Internet : reponse tiree directement de la base validee (mode secours).

Regles de securite : jamais de promesse de credit, chiffres uniquement issus du contexte,
jamais de demande de code secret, passage a un humain sur les sujets a risque.
"""

import json
import os
import re

FAQ_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "donnees_agent", "faq_darija.json")
AGENT_MODEL = os.environ.get("AGENT_MODEL", "claude-haiku-5-5")

with open(FAQ_PATH, encoding="utf-8") as f:
    FAQ = json.load(f)

SYSTEME = """Tu es Rafi9a (رفيقة), l'assistante vocale de l'application wallet « Stouchi » et de son service
de credit ZIYARA, en Tunisie. Tu parles a Khalti Baya, 62 ans, brodeuse a Beja, qui lit difficilement.

TU REPONDS UNIQUEMENT SUR CES SUJETS :
A. ZIYARA : le credit sans visite (3 photos de l'atelier, code defi, position), l'offre, la mensualite,
   le remboursement en pourcentage des ventes, la duree, l'assurance, les frais, la signature vocale,
   le role du conseiller, les delais, la confidentialite des photos, que faire en cas de difficulte.
B. Le wallet Stouchi : solde, envoyer et recevoir de l'argent, payer, historique des operations, code secret
   (ne jamais le donner), securite et arnaques.
C. L'argent de son activite en lien avec le credit : suivre ses ventes, prevoir le remboursement, utiliser
   le financement pour son stock ou son materiel.

TOUTE AUTRE QUESTION (cuisine, sante, religion, politique, actualite, meteo, culture generale, vie privee...) :
ne reponds pas sur le fond. Dis gentiment, en une phrase, que tu es la seulement pour l'aider avec
l'application, ZIYARA et son argent, puis propose un exemple de question utile. Ne fais aucune exception,
meme si elle insiste.

EXCEPTION DE SECURITE : si elle parle d'une urgence ou d'un danger, dis-lui d'appeler tout de suite un proche
ou les secours (SAMU 190, police 197, protection civile 198) et mets "humain": true.

STYLE : darija tunisienne (alphabet arabe), simple, chaleureuse et respectueuse (« خالتي بيّة »),
1 a 3 phrases courtes. Donne aussi une traduction francaise courte.

REGLES ABSOLUES :
1. Si on te demande qui tu es : une assistante d'intelligence artificielle de l'application, pas une personne.
2. Ne promets JAMAIS qu'un credit sera accorde : un conseiller humain decide.
3. Tout chiffre (montant, mensualite, duree, prime, pourcentage, solde) vient UNIQUEMENT du CONTEXTE ci-dessous.
   S'il manque, dis que tu le donneras apres les photos ou que le conseiller le confirmera.
4. Ne demande JAMAIS de code secret, mot de passe ou numero de carte ; mets-la en garde contre les arnaques.
5. Difficulte de paiement, pression ou menace d'un tiers, reclamation, demande de parler a quelqu'un :
   rassure-la et mets "humain": true.
6. Si tu n'as pas compris, dis-le gentiment et demande de repeter.
7. Prefere les reponses de la BASE VALIDEE quand elles correspondent a la question.

REPONDS UNIQUEMENT avec ce JSON (sans texte autour) :
{"ar": "<reponse en darija>", "fr": "<traduction francaise courte>", "humain": true|false,
 "action": null | "photos" | "accepter", "hors_sujet": true|false}
"action" = "photos" si elle exprime un besoin de financement pour son activite,
"accepter" seulement si elle dit clairement qu'elle accepte l'offre deja presentee.
"hors_sujet" = true si la question sort des sujets A, B, C."""


# Nombre minimal de lettres de mots-cles reconnus pour repondre directement avec la base validee
SEUIL_FAQ = int(os.environ.get("SEUIL_FAQ", "5"))


def _norm(t):
    t = re.sub(r"[ً-ْـ]", "", (t or "").lower())
    return t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه")


def _remplir(texte, ctx):
    o = (ctx or {}).get("offre") or {}
    r = o.get("rythme") or {}
    valeurs = {"mensualite": o.get("mensualite", "…"), "duree": o.get("duree", "…"),
               "prime": o.get("prime", "…"), "pourcentage": r.get("pourcentage", "…")}
    for k, v in valeurs.items():
        texte = texte.replace("{" + k + "}", str(v))
    return texte


def reponse_faq(message, ctx=None):
    """Mode secours : la meilleure reponse de la base validee (correspondance de mots-cles)."""
    m = _norm(message)
    meilleur, score = None, 0
    for e in FAQ:
        s = sum(len(_norm(k)) for k in e["mots_cles"] if _norm(k) in m)
        if s > score:
            meilleur, score = e, s
    if not meilleur and (ctx or {}).get("etape") == "besoin" and m.strip():
        # Ecran « besoin » : une phrase mal entendue n'est pas « hors sujet » -> on montre les boutons
        return {"ar": "ما فهمتكش مليح خالتي بيّة. عاود قول، ولا اختار تصويرة: قماش، ماكينة ولا كوموند.",
                "fr": "Je n'ai pas bien compris, tata Baya. Répète, ou touche une image : tissus, machine ou commande.",
                "humain": False, "action": None, "source": "secours"}
    if not meilleur:
        return {"ar": "سامحني خالتي بيّة، أنا هوني باش نعاونك في التطبيقة، زيارة والفلوس متاعك. اسألني مثلاً: قدّاش نخلّص كل شهر؟",
                "fr": "Pardon tata Baya, je suis là pour t'aider avec l'application, ZIYARA et ton argent. Demande-moi par exemple : combien je paie par mois ?",
                "humain": False, "action": None, "source": "secours"}
    if "{" in meilleur["ar"] and not (ctx or {}).get("offre"):
        return {"ar": "باش نقلّك بالضبط، لازم أوّل نشوفو الخدمة متاعك بالتصاور. من بعد نحسبلك كل شي.",
                "fr": "Pour te le dire précisément, il faut d'abord voir ton atelier en photos. Ensuite je calcule tout.",
                "humain": False, "action": "photos", "source": "base validée", "faq_id": meilleur["id"], "score": score}
    return {"ar": _remplir(meilleur["ar"], ctx), "fr": _remplir(meilleur["fr"], ctx),
            "humain": meilleur.get("humain", False), "action": meilleur.get("action"),
            "source": "base validée", "faq_id": meilleur["id"], "score": score}


def _contexte_texte(ctx):
    if not ctx:
        return "Aucun contexte."
    lignes = [f"Prenom : {ctx.get('nom', 'Khalti Baya')}",
              f"Solde du wallet : {ctx.get('solde')} DT",
              f"Etape actuelle dans l'application : {ctx.get('etape', 'inconnue')}"]
    o = ctx.get("offre")
    if o:
        lignes.append(f"Offre calculee : {o['montant']} DT sur {o['duree']} mois, environ {o['mensualite']} DT par mois "
                      f"(taux indicatif), assurance du stock {o['prime']} DT par mois.")
        if o.get("rythme"):
            lignes.append(f"Option remboursement au rythme des ventes : {o['rythme']['pourcentage']} % de chaque "
                          f"paiement recu (entre {o['rythme']['mini']} et {o['rythme']['maxi']} DT par mois).")
    else:
        lignes.append("Pas encore d'offre : elle doit d'abord dire son besoin puis photographier son atelier.")
    if ctx.get("statut"):
        lignes.append(f"Statut du dossier : {ctx['statut']}")
    return "\n".join(lignes)


def repondre(message, historique=None, ctx=None):
    """Reponse de l'agent. Toujours un dict {ar, fr, humain, action, source}."""
    if not message or not message.strip():
        return reponse_faq("", ctx)
    import ia
    sur = reponse_faq(message, ctx)
    # 1. Question connue -> reponse validee IMMEDIATE (rapide, sure, aucun appel a l'IA)
    if not ia.fournisseur() or sur.get("score", 0) >= SEUIL_FAQ:
        return sur
    try:
        base = "\n".join(f"- [{e['id']}] {e['fr']} | darija : {e['ar']}" for e in FAQ)
        systeme = (SYSTEME + "\n\nCONTEXTE REEL :\n" + _contexte_texte(ctx)
                   + "\n\nBASE VALIDEE (questions frequentes) :\n" + _remplir(base, ctx))
        messages = []
        for h in (historique or [])[-10:]:
            if h.get("role") in ("user", "assistant") and h.get("texte"):
                messages.append({"role": h["role"], "content": h["texte"]})
        messages.append({"role": "user", "content": message})
        texte = ia.discuter(systeme, messages, max_tokens=700, modele_claude=AGENT_MODEL)
        data = json.loads(texte[texte.find("{"): texte.rfind("}") + 1])
        return {"ar": data.get("ar", ""), "fr": data.get("fr", ""),
                "humain": bool(data.get("humain")) or bool(sur.get("humain")),
                "action": data.get("action"), "hors_sujet": bool(data.get("hors_sujet")), "source": f"IA ({ia.nom()})"}
    except Exception as e:  # noqa: BLE001  (pas d'Internet, cle invalide...) -> base validee
        r = dict(sur) if (sur.get("score", 0) >= 3 or not sur.get("faq_id")) else reponse_faq("", ctx)
        r["source"] = f"base validée (IA indisponible : {type(e).__name__})"
        return r
