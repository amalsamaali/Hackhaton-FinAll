// =====================================================================
// Stouchi + extension ZIYARA - application mobile (vraies API)
//  - micro : reconnaissance vocale du navigateur (arabe de Tunisie)
//  - Rafi9a : agent IA en darija (POST /v1/agent), voix (POST /v1/tts)
//  - photos : camera + GPS + heure du telephone + defi photo
//  - signature vocale : enregistrement audio envoye avec l'acceptation
// =====================================================================
const UID = "USR-BAYA";
let compte = null, resultat = null, photos = [null, null, null], actuel = "lancement", suivi = null, audio = null;
let config = { vision_reelle: false, agent_reel: false }, historique = [], posPhotos = null, heurePhotos = null;
let enregistreur = null, morceaux = [], blobSignature = null, texteSignature = "", reco = null;
const $ = (id) => document.getElementById(id);
const ECRANS_CHAT = ["compte", "atelier", "offre", "attente", "signature", "succes", "conseiller"];

// ---------------- utilitaires ----------------
function toast(t) { const e = $("toast"); e.textContent = t; e.classList.add("on"); setTimeout(() => e.classList.remove("on"), 2400); }
function dt(x) { return Number(x).toLocaleString("fr-FR", { minimumFractionDigits: 3, maximumFractionDigits: 3 }); }
function compteur(el, de, a, duree, fmt) {
  const t0 = performance.now();
  (function pas(t) { const p = Math.min(1, (t - t0) / duree), e = 1 - Math.pow(1 - p, 3);
    el.textContent = fmt(de + (a - de) * e); if (p < 1) requestAnimationFrame(pas); })(t0);
}
function joue(cle) { try { if (audio) audio.pause(); audio = new Audio("/audio/" + cle + ".mp3"); audio.play().catch(() => {}); } catch (e) {} }
function vibre(m) { try { navigator.vibrate && navigator.vibrate(m); } catch (e) {} }
function esc(t) { const d = document.createElement("div"); d.textContent = t || ""; return d.innerHTML; }
function melodie() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    [[659.3, 0], [880, .18], [1046.5, .36]].forEach(([f, t]) => {
      const o = ctx.createOscillator(), g = ctx.createGain(); o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0, ctx.currentTime + t); g.gain.linearRampToValueAtTime(.22, ctx.currentTime + t + .03);
      g.gain.exponentialRampToValueAtTime(.001, ctx.currentTime + t + .9);
      o.connect(g); g.connect(ctx.destination); o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 1);
    });
  } catch (e) {}
}
// Voix : MP3 tunisien genere par le serveur, sinon voix de l'appareil
async function dire(texteAr) {
  try {
    const r = await (await fetch("/v1/tts", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ texte: texteAr }) })).json();
    if (r.url) { if (audio) audio.pause(); audio = new Audio(r.url); await audio.play(); return; }
  } catch (e) {}
  try { const u = new SpeechSynthesisUtterance(texteAr); u.lang = "ar-TN"; u.rate = .9; speechSynthesis.cancel(); speechSynthesis.speak(u); } catch (e) {}
}
// Position GPS du telephone (null si refusee ou indisponible)
let dernierePos = null;                       // derniere position obtenue (avec son heure)
function essaiPosition(options) {
  return new Promise(ok => {
    if (!navigator.geolocation) return ok(null);
    navigator.geolocation.getCurrentPosition(p => ok({ lat: p.coords.latitude, lon: p.coords.longitude }),
                                             () => ok(null), options);
  });
}
async function position() {
  // 1) GPS precis  2) position Wi-Fi (plus rapide, marche sur ordinateur)  3) derniere position de moins de 15 min
  let p = await essaiPosition({ enableHighAccuracy: true, timeout: 8000, maximumAge: 60000 });
  if (!p) p = await essaiPosition({ enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 });
  if (p) { dernierePos = { ...p, t: Date.now() }; return p; }
  if (dernierePos && Date.now() - dernierePos.t < 15 * 60000) return { lat: dernierePos.lat, lon: dernierePos.lon };
  return null;
}
function va(id) {
  const a = $(actuel), n = $(id);
  a.classList.remove("actif"); a.classList.add("sortie"); setTimeout(() => a.classList.remove("sortie"), 700);
  n.classList.add("actif"); n.scrollTop = 0; actuel = id;
  $("bulle-chat").classList.toggle("on", ECRANS_CHAT.includes(id));
  if (id === "besoin") entreeBesoin();
  if (id === "atelier") entreeAtelier();
  if (id === "signature") entreeSignature();
}

