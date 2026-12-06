// =====================================================================
// Application mobile du wallet partenaire + extension de credit sans visite
//  - marque blanche : TOUT (noms, couleurs, logo, textes, langue) vient de
//    GET /v1/marque (pack choisi par l'institution). Aucun nom en dur ici.
//  - micro : reconnaissance vocale du navigateur (arabe de Tunisie)
//  - assistante : agent IA en darija (POST /v1/agent), voix (POST /v1/tts)
//  - photos : camera + GPS + heure du telephone + defi photo
//  - signature vocale : enregistrement audio envoye avec l'acceptation
// =====================================================================
const UID = "USR-BAYA";
let compte = null, resultat = null, photos = [null, null, null], actuel = "lancement", suivi = null, audio = null;
let jeton = null;   // jeton de session : garde en MEMOIRE seulement (jamais localStorage)
function auth() { return jeton ? { "Authorization": "Bearer " + jeton } : {}; }
let config = { vision_reelle: false, agent_reel: false, verification: "simple" }, historique = [], posPhotos = null, heurePhotos = null;
let enregistreur = null, morceaux = [], blobSignature = null, texteSignature = "", reco = null;
let besoin = "", roleAReprendre = null;   // besoin choisi par la cliente + photo a refaire
let majTimer = null, dernierNotifId = null, retourAuto = null, banniereTimer = null;
// video-preuve de l'atelier + connexion par empreinte (WebAuthn)
let enrVideo = null, morceauxVideo = [], blobVideo = null, fluxVideo = null, videoFaite = false;

// --- marque blanche (pack de l'institution acheteuse) ---
let marque = null, nomClient = "";
let T = {}, T2 = {}, LEG = {}, MOTS = {};          // textes (langue du pack), textes secondaires, textes legaux
let ROLES = [], PRIM_AR = false;                    // roles photo du metier + la langue du pack est-elle arabe ?
const $ = (id) => document.getElementById(id);
const ECRANS_CHAT = ["compte", "atelier", "offre", "attente", "signature", "succes", "conseiller"];

// ---------------- utilitaires ----------------
function toast(t) { const e = $("toast"); e.textContent = t; e.classList.add("on"); setTimeout(() => e.classList.remove("on"), 2400); }
function tToast(cle) { toast(T[cle] || ""); }
function dt(x) { return Number(x).toLocaleString("fr-FR", { minimumFractionDigits: 3, maximumFractionDigits: 3 }); }
function compteur(el, de, a, duree, fmt) {
  const t0 = performance.now();
  (function pas(t) { const p = Math.min(1, (t - t0) / duree), e = 1 - Math.pow(1 - p, 3);
    el.textContent = fmt(de + (a - de) * e); if (p < 1) requestAnimationFrame(pas); })(t0);
}
function joue(cle) { try { if (audio) audio.pause(); audio = new Audio("/audio/" + cle + ".mp3"); audio.play().catch(() => {}); } catch (e) {} }
function vibre(m) { try { navigator.vibrate && navigator.vibrate(m); } catch (e) {} }
function esc(t) { const d = document.createElement("div"); d.textContent = t || ""; return d.innerHTML; }
function R(s) { return (s == null ? "" : String(s)).replace(/\{nom\}/g, nomClient); }   // {nom} = nom du compte client
function fmt(s, vars) { return R(s).replace(/\{(\w+)\}/g, (m, k) => (vars && vars[k] != null ? vars[k] : m)); }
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
  try { const u = new SpeechSynthesisUtterance(texteAr); u.lang = marque && marque.langue ? marque.langue : "ar-TN"; u.rate = .9; speechSynthesis.cancel(); speechSynthesis.speak(u); } catch (e) {}
}

