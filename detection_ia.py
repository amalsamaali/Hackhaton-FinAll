"""Detection des photos generees par IA (Sightengine, offre gratuite : 2 000 operations / mois).

Cles dans .env (jamais dans le code, jamais partagees) :
  SIGHTENGINE_API_USER=...
  SIGHTENGINE_API_SECRET=...
Sans cles, ou si le service ne repond pas : None (le parcours continue, rien n'est invente).
Le resultat est une PROBABILITE, pas une preuve : au-dessus du seuil, le dossier part chez le conseiller.
"""
import os

SEUIL_IA_GENEREE = float(os.environ.get("SEUIL_IA_GENEREE", "0.5"))
URL = "https://api.sightengine.com/1.0/check.json"


def actif():
    u = os.environ.get("SIGHTENGINE_API_USER", "").strip()
    s = os.environ.get("SIGHTENGINE_API_SECRET", "").strip()
    return bool(u and s and "REMPLACEZ" not in u + s)


def analyser(paths, delai_s=15):
    """-> {"source", "scores": {photo: probabilite}, "max", "suspectes": [photos]} ou None."""
    if not actif():
        return None
    import httpx
    scores, erreurs = {}, []
    for p in paths:
        try:
            with open(p, "rb") as f:
                r = httpx.post(URL, timeout=delai_s,
                               data={"models": "genai", "api_user": os.environ["SIGHTENGINE_API_USER"].strip(),
                                     "api_secret": os.environ["SIGHTENGINE_API_SECRET"].strip()},
                               files={"media": (os.path.basename(p), f, "image/jpeg")})
            j = r.json()
            if j.get("status") != "success":
                erreurs.append((j.get("error") or {}).get("message", "erreur"))
                continue
            scores[os.path.basename(p)] = round(float(j["type"]["ai_generated"]), 3)
        except Exception as e:  # noqa: BLE001  (reseau, quota...)
            erreurs.append(type(e).__name__)
    if not scores:
        return {"source": "Sightengine", "scores": {}, "max": None, "suspectes": [], "erreur": "; ".join(erreurs)}
    return {"source": "Sightengine", "scores": scores, "max": max(scores.values()),
            "suspectes": [k for k, v in scores.items() if v >= SEUIL_IA_GENEREE],
            "erreur": "; ".join(erreurs) or None}