// ---------------- lancement et connexion ----------------
fetch("/v1/config").then(r => r.json()).then(c => config = c).catch(() => {});
setTimeout(() => va("connexion"), 1500);
let code = "";
["1","2","3","4","5","6","7","8","9","","0","⌫"].forEach(t => {
  const b = document.createElement("button"); b.textContent = t; if (!t) b.className = "vide";
  b.onclick = () => {
    if (t === "⌫") code = code.slice(0, -1); else if (code.length < 4) code += t;
    document.querySelectorAll("#points i").forEach((p, i) => p.classList.toggle("plein", i < code.length));
    if (code.length === 4) setTimeout(entrer, 250);
  };
  $("clavier").appendChild(b);
});
async function entrer() { compte = await (await fetch("/v1/compte/" + UID)).json(); afficheCompte(0); va("compte"); }
function afficheCompte(depuis, neuf = false) {
  compteur($("solde"), depuis, compte.solde, 1200, dt);
  $("ops").innerHTML = compte.operations.slice(0, 3).map((o, i) =>
    `<div class="op ${neuf && i === 0 ? "neuf" : ""}"><span>${esc(o.libelle)}</span>
     <span class="m ${o.montant >= 0 ? "plus" : ""}">${o.montant >= 0 ? "+" : ""}${dt(o.montant)}</span></div>`).join("");
}

// ---------------- reconnaissance vocale (vraie) ----------------
const Reco = window.SpeechRecognition || window.webkitSpeechRecognition;
function microDisponible() { return !!Reco && window.isSecureContext; }
function ecoute(cible) {
  const live = cible === "chat" ? $("live-chat") : $("live");
  if (!microDisponible()) {
    if (cible === "besoin") { $("saisie-besoin").style.display = "flex"; $("txt-besoin").focus(); }
    else $("txt-chat").focus();
    toast("Micro indisponible ici : écris ton message");
    return;
  }
  try { if (reco) reco.abort(); } catch (e) {}
  reco = new Reco(); reco.lang = "ar-TN"; reco.interimResults = true; reco.maxAlternatives = 1;
  let final = "";
  if (cible === "besoin") $("ondes").classList.add("on"); else $("micro-chat").classList.add("on");
  live.textContent = "…"; vibre(30);
  reco.onresult = (e) => {
    let txt = ""; for (const r of e.results) txt += r[0].transcript;
    live.textContent = txt; final = txt;
  };
  reco.onerror = (e) => { live.textContent = ""; if (e.error === "not-allowed") toast("Autorise le micro pour parler"); };
  reco.onend = () => {
    $("ondes").classList.remove("on"); $("micro-chat").classList.remove("on");
    live.textContent = "";
    if (final.trim()) parlerAgent(final.trim(), cible);
    else if (cible === "besoin") $("saisie-besoin").style.display = "flex";
  };
  reco.start();
}
function envoyerTexte(cible) {
  const champ = cible === "chat" ? $("txt-chat") : $("txt-besoin");
  const t = champ.value.trim(); if (!t) return; champ.value = ""; parlerAgent(t, cible);
}