// ---------------- marque blanche ----------------
function quiNom() { const n = (marque && marque.noms) || {}; return ((marque && marque.theme && marque.theme.emoji_service) || "✦") + " " + (n.assistante || ""); }
function roles() {
  const liste = (marque && marque.metiers) || [];
  const m = liste.find(x => x.id === marque.metier) || liste[0] || {};
  return m.roles || [];
}
function libelle(role, ar) { return ar ? (role.libelle_ar || role.libelle_fr) : (role.libelle_fr || role.libelle_ar); }
function appliqueMarque() {
  const t = marque.theme || {}, n = marque.noms || {}, r = document.documentElement.style;
  const set = (k, v) => { if (v) r.setProperty(k, v); };
  set("--o", t.primaire); set("--of", t.primaire); set("--oc", t.accent);   // boutons + degrade du pack
  set("--creme", t.fond); set("--encre", t.texte); set("--rayon", t.rayon);
  if (t.police) document.body.style.fontFamily = t.police;
  const meta = document.querySelector('meta[name="theme-color"]'); if (meta && t.primaire) meta.setAttribute("content", t.primaire);
  T = marque.textes || {}; T2 = marque.textes_secondaires || {}; LEG = marque.textes_legaux || {}; MOTS = marque.mots || {};
  PRIM_AR = !!marque.rtl;
  document.documentElement.lang = marque.langue || "fr";
  if (PRIM_AR) $("app").setAttribute("dir", "rtl");
  document.title = R(T.app_titre) || n.app_hote || "";
  document.querySelectorAll("[data-hote]").forEach(el => el.innerHTML = esc(n.app_hote) + '<span>.</span>');
  document.querySelectorAll("[data-logo]").forEach(el => el.textContent = t.logo || "");
  const emo = t.emoji_service || "✦", fav = document.querySelector('link[rel="icon"]');
  if (fav) fav.href = 'data:image/svg+xml,' + encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text y=".9em" font-size="90">' + emo + '</text></svg>');
  const bulle = $("bulle-chat"); if (bulle) bulle.setAttribute("aria-label", n.assistante || "");
  appliqueTextes();
}
function appliqueTextes() {
  document.querySelectorAll("[data-main]").forEach(el => {
    const v = T[el.dataset.main]; if (v != null) el.textContent = R(v);
    el.dir = PRIM_AR ? "rtl" : "ltr";
  });
  document.querySelectorAll("[data-alt]").forEach(el => {
    const v = T2[el.dataset.alt]; if (v != null) el.textContent = R(v);
    el.style.direction = marque.rtl_secondaire ? "rtl" : "ltr";
  });
  document.querySelectorAll("[data-leg]").forEach(el => { const v = LEG[el.dataset.leg]; if (v != null) el.textContent = R(v); });
  document.querySelectorAll("[data-ph]").forEach(el => { const v = T[el.dataset.ph]; if (v != null) el.placeholder = R(v); });
  document.querySelectorAll("[data-nom]").forEach(el => el.textContent = nomClient);
}

// ---------------- lancement et connexion ----------------
(async function demarre() {
  try { marque = await (await fetch("/v1/marque")).json(); } catch (e) { marque = null; }
  try { config = await (await fetch("/v1/config")).json(); } catch (e) {}
  if (marque) appliqueMarque();
  verifieEmpreinte();                       // affiche « Entrer avec mon empreinte » si elle est active
})();
setTimeout(() => va("connexion"), 1500);
let code = "", verifEnCours = false;
function attenteCode(on) {                                     // retour visuel pendant la verification serveur
  verifEnCours = on;
  const a = $("attente-code"); if (a) a.hidden = !on;
  const k = $("clavier"); if (k) k.classList.toggle("occupe", on);
}
["1","2","3","4","5","6","7","8","9","","0","⌫"].forEach(t => {
  const b = document.createElement("button"); b.textContent = t; if (!t) b.className = "vide";
  b.onclick = () => {
    if (verifEnCours) return;                                  // on attend deja la reponse du serveur
    if (t === "⌫") code = code.slice(0, -1); else if (code.length < 4) code += t;
    document.querySelectorAll("#points i").forEach((p, i) => p.classList.toggle("plein", i < code.length));
    if (code.length === 4) { attenteCode(true); setTimeout(entrer, 250); }
  };
  $("clavier").appendChild(b);
});
async function entrer() {
  // Le PIN est verifie par le SERVEUR ; il renvoie un jeton de session (garde en memoire).
  let j;
  try {
    const r = await fetch("/v1/connexion", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ uid: UID, pin: code }) });
    j = await r.json().catch(() => ({}));
    if (!r.ok) {
      code = ""; document.querySelectorAll("#points i").forEach(p => p.classList.remove("plein"));
      attenteCode(false);
      toast(j.detail || T.toast_connexion || "");
      return;
    }
  } catch (e) {
    code = ""; document.querySelectorAll("#points i").forEach(p => p.classList.remove("plein"));
    attenteCode(false);
    toast(T.toast_connexion || "");
    return;
  }
  apresConnexion(j.jeton);
}
async function apresConnexion(j) {
  // suite commune au code secret et a l'empreinte : on charge le compte et on entre.
  jeton = j;
  compte = await (await fetch("/v1/compte/" + UID, { headers: auth() })).json();
  if (compte && compte.nom) { nomClient = compte.nom; appliqueTextes(); }
  majBadge(compte.non_lues || 0);
  dernierNotifId = ((compte.notifications || [])[0] || {}).id || null;   // ne pas notifier celles deja la
  afficheCompte(0); va("compte"); demarrePolling();
  verifieEmpreinte();
}
function afficheCompte(depuis, neuf = false) {
  compteur($("solde"), depuis, compte.solde, 1200, dt);
  $("ops").innerHTML = compte.operations.slice(0, 3).map((o, i) =>
    `<div class="op ${neuf && i === 0 ? "neuf" : ""}"><span>${esc(o.libelle)}</span>
     <span class="m ${o.montant >= 0 ? "plus" : ""}">${o.montant >= 0 ? "+" : ""}${dt(o.montant)}</span></div>`).join("");
}
function va(id) {
  const a = $(actuel), n = $(id);
  a.classList.remove("actif"); a.classList.add("sortie"); setTimeout(() => a.classList.remove("sortie"), 700);
  n.classList.add("actif"); n.scrollTop = 0; actuel = id;
  $("bulle-chat").classList.toggle("on", ECRANS_CHAT.includes(id));
  if (id === "besoin") entreeBesoin();
  if (id === "atelier") entreeAtelier();
  if (id === "video") entreeVideo();
  if (id === "signature") entreeSignature();
}

