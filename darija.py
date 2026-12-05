"""
ZIYARA Sout - messages vocaux en darija tunisienne
===================================================
Chaque message : arabe (ar), translitteration simple (tr), francais (fr).

Audio, par ordre de priorite :
  1. Fichier audio/<cle>.mp3 : genere par generate_voices.py (voix neuronale tunisienne)
     ou enregistre par un humain
  2. gTTS (si installe et Internet disponible) : genere et met en cache audio/tts_<cle>_<hash>.mp3
  3. Synthese vocale du navigateur (bouton dans la page), sans Internet

Pour enregistrer vos propres voix : lisez chaque texte arabe avec votre telephone,
nommez le fichier <cle>.mp3 (ex. accueil.mp3) et placez-le dans le dossier audio/.
"""

import hashlib
import os

AUDIO_DIR = "audio"

MESSAGES = {
    "accueil": {
        "ar": "عسلامة خالتي بيّة! أنا زيارة، جيت باش نعاونك. ما تحتاجش تقرا ولا تكتب: "
              "اضغط على الميكرو وقلّي بصوتك شنوّة تحتاج.",
        "tr": "3aslema khalti Baya! Ana Ziyara, jit bech n3awnek. Ma te7tajch te9ra wala tekteb: "
              "odhghot 3al micro w 9olli b soutek chnowa te7taj.",
        "fr": "Bonjour tata Baya ! Je suis Ziyara, je suis là pour t'aider. Pas besoin de lire ni "
              "d'écrire : appuie sur le micro et dis-moi avec ta voix ce dont tu as besoin.",
    },
    "demande": {
        "ar": "نحب نشري قماش وخيط باش نكمّل كوموند متاع ثلاثين ساك. يلزمني ألف وخمسمية دينار.",
        "tr": "N7eb nechri 9mech w khit bech nkammel commande mta3 tlethin sac. "
              "Yelzemni alf w khamsmya dinar.",
        "fr": "Je voudrais acheter du tissu et du fil pour terminer une commande de 30 sacs. "
              "J'ai besoin de 1 500 dinars.",
    },
    "compris": {
        "ar": "فهمتك: تحتاج ألف وخمسمية دينار باش تشري السلعة متاع الكوموند. "
              "توّا خلّيني نشوفو الخدمة متاعك مع بعضنا.",
        "tr": "Fhemtek: te7taj alf w khamsmya dinar bech techri sel3a mta3 el commande. "
              "Tawa khallini nchoufou el khedma mte3ek m3a ba3dhna.",
        "fr": "J'ai compris : tu as besoin de 1 500 dinars pour acheter la marchandise de ta "
              "commande. Maintenant, regardons ensemble ton atelier.",
    },
    "photo": {
        "ar": "ورّيني بلاصة الخدمة متاعك، بالشويّة: أوّل تصويرة للماكينة، الثانية للقماش والخيط، "
              "والثالثة للسّاكات اللي كمّلتهم. نصوّرو كان الخدمة، موش الدّار.",
        "tr": "Warrini blaset el khedma mte3ek, bechwaya: awwel taswira lel machina, ethénya "
              "lel 9mech wel khit, we thelthe lessakat elli kammelthom. Nsawrou ken el khedma, mouch eddar.",
        "fr": "Montre-moi ton lieu de travail, doucement : la 1re photo pour la machine, la 2e pour "
              "le tissu et le fil, la 3e pour les sacs terminés. On ne photographie que le travail, "
              "pas la maison.",
    },
    "resume": {  # gabarit : {montant} {duree} {mensualite} {prime}
        "ar": "خالتي بيّة، اسمع مليح: باش تدخلّك {montant} دينار للواليت متاعك. ترجّعهم على {duree} شهر، "
              "كل شهر {mensualite} دينار. السلعة متاعك مأمّنة بـ {prime} دينار في الشهر، يتخصمو وحدهم كي "
              "تدخلّك فلوس. ما فمّا حتّى مصروف مخبّي. إذا موافقة، اضغط على الزرّ الأخضر.",
        "tr": "Khalti Baya, esma3 mli7: bech tod5ollek {montant} dinar lel wallet mte3ek. Traja3hom "
              "3la {duree} chhar, kol chhar {mensualite} dinar. Sel3tek m2ammna b {prime} dinar fel chhar, "
              "yetkhasmou wa7adhom ki tod5ollek flous. Ma famma 7atta masrouf mkhabbi. "
              "Ken mouwef9a, odhghot 3al bouton lakhdher.",
        "fr": "Tata Baya, écoute bien : tu vas recevoir {montant} dinars sur ton wallet. Tu les "
              "rembourses en {duree} mois, {mensualite} dinars par mois. Ton stock est assuré pour "
              "{prime} dinars par mois, prélevés automatiquement quand tu reçois de l'argent. "
              "Aucun frais caché. Si tu es d'accord, appuie sur le bouton vert.",
    },
    "relais": {
        "ar": "خالتي بيّة، إنتي بنفسك موافقة؟ الفلوس باش تدخل للواليت متاعك إنتي، موش لحدّ آخر. "
              "حتّى حدّ ما ينجم ياخذها في بلاصتك.",
        "tr": "Khalti Baya, enti b nafsek mouwef9a? El flous bech tod5ol lel wallet mte3ek enti, "
              "mouch l 7add ekher. 7atta 7add ma ynajjem yekhouha fi blastek.",
        "fr": "Tata Baya, est-ce bien toi qui es d'accord ? L'argent arrivera sur TON wallet, à "
              "personne d'autre. Personne ne peut le prendre à ta place.",
    },
    "encouragement": {
        "ar": "يعطيك الصحّة خالتي بيّة! كي تخلّص الفورنيسور بالواليت وتأمّن السلعة متاعك، "
              "المبلغ اللي تنجم تاخذو يطلع خطوة بخطوة، حتّى لخمسة آلاف دينار.",
        "tr": "Ya3tik essa77a khalti Baya! Ki tkhallas el fournisseur bel wallet w t2amman sel3tek, "
              "el mablagh elli tnajjem tekhou yetla3 khatwa b khatwa, 7atta l khamsa alef dinar.",
        "fr": "Bravo tata Baya ! Si tu paies tes fournisseurs avec le wallet et que tu assures ton "
              "stock, ton plafond monte étape par étape, jusqu'à 5 000 dinars.",
    },
    "verification": {
        "ar": "شكرا على صبرك. باش نكمّلو الملف، واحد من الفريق باش يكلّمك ولا يجي يزورك. "
              "هذا عادي، وهو باش نحميوك.",
        "tr": "Chokran 3la sabrek. Bech nkammlou el dossier, wa7ed mel equipe bech ykallmek "
              "wala yji yzourek. Hadha 3adi, w houwa bech n7amiwek.",
        "fr": "Merci pour ta patience. Pour finaliser ton dossier, un conseiller va t'appeler ou "
              "passer te voir. C'est normal, c'est pour te protéger.",
    },
    "cadrage_gauche": {
        "ar": "حرّك التليفون شويّة على اليمين... التصويرة مازالت ما تشدّش الماكينة الكلّ.",
        "tr": "7arrek ettelifoun chwaya 3al imin... ettaswira mazelt ma tchedech el machina lkol.",
        "fr": "Déplace un peu le téléphone vers la droite... la photo ne prend pas encore toute la machine.",
    },
    "cadrage_sombre": {
        "ar": "الضّو ضعيف. قرّب للشبّاك ولا شعّل الضّو، وبعد عاود.",
        "tr": "Edhaw dh3if. 9arreb lechobbek wala cha33el edhaw, w ba3d 3awed.",
        "fr": "La lumière est faible. Rapproche-toi de la fenêtre ou allume la lumière, puis recommence.",
    },
    "cadrage_ok": {
        "ar": "باهي برشا! ما تتحرّكش... صوّرناها. التصويرة واضحة.",
        "tr": "Behi barcha! Ma tet7arrekch... sawwarnaha. Ettaswira wadh7a.",
        "fr": "Très bien ! Ne bouge plus... c'est pris. La photo est nette.",
    },
    "confirmer": {
        "ar": "فهمتك، قلت موافقة. باش نأكّد: قول نعم مرّة أخرى.",
        "tr": "Fhemtek, 9olt mouwef9a. Bech n2akked: 9oul na3am marra okhra.",
        "fr": "J'ai compris que tu es d'accord. Pour confirmer, redis oui.",
    },
    "pas_compris": {
        "ar": "سامحني، ما فهمتكش مليح. عاود قول بالشويّة.",
        "tr": "Sam7ni, ma fhemtekch mli7. 3awed 9oul bechwaya.",
        "fr": "Pardon, je n'ai pas bien compris. Répète doucement.",
    },
    "annule": {
        "ar": "باهي، ما عملنا حتّى شي. وقت ما تحب، احكي معايا.",
        "tr": "Behi, ma 3malna 7atta chay. Wa9t ma t7eb, a7ki m3aya.",
        "fr": "D'accord, on n'a rien fait. Quand tu veux, parle-moi.",
    },
    "amine": {
        "ar": "أمين، مازلت ما وصلتش للسقف الأوّل، أما راك قريب برشا! خلّص الفواتير متاعك بالواليت "
              "في وقتها، وأمّن السلعة متاعك، وتولّي تنجم تاخذ خمسمية دينار.",
        "tr": "Amine, mazelt ma wsaltech lel se9f el awwel, ama rak 9rib barcha! Khallas el fatourat "
              "mte3ek bel wallet fi wa9tha, w amman sel3tek, w twalli tnajjem tekhou khamsmya dinar.",
        "fr": "Amine, tu n'as pas encore atteint le premier palier, mais tu es tout près ! Paie tes "
              "factures à temps avec le wallet et assure ton stock, et tu pourras obtenir 500 dinars.",
    },
}


def message(cle, **valeurs):
    """Retourne le message (ar, tr, fr) avec les valeurs du gabarit remplies."""
    m = MESSAGES[cle]
    return {k: v.format(**valeurs) if valeurs else v for k, v in m.items()}


def audio_file(cle, texte_ar, essayer_gtts=True):
    """Chemin d'un MP3 a jouer, ou None (=> utiliser la voix du navigateur)."""
    enregistre = os.path.join(AUDIO_DIR, f"{cle}.mp3")
    if os.path.exists(enregistre) and os.path.getsize(enregistre) > 0:
        return enregistre
    h = hashlib.md5(texte_ar.encode("utf-8")).hexdigest()[:8]
    cache = os.path.join(AUDIO_DIR, f"tts_{cle}_{h}.mp3")
    if os.path.exists(cache):
        return cache
    if not essayer_gtts:
        return None
    try:
        from gtts import gTTS  # optionnel : pip install gTTS (necessite Internet)
        os.makedirs(AUDIO_DIR, exist_ok=True)
        gTTS(texte_ar, lang="ar").save(cache)
        return cache
    except Exception:  # noqa: BLE001  (pas de gTTS / pas d'Internet)
        return None
