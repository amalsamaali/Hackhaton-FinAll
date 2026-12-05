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


def nom():
    return {"gemini": "Gemini", "claude": "Claude"}.get(fournisseur(), "démo")


def _nettoie(texte):
    return re.sub(r"^```(?:json)?\s*|\s*```$", "", (texte or "").strip())


# Modele de la conversation (rapide) ; par defaut le meme que la vision
GEMINI_MODEL_AGENT = os.environ.get("GEMINI_MODEL_AGENT", GEMINI_MODEL)
_CLIENT = None
_SANS_REFLEXION = {}


def _client():
    global _CLIENT
    if _CLIENT is None:                       # une seule connexion reutilisee -> plus rapide
        from google import genai
        from google.genai import types
        # Delai maximum par appel (ms) et AUCUNE nouvelle tentative automatique :
        # si Gemini est lent, on repond tout de suite avec la base validee.
        delai = int(float(os.environ.get("IA_DELAI_S", "10")) * 1000)
        _CLIENT = genai.Client(api_key=os.environ["GEMINI_API_KEY"].strip(),
                               http_options=types.HttpOptions(timeout=delai,
                                                              retry_options=types.HttpRetryOptions(attempts=1)))
    return _CLIENT


def _gemini(systeme, contenus, max_tokens, modele=None, reflexion="minimal", delai_s=None):
    """reflexion : 'minimal' pour discuter (reponse rapide), 'low' pour analyser les photos."""
    from google.genai import types
    base = dict(system_instruction=systeme, max_output_tokens=max_tokens,
                response_mime_type="application/json", temperature=0.6)
    if delai_s:
        base["http_options"] = types.HttpOptions(timeout=int(delai_s * 1000),
                                                 retry_options=types.HttpRetryOptions(attempts=1))
    modele = modele or GEMINI_MODEL
    if _SANS_REFLEXION.get(modele):
        resp = _client().models.generate_content(model=modele, contents=contenus,
                                                 config=types.GenerateContentConfig(**base))
        return _nettoie(resp.text)
    try:
        cfg = types.GenerateContentConfig(**base, thinking_config=types.ThinkingConfig(thinking_level=reflexion))
        resp = _client().models.generate_content(model=modele, contents=contenus, config=cfg)
    except Exception as e:  # noqa: BLE001  modele qui refuse ce reglage -> on le retient, appel normal
        if "thinking" not in str(e).lower():
            raise
        _SANS_REFLEXION[modele] = True
        resp = _client().models.generate_content(model=modele, contents=contenus,
                                                 config=types.GenerateContentConfig(**base))
    return _nettoie(resp.text)


def discuter(systeme, messages, max_tokens=700, modele_claude=None):
    """messages = [{"role": "user"|"assistant", "content": str}] -> texte (JSON attendu)."""
    f = fournisseur()
    if f == "gemini":
        from google.genai import types
        contenus = [types.Content(role="model" if m["role"] == "assistant" else "user",
                                  parts=[types.Part(text=m["content"])]) for m in messages]
        return _gemini(systeme, contenus, max(max_tokens, 1024), modele=GEMINI_MODEL_AGENT, reflexion="minimal")
    if f == "claude":
        import anthropic
        resp = anthropic.Anthropic().messages.create(model=modele_claude, max_tokens=max_tokens,
                                                     system=systeme, messages=messages)
        return _nettoie("".join(b.text for b in resp.content if b.type == "text"))
    raise RuntimeError("Aucune cle API")


def voir(systeme, images, consigne, max_tokens=2500, modele_claude=None):
    """images = [(nom, image PIL)] -> texte (JSON attendu)."""
    f = fournisseur()
    def jpeg(img):
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=85)
        return buf.getvalue()
    if f == "gemini":
        from google.genai import types
        parts = []
        for nom_photo, img in images:
            parts.append(types.Part(text=f"Photo : {nom_photo}"))
            parts.append(types.Part.from_bytes(data=jpeg(img), mime_type="image/jpeg"))
        parts.append(types.Part(text=consigne))
        return _gemini(systeme, [types.Content(role="user", parts=parts)], max(max_tokens, 4096), reflexion="low",
                       delai_s=float(os.environ.get("VISION_DELAI_S", "60")))
    if f == "claude":
        import anthropic, base64
        content = []
        for nom_photo, img in images:
            content.append({"type": "text", "text": f"Photo : {nom_photo}"})
            content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                            "data": base64.standard_b64encode(jpeg(img)).decode("ascii")}})
        content.append({"type": "text", "text": consigne})
        resp = anthropic.Anthropic().messages.create(model=modele_claude, max_tokens=max_tokens,
                                                     system=systeme, messages=[{"role": "user", "content": content}])
        return "".join(b.text for b in resp.content if b.type == "text")
    raise RuntimeError("Aucune cle API")