// ---------------- notifications ----------------
function demarrePolling() { clearInterval(majTimer); majTimer = setInterval(synchroniseCompte, 4000); }
function majBadge(n) { const b = $("badge-nb"); b.textContent = n; b.classList.toggle("on", (n || 0) > 0); }
function iconeDe(txt) { const c = ((txt || "").codePointAt(0) || 0); return c > 0x2100 ? String.fromCodePoint(c) : "🔔"; }
function sansIcone(txt) { const i = (txt || "").indexOf(" "); return (i > 0 && (txt.codePointAt(0) || 0) > 0x2100) ? txt.slice(i + 1) : (txt || ""); }
async function synchroniseCompte() {
  let c; try { c = await (await fetch("/v1/compte/" + UID, { headers: auth() })).json(); } catch (e) { return; }
  if (!c || c.solde === undefined) return;
  const avant = compte ? compte.solde : c.solde;
  compte = c; majBadge(c.non_lues || 0);
  if (actuel === "compte") afficheCompte(avant, c.solde !== avant);
  const n = (c.notifications || [])[0];
  if (n && n.id !== dernierNotifId && actuel === "compte") { dernierNotifId = n.id; montreBanniere(n); }
}
function montreBanniere(n) {
  $("banniere-ic").textContent = iconeDe(n.titre_fr);
  $("banniere-titre").textContent = sansIcone(n.titre_fr);
  $("banniere-texte").textContent = n.texte_fr || "";
  $("banniere").classList.add("on");
  vibre([40, 30, 40]); dire(n.titre_ar || "");
  const cl = $("cloche"); cl.classList.add("tremble"); setTimeout(() => cl.classList.remove("tremble"), 700);
  clearTimeout(banniereTimer); banniereTimer = setTimeout(() => $("banniere").classList.remove("on"), 3000);
}
async function ouvreNotifs() {
  afficheNotifs(); $("feuille-notifs").classList.add("on");
  try { await fetch(`/v1/compte/${UID}/notifications/lues`, { method: "POST", headers: auth() }); } catch (e) {}
  if (compte && compte.notifications) compte.notifications.forEach(x => x.lue = true);
  majBadge(0); afficheNotifs();
}
function fermeNotifs() { $("feuille-notifs").classList.remove("on"); }
function afficheNotifs() {
  const liste = (compte && compte.notifications) || [];
  if (!liste.length) { $("liste-notifs").innerHTML = `<div class="petit centre" style="padding:34px 0">${esc(T.notifs_vide || "")}</div>`; return; }
  $("liste-notifs").innerHTML = liste.map(n =>
    `<div class="notif ${n.lue ? "" : "neuve"}"><span class="ni">${iconeDe(n.titre_fr)}</span>
     <div class="nt"><b>${esc(sansIcone(n.titre_fr))}</b><div class="nar">${esc(n.titre_ar || "")}</div>
     <time>${esc(n.heure || "")}</time></div></div>`).join("");
}

