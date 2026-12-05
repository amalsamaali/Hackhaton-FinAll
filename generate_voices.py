"""
ZIYARA Sout - generation des voix (une seule fois, AVANT la demo)
==================================================================
Genere un fichier MP3 clair pour chaque message darija, avec une voix
neuronale TUNISIENNE (Microsoft Edge, gratuite) :
    ar-TN-ReemNeural  (voix feminine, par defaut)
    ar-TN-HediNeural  (voix masculine)

Les MP3 sont ranges dans audio/<cle>.mp3 : l'application les joue
automatiquement. Ensuite, la demo n'a plus besoin d'Internet.

Lancement (Internet necessaire, environ 30 secondes) :
    pip install edge-tts
    python generate_voices.py
Par defaut, un fichier audio/<cle>.mp3 deja present n'est PAS ecrase
(vos propres enregistrements sont conserves). Pour tout regenerer : --force
Options :
    python generate_voices.py --voix hedi       # voix masculine
    python generate_voices.py --vitesse -25%    # encore plus lent
"""

import argparse
import asyncio
import os

import darija

VOIX = {"reem": "ar-TN-ReemNeural", "hedi": "ar-TN-HediNeural"}

# Chiffres du resume = ceux de la demo de Khalti Baya (1 500 DT, 12 mois, ~139 DT/mois, ~3,2 DT assurance)
VALEURS_DEMO = {"resume": {"montant": 1500, "duree": 12, "mensualite": 139, "prime": "3.2"}}


def texte_pour_voix(cle):
    """Texte arabe a lire ; on ajoute de petites pauses pour une ecoute plus facile."""
    texte = darija.message(cle, **VALEURS_DEMO.get(cle, {}))["ar"]
    # La voix marque une pause a chaque virgule et chaque point ; ":" devient un point
    return texte.replace(": ", ". ")


async def generer(voix, vitesse, force=False):
    import edge_tts

    os.makedirs(darija.AUDIO_DIR, exist_ok=True)
    ok = 0
    for cle in darija.MESSAGES:
        chemin = os.path.join(darija.AUDIO_DIR, f"{cle}.mp3")
        if os.path.exists(chemin) and os.path.getsize(chemin) > 0 and not force:
            ok += 1
            print(f"[GARDE] {chemin} existe deja (votre voix est conservee)")
            continue
        tmp = chemin + ".tmp"
        try:
            com = edge_tts.Communicate(texte_pour_voix(cle), voix, rate=vitesse)
            await com.save(tmp)
            os.replace(tmp, chemin)
            ok += 1
            print(f"[OK] {chemin}")
        except Exception as e:  # noqa: BLE001
            if os.path.exists(tmp):
                os.remove(tmp)
            print(f"[ERREUR] {cle} : {type(e).__name__} - verifiez votre connexion Internet")
            break
    return ok


def main():
    ap = argparse.ArgumentParser(description="Genere les voix darija de ZIYARA Sout")
    ap.add_argument("--voix", choices=list(VOIX), default="reem")
    ap.add_argument("--vitesse", default="-15%", help="vitesse de lecture, ex. -15%% (plus lent = plus clair)")
    ap.add_argument("--force", action="store_true", help="regenerer TOUTES les voix (ecrase vos enregistrements)")
    args = ap.parse_args()
    print(f"Voix : {VOIX[args.voix]} · vitesse {args.vitesse}")
    ok = asyncio.run(generer(VOIX[args.voix], args.vitesse, args.force))
    if ok == len(darija.MESSAGES):
        print(f"\nTermine : {ok} voix generees. Relancez l'application : les boutons 🔊 jouent ces voix.")
    else:
        print(f"\n{ok}/{len(darija.MESSAGES)} voix generees. Connectez-vous a Internet et relancez le script.")


if __name__ == "__main__":
    main()
