/* Babyuret – veggskjermen. Store knapper, ett trykk. Ingen rammeverk, stier relative. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, attrs = {}, ...barn) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v;
      else if (k === "data") Object.assign(e.dataset, v);
      else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    for (const b of barn.flat(Infinity)) if (b != null && b !== false) e.append(b.nodeType ? b : document.createTextNode(b));
    return e;
  };
  const NS = "http://www.w3.org/2000/svg";
  const ikon = (navn) => {
    const s = document.createElementNS(NS, "svg");
    const u = document.createElementNS(NS, "use");
    u.setAttribute("href", `#i-${navn}`);
    s.append(u);
    return s;
  };

  let s = null;              // siste status fra serveren
  let sistTegnet = "";       // for å tegne knappene bare når noe er endret
  let opptatt = false;
  let toastTimer = null;
  let flaskeMl = 90;
  const sisteTrykk = {};     // knapp-id → tid, mot dobbeltregistrering på treg skjerm
  const DOBBEL_MS = 4000;

  // ------------------------------------------------------------ API
  async function api(sti, data) {
    const r = await fetch(sti, data ? { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data) } : { cache: "no-store" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.feil || "Noe gikk galt");
    return j;
  }

  async function oppdater() {
    try {
      s = await api("api/status");
      $("frakoblet").hidden = true;
      tegn();
    } catch (_) {
      $("frakoblet").hidden = false;
    }
  }

  // ------------------------------------------------------------ tid
  const kl = (iso) => new Date(iso).toLocaleTimeString("nb-NO", { hour: "2-digit", minute: "2-digit" });
  const sek = (iso) => Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  function varighet(x) {
    const m = Math.floor(x / 60), t = Math.floor(m / 60), r = m % 60;
    if (t) return r ? `${t} t ${r} min` : `${t} t`;
    return `${m} min`;
  }
  function siden(iso) {
    const x = sek(iso);
    return x < 60 ? "akkurat nå" : `${varighet(x)} siden`;
  }
  /** Stor tid: «1 t 05 min», eller «12 min 30 s» de første minuttene. */
  function stoppeklokke(x) {
    const t = Math.floor(x / 3600), m = Math.floor((x % 3600) / 60), ss = Math.floor(x % 60);
    if (t) return `${t} t <small>${String(m).padStart(2, "0")} min</small>`;
    if (m < 10) return `${m} min <small>${String(ss).padStart(2, "0")} s</small>`;
    return `${m} min`;
  }

  // ------------------------------------------------------------ tema
  function settTema() {
    if (!s) return;
    const tema = s.tema === "auto" ? (s.natt ? "natt" : "lys") : s.tema;
    document.documentElement.dataset.tema = tema;
    document.querySelector('meta[name="theme-color"]').content = getComputedStyle(document.documentElement).getPropertyValue("--bg").trim();
  }

  // ------------------------------------------------------------ tegning
  function tegn() {
    settTema();
    $("navn").textContent = s.navn || "Babyuret";
    $("alder").textContent = s.alder || "";
    const nokkel = JSON.stringify({ ...s, naa: null });
    if (nokkel !== sistTegnet) {
      sistTegnet = nokkel;
      tegnKnapper();
      tegnForslag();
      tegnIDag();
    }
    tikk();
  }

  function sideNavn(side) { return side === "V" ? "venstre" : "høyre"; }

  /** Det som står på hver knapp, ut fra status. */
  function knappInnhold(k) {
    const st = s.siste || {};
    switch (k.id) {
      case "sovn": {
        if (s.tilstand === "sover") return { kl: "k-sovn", ikon: "sol", navn: "Våknet", sist: `Sovnet ${kl(s.siden)}`, aktiv: true,
          handling: "sovn_veksle" };
        return { kl: "k-sovn", ikon: "maane", navn: k.tekst, handling: "sovn_veksle",
          sist: st.sovn && st.sovn.slutt ? `Våknet ${kl(st.sovn.slutt)} · {siden:${st.sovn.slutt}}` : "" };
      }
      case "amming_v":
      case "amming_h": {
        const a = s.amming;
        if (a && a.detaljer.side === k.side) {
          return { kl: "k-mat", ikon: "hjerte", navn: k.tekst, merke: "Pågår", aktiv: true, sist: "Trykk når ferdig",
            handling: "amming_slutt" };
        }
        if (a) return { kl: "k-mat", ikon: "hjerte", navn: k.tekst, sist: "Bytt hit", handling: "amming_start", data: { side: k.side } };
        const neste = s.neste_side === k.side;
        const m = st.mat;
        return { kl: "k-mat", ikon: "hjerte", navn: k.tekst, merke: neste ? "Neste" : null, handling: "amming_start",
          data: { side: k.side }, sist: neste && m ? `Sist matet ${kl(m.start)} · {siden:${m.start}}` : "" };
      }
      case "flaske": {
        const m = st.mat;
        let sist = "";
        if (m) sist = m.detaljer.type === "flaske" ? `Sist ${m.detaljer.ml} ml ${kl(m.start)} · {siden:${m.start}}`
          : `Sist matet ${kl(m.start)} · {siden:${m.start}}`;
        return { kl: "k-mat", ikon: "flaske", navn: k.tekst, sist, flaske: true };
      }
      case "tiss":
        return { kl: "k-tiss", ikon: "draape", navn: k.tekst, handling: "tiss",
          sist: st.tiss ? `${kl(st.tiss.start)} · {siden:${st.tiss.start}}` : "" };
      case "baesj":
        return { kl: "k-baesj", ikon: "baesj", navn: k.tekst, handling: "baesj",
          sist: st.baesj ? `${kl(st.baesj.start)} · {siden:${st.baesj.start}}` : "" };
      case "begge":
        return { kl: "k-tiss", ikon: ["draape", "baesj"], navn: k.tekst, handling: "begge", sist: "" };
      default:
        return null;
    }
  }

  function tegnKnapper() {
    const boks = $("knapper");
    boks.replaceChildren(...s.knapper.map((k) => {
      const inn = knappInnhold(k);
      if (!inn) return null;
      const ikonBoks = Array.isArray(inn.ikon)
        ? el("span", { class: "knapp-ikon dobbel" }, inn.ikon.map((i) => el("span", { class: i === "baesj" ? "k-baesj" : "k-tiss" }, ikon(i))))
        : el("span", { class: "knapp-ikon" }, ikon(inn.ikon));
      const b = el("button", { class: `knapp ${k.storrelse} ${inn.kl}${inn.aktiv ? " aktiv" : ""}`, type: "button", data: { id: k.id } },
        ikonBoks,
        el("span", { class: "knapp-tekst" },
          el("span", { class: "knapp-navn" }, inn.navn),
          el("span", { class: "knapp-sist", data: { mal: inn.sist || "" } })),
        inn.merke ? el("span", { class: "merke" }, inn.merke) : null);
      trykkbar(b, () => inn.flaske ? aapneFlaske(b) : registrer(k.id, inn.handling, inn.data || {}, b));
      return b;
    }).filter(Boolean));
  }

  function tegnHelt() {
    const h = $("helt");
    const st = s.siste || {};
    const knapper = $("helt-knapper");
    let merke, ikonNavn, tid = "–", under = "";
    if (s.amming) {
      h.dataset.tilstand = "ammer";
      merke = `Ammer ${sideNavn(s.amming.detaljer.side)} side`;
      ikonNavn = "hjerte";
      tid = stoppeklokke(sek(s.amming.start));
      under = `Startet ${kl(s.amming.start)}`;
    } else if (s.tilstand === "sover") {
      h.dataset.tilstand = "sover";
      merke = "Sover";
      ikonNavn = "maane";
      tid = stoppeklokke(sek(s.siden));
      under = `Sovnet ${kl(s.siden)}`;
    } else {
      h.dataset.tilstand = "vaaken";
      merke = "Våken";
      ikonNavn = "sol";
      if (s.siden) { tid = stoppeklokke(sek(s.siden)); under = `Våknet ${kl(s.siden)}`; }
      if (st.mat) under += `${under ? " · " : ""}Sist matet ${kl(st.mat.start)}`;
    }
    $("helt-merke").textContent = merke;
    $("helt-tid").innerHTML = tid;
    $("helt-under").textContent = under;
    const ik = $("helt-ikon");
    if (ik.dataset.ikon !== ikonNavn) { ik.dataset.ikon = ikonNavn; ik.replaceChildren(ikon(ikonNavn)); }

    // Prognose
    const p = s.prognose, pr = $("helt-prognose");
    if (p && p.klar && !p.forbi) {
      pr.hidden = false;
      pr.textContent = `${p.type === "vaakner" ? "Våkner trolig" : "Neste lur ca."} ${kl(p.fra)}–${kl(p.til)}`;
    } else pr.hidden = true;

    // Bytt side / Ferdig mens det ammes
    const vil = s.amming ? "ammer" : "";
    if (knapper.dataset.vis !== vil) {
      knapper.dataset.vis = vil;
      knapper.replaceChildren();
      if (s.amming) {
        const bytt = el("button", { class: "hk", type: "button" }, ikon("bytt"), "Bytt side");
        const ferdig = el("button", { class: "hk fyll", type: "button" }, ikon("stopp"), "Ferdig");
        trykkbar(bytt, () => registrer("bytt", "amming_bytt", {}, null));
        trykkbar(ferdig, () => registrer("ferdig", "amming_slutt", {}, null));
        knapper.append(bytt, ferdig);
      }
    }
  }

  function tegnForslag() {
    const f = s.forslag;
    $("forslag").hidden = !f || s.tilstand !== "sover";
    if (f) $("forslag-tekst").textContent = `Våknet kl. ${kl(f.tid)}?`;
  }
  document.querySelectorAll("#forslag button").forEach((b) => trykkbar(b, async () => {
    if (!s.forslag || opptatt) return;
    opptatt = true;
    try {
      const r = await api(`api/lyd/forslag/${s.forslag.id}`, { svar: b.dataset.svar });
      s = r.status; tegn(); visToast(r.melding);
    } catch (e) { visToast(e.message); } finally { opptatt = false; }
  }));

  function tegnIDag() {
    const boks = $("i-dag");
    boks.hidden = !s.vis_i_dag;
    if (!s.vis_i_dag) return;
    const d = s.i_dag;
    const tall = [
      ["k-sovn", varighet(d.sovn_sek), d.lurer ? `søvn · ${d.lurer} ${d.lurer === 1 ? "lur" : "lurer"}` : "søvn"],
      ["k-mat", String(d.maltider), d.ml ? `måltider · ${d.ml} ml` : (d.maltider === 1 ? "måltid" : "måltider")],
      ["k-tiss", String(d.tiss), "tiss"],
      ["k-baesj", String(d.baesj), "bæsj"],
    ];
    $("i-dag-tall").replaceChildren(...tall.map(([k, v, t]) => el("div", { class: `tall ${k}` }, el("b", {}, v), el("span", {}, t))));
  }

  /** Oppdaterer klokka og alle «… siden» uten å tegne knappene på nytt. */
  function tikk() {
    $("klokke").textContent = new Date().toLocaleTimeString("nb-NO", { hour: "2-digit", minute: "2-digit" });
    if (!s) return;
    tegnHelt();
    document.querySelectorAll(".knapp-sist").forEach((e) => {
      const t = e.dataset.mal.replace(/\{siden:([^}]+)\}/g, (_, iso) => siden(iso));
      if (e.textContent !== t) e.textContent = t;
    });
  }

  // ------------------------------------------------------------ trykk
  /** Viser trykket med en gang (treg skjerm), og kjører handlingen på klikk. */
  function trykkbar(knapp, fn) {
    const av = () => knapp.classList.remove("trykket");
    knapp.addEventListener("pointerdown", () => knapp.classList.add("trykket"));
    knapp.addEventListener("pointerup", () => setTimeout(av, 120));
    knapp.addEventListener("pointercancel", av);
    knapp.addEventListener("pointerleave", av);
    knapp.addEventListener("click", (e) => { e.preventDefault(); fn(); });
  }

  async function registrer(id, handling, data, knapp) {
    if (opptatt) return;
    const naa = Date.now();
    if (sisteTrykk[id] && naa - sisteTrykk[id] < DOBBEL_MS) { visToast("Allerede registrert"); return; }
    sisteTrykk[id] = naa;
    opptatt = true;
    if (knapp) knapp.classList.add("venter");
    try {
      const r = await api("api/registrer", { handling, ...data });
      s = r.status;
      tegn();
      const ny = document.querySelector(`.knapp[data-id="${id}"]`);
      if (ny) { ny.classList.add("ok"); setTimeout(() => ny.classList.remove("ok"), 1200); }
      visToast(r.melding, r.angre);
    } catch (e) {
      delete sisteTrykk[id];
      if (knapp) knapp.classList.remove("venter");
      visToast(e.message);
    } finally {
      opptatt = false;
    }
  }

  // ------------------------------------------------------------ flaske
  function aapneFlaske() {
    flaskeMl = s.standard_ml || 90;
    tegnFlaske();
    $("flaske-lag").hidden = false;
  }
  function tegnFlaske() {
    $("ml-tall").textContent = String(flaskeMl);
    $("ml-valg").replaceChildren(...s.flaske_valg.map((ml) => {
      const b = el("button", { type: "button", class: ml === flaskeMl ? "valgt" : "" }, `${ml}`);
      trykkbar(b, () => { flaskeMl = ml; tegnFlaske(); });
      return b;
    }));
  }
  trykkbar($("ml-minus"), () => { flaskeMl = Math.max(10, flaskeMl - 10); tegnFlaske(); });
  trykkbar($("ml-pluss"), () => { flaskeMl = Math.min(400, flaskeMl + 10); tegnFlaske(); });
  trykkbar($("flaske-avbryt"), () => { $("flaske-lag").hidden = true; });
  trykkbar($("flaske-ok"), () => {
    $("flaske-lag").hidden = true;
    registrer("flaske", "flaske", { ml: flaskeMl }, document.querySelector('.knapp[data-id="flaske"]'));
  });
  $("flaske-lag").addEventListener("click", (e) => { if (e.target === $("flaske-lag")) $("flaske-lag").hidden = true; });

  // ------------------------------------------------------------ toast og angre
  let angreData = null;
  function visToast(tekst, angre = null) {
    clearTimeout(toastTimer);
    angreData = angre;
    $("toast-tekst").textContent = tekst;
    $("toast-angre").hidden = !angre;
    $("toast").hidden = false;
    toastTimer = setTimeout(() => { $("toast").hidden = true; angreData = null; }, angre ? 20000 : 3500);
  }
  trykkbar($("toast-angre"), async () => {
    if (!angreData || opptatt) return;
    opptatt = true;
    try {
      const r = await api("api/angre", angreData);
      for (const k of Object.keys(sisteTrykk)) delete sisteTrykk[k];
      s = r.status; tegn(); visToast(r.melding);
    } catch (e) { visToast(e.message); } finally { opptatt = false; }
  });

  // ------------------------------------------------------------ oppstart
  oppdater();
  setInterval(tikk, 1000);
  setInterval(() => { if (!document.hidden && !opptatt) oppdater(); }, 4000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) oppdater(); });
})();