// ---------------- reconnaissance vocale (vraie) ----------------
const Reco = window.SpeechRecognition || window.webkitSpeechRecognition;
function microDisponible() { return !!Reco && window.isSecureContext; }
function ecoute(cible) {
  const live = cible === "chat" ? $("live-chat") : $("live");
  if (!microDisponible()) {
    if (cible === "besoin") { $("saisie-besoin").style.display = "flex"; $("txt-besoin").focus(); }
    else $("txt-chat").focus();
    toast(T.toast_micro_indispo || "");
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
  reco.onerror = (e) => { live.textContent = ""; if (e.error === "not-allowed") toast(T.toast_micro_autorise || ""); };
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

// ---------------- assistante (agent IA) ----------------
async function parlerAgent(texte, cible) {
  if (cible === "besoin") besoin = texte;      // le besoin (bouton, phrase dite ou ecrite) guide la verification
  const zone = cible === "chat" ? $("fil") : $("dit");
  zone.insertAdjacentHTML("beforeend", `<div class="moi">${esc(texte)}</div>`);
  const att = document.createElement("div"); att.className = "rep"; att.innerHTML = `<div class="qui">${esc(quiNom())}</div>…`;
  zone.appendChild(att); zone.scrollTop = zone.scrollHeight;
  let r;
  try {
    r = await (await fetch("/v1/agent", { method: "POST", headers: { ...auth(), "Content-Type": "application/json" },
      body: JSON.stringify({ uid: UID, message: texte, historique, etape: actuel, audit_id: resultat ? resultat.audit_id : null }) })).json();
  } catch (e) { r = { ar: "عذرًا، انقطع الاتصال. أعيدي المحاولة بعد قليل.", fr: "Pardon, pas de connexion. Réessaie.", humain: false }; }
  historique.push({ role: "user", texte }, { role: "assistant", texte: r.ar });
  att.className = "rep" + (r.humain ? " humain" : "");
  att.innerHTML = `<div class="qui">${esc(quiNom())}${r.humain ? esc(T.conseiller_appel_suffix || "") : ""}</div>
    <div class="t-ar">${esc(r.ar)}</div><div class="t-fr">${esc(r.fr)}</div>`;
  zone.scrollTop = zone.scrollHeight;
  dire(r.ar);
  if (cible === "besoin") { $("suite1").style.display = "block"; if (r.action === "photos") vibre(40); }
}
function suggestions() { return [1, 2, 3, 4].map(i => [T["chat_sugg" + i] || "", T2["chat_sugg" + i] || ""]); }
function ouvreChat() {
  $("feuille").classList.add("on");
  if (!$("fil").children.length) {
    const a = (marque && marque.assistante) || {};
    const salP = R(PRIM_AR ? a.salutation_ar : a.salutation_fr);
    const salS = R(PRIM_AR ? a.salutation_fr : a.salutation_ar);
    $("fil").innerHTML = `<div class="rep"><div class="qui">${esc(quiNom())}</div>
      <div class="t-ar"${PRIM_AR ? "" : ' style="direction:ltr;text-align:left"'} >${esc(salP)}</div>
      <div class="t-fr">${esc(salS)}</div></div>
      <div class="puces" id="puces">${suggestions().map(([big, small]) =>
        `<button class="puce" data-q="${esc(big)}">${esc(big)}<small>${esc(small)}</small></button>`).join("")}</div>`;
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
    fetch(`/v1/compte/${UID}/adresse`, { method: "POST", headers: auth(), body: fd }).catch(() => {});
  }
  }
  if (!microDisponible()) $("saisie-besoin").style.display = "flex";
}

// ---------------- 2. Atelier : defi + photos + GPS ----------------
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
async function entreeAtelier() {
  // Lien « photos de demonstration » visible seulement avec ?demo=1 dans l'adresse
  document.querySelectorAll("#atelier .lien").forEach(l => l.style.display = location.search.includes("demo") ? "" : "none");
  // Verification SIMPLE : pas de code defi ni de compteur (le conseiller regarde les photos)
  const simple = config.verification === "simple";
  const cprod = document.querySelector("#atelier .compteur-prod");
  if (cprod) cprod.style.display = simple ? "none" : "";
  const rl = roles(), dernier = rl[rl.length - 1] || { role: "produits", icone: "👜" };
  ROLES = rl.map(r => r.role);
  const mt = ((marque && marque.metiers) || []).find(x => x.id === (marque && marque.metier)) || {};
  const cpt = mt.compteur || {};
  $("cpt-fr").textContent = (cpt.icone || dernier.icone || "") + " " + ((PRIM_AR ? cpt.ar : cpt.fr) || "");
  $("cpt-ar").textContent = (marque.rtl_secondaire ? cpt.ar : cpt.fr) || "";
  $("cpt-ar").style.display = cpt.fr || cpt.ar ? "" : "none";
  $("defi-txt").textContent = fmt(T.atelier_defi, { icone: dernier.icone, libelle: libelle(dernier, PRIM_AR) });
  $("defi-ar").textContent = fmt(T2.atelier_defi, { icone: dernier.icone, libelle: libelle(dernier, marque.rtl_secondaire) });
  if (!$("cases").children.length) {
    // roles photo du METIER (config/metiers.json) : plus de machine/tissus/produits en dur
    rl.forEach((r, i) => {
      const c = document.createElement("label"); c.className = "case"; c.id = "case" + i;
      c.innerHTML = `${r.icone}<span>${esc(libelle(r, PRIM_AR))}</span><input type="file" accept="image/*" capture="environment">`;
      c.querySelector("input").onchange = (e) => prendre(i, e.target.files[0]);
      $("cases").appendChild(c);
    });
  }
  if (simple) { $("defi").style.display = "none"; return; }   // pas de code defi a faire apparaitre
  if (/^\d+$/.test($("code-defi").textContent)) return;   // garder le meme code si on revient reprendre une photo
  try {
    const d = await (await fetch("/v1/defi/" + UID, { headers: auth() })).json();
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
  $("reessayer").style.display = "none"; $("reprendre").textContent = T.verif_reprendre || "";
  if (!demo && !posPhotos) posPhotos = await position();
  const fd = new FormData(); fd.append("uid", UID); fd.append("demo", demo);
  fd.append("besoin", besoin);                        // le besoin guide la verification des photos
  if (!demo) {
    photos.forEach((p, i) => { if (p) fd.append("photos", p, ROLES[i] + ".jpg"); });
    if (blobVideo) fd.append("video", blobVideo, "atelier." + (blobVideo.type.includes("mp4") ? "mp4" : "webm"));
    if (posPhotos) { fd.append("lat", posPhotos.lat); fd.append("lon", posPhotos.lon); }
    fd.append("heure_ms", heurePhotos || Date.now());
    if (config.verification !== "simple") fd.append("produits", nbProduits);   // pas de compteur en mode simple
  }
  const debut = Date.now();
  try { resultat = await (await fetch("/v1/demande", { method: "POST", headers: auth(), body: fd })).json(); }
  catch (e) { toast(T.toast_connexion || ""); va("atelier"); return; }
  // Le dossier n'est PAS envoye a l'agent tant que la verification n'est pas concluante :
  //  - analyse IA indisponible (quota / reseau) -> on ne cree RIEN, on propose de reessayer ;
  //  - une photo ne montre pas ce que la cliente demande -> on demande de la reprendre.
  if (resultat.indisponible) {
    $("alerte-code").innerHTML = `<div>${esc(T.verif_indisponible || "")}</div><div class="ar">${esc(T2.verif_indisponible || "")}</div>`;
    $("alerte-code").style.display = "block"; $("reessayer").style.display = "block"; vibre(60);
    return;
  }
  if ((resultat.a_reprendre || []).length) {
    const r = resultat.a_reprendre[0], i = ROLES.indexOf(r.role), k = i >= 0 ? i : ROLES.length - 1;
    const role = roles()[k] || dernier;
    roleAReprendre = ROLES[k] || r.role;
    const vP = { objet: libelle(role, PRIM_AR), icone: role.icone, libelle: libelle(role, PRIM_AR) };
    const vS = { objet: libelle(role, marque.rtl_secondaire), icone: role.icone, libelle: libelle(role, marque.rtl_secondaire) };
    $("alerte-code").innerHTML = `<div>${esc(fmt(T.verif_photo_ko, vP))}</div><div class="ar">${esc(fmt(T2.verif_photo_ko, vS))}</div>`;
    $("alerte-code").style.display = "block"; $("reprendre").style.display = "block"; vibre(60);
    return;
  }
  setTimeout(() => {
    resultat.controles.forEach((c, i) => {
      const d = document.createElement("div"); d.className = "coche" + (c.ok ? "" : " ko");
      d.innerHTML = `<b>${c.ok ? "✓" : "!"}</b>${esc(c.court)}`; $("coches").appendChild(d);
      setTimeout(() => { d.classList.add("vu"); vibre(15); }, 150 + i * 600);
    });
    $("mode-vision").textContent = (config.verification === "simple" || resultat.mode_vision === "simple") ? ""
      : resultat.mode_vision === "reelle" ? (T.verif_mode_reelle || "")
      : resultat.mode_vision === "indisponible" ? (T.verif_mode_indispo || "") + (resultat.erreur_vision ? " — " + resultat.erreur_vision : "")
      : (T.verif_mode_demo || "");
    const fin = 300 + resultat.controles.length * 600;
    setTimeout(() => {
      if ((resultat.inventaire || []).length)
        $("vu-ia").innerHTML = `<span class="t">${esc(T.verif_vu_titre || "")}</span>` +
          resultat.inventaire.map(i => `<span>${esc(i.article)} × ${Math.round(i.quantite || 0)}</span>`).join("");
      const df = resultat.defi;
      const manqueCode = df && !df.reussi && !resultat.photos_demo && resultat.mode_vision === "reelle";
      const toutOK = (resultat.controles || []).every(c => c.ok) && !manqueCode;
      if (toutOK) {                                                                  // tout est ✓ : dossier chez le conseiller
        setTimeout(attendreConseiller, 700);
      } else if (manqueCode) {                                                        // code absent : on propose de reprendre la photo
        roleAReprendre = ROLES[ROLES.length - 1];                                     // le code est ecrit sur la derniere photo
        $("reprendre").textContent = T.verif_rep_photo_code || "";
        $("alerte-code").innerHTML = `<div>${esc(fmt(T.verif_code_absent, { code: df.code }))}</div>
          <div class="ar">${esc(fmt(T2.verif_code_absent, { code: df.code }))}</div>`;
        $("alerte-code").style.display = "block"; $("reprendre").style.display = "block";
        $("voir-offre").style.display = "block";
        $("voir-offre").classList.add("lien"); $("voir-offre").classList.remove("btn");
        $("voir-offre").textContent = T.verif_continue_quand_meme || "";
        vibre(60);
      } else {                                                                        // un "!" : on reste et on montre le bouton Continuer
        $("voir-offre").style.display = "block";
        $("voir-offre").classList.add("btn"); $("voir-offre").classList.remove("lien");
        $("voir-offre").textContent = T.verif_continuer || "";
      }
    }, fin);
  }, Math.max(0, 1500 - (Date.now() - debut)));
}

function reprendrePhoto() {
  const i = ROLES.indexOf(roleAReprendre), k = i >= 0 ? i : ROLES.length - 1;   // on refait seulement la photo concernee
  photos[k] = null;
  const c = $("case" + k); c.classList.remove("ok"); const im = c.querySelector("img"); if (im) im.remove();
  c.querySelector("input").value = "";
  $("verifier").disabled = true;
  va("atelier");                                       // entreeAtelier garde le MEME code defi
}

// ---------------- 4. Offre ----------------
// Apres la verification : le dossier part chez le conseiller, la cliente attend sa decision.
function attendreConseiller() {
  va("attente"); joue("verification");
  suivreDecision(resultat.audit_id);      // le suivi continue en arriere-plan
  retourAuto = setTimeout(retourCompte, 3000);
}
// L'offre ne s'affiche qu'APRES l'accord du conseiller (la cliente accepte et signe ensuite).
function montrerOffre() {
  const o = resultat.offre;
  const inst = (config && config.institution) || {};
  if (inst.produit === "micro-assurance") {          // personnalisation : micro-assurance du stock
    const stock = resultat.stock_estime || o.montant;
    $("o-tete").textContent = R(T.offre_stock_tete || "");
    $("o-tete-ar").textContent = R(T2.offre_stock_tete || "");
    $("l-mois").style.display = "none"; $("l-duree").style.display = "none";
    $("l-rythme").style.display = "none";
    $("l-prime").querySelector("span").textContent = T.offre_prime || "";
    $("o-prime").textContent = o.prime + " DT / mois";
    va("offre");
    compteur($("m-offre"), 0, stock, 1300, v => Math.round(v).toLocaleString("fr-FR"));
    setTimeout(() => joue("resume"), 900);
    return;
  }
  $("o-mois").textContent = "≈ " + o.mensualite + " DT";
  $("o-duree").textContent = fmt(T.offre_mois, { n: o.duree });
  $("o-prime").textContent = o.prime + " DT / mois";
  if (o.rythme) { $("o-rythme").textContent = fmt(T.offre_par_vente, { pct: o.rythme.pourcentage }); $("l-rythme").style.display = "flex"; }
  else $("l-rythme").style.display = "none";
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
    toast(T.toast_micro_signer || ""); return;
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
  } catch (e) { toast(T.toast_micro_autorise || ""); }
}

// ---------------- 6. Acceptation, attente, succes ----------------
// Suivi de la decision du conseiller (toutes les 2 s), quel que soit l'ecran ou se trouve la cliente
const DECISIONS = {
  refuse: ["conseiller_refuse_titre", "conseiller_refuse_sous"],
  visite: ["conseiller_visite_titre", "conseiller_visite_sous"],
};
function suivreDecision(id) {
  clearInterval(suivi);
  suivi = setInterval(async () => {
    let s; try { s = await (await fetch(`/v1/demande/${id}`, { headers: auth() })).json(); } catch (e) { return; }
    if (!s.decision) return;
    clearInterval(suivi);
    if (s.decision === "valide") { montrerOffre(); return; }   // offre approuvee : a elle de l'accepter et signer
    const [kt, ks] = DECISIONS[s.decision] || DECISIONS.refuse;
    $("c-titre").textContent = R(T[kt] || "");
    $("c-ar").textContent = R(T2[kt] || "");
    $("c-ar").style.direction = marque.rtl_secondaire ? "rtl" : "ltr";
    $("c-petit").textContent = R(T[ks] || "");
    $("c-icone").textContent = s.decision === "visite" ? "🚗" : "📞";
    va("conseiller"); vibre([60, 40, 60]); dire(PRIM_AR ? (T[kt] || "") : (T2[kt] || ""));
    retourAuto = setTimeout(retourCompte, 4000);   // puis retour automatique a l'accueil
  }, 2000);
}
async function accepter(avecSignature) {
  const fd = new FormData(); fd.append("transcription", texteSignature || "");
  if (avecSignature && blobSignature) fd.append("signature", blobSignature, "signature." + (blobSignature.type.includes("mp4") ? "mp4" : "webm"));
  let s = null;
  try {
    const r = await fetch(`/v1/demande/${resultat.audit_id}/accepter`, { method: "POST", headers: auth(), body: fd });
    s = await r.json();
  } catch (e) { /* pas de reponse : on garde les valeurs locales */ }
  // L'offre etait deja approuvee par le conseiller : l'acceptation verse l'argent sur son wallet.
  succes({ montant: resultat.offre.montant, solde: (s && s.solde != null) ? s.solde : compte.solde });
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
  retourAuto = setTimeout(retourCompte, 5000);           // retour automatique a l'accueil apres 5 s
}
async function retourCompte() {
  clearTimeout(retourAuto);
  const avant = compte ? compte.solde : 0;
  let c; try { c = await (await fetch("/v1/compte/" + UID, { headers: auth() })).json(); } catch (e) { c = compte; }
  compte = c; majBadge(c.non_lues || 0);
  afficheCompte(avant, c.solde !== avant); va("compte");
  const n = (c.notifications || [])[0];
  if (n && n.id !== dernierNotifId) { dernierNotifId = n.id; montreBanniere(n); }
}

// ---------------- Video-preuve de l'atelier (regardee par le conseiller) ----------------
function entreeVideo() {
  $("live-video").textContent = "";
  if (!(navigator.mediaDevices && window.MediaRecorder && window.isSecureContext)) $("rec-video").style.opacity = .35;
  if (blobVideo) {                                   // une video a deja ete tournee : on remontre l'apercu
    const ap = $("apercu-video"); ap.src = URL.createObjectURL(blobVideo); ap.style.display = "block";
    $("garder-video").style.display = "block"; $("rec-video").classList.remove("on"); $("rec-video").textContent = "✓";
  }
}
async function recVideo() {
  if (!(navigator.mediaDevices && window.MediaRecorder && window.isSecureContext)) { toast(T.video_indispo || ""); return; }
  if (enrVideo && enrVideo.state === "recording") { enrVideo.stop(); return; }
  try {
    fluxVideo = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: true });
    morceauxVideo = []; enrVideo = new MediaRecorder(fluxVideo);
    enrVideo.ondataavailable = (e) => { if (e.data && e.data.size) morceauxVideo.push(e.data); };
    enrVideo.onstop = () => {
      fluxVideo.getTracks().forEach(t => t.stop());
      blobVideo = new Blob(morceauxVideo, { type: enrVideo.mimeType || "video/webm" });
      const ap = $("apercu-video"); ap.src = URL.createObjectURL(blobVideo); ap.style.display = "block";
      $("rec-video").classList.remove("on"); $("rec-video").textContent = "✓";
      $("garder-video").style.display = "block"; vibre(60);
    };
    enrVideo.start(); $("rec-video").classList.add("on"); $("rec-video").textContent = "⏹"; $("live-video").textContent = "…";
    setTimeout(() => { if (enrVideo.state === "recording") enrVideo.stop(); }, 12000);   // 12 s maximum
  } catch (e) { toast(T.video_indispo || ""); }
}
function garderVideo() {
  videoFaite = !!blobVideo;
  tToast(videoFaite ? "video_faite" : "video_indispo");
  const b = $("btn-video"), cle = videoFaite ? "video_faite" : "video_ajouter";
  if (b) { b.dataset.main = cle; if (T[cle] != null) b.textContent = R(T[cle]); }
  va("atelier");
}