// ---------------- Rafi9a (agent IA) ----------------
async function parlerAgent(texte, cible) {
  const zone = cible === "chat" ? $("fil") : $("dit");
  zone.insertAdjacentHTML("beforeend", `<div class="moi">${esc(texte)}</div>`);
  const att = document.createElement("div"); att.className = "rep"; att.innerHTML = `<div class="qui">✦ Rafi9a</div>…`;
  zone.appendChild(att); zone.scrollTop = zone.scrollHeight;
  let r;
  try {
    r = await (await fetch("/v1/agent", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uid: UID, message: texte, historique, etape: actuel, audit_id: resultat ? resultat.audit_id : null }) })).json();
  } catch (e) { r = { ar: "سامحني، الكونيكسيون مقطوعة. عاود من بعد.", fr: "Pardon, pas de connexion. Réessaie.", humain: false }; }
  historique.push({ role: "user", texte }, { role: "assistant", texte: r.ar });
  att.className = "rep" + (r.humain ? " humain" : "");
  att.innerHTML = `<div class="qui">✦ Rafi9a${r.humain ? " · 📞 un conseiller va t'appeler" : ""}</div>
    <div class="t-ar">${esc(r.ar)}</div><div class="t-fr">${esc(r.fr)}</div>`;
  zone.scrollTop = zone.scrollHeight;
  dire(r.ar);
  if (cible === "besoin") { $("suite1").style.display = "block"; if (r.action === "photos") vibre(40); }
}
const SUGGESTIONS = [["قدّاش نخلّص كل شهر؟", "Combien je paie par mois ?"], ["كيفاش نبعث فلوس بالواليت؟", "Envoyer de l'argent"],
                     ["علاش التصاور؟", "Pourquoi les photos ?"], ["شنوّة هي زيارة؟", "C'est quoi ZIYARA ?"]];
function ouvreChat() {
  $("feuille").classList.add("on");
  if (!$("fil").children.length) {
    $("fil").innerHTML = `<div class="rep"><div class="qui">✦ Rafi9a</div><div class="t-ar">عسلامة خالتي بيّة! أنا رفيقة، نعاونك في الواليت، في زيارة وفي فلوس خدمتك.</div>
      <div class="t-fr">Bonjour tata Baya ! Je suis Rafi9a, je t'aide avec le wallet, ZIYARA et l'argent de ton activité.</div></div>
      <div class="puces" id="puces">${SUGGESTIONS.map(([ar, fr]) => `<button class="puce" data-q="${ar}">${ar}<small>${fr}</small></button>`).join("")}</div>`;
    document.querySelectorAll(".puce").forEach(b => b.onclick = () => { $("puces").remove(); parlerAgent(b.dataset.q, "chat"); });
  }
}
function fermeChat() { $("feuille").classList.remove("on"); }

// ---------------- 1. Besoin ----------------
function choixBesoin(texte) { vibre(30); parlerAgent(texte, "besoin"); }
let adresseFaite = false;
async function entreeBesoin() {
  if (!adresseFaite) {
  const p = await position();                 // adresse de l'atelier (enregistree la 1re fois)
  if (p) {
    adresseFaite = true;
    const fd = new FormData(); fd.append("lat", p.lat); fd.append("lon", p.lon);
    fetch(`/v1/compte/${UID}/adresse`, { method: "POST", body: fd }).catch(() => {});
  }
  }
  if (!microDisponible()) $("saisie-besoin").style.display = "flex";
}

