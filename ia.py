"""Choix automatique du fournisseur d'IA.

- GEMINI_API_KEY dans .env  -> Google Gemini (offre gratuite)
- ANTHROPIC_API_KEY dans .env -> Claude
- aucune cle -> None : l'application reste en mode demo (base validee + vision simulee)
"""
import io
import os
import re

GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")


def fournisseur():
    if os.environ.get("GEMINI_API_KEY", "").strip() and "REMPLACEZ" not in os.environ.get("GEMINI_API_KEY", ""):
        return "gemini"
    if os.environ.get("ANTHROPIC_API_KEY", "").strip() and "REMPLACEZ" not in os.environ.get("ANTHROPIC_API_KEY", ""):
        return "claude"
    return None


def _claude_dispo():
    k = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    return bool(k) and "REMPLACEZ" not in k


def nom():
    return {"gemini": "Gemini", "claude": "Claude"}.get(fournisseur(), "démo")


def _nettoie(texte):
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", (texte or "").strip())


# Modele de la conversation (rapide) ; par defaut le meme que la vision
GEMINI_MODEL_AGENT = os.environ.get("GEMINI_MODEL_AGENT", GEMINI_MODEL)
# Modeles de secours (chaque modele a son propre quota gratuit), separes par des virgules
GEMINI_SECOURS = [m.strip() for m in os.environ.get("GEMINI_SECOURS", "").split(",") if m.strip()]
_CLIENTS = {}
_SANS_REFLEXION = {}
_EPUISES = {}                     # (cle, modele) -> heure ou le quota a ete vu epuise
PAUSE_EPUISE_S = 15 * 60


def _cles():
    """GEMINI_API_KEY puis GEMINI_API_KEY_2, _3... (cles de secours de l'equipe, autres comptes Google)."""
    noms = ["GEMINI_API_KEY"] + [f"GEMINI_API_KEY_{i}" for i in range(2, 6)]
    return [os.environ[n].strip() for n in noms
            if os.environ.get(n, "").strip() and "REMPLACEZ" not in os.environ[n]]


def _client(cle):
    if cle not in _CLIENTS:                   # une connexion par cle, reutilisee -> plus rapide
        from google import genai
        from google.genai import types
        # Delai maximum par appel (ms) et AUCUNE nouvelle tentative automatique
        delai = int(float(os.environ.get("IA_DELAI_S", "10")) * 1000)
        _CLIENTS[cle] = genai.Client(api_key=cle, http_options=types.HttpOptions(
            timeout=delai, retry_options=types.HttpRetryOptions(attempts=1)))
    return _CLIENTS[cle]


def _quota_ou_absent(e):
    t = str(e)
    return any(m in t for m in ("429", "RESOURCE_EXHAUSTED", "quota", "Quota", "404", "NOT_FOUND"))


def _un_appel(cle, modele, systeme, contenus, base, reflexion):
    from google.genai import types
    if _SANS_REFLEXION.get(modele):
        resp = _client(cle).models.generate_content(model=modele, contents=contenus,
                                                    config=types.GenerateContentConfig(**base))
    else:
        try:
            cfg = types.GenerateContentConfig(**base, thinking_config=types.ThinkingConfig(thinking_level=reflexion))
            resp = _client(cle).models.generate_content(model=modele, contents=contenus, config=cfg)
        except Exception as e:  # noqa: BLE001  modele qui refuse ce reglage -> on le retient, appel normal
            if "thinking" not in str(e).lower():
                raise
            _SANS_REFLEXION[modele] = True
            resp = _client(cle).models.generate_content(model=modele, contents=contenus,
                                                        config=types.GenerateContentConfig(**base))
    texte = resp.text
    if not texte:
        raison = ""
        try:
            raison = str(resp.candidates[0].finish_reason)
        except Exception:  # noqa: BLE001
            pass
        raise RuntimeError(f"Réponse vide de Gemini ({raison or 'sans raison'})")
    return _nettoie(texte)