// ---------------- Connexion par empreinte (WebAuthn / passkeys) ----------------
// La cle privee reste dans le telephone ; le serveur ne garde qu'une cle publique.
function b64u(octets) {
  let s = ""; const b = new Uint8Array(octets);
  for (let i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}
function deB64u(txt) {
  let s = String(txt).replace(/-/g, "+").replace(/_/g, "/"); s += "=".repeat((4 - s.length % 4) % 4);
  const bin = atob(s), b = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) b[i] = bin.charCodeAt(i);
  return b;
}
function empreinteSupportee() { return !!(window.PublicKeyCredential && navigator.credentials && window.isSecureContext); }
async function verifieEmpreinte() {
  const act = $("btn-activer-empreinte"), ent = $("btn-empreinte");
  if (!empreinteSupportee()) { if (act) act.style.display = "none"; if (ent) ent.style.display = "none"; return; }
  let e = {}; try { e = await (await fetch("/v1/webauthn/etat/" + UID)).json(); } catch (x) {}
  if (act) act.style.display = e.active ? "none" : "";      // propose d'activer si ce n'est pas deja fait
  if (ent) ent.style.display = e.active ? "" : "none";      // propose d'entrer si une empreinte existe
}
async function entrerEmpreinte() {
  if (!empreinteSupportee()) { tToast("empreinte_indispo"); return; }
  let opt;
  try { opt = await (await fetch("/v1/webauthn/login/options", { method: "POST", headers: { "Content-Type": "application/json" },
                                                                  body: JSON.stringify({ uid: UID }) })).json(); }
  catch (e) { tToast("empreinte_annule"); return; }
  if (!opt || !opt.challenge) { tToast("empreinte_annule"); return; }
  const pk = { ...opt, challenge: deB64u(opt.challenge),
               allowCredentials: (opt.allowCredentials || []).map(c => ({ ...c, id: deB64u(c.id) })) };
  let cred;
  try { cred = await navigator.credentials.get({ publicKey: pk }); }
  catch (e) { console.error("WebAuthn get:", e); toast((T.empreinte_annule || "") + " — " + ((e && e.name) || "?")); return; }
  const corps = { uid: UID, id: cred.id, rawId: b64u(cred.rawId), type: cred.type,
                  response: { clientDataJSON: b64u(cred.response.clientDataJSON),
                              authenticatorData: b64u(cred.response.authenticatorData),
                              signature: b64u(cred.response.signature),
                              userHandle: cred.response.userHandle ? b64u(cred.response.userHandle) : null },
                  clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {} };
  let r;
  try { r = await (await fetch("/v1/webauthn/login/verify", { method: "POST", headers: { "Content-Type": "application/json" },
                                                               body: JSON.stringify(corps) })).json(); }
  catch (e) { tToast("empreinte_annule"); return; }
  if (!r || !r.jeton) { tToast("empreinte_annule"); return; }
  apresConnexion(r.jeton);
}
async function activerEmpreinte() {
  if (!empreinteSupportee() || !jeton) { tToast("empreinte_indispo"); return; }
  let opt;
  try { opt = await (await fetch("/v1/webauthn/register/options", { method: "POST", headers: { ...auth(), "Content-Type": "application/json" },
                                                                    body: JSON.stringify({ uid: UID }) })).json(); }
  catch (e) { tToast("empreinte_annule"); return; }
  if (!opt || !opt.challenge) { tToast("empreinte_annule"); return; }
  const pk = { ...opt, challenge: deB64u(opt.challenge),
               user: { ...opt.user, id: deB64u(opt.user.id) },
               excludeCredentials: (opt.excludeCredentials || []).map(c => ({ ...c, id: deB64u(c.id) })) };
  let cred;
  try { cred = await navigator.credentials.create({ publicKey: pk }); }
  catch (e) { console.error("WebAuthn create:", e); toast((T.empreinte_annule || "") + " — " + ((e && e.name) || "?")); return; }
  const corps = { uid: UID, id: cred.id, rawId: b64u(cred.rawId), type: cred.type,
                  response: { clientDataJSON: b64u(cred.response.clientDataJSON),
                              attestationObject: b64u(cred.response.attestationObject) },
                  clientExtensionResults: cred.getClientExtensionResults ? cred.getClientExtensionResults() : {} };
  let r = {};
  try { r = await (await fetch("/v1/webauthn/register/verify", { method: "POST", headers: { ...auth(), "Content-Type": "application/json" },
                                                                  body: JSON.stringify(corps) })).json(); }
  catch (e) { tToast("empreinte_annule"); return; }
  if (r && r.ok) { tToast("empreinte_activee"); const b = $("btn-activer-empreinte"); if (b) b.style.display = "none"; }
  else tToast("empreinte_annule");
}
