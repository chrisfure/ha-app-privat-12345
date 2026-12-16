/* Stjerneboka – barnesiden på veggskjermen. Ingen rammeverk, stier relative. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const el = (tag, attrs = {}, ...barn) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v;
      else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    for (const b of barn.flat(Infinity)) if (b != null && b !== false) e.append(b.nodeType ? b : document.createTextNode(b));
    return e;
  };
  const NS = "http://www.w3.org/2000/svg";
  // Stjernen tegnes direkte i siden (ikke som <img>), så skjermen ikke blander bildene.
  function stjerne(klasse) {
    const s = document.createElementNS(NS, "svg");
    s.setAttribute("viewBox", "0 0 100 100");
    s.setAttribute("class", klasse);
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", "M50 4 L63 34 L96 37 L71 59 L78 92 L50 75 L22 92 L29 59 L4 37 L37 34 Z");
    p.setAttribute("fill", "#ffd23f");
    p.setAttribute("stroke", "#3a2e5c");
    p.setAttribute("stroke-width", "6");
    p.setAttribute("stroke-linejoin", "round");
    const g = document.createElementNS(NS, "path");
    g.setAttribute("d", "M50 18 L56 32");
    g.setAttribute("stroke", "#fff6c2");
    g.setAttribute("stroke-width", "6");
    g.setAttribute("stroke-linecap", "round");
    s.append(p, g);
    return s;
  }
  const FARGEKODE = { rosa: "#ff5fa2", blaa: "#3d8bff", lilla: "#9b5de5", gronn: "#2ecc71", oransje: "#ff9f1c", gul: "#ffd23f" };
  const OKT_IKON = { morgen: "☀️", dag: "🌤️", kveld: "🌙" };

  // Hvilket barn denne skjermen viser: ?barn=Navn i adressen, ellers valget i velgeren (huskes på enheten).
  // Veggskjermen viser siden i en popup (iframe) og får ingen velger – der vises alle.
  const iPopup = window.self !== window.top;
  const fraAdresse = new URLSearchParams(location.search).get("barn");
  let valgt = fraAdresse || "";
  if (!fraAdresse && !iPopup) { try { valgt = localStorage.getItem("stjerneboka_barn") || ""; } catch (_) { valgt = ""; } }
  const erValgt = (navn) => !valgt || valgt.toLowerCase() === String(navn).toLowerCase();

  function tegnVelger() {
    const v = $("velger");
    const alle = (status?.barn || []).filter((b) => b.rutiner.length || b.hjelpe.length || (b.engang || []).length);
    if (iPopup || fraAdresse || status?.barn.length < 2) { v.hidden = true; return; }
    v.hidden = false;
    // På mobil er det for trangt til begge barna samtidig: vis ett om gangen
    const smal = window.innerWidth < 600;
    if (smal && !valgt && status.barn.length) valgt = (alle[0] || status.barn[0]).navn;
    const knapp = (navn, tekst) => el("button", { class: `velg${(valgt || "") === navn ? " på" : ""}`, type: "button",
      onclick: () => { valgt = navn; try { localStorage.setItem("stjerneboka_barn", navn); } catch (_) { /* privat modus */ }
        sistTegnet = ""; tegn(); } }, tekst);
    v.replaceChildren(...(smal ? [] : [knapp("", "Alle")]), ...status.barn.map((b) => knapp(b.navn, `${b.emoji || ""} ${b.navn}`)));
    if (!alle.length) v.hidden = true;
  }

  let status = null;
  let sett = null;          // feiringer vi allerede har vist
  let opptatt = false;
  let toastTimer = null;
  let feirer = false;
  const feirKo = [];

  async function api(sti, data) {
    const r = await fetch(sti, data ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) } : {});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) { const e = new Error(j.feil || "Noe gikk galt"); e.sperret = !!j.sperret; throw e; }
    return j;
  }

  function bildeFor(b) {
    const [art, verdi] = [b.split(":")[0], b.slice(b.indexOf(":") + 1)];
    if (art === "emoji") return el("span", { class: "emoji" }, verdi);
    const src = art === "innebygd" ? `static/bilder/${verdi}.png?v=1` : `bilder/${verdi}`;
    return el("img", { src, alt: "", draggable: "false" });
  }

  function flis(barn, o) {
    const knapp = el("button", { class: `flis${o.ferdig ? " ferdig" : ""}${o.venter ? " venter" : ""}`, type: "button",
      onclick: () => trykk(barn, o) },
      el("div", { class: "bilde" }, bildeFor(o.bilde)),
      el("div", { class: "navn" }, o.navn));
    if (o.type !== "rutine") knapp.append(el("div", { class: "poeng" }, "⭐".repeat(o.poeng)));
    if (o.penger && status.ukepenger) knapp.append(el("div", { class: "penger" }, "💰"));
    if (o.maks_per_dag > 1) knapp.append(el("div", { class: "antall" }, `${o.brukt_i_dag}/${o.maks_per_dag}`));
    else if (o.fri && o.antall_i_dag) knapp.append(el("div", { class: "antall" }, `×${o.antall_i_dag}`));
    if (o.ferdig) knapp.append(stjerne("stor-stjerne"));
    if (o.venter) knapp.append(el("div", { class: "vent" }, "⏳ Venter på voksen"));
    // Aktive oppgaver «rister» litt innimellom – hver flis i sin egen takt
    if (!o.ferdig && !o.venter) {
      // Lite kryss: fjern oppgaven for i dag (gir ingen stjerne, men stopper ikke feiringen)
      knapp.append(el("span", { class: "hopp", role: "button", "aria-label": "Fjern for i dag", onclick: (e) => {
        e.stopPropagation();
        hoppOver(barn, o);
      } }, "✕"));
      knapp.classList.add("aktiv");
      knapp.style.animationDelay = `${(Math.random() * 7).toFixed(2)}s`;
      knapp.style.animationDuration = `${(6.5 + Math.random() * 2.5).toFixed(2)}s`;
    }
    return knapp;
  }

  // Liten flis til «Etterpå» og «Hjelpe til»
  function minifllis(barn, o, klasse = "") {
    const k = el("button", { class: `mini ${klasse}${o.venter ? " venter" : ""}${o.ferdig ? " ferdig" : ""}`, type: "button",
      onclick: () => trykk(barn, o) },
      el("div", { class: "bilde" }, bildeFor(o.bilde)),
      el("div", { class: "navn" }, o.navn));
    if (o.type !== "rutine") k.append(el("div", { class: "poeng" }, "⭐".repeat(o.poeng)));
    if (o.venter) k.append(el("div", { class: "vent" }, "⏳"));
    if (o.ferdig) k.append(stjerne("mini-stjerne"));
    return k;
  }

  // Stor flis for det barnet skal gjøre nå
  function naaFlis(barn, o) {
    return el("button", { class: "naa", type: "button", onclick: () => trykk(barn, o) },
      el("div", { class: "bilde" }, bildeFor(o.bilde)),
      el("div", { class: "navn" }, o.navn));
  }

  // Stjernestien: én plass per rutine – stjerne når den er gjort
  function sti(rutiner) {
    const ferdige = rutiner.filter((o) => o.ferdig).length;
    return el("div", { class: "sti" },
      rutiner.map((o) => o.ferdig ? stjerne("sti-stjerne") : el("span", { class: `sti-plass${o.venter ? " venter" : ""}` }, o.venter ? "⏳" : "")),
      el("span", { class: "sti-tekst" }, `${ferdige} av ${rutiner.length}`));
  }

  // En engangsoppgave vises alene – stort bilde, ingenting annet å velge mellom
  function engangDel(b) {
    const [forst, ...resten] = b.engang;
    const stort = el("button", { class: `naa engang${forst.venter ? " venter" : ""}`, type: "button", onclick: () => trykk(b, forst) },
      el("div", { class: "bilde" }, bildeFor(forst.bilde)),
      el("div", { class: "engang-tekst" },
        el("div", { class: "navn" }, forst.navn),
        el("div", { class: "engang-stjerner" }, Array.from({ length: forst.poeng || 1 }, () => stjerne("engang-stjerne"))),
        forst.venter ? el("div", { class: "engang-vent" }, "⏳ En voksen sjekker") : null));
    const del = el("section", { class: `barn farge-${b.farge}` },
      el("div", { class: "barn-topp" },
        el("div", { class: "barn-navn" }, `${b.emoji ? b.emoji + " " : ""}${b.navn}`),
        el("div", { class: "barn-stjerner" }, stjerne("stj"), String(b.stjerner_i_dag))),
      el("div", { class: "plan-naa" }, el("div", { class: "etikett" }, "📸 Ny oppgave"), stort));
    if (resten.length) {
      del.append(el("div", { class: "plan-etterpa" }, el("div", { class: "etikett" }, "Etterpå"),
        el("div", { class: "etterpa-liste" }, resten.map((o) => minifllis(b, o)))));
    }
    return del;
  }

  // Alle bildene like store, ferdige får stor stjerne
  function rutenettDel(b) {
    const statustekst = b.alt_ferdig ? "🌟 Alt ferdig – bra jobba!"
      : b.mangler.length ? `👉 Igjen: ${b.mangler.join(", ").toLowerCase()}` : "💪 Vil du hjelpe til?";
    const del = el("section", { class: `barn farge-${b.farge}` },
      el("div", { class: "barn-topp" },
        el("div", { class: "barn-navn" }, `${b.emoji ? b.emoji + " " : ""}${b.navn}`),
        gjortStripe(b),
        el("div", { class: "barn-stjerner" }, stjerne("stj"), String(b.stjerner_i_dag))),
      el("div", { class: `barn-status${b.alt_ferdig ? " ferdig" : ""}` }, statustekst));
    // Oppgaver som er brukt opp (gjort, eller nådd grensen for i dag) tas bort fra skjermen
    // Alt i ett rutenett som fyller barnets halvdel; hjelpeoppgaver får stiplet kant
    const fliser = [...b.rutiner.filter((o) => !o.ferdig).map((o) => flis(b, o)),
      ...b.hjelpe.filter((o) => !o.ferdig).map((o) => { const f = flis(b, o); f.classList.add("hjelp"); return f; })];
    if (fliser.length) del.append(el("div", { class: "rutenett fyll" }, fliser));
    else {
      // Ingenting igjen: stor feiring som fyller hele feltet
      del.querySelector(".barn-status").hidden = true;
      const n = Math.max(0, b.stjerner_i_dag || 0);
      del.append(el("div", { class: "ferdig-flate" },
        el("div", { class: "ferdig-ikon-stor" }, b.alt_ferdig ? (OKT_IKON[status.okt] || "🌟") : "😊"),
        el("div", { class: "ferdig-tittel" }, b.alt_ferdig ? "Alt ferdig!" : "Ingenting å gjøre nå"),
        el("div", { class: "ferdig-under" }, b.alt_ferdig ? `Bra jobba, ${b.navn}!` : "Kom tilbake litt senere"),
        n ? el("div", { class: "ferdig-stjerner" }, Array.from({ length: Math.min(n, 10) }, (_, i) => {
          const st = stjerne("ferdig-stjerne"); st.style.animationDelay = `${i * 0.12}s`; return st; }),
          n > 10 ? el("span", { class: "ferdig-flere" }, `+${n - 10}`) : null) : null));
    }
    return del;
  }

  // Finn største flisstørrelse som får plass: prøv alle antall kolonner og velg den som gir størst bilder
  function tilpass() {
    const fyll = status && status.visning !== "na_etterpa";
    document.body.classList.toggle("fyll", !!fyll);
    // Nettbrett (ikke veggskjermen): barna side om side i stedet for over hverandre
    document.body.classList.toggle("side", !iPopup && window.innerWidth >= 600);
    if (!fyll) return;
    for (const g of document.querySelectorAll(".rutenett.fyll")) {
      const n = g.children.length;
      if (!n) continue;
      const W = g.clientWidth, H = g.clientHeight, gap = 14;
      const hoyde = (w) => { const f = Math.max(13, Math.min(38, w * 0.1)); return (w - 12) * 20 / 21 + 20 + 2.3 * f; };
      let best = { w: 0, c: 1 };
      for (let c = 1; c <= n; c++) {
        const r = Math.ceil(n / c);
        let lo = 0, hi = (W - gap * (c - 1)) / c;
        const radH = (H - gap * (r - 1)) / r;
        if (hoyde(hi) > radH) { for (let i = 0; i < 25; i++) { const m = (lo + hi) / 2; if (hoyde(m) > radH) hi = m; else lo = m; } hi = lo; }
        const w = hi;
        if (w > best.w) best = { w, c };
      }
      const w = Math.floor(Math.min(best.w, 460));
      g.style.gridTemplateColumns = `repeat(${best.c}, ${w}px)`;
      g.style.setProperty("--navn", `${Math.max(13, Math.min(38, w * 0.1))}px`);
      g.style.setProperty("--emoji", `${Math.round(w * 0.55)}px`);
    }
  }
  window.addEventListener("resize", () => tilpass());

  let sistTegnet = "";
  function tegn() {
    if (!status) return;
    // Tegn bare på nytt når noe faktisk er endret, så animasjonene ikke starter om igjen hvert 3. sekund
    const nokkel = JSON.stringify({ ...status, naa: null, feiringer: null });
    if (nokkel === sistTegnet) return;
    sistTegnet = nokkel;
    $("okt").textContent = `${OKT_IKON[status.okt] || "⭐"} ${status.okt_navn}`;
    const boks = $("barn");
    boks.replaceChildren();
    tegnVelger();
    const synlige = status.barn.filter((b) => erValgt(b.navn) && (b.rutiner.length || b.hjelpe.length || (b.engang || []).length));
    $("tom").hidden = synlige.length > 0;
    for (const b of synlige) {
      if ((b.engang || []).length) { boks.append(engangDel(b)); continue; }
      if (status.visning !== "na_etterpa") { boks.append(rutenettDel(b)); continue; }
      const del = el("section", { class: `barn farge-${b.farge}` },
        el("div", { class: "barn-topp" },
          el("div", { class: "barn-navn" }, `${b.emoji ? b.emoji + " " : ""}${b.navn}`),
          b.rutiner.length ? sti(b.rutiner) : null,
          el("div", { class: "barn-stjerner" }, stjerne("stj"), String(b.stjerner_i_dag))));
      if (b.rutiner.length) {
        const aapne = b.rutiner.filter((o) => !o.ferdig && !o.venter);
        const venter = b.rutiner.filter((o) => o.venter);
        const [naa, ...etterpa] = aapne;
        const plan = el("div", { class: "plan" });
        if (naa) {
          plan.append(el("div", { class: "plan-naa" }, el("div", { class: "etikett" }, "Nå"), naaFlis(b, naa)));
        } else {
          plan.append(el("div", { class: "plan-naa" }, el("div", { class: "etikett" }, venter.length ? "Nesten" : "Ferdig"),
            el("div", { class: "naa ferdig-kort" },
              el("div", { class: "ferdig-ikon" }, venter.length ? "⏳" : (OKT_IKON[status.okt] || "🌟")),
              el("div", { class: "navn" }, venter.length ? "En voksen sjekker" : "Alt ferdig – bra jobba!"))));
        }
        const resten = [...etterpa, ...venter];
        if (resten.length) {
          plan.append(el("div", { class: "plan-etterpa" }, el("div", { class: "etikett" }, "Etterpå"),
            el("div", { class: "etterpa-liste" }, resten.map((o) => minifllis(b, o)))));
        }
        del.append(plan);
      }
      if (b.hjelpe.length) {
        if (b.rutiner.length) {
          del.append(el("div", { class: "hjelpe" }, el("div", { class: "etikett" }, "💪 Vil du hjelpe til? Ekstra stjerner"),
            el("div", { class: "hjelpe-liste" }, b.hjelpe.map((o) => minifllis(b, o, "liten")))));
        } else {
          // Bare hjelpeoppgaver (f.eks. på dagtid): vanlig rutenett
          del.append(el("div", { class: "seksjon" }, "💪 Vil du hjelpe til?"));
          del.append(el("div", { class: "rutenett" }, b.hjelpe.map((o) => flis(b, o))));
        }
      }
      boks.append(del);
    }
    requestAnimationFrame(tilpass);
  }

  function toast(tekst, angreId) {
    $("toast-tekst").textContent = tekst;
    const k = $("toast-angre");
    k.hidden = !angreId;
    k.onclick = async () => {
      k.hidden = true;
      try { status = (await api("api/angre", { id: angreId })).status; marker(); tegn(); toast("Angret ↩︎"); }
      catch (e) { toast(e.message); }
    };
    $("toast").hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { $("toast").hidden = true; }, angreId ? 9000 : 4500);
  }

  /** Enkelt ja/nei-spørsmål med bilde, store knapper. Gir true/false. */
  function sporsmal(barn, bilde, tekst, ja, nei = "Nei") {
    return new Promise((ferdig) => {
      const lukk = (v) => { boks.remove(); ferdig(v); };
      const boks = el("div", { class: `temp-velger farge-${barn.farge}`, onclick: (e) => { if (e.target === boks) lukk(false); } },
        el("div", { class: "temp-kort sporsmal" },
          el("div", { class: "sporsmal-bilde" }, bildeFor(bilde)),
          el("div", { class: "temp-tittel" }, tekst),
          el("div", { class: "temp-rad" },
            el("button", { class: "temp-avbryt", onclick: () => lukk(false) }, nei),
            el("button", { class: "temp-ok", onclick: () => lukk(true) }, ja))));
      document.body.append(boks);
    });
  }

  async function hoppOver(barn, o) {
    if (!(await sporsmal(barn, o.bilde, `Ikke ${o.navn.toLowerCase()} nå?`, "Fjern for i dag"))) return;
    try {
      status = (await api("api/hopp", { barn_id: barn.id, oppgave_id: o.id })).status;
      marker(); tegn(); toast(`${o.navn} er fjernet for denne gang`);
    } catch (e) { toast(e.message); }
  }

  async function angreGjort(barn, g) {
    const tekst = g.status === "hoppet" ? `Ta tilbake ${g.navn.toLowerCase()}?` : `Angre ${g.navn.toLowerCase()}?`;
    if (!(await sporsmal(barn, g.bilde, tekst, g.status === "hoppet" ? "Ta tilbake" : "Angre"))) return;
    try { status = (await api("api/angre", { id: g.id })).status; marker(); tegn(); toast("Angret ↩︎"); }
    catch (e) { toast(e.message); }
  }

  // Små bilder øverst: det som er gjort i økta – trykk for å angre
  function gjortStripe(b) {
    const gjort = b.gjort || [];
    if (!gjort.length) return null;
    return el("div", { class: "gjort-stripe" }, gjort.map((g) => el("button", {
      class: `gjort ${g.status}`, type: "button", title: g.navn, onclick: () => angreGjort(b, g) },
      bildeFor(g.bilde),
      el("span", { class: "gjort-merke" }, g.status === "hoppet" ? "✕" : g.status === "venter" ? "⏳" : "⭐"))));
  }

  /** Stor, enkel temperaturvelger for barn: − / + i tideler. Gir tallet, eller null ved avbryt. */
  function velgTemperatur(barn, o) {
    return new Promise((ferdig) => {
      let verdi = 37.0;
      const tall = el("div", { class: "temp-tall" });
      const vis = () => {
        tall.textContent = `${verdi.toFixed(1).replace(".", ",")} °C`;
        tall.classList.toggle("feber", verdi >= 38);
      };
      const endre = (d) => { verdi = Math.round(Math.min(43, Math.max(34, verdi + d)) * 10) / 10; vis(); };
      const lukk = (v) => { boks.remove(); ferdig(v); };
      const knapp = (tekst, d, kl) => el("button", { class: `temp-knapp ${kl || ""}`, onclick: () => endre(d) }, tekst);
      const boks = el("div", { class: `temp-velger farge-${barn.farge}` },
        el("div", { class: "temp-kort" },
          el("div", { class: "temp-tittel" }, `${barn.navn}: ${o.navn}`),
          el("div", { class: "temp-hint" }, "Hva viste termometeret?"),
          el("div", { class: "temp-rad" }, knapp("−", -0.1), tall, knapp("+", 0.1)),
          el("div", { class: "temp-rad smaa" }, knapp("−1", -1, "liten"), knapp("+1", 1, "liten")),
          el("div", { class: "temp-rad" },
            el("button", { class: "temp-avbryt", onclick: () => lukk(null) }, "Avbryt"),
            el("button", { class: "temp-ok", onclick: () => lukk(verdi) }, "Ferdig ⭐"))));
      vis();
      document.body.append(boks);
    });
  }

  async function trykk(barn, o) {
    if (opptatt) return;
    if (o.ferdig || o.venter) {
      toast(o.venter ? "En voksen skal sjekke denne snart ⏳" : `${o.navn} er allerede ferdig ⭐`, o.angre_id);
      return;
    }
    let temperatur = null;
    if (o.spor_temperatur) {
      temperatur = await velgTemperatur(barn, o);
      if (temperatur == null) return;
    }
    opptatt = true;
    try {
      const res = await api("api/registrer", { barn_id: barn.id, oppgave_id: o.id, temperatur, enhet: iPopup ? "veggskjerm" : "enhet" });
      status = res.status;
      // Vis feiringen med en gang (og ikke en gang til når den dukker opp i statusen)
      const r = res.registrering;
      if (!sett) sett = new Set();
      sett.add(`${r.id}-${r.status[0]}`);
      huskSett();
      tegn();
      feir({ barn: barn.navn, farge: barn.farge, tekst: o.navn, poeng: o.poeng, bilde: o.bilde, art: r.status === "venter" ? "venter" : "stjerne" });
      setTimeout(() => toast(r.status === "venter" ? "Nå må en voksen sjekke ⏳" : `${o.navn} ⭐`, r.id), 3400);
    } catch (e) {
      toast(e.message);
      if (e.sperret) oppdater();
    } finally {
      setTimeout(() => { opptatt = false; }, 600);
    }
  }

  function feir(f) {
    if (!erValgt(f.barn)) return;   // denne enheten viser et annet barn
    feirKo.push(f);
    if (!feirer) nesteFeiring();
  }

  const KONFETTIFARGER = ["#ff5fa2", "#3d8bff", "#ffd23f", "#2ecc71", "#9b5de5", "#ff9f1c", "#ffffff"];
  const tilf = (a, b) => a + Math.random() * (b - a);
  const velg = (liste) => liste[Math.floor(Math.random() * liste.length)];
  const stil = (e, v) => { for (const [k, x] of Object.entries(v)) e.style.setProperty(k, x); return e; };

  // Animasjonene som legges over bildet. En ny velges hver gang (aldri den samme to ganger på rad).
  const EFFEKTER = {
    konfetti(boks) {
      for (let i = 0; i < 46; i++) {
        const k = el("div", { class: "konfetti" });
        stil(k, { left: `${tilf(0, 100)}%`, background: velg(KONFETTIFARGER), "--x": `${tilf(-18, 18)}vw`,
          "--r": `${tilf(360, 1080)}deg`, "--d": `${tilf(2, 3.1)}s`, "--f": `${tilf(0, .9)}s` });
        boks.append(k);
      }
    },
    stjerneregn(boks) {
      for (let i = 0; i < 22; i++) {
        const s2 = stjerne("regnstjerne");
        stil(s2, { left: `${tilf(0, 94)}%`, "--s": `${tilf(34, 80)}px`, "--x": `${tilf(-6, 6)}vw`, "--r": `${tilf(-360, 360)}deg`,
          "--d": `${tilf(2.2, 3.2)}s`, "--f": `${tilf(0, 1)}s` });
        boks.append(s2);
      }
    },
    fyrverkeri(boks) {
      [[22, 24, 0], [76, 30, .45], [50, 14, .9], [30, 70, 1.3], [72, 74, 1.6]].forEach(([x, y, f]) => {
        const farge = velg(KONFETTIFARGER);
        for (let i = 0; i < 16; i++) {
          const v = (i / 16) * Math.PI * 2, avst = tilf(14, 22);
          const g = el("div", { class: "gnist" });
          stil(g, { "--px": `${x}%`, "--py": `${y}%`, color: farge, "--f": `${f}s`,
            "--dx": `${Math.cos(v) * avst}vw`, "--dy": `${Math.sin(v) * avst}vw` });
          boks.append(g);
        }
      });
    },
    rakett(boks) {
      [[8, 0], [70, .7]].forEach(([x, f]) => {
        const r = $("rakett-mal").content.firstElementChild.cloneNode(true);
        stil(r, { "--rx": `${x}%` });
        r.style.animationDelay = `${f}s`;
        boks.append(r);
      });
      EFFEKTER.stjerneregn(boks);
    },
    ballonger(boks) {
      for (let i = 0; i < 12; i++) {
        const b = el("div", { class: "ballong" });
        stil(b, { left: `${tilf(2, 88)}%`, "--c": velg(KONFETTIFARGER.slice(0, 6)), "--x": `${tilf(-8, 8)}vw`,
          "--d": `${tilf(2.6, 3.4)}s`, "--f": `${tilf(0, .8)}s` });
        boks.append(b);
      }
    },
    glitter(boks) {
      for (let i = 0; i < 36; i++) {
        const g = el("span", { class: "glitter" }, velg(["✦", "★", "✧"]));
        stil(g, { "--v": `${(i / 36) * 720}deg`, "--s": `${tilf(26, 60)}px`, "--f": `${(i / 36) * 1.1}s` });
        boks.append(g);
      }
    },
  };
  let forrigeEffekt = null;

  function nesteFeiring() {
    const f = feirKo.shift();
    if (!f) { feirer = false; return; }
    feirer = true;
    const boks = $("feiring");
    boks.style.setProperty("--rakett", FARGEKODE[f.farge] || "#ff5fa2");
    const venter = f.art === "venter";
    $("feiring-linje1").textContent = venter ? "Så flott," : f.art === "godkjent" ? "Godkjent!" : "Godt jobba,";
    $("feiring-linje2").textContent = `${f.barn.toUpperCase()}!`;
    $("feiring-linje3").textContent = venter ? `${f.tekst} – en voksen sjekker ⏳` : f.tekst;
    const kort = $("feiring-kort");
    kort.replaceChildren(bildeFor(f.bilde || "emoji:⭐"));
    // Like mange stjerner som barnet fikk (1–3), stemplet inn én etter én
    const rad = $("feiring-stjerner");
    rad.replaceChildren();
    if (!venter) {
      const n = Math.max(1, Math.min(3, f.poeng || 1));
      for (let i = 0; i < n; i++) {
        const s2 = stjerne("rad-stjerne");
        s2.style.animationDelay = `${0.6 + i * 0.38}s`;
        rad.append(s2);
      }
    }
    // Velg en animasjon (ikke den samme som sist). Venter-feiringen er roligere.
    const navn = venter ? "glitter" : velg(Object.keys(EFFEKTER).filter((n) => n !== forrigeEffekt));
    forrigeEffekt = navn;
    const effekt = $("feiring-effekt");
    effekt.replaceChildren();
    EFFEKTER[navn](effekt);
    // Start animasjonene på nytt
    boks.hidden = true;
    void boks.offsetWidth;
    boks.hidden = false;
    setTimeout(() => { boks.hidden = true; effekt.replaceChildren(); nesteFeiring(); }, 3400);
  }

  // Feiringer som allerede er vist på denne enheten huskes, så de ikke vises to ganger om siden lastes på nytt
  function huskSett() {
    try { localStorage.setItem("stjerneboka_sett", JSON.stringify([...sett].slice(-60))); } catch (_) { /* ok */ }
  }
  function marker() {
    if (!status) return;
    if (!sett) {
      sett = new Set();
      try { for (const k of JSON.parse(localStorage.getItem("stjerneboka_sett") || "[]")) sett.add(k); } catch (_) { /* ok */ }
    }
    const naa = Date.parse(status.naa);
    for (const f of status.feiringer || []) {
      // Helt ferske feiringer (f.eks. fra iPaden, som åpnet skjermen) vises også når siden nettopp er åpnet
      if (!sett.has(f.nokkel) && f.tid && naa - Date.parse(f.tid) < 12000) { sett.add(f.nokkel); feir(f); }
      else sett.add(f.nokkel);
    }
    huskSett();
  }

  async function oppdater() {
    try {
      const ny = await api("api/status");
      const forste = !sett;
      if (forste) { status = ny; marker(); }
      else {
        for (const f of ny.feiringer || []) {
          if (!sett.has(f.nokkel)) { sett.add(f.nokkel); huskSett(); feir(f); }
        }
        status = ny;
      }
      tegn();
    } catch (_) { /* prøver igjen */ }
  }

  function klokke() {
    $("klokke").textContent = new Date().toLocaleTimeString("nb-NO", { hour: "2-digit", minute: "2-digit" });
  }

  klokke();
  setInterval(klokke, 10000);
  oppdater();
  setInterval(oppdater, 3000);
  // Hindre zoom og tekstmarkering på veggskjermen
  document.addEventListener("gesturestart", (e) => e.preventDefault());
})();