def _gemini(systeme, contenus, max_tokens, modele=None, reflexion="minimal", delai_s=None):
    """Essaie chaque cle puis chaque modele de secours tant que le quota est epuise (429) ou le modele absent."""
    import time
    from google.genai import types
    base = dict(system_instruction=systeme, max_output_tokens=max_tokens,
                response_mime_type="application/json", temperature=0.6)
    if delai_s:
        base["http_options"] = types.HttpOptions(timeout=int(delai_s * 1000),
                                                 retry_options=types.HttpRetryOptions(attempts=1))
    modeles = [modele or GEMINI_MODEL] + [m for m in GEMINI_SECOURS if m != (modele or GEMINI_MODEL)]
    derniere = None
    for cle in _cles():
        for m in modeles:
            if time.time() - _EPUISES.get((cle, m), 0) < PAUSE_EPUISE_S:
                continue                                  # quota vu epuise il y a peu : on passe directement
            try:
                return _un_appel(cle, m, systeme, contenus, base, reflexion)
            except Exception as e:  # noqa: BLE001
                if not _quota_ou_absent(e):
                    raise
                _EPUISES[(cle, m)] = time.time()
                derniere = e
    raise RuntimeError("Quota Gemini épuisé sur toutes les clés et tous les modèles"
                       + (f" ({str(derniere)[:80]})" if derniere else " (nouvel essai dans 15 min)"))


def discuter(systeme, messages, max_tokens=700, modele_claude=None):
    """messages = [{"role": "user"|"assistant", "content": str}] -> texte (JSON attendu)."""
    f = fournisseur()
    if f == "gemini":
        from google.genai import types
        contenus = [types.Content(role="model" if m["role"] == "assistant" else "user",
                                  parts=[types.Part(text=m["content"])]) for m in messages]
        try:
            return _gemini(systeme, contenus, max(max_tokens, 1024), modele=GEMINI_MODEL_AGENT, reflexion="minimal")
        except RuntimeError as e:
            if "Quota" not in str(e) or not _claude_dispo():
                raise
            f = "claude"                              # quota Gemini epuise -> Claude si une cle existe
    if f == "claude":
        import anthropic
        resp = anthropic.Anthropic().messages.create(model=modele_claude or "claude-haiku-5-5", max_tokens=max_tokens,
                                                     system=systeme, messages=messages)
        return _nettoie("".join(b.text for b in resp.content if b.type == "text"))
    raise RuntimeError("Aucune cle API")


def voir(systeme, images, consigne, max_tokens=2500, modele_claude=None):
    """images = [(nom, image PIL)] -> texte (JSON attendu)."""
    f = fournisseur()
    def jpeg(img):
        buf = io.BytesIO()
        img = img.convert("RGB")
        img.thumbnail((1280, 1280))
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    if f == "gemini":
        from google.genai import types
        parts = []
        for nom_photo, img in images:
            parts.append(types.Part(text=f"Photo : {nom_photo}"))
            parts.append(types.Part.from_bytes(data=jpeg(img), mime_type="image/jpeg"))
        parts.append(types.Part(text=consigne))
        try:
            return _gemini(systeme, [types.Content(role="user", parts=parts)], max(max_tokens, 8192),
                           reflexion="minimal", delai_s=float(os.environ.get("VISION_DELAI_S", "60")))
        except RuntimeError as e:
            if "Quota" not in str(e) or not _claude_dispo():
                raise
            f = "claude"                              # quota Gemini epuise -> Claude si une cle existe
    if f == "claude":
        import anthropic, base64
        content = []
        for nom_photo, img in images:
            content.append({"type": "text", "text": f"Photo : {nom_photo}"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                            "data": base64.standard_b64encode(jpeg(img)).decode("ascii")}})
        content.append({"type": "text", "text": consigne})
        resp = anthropic.Anthropic().messages.create(model=modele_claude or "claude-sonnet-5-5", max_tokens=max_tokens,
                                                     system=systeme, messages=[{"role": "user", "content": content}])
        return "".join(b.text for b in resp.content if b.type == "text")
    raise RuntimeError("Aucune cle API")