// ---------------- 2. Atelier : defi + photos + GPS ----------------
const CASES = [["🧵", "Machine"], ["🧶", "Tissus"], ["👜", "Produits"]];
const ROLES = ["machine", "tissus", "produits"];
async function entreeAtelier() {
  // Lien « photos de demonstration » visible seulement avec ?demo=1 dans l'adresse
  document.querySelectorAll("#atelier .lien").forEach(l => l.style.display = location.search.includes("demo") ? "" : "none");
  if (!$("cases").children.length) {
    CASES.forEach(([ic, lib], i) => {
      const c = document.createElement("label"); c.className = "case"; c.id = "case" + i;
      c.innerHTML = `${ic}<span>${lib}</span><input type="file" accept="image/*" capture="environment">`;
      c.querySelector("input").onchange = (e) => prendre(i, e.target.files[0]);
      $("cases").appendChild(c);
    });
  }
  if (/^\d+$/.test($("code-defi").textContent)) return;   // garder le meme code si on revient reprendre une photo
  try {
    const d = await (await fetch("/v1/defi/" + UID)).json();
    $("code-defi").textContent = d.code; $("defi").style.display = "block";
  } catch (e) {}
}
function reduit(f) {
  return new Promise(ok => {
    const img = new Image();
    img.onload = () => { const k = Math.min(1, 1600 / Math.max(img.width, img.height));
      const c = document.createElement("canvas"); c.width = img.width * k; c.height = img.height * k;
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height); c.toBlob(b => ok(b || f), "image/jpeg", .88); };
    img.onerror = () => ok(f); img.src = URL.createObjectURL(f);
  });
}
async function prendre(i, f) {
  if (!f) return;
  heurePhotos = Date.now();
  if (!posPhotos) position().then(p => { if (p) posPhotos = p; });   // GPS au moment des photos
  photos[i] = await reduit(f); vibre(40);
  const c = $("case" + i); c.classList.add("ok");
  let im = c.querySelector("img"); if (!im) { im = document.createElement("img"); c.appendChild(im); }
  im.src = URL.createObjectURL(photos[i]);
  $("verifier").disabled = photos.filter(Boolean).length < 3;      // les 3 photos sont obligatoires
}

let nbProduits = 0;
function changeProduits(d) { nbProduits = Math.max(0, Math.min(500, nbProduits + d)); $("nb-prod").textContent = nbProduits; vibre(15); }

// ---------------- 3. Verification ----------------
async function envoyer(demo) {
  va("verification"); $("coches").innerHTML = ""; $("mode-vision").textContent = "";
  $("vu-ia").innerHTML = ""; $("voir-offre").style.display = "none";
  $("alerte-code").style.display = "none"; $("reprendre").style.display = "none";
  if (!demo && !posPhotos) posPhotos = await position();
  const fd = new FormData(); fd.append("uid", UID); fd.append("aide", $("aide").checked); fd.append("demo", demo);
  if (!demo) {
    photos.forEach((p, i) => { if (p) fd.append("photos", p, ROLES[i] + ".jpg"); });
    if (posPhotos) { fd.append("lat", posPhotos.lat); fd.append("lon", posPhotos.lon); }
    fd.append("heure_ms", heurePhotos || Date.now());
    fd.append("produits", nbProduits);
  }
  const debut = Date.now();
  try { resultat = await (await fetch("/v1/demande", { method: "POST", body: fd })).json(); }
  catch (e) { toast("Connexion impossible"); va("atelier"); return; }
  setTimeout(() => {
    resultat.controles.forEach((c, i) => {
      const d = document.createElement("div"); d.className = "coche" + (c.ok ? "" : " ko");
      d.innerHTML = `<b>${c.ok ? "✓" : "!"}</b>${esc(c.court)}`; $("coches").appendChild(d);
      setTimeout(() => { d.classList.add("vu"); vibre(15); }, 150 + i * 600);
    });
    $("mode-vision").textContent = resultat.mode_vision === "reelle" ? "IA de vision : réelle"
      : resultat.mode_vision === "indisponible" ? "IA de vision indisponible" + (resultat.erreur_vision ? " — " + resultat.erreur_vision : "")
      : "IA de vision : mode démo";
    const fin = 300 + resultat.controles.length * 600;
    setTimeout(() => {
      if ((resultat.inventaire || []).length)
        $("vu-ia").innerHTML = `<span class="t">Vu sur tes photos</span>` +
          resultat.inventaire.map(i => `<span>${esc(i.article)} × ${Math.round(i.quantite || 0)}</span>`).join("");
      $("voir-offre").style.display = "block";
      const df = resultat.defi;
      if (df && !df.reussi && !resultat.photos_demo && resultat.mode_vision === "reelle") {          // code absent : on propose de reprendre la photo
        $("alerte-code").innerHTML = `Je ne vois pas le code <b>${esc(df.code)}</b> sur tes photos.
          <div class="ar">ما لقيتش الأرقام ${esc(df.code)} في التصاور. عاود صوّر السلعة والورقة حذاها.</div>`;
        $("alerte-code").style.display = "block"; $("reprendre").style.display = "block";
        $("voir-offre").classList.add("lien"); $("voir-offre").classList.remove("btn");
        $("voir-offre").textContent = "Continuer quand même (un conseiller vérifiera)";
        vibre(60);
      } else { $("voir-offre").classList.add("btn"); $("voir-offre").classList.remove("lien"); $("voir-offre").textContent = "Continuer"; }
    }, fin);
  }, Math.max(0, 1500 - (Date.now() - debut)));
}

function reprendrePhoto() {
  photos[2] = null;                                    // on refait seulement la photo des produits
  const c = $("case2"); c.classList.remove("ok"); const im = c.querySelector("img"); if (im) im.remove();
  c.querySelector("input").value = "";
  $("verifier").disabled = true;
  va("atelier");
}

// ---------------- 4. Offre ----------------
function montrerOffre() {
  if (!resultat.eligible) {                 // dossier chez le conseiller : on attend aussi sa decision
    $("c-titre").textContent = "Un conseiller va t'appeler"; $("c-ar").textContent = "مستشار باش يكلّمك";
    $("c-petit").textContent = "C'est normal, c'est pour te protéger"; $("c-icone").textContent = "📞";
    va("conseiller"); joue("verification"); suivreDecision(resultat.audit_id); return;
  }
  const o = resultat.offre;
  $("o-mois").textContent = "≈ " + o.mensualite + " DT"; $("o-duree").textContent = o.duree + " mois";
  $("o-prime").textContent = o.prime + " DT / mois";
  if (o.rythme) { $("o-rythme").textContent = o.rythme.pourcentage + " % de chaque vente"; $("l-rythme").style.display = "flex"; }
  else $("l-rythme").style.display = "none";
  const zone = $("confirme-zone"), bouton = $("accepte");
  zone.style.display = resultat.relais ? "flex" : "none"; bouton.disabled = !!resultat.relais;
  $("moi").checked = false; $("moi").onchange = (e) => bouton.disabled = !e.target.checked;
  va("offre");
  compteur($("m-offre"), 0, o.montant, 1300, v => Math.round(v).toLocaleString("fr-FR"));
  setTimeout(() => joue("resume"), 900);
}

// ---------------- 5. Signature vocale ----------------
function entreeSignature() {
  blobSignature = null; texteSignature = ""; $("live-sig").textContent = ""; $("valider-sig").style.display = "none";
  if (!(navigator.mediaDevices && window.MediaRecorder && window.isSecureContext)) $("rec").style.opacity = .35;
}
async function signer() {
  if (!(navigator.mediaDevices && window.MediaRecorder && window.isSecureContext)) {
    toast("Micro indisponible ici : utilise « Accepter sans enregistrement »"); return;
  }
  if (enregistreur && enregistreur.state === "recording") { enregistreur.stop(); try { reco && reco.stop(); } catch (e) {} return; }
  try {
    const flux = await navigator.mediaDevices.getUserMedia({ audio: true });
    morceaux = []; enregistreur = new MediaRecorder(flux);
    enregistreur.ondataavailable = (e) => morceaux.push(e.data);
    enregistreur.onstop = () => {
      flux.getTracks().forEach(t => t.stop());
      blobSignature = new Blob(morceaux, { type: enregistreur.mimeType || "audio/webm" });
      $("rec").classList.remove("on"); $("rec").textContent = "✓";
      $("valider-sig").style.display = "block"; vibre(60);
    };
    enregistreur.start(); $("rec").classList.add("on"); $("rec").textContent = "⏹"; $("live-sig").textContent = "…";
    if (Reco) {                      // transcription en meme temps, pour le journal d'audit
      reco = new Reco(); reco.lang = "ar-TN"; reco.interimResults = true;
      reco.onresult = (e) => { let t = ""; for (const r of e.results) t += r[0].transcript; texteSignature = t; $("live-sig").textContent = t; };
      try { reco.start(); } catch (e) {}
    }
    setTimeout(() => { if (enregistreur.state === "recording") { enregistreur.stop(); try { reco && reco.stop(); } catch (e) {} } }, 6000);
  } catch (e) { toast("Autorise le micro pour signer"); }
}

// ---------------- 6. Acceptation, attente, succes ----------------
// Suivi de la decision du conseiller (toutes les 2 s), quel que soit l'ecran ou se trouve Baya
const DECISIONS = {
  refuse: ["Ta demande n'est pas acceptée pour le moment", "الطلب متاعك ما تقبلش توّا", "Le conseiller va t'appeler pour t'expliquer"],
  visite: ["Un conseiller va venir voir ton atelier", "مستشار باش يجي يشوف بلاصة خدمتك", "Il t'appellera avant pour fixer un rendez-vous"],
};
function suivreDecision(id) {
  clearInterval(suivi);
  suivi = setInterval(async () => {
    let s; try { s = await (await fetch(`/v1/demande/${id}`)).json(); } catch (e) { return; }
    if (!s.decision) return;
    clearInterval(suivi);
    if (s.decision === "valide") { succes(s); return; }
    const [fr, ar, petit] = DECISIONS[s.decision] || DECISIONS.refuse;
    $("c-titre").textContent = fr; $("c-ar").textContent = ar; $("c-petit").textContent = petit;
    $("c-icone").textContent = s.decision === "visite" ? "🚗" : "📞";
    va("conseiller"); vibre([60, 40, 60]); dire(ar);
  }, 2000);
}
async function accepter(avecSignature) {
  const fd = new FormData(); fd.append("transcription", texteSignature || "");
  if (avecSignature && blobSignature) fd.append("signature", blobSignature, "signature." + (blobSignature.type.includes("mp4") ? "mp4" : "webm"));
  await fetch(`/v1/demande/${resultat.audit_id}/accepter`, { method: "POST", body: fd });
  va("attente");
  suivreDecision(resultat.audit_id);
}
function succes(s) {
  va("succes"); melodie(); vibre([80, 60, 80, 60, 200]);
  compteur($("recu"), 0, s.montant, 1300, v => "+" + Math.round(v).toLocaleString("fr-FR") + " DT");
  compteur($("nouveau"), compte.solde, s.solde, 1800, v => dt(v) + " DT");
  const couleurs = ["#E8C766", "#FAF6EC", "#FFFFFF", "#B5CC93", "#D9B44A"];
  for (let i = 0; i < 70; i++) {
    const c = document.createElement("div"); c.className = "confetti"; c.style.left = Math.random() * 100 + "%";
    c.style.background = couleurs[i % 5]; c.style.animationDuration = 2 + Math.random() * 2 + "s";
    c.style.animationDelay = Math.random() * .6 + "s"; $("succes").appendChild(c); setTimeout(() => c.remove(), 4800);
  }
  setTimeout(() => joue("encouragement"), 1600);
}
async function retourCompte() {
  const avant = compte.solde; compte = await (await fetch("/v1/compte/" + UID)).json();
  afficheCompte(avant, compte.solde !== avant); va("compte");
}
