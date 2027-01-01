/* Pengeboka – frontend. Ingen rammeverk, alle stier relative til ingress. */
(() => {
  "use strict";

  // ------------------------------------------------------------ hjelpere
  const $ = (id) => document.getElementById(id);
  const el = (tag, attrs = {}, ...barn) => {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") e.className = v;
      else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
      else if (k === "value") e.value = v ?? "";
      else if (k === "style") e.setAttribute("style", v);
      else if (v !== false && v != null) e.setAttribute(k, v === true ? "" : v);
    }
    for (const b of barn.flat(Infinity)) if (b != null && b !== false) e.append(b.nodeType ? b : document.createTextNode(b));
    return e;
  };
  const SVGNS = "http://www.w3.org/2000/svg";
  const ikon = (navn) => {
    const s = document.createElementNS(SVGNS, "svg");
    const u = document.createElementNS(SVGNS, "use");
    u.setAttribute("href", `#i-${navn}`);
    s.append(u);
    return s;
  };
  const kr = (ore, fortegn = false) => {
    const n = Math.round((ore || 0) / 100);
    const s = Math.abs(n).toLocaleString("nb-NO").replace(/\s/g, " ");
    return `${n < 0 ? "−" : fortegn && n > 0 ? "+" : ""}${s} kr`;
  };
  const MND = ["januar", "februar", "mars", "april", "mai", "juni", "juli", "august", "september", "oktober", "november", "desember"];
  const mndNavn = (ym) => { const [y, m] = ym.split("-").map(Number); return `${MND[m - 1]} ${y}`; };
  const dato = (iso, aar = false) => {
    const [y, m, d] = iso.split("-").map(Number);
    return `${d}. ${MND[m - 1].slice(0, 3)}${aar ? ` ${y}` : ""}`;
  };
  const dagHode = (iso) => {
    const d = new Date(`${iso}T12:00:00`);
    const idag = new Date(); idag.setHours(12, 0, 0, 0);
    const diff = Math.round((idag - d) / 864e5);
    if (diff === 0) return "I dag";
    if (diff === 1) return "I går";
    return d.toLocaleDateString("nb-NO", { weekday: "long", day: "numeric", month: "long", ...(d.getFullYear() !== idag.getFullYear() ? { year: "numeric" } : {}) });
  };
  const lagre = (k, v) => { try { localStorage.setItem(`pengeboka-${k}`, JSON.stringify(v)); } catch (_) { /* */ } };
  const hent = (k, std) => { try { const v = JSON.parse(localStorage.getItem(`pengeboka-${k}`)); return v ?? std; } catch (_) { return std; } };
  const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

  async function api(sti, { metode = "GET", data, kropp, hoder } = {}) {
    const opts = { method: metode, headers: { ...(hoder || {}) } };
    if (data !== undefined) { opts.body = JSON.stringify(data); opts.headers["Content-Type"] = "application/json"; }
    if (kropp !== undefined) opts.body = kropp;
    let svar;
    try { svar = await fetch(`api/${sti}`, opts); } catch (_) { throw new Error("Får ikke kontakt med appen"); }
    if (!(svar.headers.get("Content-Type") || "").includes("json")) {
      if (!svar.ok) throw new Error(`Feil ${svar.status}`);
      return svar;
    }
    const j = await svar.json();
    if (!svar.ok) throw new Error(j.feil || `Feil ${svar.status}`);
    return j;
  }

  let toastTimer;
  function toast(tekst, ms = 3500) {
    const t = $("toast");
    t.textContent = tekst;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, ms);
  }
  const feil = (e) => toast(e.message || String(e), 5000);

  // ------------------------------------------------------------ ark (bunnark)
  function visArk(...innhold) {
    const ark = $("ark");
    ark.replaceChildren(el("div", { class: "ark-handtak" }), ...innhold.flat(Infinity).filter((x) => x != null && x !== false));
    ark.hidden = false;
    $("ark-bakgrunn").hidden = false;
    ark.scrollTop = 0;
  }
  function lukkArk() { $("ark").hidden = true; $("ark-bakgrunn").hidden = true; }
  $("ark-bakgrunn").addEventListener("click", lukkArk);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") lukkArk(); });

  // ------------------------------------------------------------ tilstand
  const S = {
    fane: "oversikt",
    maned: null,
    periode: "maned",
    oversikt: null,
    kategorier: [],
    filter: hent("filter", { sok: "", maned: "", konto: "", kategori: "", skjulte: false }),
    grense: 300,
  };
  const katMap = () => Object.fromEntries(S.kategorier.map((k) => [k.id, k]));

  function byttFane(fane) {
    S.fane = fane;
    for (const b of document.querySelectorAll("#faner button")) b.classList.toggle("aktiv", b.dataset.fane === fane);
    for (const v of document.querySelectorAll(".visning")) v.hidden = v.id !== `v-${fane}`;
    $("sidetittel").textContent = { oversikt: "Oversikt", transaksjoner: "Transaksjoner", budsjett: "Budsjett", faste: "Faste trekk", import: "Import", innstillinger: "Innstillinger" }[fane];
    window.scrollTo(0, 0);
    const vis = { oversikt: visOversikt, transaksjoner: visTransaksjoner, budsjett: visBudsjett, faste: visFaste,
      import: visImport, innstillinger: visInnstillinger }[fane];
    vis().catch(feil);
  }
  for (const b of document.querySelectorAll("#faner button")) b.addEventListener("click", () => byttFane(b.dataset.fane));
  $("til-innstillinger").addEventListener("click", () => byttFane("innstillinger"));

  async function lastKategorier() { S.kategorier = (await api("kategorier")).kategorier; }

  // Kategorier i nedtrekkslister og valg: hovedkategorien først, så underkategoriene innrykket
  const katValgListe = (kats) => kats.map((k) => [String(k.id), `${k.forelder_id ? "\u00a0\u00a0\u00a0\u00a0" : ""}${k.ikon} ${k.navn}`]);
  const katSelect = (kats, valgt, navn) => el("select", { "aria-label": navn }, katValgListe(kats).map(([v, t]) => el("option", { value: v, selected: v === String(valgt) }, t)));
  // Hovedkategoriene som er åpnet i oversikten
  const apneKat = new Set();
  // Én hovedkategori i oversikten. Trykk åpner underkategoriene; trykk på en av dem viser transaksjonene.
  function katLinje(k, radInnhold, visTx) {
    if (!k.under?.length) return el("li", {}, el("button", { class: "katrad", onclick: () => visTx(k) }, radInnhold(k)));
    const ul = el("ul", { class: "underliste", hidden: !apneKat.has(k.id) },
      k.under.map((u) => el("li", {}, el("button", { class: "katrad under", onclick: () => visTx(u) }, radInnhold(u)))),
      el("li", {}, el("button", { class: "lenke alle-tx", onclick: () => visTx(k) }, `Vis alt i ${k.navn}`)));
    const knapp = el("button", { class: `katrad har-under${apneKat.has(k.id) ? " apen" : ""}`, "aria-expanded": String(apneKat.has(k.id)), onclick: () => {
      const apen = !apneKat.has(k.id);
      if (apen) apneKat.add(k.id); else apneKat.delete(k.id);
      ul.hidden = !apen;
      knapp.classList.toggle("apen", apen);
      knapp.setAttribute("aria-expanded", String(apen));
    } }, radInnhold(k));
    return el("li", {}, knapp, ul);
  }

  function settPrikk(n) {
    const knapp = document.querySelector('#faner button[data-fane="oversikt"]');
    knapp.querySelector(".prikk")?.remove();
    if (n) knapp.append(el("span", { class: "prikk" }, String(n)));
  }

  // ============================================================ PERIODER
  // Oversikten kan vise én måned, et kvartal, et år eller de siste 12 månedene.
  // S.maned er «ankeret»: måneden perioden regnes ut fra.
  const pad2 = (n) => String(n).padStart(2, "0");
  const ymPluss = (ym, n) => { const [y, m] = ym.split("-").map(Number); const t = y * 12 + m - 1 + n; return `${Math.floor(t / 12)}-${pad2(t % 12 + 1)}`; };
  const naYm = () => { const d = new Date(); return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}`; };
  const PERIODER = [["maned", "Måned"], ["kvartal", "Kvartal"], ["aar", "År"], ["tolv", "12 mnd"]];
  const STEG = { maned: 1, kvartal: 3, aar: 12, tolv: 1 };
  function spenn(type, anker) {
    const [y, m] = anker.split("-").map(Number);
    if (type === "kvartal") { const q = Math.floor((m - 1) / 3) * 3; return [`${y}-${pad2(q + 1)}`, `${y}-${pad2(q + 3)}`]; }
    if (type === "aar") return [`${y}-01`, `${y}-12`];
    if (type === "tolv") return [ymPluss(anker, -11), anker];
    return [anker, anker];
  }
  const stor = (t) => t.charAt(0).toUpperCase() + t.slice(1);
  function periodeNavn(fra, til, type) {
    if (fra === til) return stor(mndNavn(fra));
    const [y1, m1] = fra.split("-").map(Number), [y2, m2] = til.split("-").map(Number);
    if (type === "tolv" && til === naYm()) return "Siste 12 måneder";
    if (y1 === y2 && m1 === 1 && m2 === 12) return `Hele ${y1}`;
    if (y1 === y2 && (m1 - 1) % 3 === 0 && m2 === m1 + 2) return `${(m1 - 1) / 3 + 1}. kvartal ${y1}`;
    const k = (m) => MND[m - 1].slice(0, 3);
    return stor(y1 === y2 ? `${k(m1)}–${k(m2)} ${y1}` : `${k(m1)} ${y1} – ${k(m2)} ${y2}`);
  }
  const klem = (ym, maneder) => ym < maneder[0] ? maneder[0] : ym > maneder[maneder.length - 1] ? maneder[maneder.length - 1] : ym;
  // Det finnes mer å bla til så lenge perioden ikke allerede dekker første/siste måned
  function kanFlytte(retning, maneder) {
    const [fra, til] = spenn(S.periode, S.maned);
    return retning < 0 ? fra > maneder[0] : til < maneder[maneder.length - 1];
  }
  function flytt(retning) {
    const ms = S.oversikt.maneder;
    // Kvartal og år hopper til samme del av forrige/neste periode, men aldri utenfor månedene med data
    S.maned = klem(ymPluss(S.maned, retning * STEG[S.periode]), ms);
    visOversikt().catch(feil);
  }
  function settPeriode(type, anker) {
    S.periode = type;
    if (anker) S.maned = anker;
    visOversikt().catch(feil);
  }

  // Øverst i oversikten: piler, periodenavn (trykk for å hoppe) og valg av periodelengde
  function periodeLinje(o) {
    const [fra, til] = spenn(S.periode, S.maned);
    const segment = el("div", { class: "segment", role: "tablist", "aria-label": "Periode" }, PERIODER.map(([t, navn]) =>
      el("button", { class: S.periode === t ? "valgt" : "", role: "tab", "aria-selected": S.periode === t ? "true" : "false", onclick: () => settPeriode(t) }, navn)));
    return el("div", { class: "periodelinje" },
      el("div", { class: "mnd" },
        el("button", { class: "ikonknapp", "aria-label": "Forrige periode", "data-steg": "-1", disabled: !kanFlytte(-1, o.maneder), onclick: () => flytt(-1) }, ikon("venstre")),
        el("button", { class: "mnd-navn", title: "Velg periode", onclick: () => periodeArk(o) }, el("b", {}, periodeNavn(fra, til, S.periode)), el("span", { class: "mnd-pil", "aria-hidden": "true" }, "▾")),
        el("button", { class: "ikonknapp", "aria-label": "Neste periode", "data-steg": "1", disabled: !kanFlytte(1, o.maneder), onclick: () => flytt(1) }, ikon("hoyre"))),
      segment);
  }

  // Hopp rett til en måned, et kvartal eller et år uten å bla
  function periodeArk(o) {
    const forste = o.maneder[0], siste = o.maneder[o.maneder.length - 1];
    let type = S.periode;
    const innhold = el("div");
    const velg = (t, anker) => { lukkArk(); settPeriode(t, klem(anker, o.maneder)); };
    const tegn = () => {
      const [fra, til] = spenn(S.periode, S.maned);
      const aar = [...new Set(o.maneder.map((m) => m.slice(0, 4)))].reverse();
      const valgt = (f, t) => type === S.periode && f === fra && t === til;
      let rutenett;
      if (type === "aar") {
        rutenett = el("div", { class: "periodegrid aar" }, aar.map((y) => el("button", { class: valgt(`${y}-01`, `${y}-12`) ? "valgt" : "", onclick: () => velg("aar", `${y}-12`) }, y)));
      } else {
        rutenett = aar.map((y) => [el("div", { class: "ark-etikett" }, y),
          type === "kvartal"
            ? el("div", { class: "periodegrid kv" }, [1, 2, 3, 4].map((q) => {
              const f = `${y}-${pad2(q * 3 - 2)}`, t = `${y}-${pad2(q * 3)}`;
              return el("button", { disabled: t < forste || f > siste, class: valgt(f, t) ? "valgt" : "", onclick: () => velg("kvartal", t) },
                `${q}. kvartal`, el("small", {}, `${MND[q * 3 - 3].slice(0, 3)}–${MND[q * 3 - 1].slice(0, 3)}`));
            }))
            : el("div", { class: "periodegrid" }, MND.map((navn, i) => {
              const ym = `${y}-${pad2(i + 1)}`;
              const [f, t] = spenn(type, ym);
              return el("button", { disabled: ym < forste || ym > siste, class: valgt(f, t) ? "valgt" : "", onclick: () => velg(type, ym) }, navn.slice(0, 3));
            }))]);
      }
      innhold.replaceChildren(...[
        el("div", { class: "segment bred" }, PERIODER.map(([t, navn]) => el("button", { class: type === t ? "valgt" : "", onclick: () => { type = t; tegn(); } }, navn))),
        type === "tolv" ? el("p", { class: "hint", style: "margin-top:10px" }, "Velg siste måned i perioden.") : null,
        rutenett].flat(Infinity).filter(Boolean));
    };
    tegn();
    visArk(
      el("h3", {}, "Velg periode"),
      innhold,
      el("div", { class: "ark-knapper" },
        el("button", { class: "knapp noytral", onclick: lukkArk }, "Avbryt"),
        el("button", { class: "knapp sekundaer", onclick: () => velg("maned", naYm()) }, "Denne måneden")));
  }

  // ============================================================ OVERSIKT
  async function visOversikt() {
    const v = $("v-oversikt");
    if (S.periode !== "maned" && !S.maned) S.maned = naYm();
    const [fra, til] = S.maned ? spenn(S.periode, S.maned) : [];
    const q = S.periode === "maned" ? (S.maned ? `?maned=${S.maned}` : "") : `?fra=${fra}&til=${til}`;
    const [o, fa] = await Promise.all([api(`oversikt${q}`), api("faste").catch(() => ({ faste: [] }))]);
    S.oversikt = o;
    if (o.maned) S.maned = o.maned.maned;
    $("undertittel").textContent = o.bruker ? `Hei, ${o.bruker.split(" ")[0]}` : "";
    settPrikk(o.trenger.length);
    if (!o.har_data) {
      v.replaceChildren(el("div", { class: "velkommen" },
        el("h2", {}, "Velkommen til Pengeboka"),
        el("p", {}, "Last ned transaksjonene fra nettbanken som en fil, og importer dem her. Appen sorterer alt i kategorier, finner faste trekk og overføringer mellom kontoene deres – uten å sende noe ut av Home Assistant."),
        el("button", { class: "knapp", onclick: () => byttFane("import") }, ikon("opp"), "Importer første fil")));
      return;
    }
    const mnd = periodeLinje(o);
    if (o.periode) { visPeriode(v, mnd, o); return; }
    const m = o.maned;

    // Midt i måneden har lønna ofte ikke kommet ennå – da er «brukt så langt» et ærligere hovedtall enn «igjen».
    const helt = el("div", { class: `helt${!m.pagar && m.igjen < 0 ? " minus" : ""}` },
      el("div", { class: "helt-etikett" }, m.pagar ? "Brukt så langt denne måneden" : (m.igjen < 0 ? "Brukt mer enn dere fikk inn" : "Igjen etter måneden")),
      el("div", { class: "helt-tall tall" }, kr(m.pagar ? m.ut : m.igjen)),
      el("div", { class: "helt-rad" },
        el("div", {}, el("span", {}, "Inn"), el("b", { class: "tall" }, kr(m.inn))),
        el("div", {}, el("span", {}, "Ut"), el("b", { class: "tall" }, kr(m.ut))),
        el("div", {}, el("span", {}, "Spart"), el("b", { class: "tall" }, kr(m.sparing)))),
      m.pagar ? [
        el("div", { class: "helt-under" },
          m.prognose_ut != null ? `Ligger an til ca. ${kr(m.prognose_ut)} i utgifter` : "",
          m.budsjett_sum ? ` · budsjett ${kr(m.budsjett_sum)}` : "",
          m.faste ? ` · ${kr(m.faste)} av utgiftene er faste trekk` : ""),
        el("div", { class: "mnd-fremdrift", title: `Dag ${m.dag} av ${m.dager}` }, el("i", { style: `width:${Math.round(100 * m.dag / m.dager)}%` }))
      ] : el("div", { class: "helt-under" }, m.faste ? `${kr(m.faste)} av utgiftene var faste trekk` : ""));

    v.replaceChildren(mnd, el("div", { class: "oversikt-rute" },
      el("div", { class: "kol" }, helt, trengerKort(o.trenger), m.pagar ? kommendeKort(fa.faste) : null),
      kategoriKort(m)));
  }

  // ------------------------------------------------------------ større perioder
  function visPeriode(v, topp, o) {
    const p = o.periode;
    const periode = `${p.fra}:${p.til}`;
    if (!p.antall) {
      v.replaceChildren(topp, el("div", { class: "kort" }, el("p", { class: "tom" }, "Ingen transaksjoner i denne perioden.")));
      return;
    }
    // Lønna kommer ofte sent i måneden, så en uferdig måned ville gjort hovedtallet misvisende.
    // Hovedtallet er derfor hele måneder; inneværende måned vises for seg under.
    const ms = p.maneder.filter((s) => s.data);
    const hele = ms.filter((s) => !s.pagar);
    const grunn = hele.length ? hele : ms;
    const sum = (f) => grunn.reduce((t, s) => t + s[f], 0);
    const g = { inn: sum("inn"), ut: sum("ut"), sparing: sum("sparing"), igjen: sum("igjen") };
    const na = ms.find((s) => s.pagar);
    const utenNa = hele.length && na;
    const helt = el("div", { class: `helt${g.igjen < 0 ? " minus" : ""}` },
      el("div", { class: "helt-etikett" }, g.igjen < 0 ? "Brukt mer enn dere fikk inn" : "Igjen etter perioden",
        utenNa ? ` (${hele.length} hele ${hele.length === 1 ? "måned" : "måneder"})` : !hele.length ? " – så langt" : ""),
      el("div", { class: "helt-tall tall" }, kr(g.igjen)),
      el("div", { class: "helt-rad" },
        el("div", {}, el("span", {}, "Inn"), el("b", { class: "tall" }, kr(g.inn))),
        el("div", {}, el("span", {}, "Ut"), el("b", { class: "tall" }, kr(g.ut))),
        el("div", {}, el("span", {}, "Spart"), el("b", { class: "tall" }, kr(g.sparing)))),
      el("div", { class: "helt-under" },
        grunn.length > 1 ? `Snitt per måned: inn ${kr(p.snitt.inn)} · ut ${kr(p.snitt.ut)} · ${p.snitt.igjen < 0 ? `${kr(-p.snitt.igjen)} for mye` : `${kr(p.snitt.igjen)} igjen`}` : null,
        utenNa ? el("div", { class: "helt-liten" }, `${stor(MND[+na.maned.slice(5) - 1])} er ikke med før den er ferdig – brukt ${kr(na.ut)} så langt.`) : null));
    v.replaceChildren(topp, el("div", { class: "oversikt-rute" },
      el("div", { class: "kol" }, helt, manedGraf(p), trengerKort(o.trenger)),
      periodeKategoriKort(p, periode)));
  }

  // Inn og ut måned for måned. Trykk på en måned for å se den.
  function manedGraf(p) {
    const ms = p.maneder;
    const maks = Math.max(...ms.map((s) => Math.max(s.inn, s.ut)), 1);
    const kort = el("div", { class: "kort" },
      el("div", { class: "kort-hode" }, el("h2", {}, "Måned for måned"),
        el("span", { class: "forklaring-merker" }, el("span", { class: "merke-inn" }, "Inn"), el("span", { class: "merke-ut" }, "Ut"))));
    const graf = el("div", { class: `mgraf${ms.length > 8 ? " tett" : ""}` }, ms.map((s) => {
      const [y, m] = s.maned.split("-").map(Number);
      const tittel = `${mndNavn(s.maned)}: inn ${kr(s.inn)}, ut ${kr(s.ut)}, ${s.igjen < 0 ? `${kr(-s.igjen)} for mye` : `${kr(s.igjen)} igjen`}`;
      return el("button", { class: `mg-kol${s.igjen < 0 && !s.pagar ? " minus" : ""}${s.pagar ? " pagar" : ""}`, title: tittel, "aria-label": tittel, disabled: !s.data,
        onclick: () => settPeriode("maned", s.maned) },
        el("span", { class: "mg-stolper" },
          el("i", { class: "inn", style: `height:${(100 * s.inn / maks).toFixed(1)}%` }),
          el("i", { class: "ut", style: `height:${(100 * s.ut / maks).toFixed(1)}%` })),
        el("span", { class: "mg-navn" }, MND[m - 1].slice(0, 3), m === 1 || s === ms[0] ? el("small", {}, String(y).slice(2)) : null));
    }));
    kort.append(graf);
    const med = ms.filter((s) => s.data && !s.pagar);
    if (med.length > 1) {
      const best = med.reduce((a, b) => (b.igjen > a.igjen ? b : a));
      const dyr = med.reduce((a, b) => (b.ut > a.ut ? b : a));
      kort.append(el("div", { class: "mg-fakta" },
        el("div", {}, el("span", { class: "mg-etikett" }, "Mest igjen"), el("b", {}, stor(MND[+best.maned.slice(5) - 1]), " · ", el("span", { class: "tall" }, kr(best.igjen)))),
        el("div", {}, el("span", { class: "mg-etikett" }, "Mest brukt"), el("b", {}, stor(MND[+dyr.maned.slice(5) - 1]), " · ", el("span", { class: "tall" }, kr(dyr.ut))))));
    }
    return kort;
  }

  function periodeKategoriKort(p, periode) {
    const kort = el("div", { class: "kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "Kategorier"),
      el("span", { class: "forklaring" }, "sum · snitt per måned")));
    const rader = p.kategorier.filter((k) => k.brukt || k.budsjett);
    if (p.ukategorisert) rader.push({ id: "ingen", ikon: "?", navn: "Uten kategori", brukt: p.ukategorisert, snitt: null });
    if (!rader.length) { kort.append(el("p", { class: "tom" }, "Ingen utgifter i perioden.")); return kort; }
    const maks = Math.max(...rader.map((k) => Math.max(k.brukt, k.budsjett || 0)), 1);
    const ul = el("ul", { class: "katliste" });
    const innhold = (k) => {
      const mal = k.budsjett || null;
      const skala = mal ? Math.max(mal, k.brukt) : maks;
      const stolpe = el("div", { class: `stolpe ${!mal ? "snitt" : k.brukt > mal ? "over" : ""}` }, el("i", { style: `width:${Math.min(100, 100 * k.brukt / skala)}%` }));
      const under = [];
      if (k.snitt != null && p.antall > 1) under.push(`Snitt ${kr(k.snitt)}/mnd`);
      if (mal) {
        const rest = mal - k.brukt;
        under.push(rest >= 0 ? `${kr(rest)} under budsjett` : el("span", { class: "over" }, `${kr(-rest)} over budsjett`));
      }
      if (k.topp) under.push(`mest i ${MND[+k.topp.maned.slice(5) - 1]}`);
      const linje = [];
      under.forEach((u, i) => { if (i) linje.push(" · "); linje.push(u); });
      return [
        el("span", { class: "k-ikon" }, k.ikon),
        el("span", { class: "k-navn" }, k.navn),
        el("span", { class: "k-tall tall" }, kr(k.brukt)),
        stolpe,
        linje.length || k.serie ? el("span", { class: "k-under" }, el("span", {}, linje), k.serie && k.serie.length > 1 ? gnist(k.serie) : null) : null];
    };
    const visTx = (k) => { S.filter = { ...S.filter, kategori: String(k.id), maned: periode, konto: "", sok: "" }; byttFane("transaksjoner"); };
    ul.append(...rader.map((k) => katLinje(k, innhold, visTx)));
    kort.append(ul);
    return kort;
  }

  // Liten søylerekke som viser hvordan en kategori har variert gjennom perioden
  function gnist(serie) {
    const maks = Math.max(...serie, 1);
    return el("span", { class: "gnist", "aria-hidden": "true" }, serie.map((x) => el("i", { style: `height:${Math.max(x ? 12 : 4, Math.round(100 * x / maks))}%` })));
  }

  // Bare på PC: de neste faste trekkene, så det er lett å se hva som kommer resten av måneden
  function kommendeKort(faste) {
    const lokal = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    const idag = lokal(new Date());
    const om30 = lokal(new Date(Date.now() + 30 * 864e5));
    const kommer = faste.filter((f) => !f.uteblitt && f.neste >= idag && f.neste <= om30).sort((a, b) => a.neste.localeCompare(b.neste)).slice(0, 6);
    if (!kommer.length) return null;
    return el("div", { class: "kort bare-pc" },
      el("div", { class: "kort-hode" }, el("h2", {}, "Kommende faste trekk"), el("button", { class: "lenke", onclick: () => byttFane("faste") }, "Alle")),
      el("ul", { class: "liste" }, kommer.map((f) => el("li", {}, el("div", { class: "txrad" },
        el("span", { class: "k-ikon" }, f.ikon || "🔁"),
        el("span", { class: "tx-tekst" }, el("div", { class: "tx-navn" }, f.motpart), el("div", { class: "tx-under" }, `ca. ${dato(f.neste)}`)),
        el("span", { class: "tx-belop tall" }, `${f.fast_belop ? "" : "ca. "}${kr(f.typisk)}`))))),
      el("div", { class: "sumlinje", style: "margin-top:8px" }, el("span", {}, "Sum neste 30 dager"), el("span", { class: "tall" }, kr(kommer.reduce((s, f) => s + f.typisk, 0)))));
  }

  function trengerKort(liste) {
    const kort = el("div", { class: "kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "Trenger dere")));
    if (!liste.length) {
      kort.append(el("div", { class: "alt-ok" }, ikon("sjekk"), "Alt i orden – ingenting å se på nå"));
      return kort;
    }
    const symbol = { ai: "🤖", ukategorisert: "?", pris: "💸", ny_fast: "🔁", avvik: "⚠️", over: "🚨", kurs: "📈", import: "📥" };
    const ul = el("ul", { class: "trenger" });
    for (const t of liste) {
      const knapper = el("div", { class: "t-knapper" });
      const se = (fn) => knapper.append(el("button", { class: "knapp liten sekundaer", onclick: fn }, "Se"));
      if (t.type === "ukategorisert") se(() => { S.filter = { ...S.filter, kategori: "ingen", maned: "", konto: "", sok: "" }; byttFane("transaksjoner"); });
      else if (t.type === "pris" || t.type === "ny_fast") se(() => byttFane("faste"));
      else if (t.type === "avvik") se(() => apneTransaksjon(t.id));
      else if (t.type === "over" || t.type === "kurs") se(() => { S.filter = { ...S.filter, kategori: String(t.kategori_id), maned: S.maned, konto: "", sok: "" }; byttFane("transaksjoner"); });
      else if (t.type === "import") se(() => byttFane("import"));
      else if (t.type === "bank") se(() => byttFane("innstillinger"));
      else if (t.type === "ai") se(() => aiForslagArk().catch(feil));
      if (t.nokkel) knapper.append(el("button", { class: "knapp liten noytral", title: "Sett – skjul dette", onclick: async () => {
        try { await api("avvis", { metode: "POST", data: { nokkel: t.nokkel } }); visOversikt().catch(feil); } catch (e) { feil(e); }
      } }, "OK"));
      ul.append(el("li", {}, el("span", { class: "t-ikon" }, symbol[t.type] || "•"), el("span", { class: "t-tekst" }, t.tekst), knapper));
    }
    kort.append(ul);
    return kort;
  }

  function kategoriKort(m) {
    const kort = el("div", { class: "kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "Kategorier"),
      el("button", { class: "lenke", onclick: () => byttFane("budsjett") }, "Budsjett")));
    const ul = el("ul", { class: "katliste" });
    const rader = m.kategorier.filter((k) => k.brukt || k.budsjett || (m.pagar && k.prognose));
    if (m.ukategorisert.ut) rader.push({ id: "ingen", ikon: "?", navn: "Uten kategori", brukt: m.ukategorisert.ut, ukat: true });
    if (!rader.length) kort.append(el("p", { class: "tom" }, "Ingen utgifter denne måneden ennå."));
    const maks = Math.max(...rader.map((k) => Math.max(k.brukt, k.budsjett || 0, k.prognose || 0)), 1);
    const innhold = (k) => {
      const mal = k.budsjett || null;
      const skala = mal ? Math.max(mal, k.brukt, k.prognose || 0) : maks;
      const tilstand = !mal ? "snitt" : k.brukt > mal ? "over" : (k.prognose && k.prognose > mal * 1.05 ? "kurs" : "");
      const stolpe = el("div", { class: `stolpe ${tilstand}` });
      if (m.pagar && k.prognose && k.prognose > k.brukt) stolpe.append(el("i", { class: "prognose", style: `width:${Math.min(100, 100 * k.prognose / skala)}%` }));
      stolpe.append(el("i", { style: `width:${Math.min(100, 100 * k.brukt / skala)}%` }));
      const under = [];
      if (mal) {
        const rest = mal - k.brukt;
        under.push(rest >= 0 ? `${kr(rest)} igjen av ${kr(mal)}` : el("span", { class: "over" }, `${kr(-rest)} over budsjett (${kr(mal)})`));
      } else if (k.snitt) under.push(`Snitt ${kr(k.snitt)} i måneden`);
      if (k.kvitteringer?.av) under.push(`${under.length ? " · " : ""}🧾 ${k.kvitteringer.har} av ${k.kvitteringer.av} med kvittering`);
      if (m.pagar && k.prognose && k.prognose > k.brukt * 1.02) under.push(`${under.length ? " · " : ""}ligger an til ${kr(k.prognose)}`);
      return [
        el("span", { class: "k-ikon" }, k.ikon),
        el("span", { class: "k-navn" }, k.navn),
        el("span", { class: "k-tall tall" }, kr(k.brukt)),
        stolpe,
        under.length ? el("span", { class: "k-under" }, el("span", {}, under)) : null];
    };
    const visTx = (k) => { S.filter = { ...S.filter, kategori: String(k.id), maned: m.maned, konto: "", sok: "" }; byttFane("transaksjoner"); };
    const vises = (k) => k.brukt || k.budsjett || (m.pagar && k.prognose);
    ul.append(...rader.map((k) => katLinje({ ...k, under: (k.under || []).filter(vises) }, innhold, visTx)));
    kort.append(ul);
    return kort;
  }

  // ============================================================ TRANSAKSJONER
  async function visTransaksjoner() {
    if (!S.kategorier.length) await lastKategorier();
    if (!S.oversikt) S.oversikt = await api("oversikt");
    S.matplan = await api("matplan").catch(() => null);
    const v = $("v-transaksjoner");
    const f = S.filter;
    const sok = el("input", { type: "search", placeholder: "Søk i tekst, mottaker eller notat", value: f.sok, "aria-label": "Søk" });
    sok.addEventListener("input", debounce(() => { f.sok = sok.value; S.grense = 300; lastListe(); }, 250));
    const velg = (navn, valg, verdi) => {
      const s = el("select", { "aria-label": navn }, valg.map(([v, t]) => el("option", { value: v, selected: String(verdi) === String(v) }, t)));
      return s;
    };
    const aarValg = [...new Set(S.oversikt.maneder.map((m) => m.slice(0, 4)))].reverse().map((y) => [`${y}-01:${y}-12`, `Hele ${y}`]);
    const mndValg = [["", "Måned"], ...S.oversikt.maneder.slice().reverse().map((m) => [m, mndNavn(m)]), ...aarValg];
    if (f.maned && !mndValg.some(([v]) => v === f.maned)) {
      const [a, b] = f.maned.split(":");
      mndValg.splice(1, 0, [f.maned, periodeNavn(a, b || a)]);
    }
    const kontoValg = [["", "Konto"], ["skjulte", "Alle, også skjulte"], ...S.oversikt.kontoer.map((k) => [String(k.id), k.navn + (k.skjult ? " (skjult)" : "")])];
    const katValg = [["", "Kategori"], ["ingen", "Uten kategori"], ...katValgListe(S.kategorier)];
    if (String(f.kategori).startsWith("bare:")) {
      const h = S.kategorier.find((k) => String(k.id) === f.kategori.slice(5));
      katValg.splice(2, 0, [f.kategori, `${h?.navn || ""} – uten underkategori`]);
    } else if (f.kategori && !katValg.some(([v]) => v === String(f.kategori))) f.kategori = "";
    const sM = velg("Måned", mndValg, f.maned);
    const sK = velg("Konto", kontoValg, f.skjulte && !f.konto ? "skjulte" : f.konto);
    const sC = velg("Kategori", katValg, f.kategori);
    const medKv = !!S.matplan?.tilkoblet;
    if (!medKv) f.kvittering = "";
    const sV = velg("Kvittering", [["", "Kvittering"], ["har", "🧾 Med kvittering"], ["mangler", "Dagligvarer uten kvittering"]], f.kvittering || "");
    const endret = () => {
      f.maned = sM.value; f.kategori = sC.value; f.kvittering = sV.value;
      f.skjulte = sK.value === "skjulte"; f.konto = sK.value === "skjulte" ? "" : sK.value;
      S.grense = 300; lagre("filter", { ...f, sok: "" }); lastListe();
    };
    [sM, sK, sC, sV].forEach((s) => s.addEventListener("change", endret));
    const liste = el("div", { id: "txliste" });
    v.replaceChildren(
      el("div", { class: "filtre" }, el("div", { class: "sok" }, ikon("sok"), sok), el("div", { class: `filterrad${medKv ? " fire" : ""}` }, sM, sC, sK, medKv ? sV : null)),
      el("div", { class: "kort" }, liste));
    await lastListe();
  }

  async function lastListe() {
    const f = S.filter;
    const q = new URLSearchParams();
    for (const k of ["sok", "maned", "konto", "kategori", "kvittering"]) if (f[k]) q.set(k, f[k]);
    if (f.skjulte) q.set("skjulte", "1");
    if (f.kategori && f.kategori !== "ingen") q.set("overforinger", "1");
    q.set("grense", S.grense);
    const d = await api(`transaksjoner?${q}`);
    const liste = $("txliste");
    if (!liste) return;
    const n = d.transaksjoner.length;
    const innhold = [el("div", { class: "sumlinje" }, el("span", {}, `${n}${d.flere ? "+" : ""} ${n === 1 ? "transaksjon" : "transaksjoner"}`), el("span", { class: "tall" }, `Sum ${kr(d.sum)}`))];
    if (n) innhold.push(el("div", { class: "txhode bare-pc" }, el("span", {}), el("span", {}, "Mottaker"), el("span", {}, "Konto"), el("span", {}, "Kategori"), el("span", {}, "Beløp")));
    if (!n) innhold.push(el("p", { class: "tom" }, "Ingen transaksjoner med dette filteret."));
    let dag = null, ul = null;
    for (const t of d.transaksjoner) {
      if (t.dato !== dag) {
        dag = t.dato;
        innhold.push(el("div", { class: "dag-hode" }, dagHode(t.dato)));
        ul = el("ul", { class: "liste" });
        innhold.push(ul);
      }
      ul.append(el("li", {}, txRad(t)));
    }
    if (d.flere) innhold.push(el("button", { class: "vis-mer", onclick: () => { S.grense += 300; lastListe().catch(feil); } }, "Vis flere"));
    liste.replaceChildren(...innhold);
  }

  function txRad(t) {
    const kategori = t.hoved ? `${t.hoved} › ${t.kategori}` : t.kategori || "Uten kategori";
    const under = [t.konto, t.kategori || "Uten kategori"];
    if (t.notat) under.push(t.notat);
    return el("button", { class: "txrad", onclick: () => apneTransaksjon(t.id) },
      el("span", { class: `k-ikon${t.kategori ? "" : " mangler"}` }, t.ikon || "?"),
      el("span", { class: "tx-tekst" }, el("div", { class: "tx-navn" }, el("span", { class: "tx-motpart" }, t.motpart),
          t.kvittering ? el("span", { class: "merke kv", title: "Har kvittering i Matplan" }, "🧾", el("span", { class: "bare-pc" }, "\u00a0Kvittering")) : null,
          t.kvittering_mangler ? el("span", { class: "merke ingen-kv", title: "Fant ingen kvittering i Matplan med samme beløp" }, "Ingen kvittering") : null),
        el("div", { class: "tx-under bare-mobil" }, under.join(" · ")),
        el("div", { class: "tx-under bare-pc", title: t.tekst }, t.notat ? `📝 ${t.notat}` : t.tekst)),
      el("span", { class: "tx-kol bare-pc" }, t.konto),
      el("span", { class: `tx-kol tx-kat bare-pc${t.kategori ? "" : " mangler"}`, title: kategori }, t.kategori || "Uten kategori"),
      el("span", { class: `tx-belop tall${t.belop_ore > 0 ? " inn" : ""}` }, kr(t.belop_ore, true)));
  }

  async function apneTransaksjon(id) {
    try {
      if (!S.kategorier.length) await lastKategorier();
      const t = (await api(`transaksjoner/${id}`)).transaksjon;
      visTxArk(t);
    } catch (e) { feil(e); }
  }

  function visTxArk(t) {
    let alle = !!t.regel_anbefalt;
    const regelBryter = el("span", { class: `bryter${alle ? " paa" : ""}` });
    const regelRad = t.like > 0 ? el("button", { class: "bryter-rad", onclick: () => { alle = !alle; regelBryter.classList.toggle("paa", alle); } },
      el("span", { class: "rad-tekst" }, `Gjelder alle fra «${t.motpart}»`, el("small", {}, `${t.like} til – og nye som kommer`)), regelBryter) : null;
    const notat = el("textarea", { placeholder: "Notat (valgfritt)", rows: 2 }, t.notat || "");
    const velg = async (kid) => {
      try {
        // Samme kategori som appen allerede hadde gitt: ingen grunn til en egen regel
        const regel = alle && kid != null && !(kid === t.kategori_id && t.kilde !== "manuell");
        await api(`transaksjoner/${t.id}`, { metode: "PATCH", data: { kategori_id: kid, regel, notat: notat.value } });
        lukkArk();
        toast(regel ? `Lagret – gjelder alle fra ${t.motpart}` : "Lagret");
        oppdaterGjeldende();
      } catch (e) { feil(e); }
    };
    const grupper = [["utgift", "Utgifter"], ["inntekt", "Inntekter"], ["sparing", "Sparing og overføring"]];
    const katKnapp = (k, tekst) => el("button", { class: k.id === t.kategori_id ? "valgt" : "", onclick: () => velg(k.id) }, el("span", {}, k.ikon), tekst || k.navn);
    const valg = grupper.map(([g, navn]) => {
      const kats = S.kategorier.filter((k) => !k.skjult && (k.gruppe === g || (g === "sparing" && k.gruppe === "overforing")));
      const barn = (h) => kats.filter((k) => k.forelder_id === h.id);
      const hoved = kats.filter((k) => !k.forelder_id || !kats.some((h) => h.id === k.forelder_id));
      const enkle = hoved.filter((h) => !barn(h).length);
      return [el("div", { class: "ark-etikett" }, navn),
        hoved.filter((h) => barn(h).length).map((h) => el("details", { class: "kathoved", open: h.id === t.kategori_id || barn(h).some((u) => u.id === t.kategori_id) },
          el("summary", {}, el("span", {}, h.ikon), h.navn),
          el("div", { class: "katvalg" }, barn(h).map((u) => katKnapp(u)), katKnapp(h, `Bare ${h.navn}`)))),
        enkle.length ? el("div", { class: "katvalg" }, enkle.map((k) => katKnapp(k))) : null];
    });
    const info = [];
    if (t.kvittering) info.push(kvitteringBoks(t.kvittering));
    else if (t.kvittering_mangler) info.push(el("div", { class: "infoboks" }, "Ingen kvittering i Matplan med samme beløp, butikk og dato."));
    if (t.par) info.push(el("div", { class: "infoboks spar" }, `${t.belop_ore < 0 ? "Overført til" : "Overført fra"} ${t.par.konto} ${dato(t.par.dato)} – telles ikke som forbruk`));
    if (t.endret_av) info.push(el("div", { class: "infoboks" }, `Sist endret av ${t.endret_av}`));
    visArk(
      el("div", { class: "hint" }, `${dagHode(t.dato)} · ${t.konto}`),
      el("h3", {}, t.motpart),
      el("div", { class: `stort tall${t.belop_ore > 0 ? " inn" : ""}` }, kr(t.belop_ore, true)),
      el("p", { class: "hint" }, t.tekst),
      info.length ? el("div", { class: "infobokser" }, info) : null,
      regelRad,
      valg,
      el("div", { class: "ark-etikett" }, "Notat"),
      notat,
      el("div", { class: "ark-knapper" },
        t.par ? el("button", { class: "knapp noytral", onclick: async () => {
          try { await api(`transaksjoner/${t.id}`, { metode: "PATCH", data: { ikke_overforing: true } }); lukkArk(); toast("Ikke lenger en overføring"); oppdaterGjeldende(); } catch (e) { feil(e); }
        } }, "Ikke en overføring") : null,
        t.kategori_id && t.kilde === "manuell" ? el("button", { class: "knapp noytral", onclick: () => velg(null) }, "Fjern kategori") : null,
        el("button", { class: "knapp", onclick: async () => {
          try { await api(`transaksjoner/${t.id}`, { metode: "PATCH", data: { notat: notat.value } }); lukkArk(); oppdaterGjeldende(); } catch (e) { feil(e); }
        } }, "Lukk")));
  }

  // Kvitteringen fra Matplan: oppsummering med en gang, varelinjene hentes når den åpnes
  function kvitteringBoks(k) {
    const linjer = el("div", { class: "kv-linjer" }, el("p", { class: "hint" }, "Henter varelinjer …"));
    const boks = el("details", { class: "infoboks kv-boks" },
      el("summary", {}, `🧾 Kvittering fra ${k.butikk || "butikken"} ${k.dato ? dato(k.dato) : ""} · ${k.varer} varer · ${kr(k.total_ore)}`),
      linjer);
    let hentet = false;
    boks.addEventListener("toggle", async () => {
      if (!boks.open || hentet) return;
      hentet = true;
      try {
        const d = await api(`kvittering/${k.matplan_id}`);
        linjer.replaceChildren(el("table", { class: "eksempel" }, (d.varer || []).map((v) => el("tr", {},
          el("td", {}, v.produkt || v.navn, v.antall && v.antall !== 1 ? el("span", { class: "dempet" }, ` × ${String(v.antall).replace(".", ",")}`) : null),
          el("td", { class: "b" }, v.pris != null ? kr(Math.round(v.pris * 100)) : "")))));
      } catch (e) { linjer.replaceChildren(el("p", { class: "hint" }, e.message)); hentet = false; }
    });
    return boks;
  }

  function oppdaterGjeldende() {
    if (S.fane === "transaksjoner") lastListe().catch(feil);
    else byttFane(S.fane);
    api("oversikt").then((o) => settPrikk(o.trenger.length)).catch(() => {});
  }

  // ============================================================ BUDSJETT
  async function visBudsjett() {
    const v = $("v-budsjett");
    const d = await api("budsjett");
    await lastKategorier();
    const felt = {};
    const utgifter = d.kategorier.filter((k) => k.gruppe === "utgift");
    const sumEl = el("b", { class: "tall" });
    const regnSum = () => {
      let s = 0;
      const tall = (k) => { const x = parseFloat(String(felt[k.id].value).replace(/\s/g, "").replace(",", ".")); return x > 0 ? x * 100 : 0; };
      // Står det et beløp på hovedkategorien, gjelder det alt under den
      for (const h of utgifter.filter((k) => !k.forelder_id)) s += tall(h) || utgifter.filter((u) => u.forelder_id === h.id).reduce((a, u) => a + tall(u), 0);
      sumEl.textContent = `${kr(s)} i måneden`;
    };
    const rader = utgifter.map((k) => {
      const inp = el("input", { type: "text", inputmode: "numeric", placeholder: "– kr", value: k.budsjett_ore != null ? String(Math.round(k.budsjett_ore / 100)) : "", "aria-label": `Budsjett for ${k.navn}` });
      inp.addEventListener("input", regnSum);
      felt[k.id] = inp;
      return el("div", { class: `budrad${k.forelder_id ? " under" : ""}` },
        el("span", { class: "k-ikon" }, k.ikon),
        el("button", { class: "b-navn", onclick: () => redigerKategori(k) }, k.navn, k.skjult ? " (skjult)" : "", k.laget_av === "AI" ? " 🤖" : "",
          el("small", {}, k.snitt ? `Snitt ${kr(k.snitt)}` : "Ingen utgifter siste 3 mnd")),
        inp);
    });
    regnSum();
    const lagreKnapp = el("button", { class: "knapp", onclick: async () => {
      const budsjett = {};
      for (const k of utgifter) budsjett[k.id] = felt[k.id].value.replace(/\s/g, "") || null;
      try { await api("budsjett", { metode: "PUT", data: { budsjett } }); toast("Budsjettet er lagret"); } catch (e) { feil(e); }
    } }, ikon("sjekk"), "Lagre");
    const forslag = el("button", { class: "knapp sekundaer", disabled: !d.maneder_grunnlag, onclick: async () => {
      try {
        const f = (await api("budsjett/forslag")).forslag;
        for (const k of utgifter) if (f[k.id] != null) felt[k.id].value = String(f[k.id]);
        regnSum();
        toast("Fylt ut fra snittet – se over og trykk Lagre");
      } catch (e) { feil(e); }
    } }, "Foreslå");
    v.replaceChildren(
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Månedsbudsjett")),
        el("p", { class: "forklaring" }, d.maneder_grunnlag
          ? `«Foreslå» fyller ut snittet av de siste ${d.maneder_grunnlag} hele månedene, rundet opp. Et beløp på en hovedkategori gjelder alt under den. Trykk på et navn for å endre, flytte eller slå sammen kategorien.`
          : "Når dere har importert minst én hel måned, kan appen foreslå et budsjett ut fra det dere faktisk bruker."),
        el("div", { class: "budliste", style: "margin-top:10px" }, rader),
        el("div", { class: "budsum" }, el("span", {}, "Sum utgifter"), sumEl)),
      el("button", { class: "knapp noytral", onclick: () => redigerKategori(null) }, ikon("pluss"), "Ny kategori"),
      el("div", { class: "lagrelinje" }, forslag, lagreKnapp));
  }

  function redigerKategori(k, etter = () => visBudsjett().catch(feil)) {
    const navn = el("input", { value: k?.navn || "", placeholder: "Navn", maxlength: 40 });
    const ikn = el("input", { value: k?.ikon || "📦", maxlength: 4, style: "text-align:center;font-size:22px" });
    let skjult = !!k?.skjult;
    const br = el("span", { class: `bryter${skjult ? " paa" : ""}` });
    const gruppe = k?.gruppe || "utgift";
    const harBarn = k && S.kategorier.some((x) => x.forelder_id === k.id);
    const under = gruppe === "utgift" && !harBarn ? el("select", {}, el("option", { value: "" }, "Ingen – er en hovedkategori"),
      S.kategorier.filter((h) => h.gruppe === "utgift" && !h.forelder_id && h.id !== k?.id).map((h) => el("option", { value: h.id, selected: h.id === k?.forelder_id }, `${h.ikon} ${h.navn}`))) : null;
    const andre = S.kategorier.filter((x) => x.id !== k?.id && x.gruppe === gruppe);
    const til = k && !harBarn && andre.length && k.navn !== "Dagligvarer" ? katSelect(andre, k.forelder_id, "Flytt alt til") : null;
    const ferdig = async () => { lukkArk(); await lastKategorier(); etter(); };
    visArk(
      el("h3", {}, k ? "Endre kategori" : "Ny kategori"),
      el("div", { class: "skjema" },
        el("div", { class: "felt-rad", style: "grid-template-columns: 80px 1fr" },
          el("label", { class: "felt" }, el("span", {}, "Ikon"), ikn),
          el("label", { class: "felt" }, el("span", {}, "Navn"), navn)),
        under ? el("label", { class: "felt" }, el("span", {}, "Ligger under"), under) : null,
        k ? el("button", { class: "bryter-rad", onclick: () => { skjult = !skjult; br.classList.toggle("paa", skjult); } },
          el("span", { class: "rad-tekst" }, "Skjul kategorien", el("small", {}, "Vises ikke som valg. Transaksjoner som har den, beholder den.")), br) : null),
      til ? el("details", { style: "margin-top:12px" }, el("summary", { class: "forklaring", style: "cursor:pointer;font-weight:800" }, "Fjern kategorien"),
        el("p", { class: "forklaring", style: "margin:8px 0" }, "Alt som ligger her, også regler og budsjett, flyttes til:"),
        el("div", { class: "ai-valg" }, til, el("button", { class: "knapp liten noytral", onclick: async () => {
          const mal = S.kategorier.find((x) => String(x.id) === til.value);
          if (!confirm(`Flytte alt fra ${k.navn} til ${mal.navn} og fjerne ${k.navn}? Dette kan ikke angres.`)) return;
          try { await api(`kategorier/${k.id}/flytt-til`, { metode: "POST", data: { til: mal.id } }); toast(`Flyttet til ${mal.navn}`); await ferdig(); } catch (e) { feil(e); }
        } }, "Flytt og fjern"))) : null,
      el("div", { class: "ark-knapper" },
        el("button", { class: "knapp noytral", onclick: lukkArk }, "Avbryt"),
        el("button", { class: "knapp", onclick: async () => {
          try {
            const data = { navn: navn.value, ikon: ikn.value, skjult, gruppe };
            if (under) data.forelder_id = under.value || null;
            await api(k ? `kategorier/${k.id}` : "kategorier", { metode: k ? "PATCH" : "POST", data });
            await ferdig();
          } catch (e) { feil(e); }
        } }, "Lagre")));
  }

  // ============================================================ FASTE
  async function visFaste() {
    const v = $("v-faste");
    const { faste } = await api("faste");
    const sum = faste.filter((f) => !f.uteblitt).reduce((s, f) => s + f.per_maned, 0);
    const neste = faste.filter((f) => !f.uteblitt).sort((a, b) => a.neste.localeCompare(b.neste));
    const hyp = { "måned": "hver måned", uke: "hver uke", kvartal: "hvert kvartal", "år": "hvert år", uregelmessig: "uregelmessig" };
    const rad = (f) => el("li", {}, el("button", { class: "txrad", onclick: () => fastArk(f) },
      el("span", { class: "k-ikon" }, f.ikon || "🔁"),
      el("span", { class: "tx-tekst" },
        el("div", { class: "tx-navn" }, f.motpart, " ",
          f.endring ? el("span", { class: "merke pris" }, `${kr(f.endring.fra)} → ${kr(f.endring.til)}`) : null,
          f.ny ? el("span", { class: "merke ny" }, "Ny") : null,
          f.uteblitt ? el("span", { class: "merke borte" }, "Uteblitt?") : null),
        el("div", { class: "tx-under" }, `${hyp[f.hyppighet] || f.hyppighet}${f.fast_belop ? "" : " · varierer"} · ${f.uteblitt ? `sist ${dato(f.siste)}` : `neste ca. ${dato(f.neste)}`}`)),
      el("span", { class: "tx-belop tall" }, `${f.fast_belop ? "" : "ca. "}${kr(f.typisk)}`)));
    v.replaceChildren(
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Faste trekk")),
        el("div", { class: "nokkeltall", style: "grid-template-columns: 1fr 1fr" },
          el("div", {}, el("span", {}, "Per måned"), el("b", { class: "tall" }, kr(sum))),
          el("div", {}, el("span", {}, "Per år"), el("b", { class: "tall" }, kr(sum * 12)))),
        el("p", { class: "forklaring", style: "margin-top:10px" }, "Funnet automatisk: samme mottaker, jevne mellomrom og omtrent samme beløp. Trykk på et trekk for å bekrefte eller fjerne det."),
        faste.length ? el("ul", { class: "liste rute-liste", style: "margin-top:6px" }, neste.map(rad), faste.filter((f) => f.uteblitt).map(rad))
          : el("p", { class: "tom" }, "Ingen faste trekk funnet ennå. Det trengs minst tre trekk fra samme mottaker.")));
  }

  function fastArk(f) {
    const merk = async (valg) => {
      try { await api("faste", { metode: "POST", data: { motpart: f.motpart, valg } }); lukkArk(); visFaste().catch(feil); } catch (e) { feil(e); }
    };
    visArk(
      el("h3", {}, `${f.ikon || "🔁"} ${f.motpart}`),
      el("div", { class: "stort tall" }, `${f.fast_belop ? "" : "ca. "}${kr(f.typisk)}`),
      el("p", { class: "hint" }, `${f.kategori || "Uten kategori"} · ${f.antall} trekk siden ${dato(f.forst, true)} · siste ${dato(f.siste)} (${kr(f.siste_belop)})`),
      el("div", { class: "infobokser" },
        f.endring ? el("div", { class: "infoboks" }, `Beløpet har endret seg fra ${kr(f.endring.fra)} til ${kr(f.endring.til)}.`) : null,
        f.uteblitt ? el("div", { class: "infoboks" }, "Ventet trekk har ikke kommet. Kanskje abonnementet er sagt opp – eller filen er ikke importert ennå.") : null,
        el("div", { class: "infoboks" }, `Omtrent ${kr(f.per_maned)} i måneden – ${kr(f.per_maned * 12)} i året.`)),
      el("div", { class: "ark-knapper" },
        el("button", { class: "knapp noytral", onclick: () => merk("nei") }, "Ikke et fast trekk"),
        f.bekreftet ? el("button", { class: "knapp sekundaer", onclick: () => merk(null) }, "Angre bekreftelse")
          : el("button", { class: "knapp", onclick: () => merk("ja") }, ikon("sjekk"), "Stemmer")),
      el("button", { class: "knapp noytral bred", style: "margin-top:10px", onclick: () => {
        lukkArk(); S.filter = { ...S.filter, sok: f.motpart, maned: "", konto: "", kategori: "" }; byttFane("transaksjoner");
      } }, "Se alle trekkene"));
  }

  // ============================================================ IMPORT
  // Flere filer på én gang. Appen finner kontoen selv (kontonummer i filen, eller transaksjoner den har sett før).
  const imp = { filer: [], kontoer: [] };
  let filTeller = 0;

  async function visImport() {
    const v = $("v-import");
    const k = await api("kontoer");
    imp.kontoer = k.kontoer;
    const filInput = el("input", { type: "file", accept: ".csv,.txt,.xlsx,text/csv", multiple: true, hidden: true });
    const slipp = el("button", { class: "slipp", onclick: () => filInput.click() }, ikon("fil"),
      el("b", {}, "Velg filer eller slipp dem her"),
      el("span", {}, "CSV eller Excel – gjerne alle kontoene på én gang"));
    const ta = async (filer) => {
      for (const fil of filer) {
        const f = { nr: ++filTeller, navn: fil.name, data: await fil.arrayBuffer(), oppsett: null, forhand: null, valg: null, nyNavn: "", nyType: "bruk" };
        imp.filer.push(f);
      }
      tegnFiler();
      await Promise.all(imp.filer.filter((f) => !f.forhand).map((f) => forhandsvisFil(f)));
    };
    filInput.addEventListener("change", () => { ta([...filInput.files]); filInput.value = ""; });
    slipp.addEventListener("dragover", (e) => { e.preventDefault(); slipp.classList.add("over"); });
    slipp.addEventListener("dragleave", () => slipp.classList.remove("over"));
    slipp.addEventListener("drop", (e) => { e.preventDefault(); slipp.classList.remove("over"); ta([...e.dataTransfer.files]); });
    v.replaceChildren(
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Importer fra nettbanken")),
        slipp, filInput,
        el("p", { class: "forklaring", style: "margin-top:10px" },
          "Last ned transaksjonene for hver konto (én fil per konto) og velg alle filene her. Har filen kontonummer, finner appen kontoen selv. Det gjør ingenting om periodene overlapper – det som er importert fra før, hoppes over.")),
      el("div", { id: "filer", class: "rute-filer" }),
      el("div", { id: "importlinje", class: "lagrelinje", hidden: true }),
      ...[importHistorikk(k.importer)].filter(Boolean));
    tegnFiler();
  }

  async function forhandsvisFil(f) {
    const q = new URLSearchParams();
    if (/^\d+$/.test(String(f.valg ?? ""))) q.set("konto", f.valg);
    if (f.oppsett) q.set("oppsett", JSON.stringify(f.oppsett));
    try {
      f.forhand = await api(`import/forhandsvis?${q}`, { metode: "POST", kropp: f.data,
        hoder: { "Content-Type": "application/octet-stream", "X-Filnavn": encodeURIComponent(f.navn) } });
      f.feil = null;
    } catch (e) { f.forhand = null; f.feil = e.message; }
    const d = f.forhand;
    if (d) {
      const kol = d.oppsett.kolonner || {};
      f.oppsett = { ...d.oppsett, toKol: f.oppsett?.toKol ?? ("ut" in kol || "inn" in kol) };
      if (f.valg == null) {
        // Første gang: bruk kontoen appen fant, ellers foreslå ny konto når filen har et ukjent kontonummer
        if (d.konto) f.valg = String(d.konto.id);
        else if (d.kontonummer && !imp.kontoer.some((k) => k.nummer === d.kontonummer)) {
          const samme = imp.filer.find((x) => x !== f && x.valg === "ny" && x.forhand?.kontonummer === d.kontonummer);
          f.valg = samme ? `samme:${samme.nr}` : "ny";
          f.nyNavn = `Konto ${d.kontonummer_vis}`;
          f.nyType = d.kontotype || "bruk";
        } else f.valg = imp.kontoer.length ? "" : "ny";
        if (f.valg === "ny" && !f.nyNavn) { f.nyNavn = f.navn.replace(/\.[^.]+$/, "").slice(0, 40); f.nyType = d.kontotype || "bruk"; }
      }
    }
    tegnFiler();
  }

  const KLAR = (f) => f.forhand && !f.forhand.feil && f.valg && (f.valg !== "ny" || f.nyNavn.trim());

  function tegnFiler() {
    const boks = $("filer");
    if (!boks) return;
    boks.replaceChildren(...imp.filer.map(filKort));
    tegnLinje();
  }

  function tegnLinje() {
    const linje = $("importlinje");
    if (!linje) return;
    const klare = imp.filer.filter(KLAR);
    const nye = klare.reduce((s, f) => s + (f.forhand.nye || 0), 0);
    linje.hidden = !imp.filer.length;
    const venter = imp.filer.length - klare.length;
    linje.replaceChildren(
      el("button", { class: "knapp noytral", onclick: () => { imp.filer = []; tegnFiler(); } }, "Tøm"),
      el("button", { class: "knapp", disabled: !klare.length || !nye || venter > 0, onclick: importerAlle }, ikon("opp"),
        venter > 0 ? `${venter} ${venter === 1 ? "fil mangler" : "filer mangler"} konto` : nye ? `Importer ${nye} nye` : "Alt er importert fra før"));
  }

  function filKort(f) {
    const d = f.forhand;
    const fjern = el("button", { class: "ikonknapp flat", "aria-label": "Fjern filen", onclick: () => { imp.filer = imp.filer.filter((x) => x !== f); tegnFiler(); } }, ikon("kryss"));
    const hode = el("div", { class: "kort-hode" }, el("h2", { style: "font-size:16px;word-break:break-all" }, f.navn), fjern);
    if (!d && !f.feil) return el("div", { class: "kort" }, hode, el("p", { class: "forklaring" }, "Leser filen …"));
    if (f.feil) return el("div", { class: "kort" }, hode, el("div", { class: "feilmelding" }, f.feil));

    // Konto
    const andreNye = imp.filer.filter((x) => x !== f && x.valg === "ny");
    const sel = el("select", { "aria-label": "Konto" },
      el("option", { value: "", selected: !f.valg }, "Velg konto …"),
      imp.kontoer.map((k) => el("option", { value: k.id, selected: String(k.id) === f.valg }, `${k.navn}${k.nummer_vis ? ` (${k.nummer_vis})` : ""}`)),
      andreNye.map((x) => el("option", { value: `samme:${x.nr}`, selected: f.valg === `samme:${x.nr}` }, `Samme nye konto som ${x.nyNavn || x.navn}`)),
      el("option", { value: "ny", selected: f.valg === "ny" }, "+ Ny konto"));
    sel.addEventListener("change", () => { f.valg = sel.value; if (f.valg === "ny" && !f.nyNavn) f.nyNavn = d.kontonummer_vis ? `Konto ${d.kontonummer_vis}` : ""; forhandsvisFil(f); });
    let hint = null;
    if (d.konto && String(d.konto.id) === f.valg) hint = el("p", { class: "forklaring ok" }, "✓ ", d.konto.grunn === "kontonummer" ? `Funnet fra kontonummeret ${d.kontonummer_vis}` : "Funnet – transaksjonene er importert til denne kontoen før");
    else if (f.valg === "ny" && d.kontonummer) hint = el("p", { class: "forklaring" }, `Kontonummer ${d.kontonummer_vis} er nytt. Kontoen lages når du importerer.`);
    else if (!f.valg) hint = el("p", { class: "forklaring" }, "Fant ikke kontonummer i filen. Velg kontoen – neste gang kjenner appen den igjen.");
    const ny = f.valg === "ny" ? (() => {
      const navn = el("input", { value: f.nyNavn, placeholder: "Navn, f.eks. Felleskonto", maxlength: 60 });
      navn.addEventListener("input", () => { f.nyNavn = navn.value; tegnLinje(); });
      const typ = el("select", {}, TYPER.map(([v, t]) => el("option", { value: v, selected: f.nyType === v }, t)));
      typ.addEventListener("change", () => { f.nyType = typ.value; });
      return el("div", { class: "felt-rad", style: "margin-top:8px" }, el("label", { class: "felt" }, el("span", {}, "Navn"), navn), el("label", { class: "felt" }, el("span", {}, "Type"), typ));
    })() : null;

    const innhold = [hode, el("div", { class: "felt" }, el("span", {}, "Konto"), sel), hint, ny];

    if (d.feil) {
      innhold.push(el("div", { class: "feilmelding", style: "margin-top:10px" }, d.feil), kolonneValg(f));
      return el("div", { class: "kort" }, innhold);
    }
    innhold.push(
      el("div", { class: "nokkeltall", style: "margin-top:12px" },
        el("div", {}, el("span", {}, "Nye"), el("b", {}, /^\d+$/.test(f.valg || "") || f.valg === "ny" || String(f.valg).startsWith("samme") ? d.nye : d.antall)),
        el("div", {}, el("span", {}, "Fra før"), el("b", {}, /^\d+$/.test(f.valg || "") ? d.duplikater : 0)),
        el("div", {}, el("span", {}, "Periode"), el("b", { style: "font-size:15px" }, `${dato(d.fra)} – ${dato(d.til, true)}`))),
      el("p", { class: "forklaring", style: "margin-top:8px" }, `Inn ${kr(d.sum_inn)} · ut ${kr(d.sum_ut)}`,
        d.reservert ? ` · ${d.reservert} reserverte kjøp kommer med når de er bokført` : "",
        d.hoppet ? ` · ${d.hoppet} linjer uten dato eller beløp hoppes over` : ""),
      el("details", { style: "margin-top:6px" },
        el("summary", { class: "forklaring", style: "cursor:pointer;font-weight:800" }, "Se eksempel og kolonner"),
        el("div", { class: "tabell-wrap", style: "margin-top:8px" }, el("table", { class: "eksempel" },
          el("tr", {}, el("th", {}, "Dato"), el("th", {}, "Mottaker"), el("th", { style: "text-align:right" }, "Beløp")),
          d.eksempel.map((t) => el("tr", {}, el("td", {}, dato(t.dato)), el("td", {}, t.motpart), el("td", { class: `b${t.belop_ore > 0 ? " inn" : ""}` }, kr(t.belop_ore, true)))))),
        kolonneValg(f)));
    return el("div", { class: "kort" }, innhold);
  }

  function kolonneValg(f) {
    const d = f.forhand;
    const kol = d.oppsett.kolonner || {};
    const valg = (felt, navn, valgfri) => {
      const s = el("select", { "aria-label": navn },
        el("option", { value: "" }, valgfri ? "–" : "Velg …"),
        d.overskrifter.map((h, i) => el("option", { value: i, selected: kol[felt] === i }, h)));
      s.addEventListener("change", () => {
        const k = { ...f.oppsett.kolonner };
        if (s.value === "") delete k[felt]; else k[felt] = +s.value;
        f.oppsett = { ...f.oppsett, kolonner: k };
        forhandsvisFil(f);
      });
      return el("label", { class: "felt" }, el("span", {}, navn), s);
    };
    const toKol = f.oppsett.toKol;
    const bytt = el("button", { class: "knapp noytral liten", style: "align-self:flex-start", onclick: () => {
      const k = { ...kol }; delete k.belop; delete k.ut; delete k.inn;
      f.oppsett = { ...f.oppsett, kolonner: k, toKol: !toKol }; forhandsvisFil(f);
    } }, toKol ? "Beløpet står i én kolonne" : "Ut og inn står i hver sin kolonne");
    return el("div", { class: "skjema", style: "margin-top:12px" },
      el("div", { class: "felt-rad" }, valg("dato", "Dato"), valg("tekst", "Tekst")),
      toKol ? el("div", { class: "felt-rad" }, valg("ut", "Penger ut", true), valg("inn", "Penger inn", true)) : valg("belop", "Beløp (minus = ut)"),
      bytt,
      d.feil && d.radeksempel?.length ? el("div", { class: "tabell-wrap" }, el("table", { class: "eksempel" },
        el("tr", {}, d.overskrifter.map((h) => el("th", {}, h))), d.radeksempel.map((r) => el("tr", {}, r.map((c) => el("td", {}, c)))))) : null);
  }

  async function importerAlle() {
    const knapp = $("importlinje").querySelector(".knapp:last-child");
    knapp.disabled = true;
    const nyeKontoer = {};  // fil-nr → konto-id for kontoer laget nå
    let nye = 0, trenger = 0;
    const ferdige = [];
    try {
      for (const f of imp.filer.filter(KLAR)) {
        let kid = f.valg;
        if (kid === "ny") {
          const r = await api("kontoer", { metode: "POST", data: { navn: f.nyNavn.trim(), type: f.nyType, nummer: f.forhand.kontonummer || undefined } });
          kid = String(r.konto.id);
          nyeKontoer[f.nr] = kid;
        } else if (kid.startsWith("samme:")) {
          kid = nyeKontoer[kid.slice(6)];
          if (!kid) throw new Error(`Fant ikke den nye kontoen for ${f.navn}`);
        }
        const q = new URLSearchParams({ konto: kid });
        if (f.oppsett) q.set("oppsett", JSON.stringify(f.oppsett));
        const r = await api(`import?${q}`, { metode: "POST", kropp: f.data, hoder: { "Content-Type": "application/octet-stream", "X-Filnavn": encodeURIComponent(f.navn) } });
        nye += r.nye; trenger += r.ukategorisert;
        ferdige.push(f);
      }
    } catch (e) {
      feil(e);
    }
    imp.filer = imp.filer.filter((f) => !ferdige.includes(f));
    if (ferdige.length) {
      toast(`${nye} transaksjoner importert fra ${ferdige.length} ${ferdige.length === 1 ? "fil" : "filer"}${trenger ? ` – ${trenger} trenger kategori` : ""}`, 5000);
      S.oversikt = null; S.maned = null;
      if (!imp.filer.length) { byttFane("oversikt"); return; }
    }
    visImport().catch(feil);
  }

  function importHistorikk(liste) {
    if (!liste.length) return null;
    return el("div", { class: "kort" },
      el("div", { class: "kort-hode" }, el("h2", {}, "Tidligere importer")),
      el("ul", { class: "liste" }, liste.map((i) => el("li", {}, el("div", { class: "txrad" },
        el("span", { class: "k-ikon" }, "📥"),
        el("span", { class: "tx-tekst" }, el("div", { class: "tx-navn" }, `${i.konto}: ${i.nye} nye`),
          el("div", { class: "tx-under" }, `${dato(i.fra)} – ${dato(i.til, true)} · ${new Date(i.tid).toLocaleDateString("nb-NO")}${i.av ? ` · ${i.av}` : ""}`)),
        el("button", { class: "knapp liten noytral", onclick: async () => {
          if (!confirm(`Angre importen? ${i.nye} transaksjoner fra ${i.konto} slettes, også kategoriene dere har satt på dem.`)) return;
          try { const r = await api(`importer/${i.id}`, { metode: "DELETE" }); toast(`${r.slettet} transaksjoner slettet`); visImport().catch(feil); } catch (e) { feil(e); }
        } }, "Angre"))))));
  }

  // ============================================================ INNSTILLINGER
  const TYPER = [["felles", "Felleskonto"], ["bruk", "Brukskonto"], ["kreditt", "Kredittkort"], ["sparing", "Sparekonto"], ["lan", "Lån"], ["annet", "Annet"]];

  function kontoArk(k, ferdig) {
    const navn = el("input", { value: k?.navn || "", placeholder: "F.eks. Felleskonto", maxlength: 60 });
    const type = el("select", {}, TYPER.map(([v, t]) => el("option", { value: v, selected: (k?.type || "felles") === v }, t)));
    let skjult = !!k?.skjult;
    const br = el("span", { class: `bryter${skjult ? " paa" : ""}` });
    visArk(
      el("h3", {}, k ? "Endre konto" : "Ny konto"),
      el("div", { class: "skjema" },
        el("label", { class: "felt" }, el("span", {}, "Navn"), navn),
        el("label", { class: "felt" }, el("span", {}, "Type"), type),
        el("p", { class: "forklaring" }, "Typen styrer overføringer: penger til en sparekonto telles som sparing, og betaling av kredittkort telles ikke dobbelt."),
        el("button", { class: "bryter-rad", onclick: () => { skjult = !skjult; br.classList.toggle("paa", skjult); } },
          el("span", { class: "rad-tekst" }, "Skjul i oversikten", el("small", {}, "Vises ikke i tall og lister, men brukes fortsatt til å kjenne igjen overføringer.")), br)),
      el("div", { class: "ark-knapper" },
        k ? el("button", { class: "knapp fare", onclick: async () => {
          if (!confirm(`Slette ${k.navn} og alle ${k.antall} transaksjonene på kontoen? Dette kan ikke angres.`)) return;
          try { await api(`kontoer/${k.id}`, { metode: "DELETE" }); lukkArk(); toast("Kontoen er slettet"); S.oversikt = null; ferdig?.(); } catch (e) { feil(e); }
        } }, "Slett") : el("button", { class: "knapp noytral", onclick: lukkArk }, "Avbryt"),
        el("button", { class: "knapp", onclick: async () => {
          try {
            const r = await api(k ? `kontoer/${k.id}` : "kontoer", { metode: k ? "PATCH" : "POST", data: { navn: navn.value, type: type.value, skjult } });
            lukkArk(); S.oversikt = null; ferdig?.(r.konto);
          } catch (e) { feil(e); }
        } }, "Lagre")));
    if (!k) setTimeout(() => navn.focus(), 300);
  }

  function bankKort(b, kontoer) {
    const kort = el("div", { class: "kort bank-kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "🏦 Automatisk fra banken")));
    if (!b) return kort;
    const tid = (iso) => new Date(iso).toLocaleString("nb-NO", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const oppdater = () => visInnstillinger().catch(feil);
    if (!b.satt_opp) {
      const appId = el("input", { type: "text", placeholder: "f.eks. 8d2c…", autocomplete: "off", spellcheck: "false" });
      const filvalg = el("input", { type: "file", accept: ".pem,.key,.txt,application/x-pem-file" });
      const redirect = el("input", { type: "text", value: b.standard_redirect });
      kort.append(
        el("p", { class: "forklaring" }, "Henter transaksjonene fra banken hver natt, så dere slipper å laste ned filer. Går via Enable Banking (open banking, bare lesetilgang). Gratis for egne kontoer."),
        el("ol", { class: "forklaring steg" },
          el("li", {}, "Lag en app hos Enable Banking (Production, redirect ", el("code", {}, b.standard_redirect), ") og trykk «Link accounts»."),
          el("li", {}, "Lim inn app-ID-en og velg nøkkelfilen (.pem) som ble lastet ned."),
          el("li", {}, "Koble til banken med BankID.")),
        el("div", { class: "skjema", style: "margin-top:10px" },
          el("label", { class: "felt" }, el("span", {}, "App-ID (Application ID)"), appId),
          el("label", { class: "felt" }, el("span", {}, "Nøkkelfil (.pem)"), filvalg),
          el("details", {}, el("summary", { class: "forklaring", style: "cursor:pointer;font-weight:800" }, "Avansert: redirect-adresse"),
            el("label", { class: "felt", style: "margin-top:8px" }, el("span", {}, "Må stå under «Allowed redirect URLs» i appen"), redirect)),
          el("button", { class: "knapp", onclick: async (e) => {
            const knapp = e.currentTarget;
            const f = filvalg.files[0];
            if (!appId.value.trim() || !f) return feil(new Error("Fyll inn app-ID og velg nøkkelfilen"));
            if (f.size > 20000) return feil(new Error("Det ser ikke ut som nøkkelfilen"));
            knapp.disabled = true;
            try {
              await api("bank/oppsett", { metode: "PUT", data: { app_id: appId.value.trim(), nokkel: await f.text(), redirect: redirect.value.trim() } });
              toast("Enable Banking er satt opp – koble til banken"); oppdater();
            } catch (er) { feil(er); knapp.disabled = false; }
          } }, "Lagre")));
      return kort;
    }

    const kontoValg = (bk) => {
      const verdi = !bk.aktiv ? "av" : String(bk.konto_id ?? "");
      const sel = el("select", { "aria-label": `Pengeboka-konto for ${bk.navn}` },
        kontoer.map((k) => el("option", { value: k.id, selected: verdi === String(k.id) }, k.navn)),
        el("option", { value: "ny" }, "+ Ny konto"),
        el("option", { value: "av", selected: verdi === "av" }, "Ikke hent"));
      sel.onchange = async () => {
        try {
          const data = sel.value === "av" ? { aktiv: false } : { aktiv: true, konto_id: sel.value === "ny" ? "ny" : Number(sel.value) };
          await api(`bank/konto/${encodeURIComponent(bk.uid)}`, { metode: "PATCH", data }); oppdater();
        } catch (e) { feil(e); }
      };
      return sel;
    };

    const tilkobling = el("div", { class: "bank-tilkobling" });
    const visTilkobling = async (forvalgt) => {
      try {
        const { banker } = await api("bank/banker");
        const valg = el("select", { "aria-label": "Bank" }, banker.map((x) => el("option", { value: x.navn, selected: x.navn === (forvalgt || "DNB") }, x.navn)));
        const adresse = el("input", { type: "text", placeholder: "https://localhost/?code=…", autocomplete: "off", spellcheck: "false" });
        const steg2 = el("div", { class: "skjema", hidden: true },
          el("p", { class: "forklaring" }, "Etter BankID havner du på en side som ikke laster. Det er meningen: kopier hele adressen fra adressefeltet og lim den inn her."),
          el("label", { class: "felt" }, el("span", {}, "Adressen du havnet på"), adresse),
          el("button", { class: "knapp", onclick: async (e) => {
            const knapp = e.currentTarget; knapp.disabled = true; knapp.textContent = "Henter transaksjoner …";
            try { await api("bank/fullfor", { metode: "POST", data: { adresse: adresse.value } }); toast("Banken er koblet til"); oppdater(); }
            catch (er) { feil(er); knapp.disabled = false; knapp.textContent = "Fullfør"; }
          } }, "Fullfør"));
        tilkobling.replaceChildren(el("div", { class: "skjema" },
          el("label", { class: "felt" }, el("span", {}, "Bank"), valg),
          el("button", { class: "knapp", onclick: async (e) => {
            e.currentTarget.disabled = true;
            const vindu = window.open("", "_blank");   // åpnes med en gang, ellers stopper nettleseren det
            try {
              const { url } = await api("bank/start", { metode: "POST", data: { bank: valg.value } });
              if (vindu) vindu.location.href = url;
              else steg2.prepend(el("p", {}, el("a", { href: url, target: "_blank", rel: "noopener" }, "Åpne innloggingen hos banken")));
              steg2.hidden = false; adresse.focus();
            } catch (er) { if (vindu) vindu.close(); feil(er); }
            e.target.disabled = false;
          } }, "Logg inn med BankID"),
          steg2));
      } catch (e) { feil(e); }
    };

    const okter = (b.okter || []).map((o) => el("div", { class: "bank-okt" },
      el("div", { class: "bank-okt-hode" },
        el("b", {}, o.bank),
        o.utlopt ? el("span", { class: "merke borte" }, "Samtykket har gått ut")
          : el("span", { class: `merke ${o.dager_igjen <= 14 ? "pris" : "ny"}` }, `Gyldig i ${o.dager_igjen} dager`)),
      el("ul", { class: "liste" }, o.kontoer.map((bk) => el("li", { class: "bank-konto" },
        el("span", { class: "tx-tekst" },
          el("div", { class: "tx-navn" }, bk.navn),
          el("div", { class: "tx-under" }, [bk.nummer_vis, bk.sist_hentet ? `hentet ${tid(bk.sist_hentet)}` : "ikke hentet ennå"].filter(Boolean).join(" · ")),
          ...(bk.feil && bk.aktiv ? [el("div", { class: "feilmelding liten" }, bk.feil)] : [])),
        kontoValg(bk)))),
      el("div", { class: "ark-knapper" }, ...[
        el("button", { class: "knapp noytral", onclick: async () => {
          if (!confirm(`Koble fra ${o.bank}? Transaksjonene som er hentet, blir liggende.`)) return;
          try { await api(`bank/okt/${encodeURIComponent(o.session_id)}`, { metode: "DELETE" }); oppdater(); } catch (e) { feil(e); }
        } }, "Koble fra"),
        o.utlopt || o.dager_igjen <= 30 ? el("button", { class: "knapp sekundaer", onclick: () => visTilkobling(o.bank) }, "Forny med BankID") : null].filter(Boolean))));

    const sist = b.sist;
    kort.append(...[
      el("p", { class: "forklaring" }, "Nye transaksjoner hentes hver natt og havner i samme kontoer, kategorier og regler som filene. Kjøp som allerede er importert fra fil, blir ikke dobbelt."),
      ...okter,
      b.okter.length ? null : el("p", { class: "forklaring", style: "margin-top:8px" }, `Enable Banking-appen «${b.app?.navn || ""}» er klar. Koble til banken:`),
      tilkobling,
      b.okter.length ? el("div", { class: "ark-knapper", style: "margin-top:12px" },
        el("button", { class: "knapp sekundaer", onclick: async (e) => {
          const knapp = e.currentTarget; knapp.disabled = true;
          try { const r = await api("bank/hent", { metode: "POST" }); toast(r.resultat.nye ? `${r.resultat.nye} nye transaksjoner` : "Ingen nye transaksjoner"); }
          catch (er) { feil(er); }
          oppdater();
        } }, "Hent nå"),
        el("button", { class: "knapp noytral", onclick: () => visTilkobling() }, "Koble til en bank til")) : null,
      sist ? el("p", { class: "forklaring", style: "margin-top:8px" }, `Sist hentet ${tid(sist.tid)}: ${sist.nye} nye.`) : null,
      el("details", { style: "margin-top:10px" }, el("summary", { class: "forklaring", style: "cursor:pointer" }, "Fjern oppsettet"),
        el("p", { class: "forklaring", style: "margin:6px 0" }, "Kobler fra alle banker og sletter app-ID og nøkkel fra Pengeboka. Transaksjonene blir liggende."),
        el("button", { class: "knapp noytral", onclick: async () => {
          if (!confirm("Fjerne bankoppsettet?")) return;
          try { await api("bank/oppsett", { metode: "DELETE" }); oppdater(); } catch (e) { feil(e); }
        } }, "Fjern oppsett"))].filter(Boolean));
    if (!b.okter.length) visTilkobling();
    return kort;
  }

  function matplanKort(m) {
    const kort = el("div", { class: "kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "🧾 Matplan")));
    if (!m) return kort;
    const st = m.status || {};
    const tid = (iso) => new Date(iso).toLocaleString("nb-NO", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    if (m.tilkoblet) {
      kort.append(
        el("p", { class: "forklaring" }, "Dagligvarekjøp kobles mot kvitteringene i Matplan når beløp, butikk og dato stemmer. Matplan får bare vite hvilke kvitteringer som er funnet – aldri resten av bankdataene."),
        st.synket ? el("div", { class: "nokkeltall", style: "margin-top:10px" },
          el("div", {}, el("span", {}, "Med kvittering"), el("b", {}, st.koblet ?? 0)),
          el("div", {}, el("span", {}, "Uten"), el("b", {}, st.uten_kvittering ?? 0)),
          el("div", {}, el("span", {}, "Kvitteringer"), el("b", {}, st.kvitteringer ?? 0))) : null,
        el("p", { class: "forklaring", style: "margin-top:8px" }, st.synket ? `Sist oppdatert ${tid(st.synket)}. Oppdateres hver time og etter hver import.` : ""),
        st.feil ? el("div", { class: "feilmelding", style: "margin-top:8px" }, st.feil) : null,
        el("div", { class: "ark-knapper", style: "margin-top:12px" },
          el("button", { class: "knapp noytral", onclick: async () => {
            if (!confirm("Koble fra Matplan? Koblingene mellom kjøp og kvitteringer fjernes.")) return;
            try { await api("matplan", { metode: "DELETE" }); visInnstillinger().catch(feil); } catch (e) { feil(e); }
          } }, "Koble fra"),
          el("button", { class: "knapp sekundaer", onclick: async (e) => {
            e.currentTarget.disabled = true;
            try { await api("matplan/synk", { metode: "POST" }); toast("Oppdatert fra Matplan"); } catch (er) { feil(er); }
            visInnstillinger().catch(feil);
          } }, "Oppdater nå")));
      return kort;
    }
    const kode = el("input", { type: "text", placeholder: "Lim inn koblingskoden", autocomplete: "off", spellcheck: "false" });
    const url = el("input", { type: "text", value: m.url || m.standard_url });
    kort.append(
      el("p", { class: "forklaring" }, "Koble dagligvarekjøpene i banken mot kvitteringene i Matplan. Da ser dere hvilke kjøp som har kvittering, og varelinjene rett i Pengeboka."),
      el("p", { class: "forklaring", style: "margin-top:8px" }, "Hent koblingskoden i Matplan: Mer → Innstillinger → 🏦 Pengeboka → Kopier."),
      el("div", { class: "skjema", style: "margin-top:10px" },
        el("label", { class: "felt" }, el("span", {}, "Koblingskode"), kode),
        el("details", {}, el("summary", { class: "forklaring", style: "cursor:pointer;font-weight:800" }, "Avansert: adressen til Matplan"),
          el("label", { class: "felt", style: "margin-top:8px" }, el("span", {}, "Adresse inne i Home Assistant"), url)),
        st.feil ? el("div", { class: "feilmelding" }, st.feil) : null,
        el("button", { class: "knapp", onclick: async (e) => {
          const b = e.currentTarget; b.disabled = true;
          try { await api("matplan", { metode: "PUT", data: { kode: kode.value, url: url.value } }); toast("Matplan er koblet til"); visInnstillinger().catch(feil); }
          catch (er) { feil(er); b.disabled = false; }
        } }, "Koble til Matplan")));
    return kort;
  }

  // ------------------------------------------------------------ AI-hjelp til kategorier
  function aiKort(a) {
    const kort = el("div", { class: "kort" }, el("div", { class: "kort-hode" }, el("h2", {}, "🤖 AI-hjelp til kategorier")));
    if (!a) return kort;
    const j = a.jobb || {};
    const t = a.tall || {};
    const tid = (iso) => new Date(iso).toLocaleString("nb-NO", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    const lagre = async (data) => { try { await api("ai", { metode: "PUT", data }); visInnstillinger().catch(feil); } catch (e) { feil(e); } };
    const valg = [["", "Ingen – slått av"], ...(a.oppgaver || []).map((o) => [o.entity_id, o.navn])];
    if (a.oppgave && !valg.some(([v]) => v === a.oppgave)) valg.push([a.oppgave, a.oppgave]);
    const sel = el("select", { "aria-label": "AI-oppgave", onchange: (e) => lagre({ oppgave: e.target.value }) },
      valg.map(([v, n]) => el("option", { value: v, selected: (a.oppgave || "") === v }, n)));
    const bryter = (navn, under, paa, nokkel) => {
      const br = el("span", { class: `bryter${paa ? " paa" : ""}` });
      return el("button", { class: "bryter-rad", onclick: () => lagre({ [nokkel]: !paa }) }, el("span", { class: "rad-tekst" }, navn, el("small", {}, under)), br);
    };
    kort.append(...[
      el("p", { class: "forklaring" }, "Pengeboka spør en AI-oppgave i Home Assistant om kategori for hver mottaker. Velg den lokale modellen deres, så forlater ingenting huset. Det dere har bestemt selv, rører den aldri."),
      a.feil ? el("div", { class: "feilmelding", style: "margin-top:8px" }, a.feil) : null,
      el("div", { class: "skjema", style: "margin-top:10px" }, el("label", { class: "felt" }, el("span", {}, "AI-oppgave i Home Assistant"), sel))].filter(Boolean));
    if (!a.oppgave) return kort;
    kort.append(...[
      bryter("Jobb selvstendig", "AI-en sorterer uten å spørre når den er sikker nok. Dere ser alt i loggen og kan flytte det som er feil.", a.auto, "auto"),
      a.auto ? bryter("Kan lage underkategorier", "Når flere mottakere trenger det. Høyst 5 per gjennomgang og 15 til sammen, aldri hovedkategorier.", a.lag, "lag") : null,
      bryter("Se på nye mottakere hver natt", "Etter bankhentingen. Kjente mottakere får kategori uten å spørre AI-en igjen.", a.nye, "nye"),
      el("div", { class: "nokkeltall", style: "margin-top:10px" },
        el("div", {}, el("span", {}, "Usikre"), el("b", {}, t.forslag ?? 0)),
        el("div", {}, el("span", {}, "Sortert av AI"), el("b", {}, t.transaksjoner ?? 0)),
        el("div", {}, el("span", {}, "Ikke sett ennå"), el("b", {}, t.gjenstar ?? 0)))].filter(Boolean));
    if (j.kjorer) {
      const pst = j.totalt ? Math.round(100 * j.gjort / j.totalt) : 0;
      kort.append(
        el("div", { class: "stolpe", style: "margin-top:12px" }, el("i", { style: `width:${pst}%` })),
        el("p", { class: "forklaring", style: "margin-top:6px" }, `AI-en jobber: ${j.gjort} av ${j.totalt} mottakere · ${j.brukt} sortert · ${j.nye} usikre. Lokale modeller kan bruke lang tid – dere kan lukke appen.`),
        el("div", { class: "ark-knapper", style: "margin-top:10px" },
          el("button", { class: "knapp noytral", onclick: async () => { await api("ai/stopp", { metode: "POST" }).catch(feil); visInnstillinger().catch(feil); } }, "Stopp")));
      clearTimeout(aiKort._t);
      aiKort._t = setTimeout(() => { if (S.fane === "innstillinger" && $("ark").hidden) visInnstillinger().catch(() => {}); }, 5000);
      return kort;
    }
    const sist = a.sist && a.sist.ferdig ? a.sist : null;
    if (sist) kort.append(el("p", { class: "forklaring", style: "margin-top:8px" },
      `Sist ${tid(sist.ferdig)}: ${sist.gjort} av ${sist.totalt} mottakere, ${sist.brukt} sortert, ${sist.nye} usikre${sist.avbrutt ? " (stoppet)" : ""}${sist.hoppet ? `. ${sist.hoppet} fikk ikke svar og tas neste gang` : ""}.${sist.kategorier?.length ? ` Nye underkategorier: ${sist.kategorier.join(", ")}.` : ""}`));
    if (sist && sist.feil) kort.append(el("div", { class: "feilmelding", style: "margin-top:8px" }, sist.feil));
    const start = (alle) => async (e) => {
      e.currentTarget.disabled = true;
      try { await api("ai/start", { metode: "POST", data: { alle } }); toast("AI-en har begynt"); } catch (er) { feil(er); }
      visInnstillinger().catch(feil);
    };
    kort.append(el("div", { class: "ark-knapper", style: "margin-top:12px" },
      t.forslag ? el("button", { class: "knapp", onclick: () => aiForslagArk() }, `Se ${t.forslag} usikre`) : null,
      el("button", { class: `knapp ${t.forslag ? "sekundaer" : ""}`, disabled: !t.gjenstar, onclick: start(false) },
        t.gjenstar ? `Gå gjennom ${t.gjenstar} mottakere` : "Alle mottakere er sett")),
      t.transaksjoner || t.egne ? el("button", { class: "knapp noytral bred", style: "margin-top:10px", onclick: () => aiLoggArk().catch(feil) }, "Se hva AI-en har gjort") : "",
      el("details", { style: "margin-top:10px" }, el("summary", { class: "forklaring", style: "cursor:pointer;font-weight:800" }, "Mer"),
        el("div", { class: "ark-knapper", style: "margin-top:8px" },
          el("button", { class: "knapp noytral", onclick: start(true) }, "Gå gjennom alt på nytt"),
          el("button", { class: "knapp noytral", onclick: async () => {
            if (!confirm("Fjerne alt AI-en har gjort på egen hånd, også kategoriene den har laget? Transaksjonene får tilbake kategorien fra reglene. Det dere har bestemt selv, beholdes.")) return;
            try { const r = await api("ai", { metode: "DELETE" }); toast(`${r.tilbakestilt} transaksjoner tilbakestilt`); } catch (er) { feil(er); }
            visInnstillinger().catch(feil);
          } }, "Angre alt fra AI"))));
    return kort;
  }

  async function aiForslagArk() {
    const d = await api("ai/forslag");
    const kats = d.kategorier.filter((k) => k.gruppe !== "overforing");
    let liste = d.forslag;
    const boks = el("div");
    const svar = async (nokler, godta, kategori_id = null) => {
      try {
        const r = await api("ai/forslag", { metode: "POST", data: { nokler, godta, kategori_id } });
        liste = r.forslag;
        tegn();
        if (!liste.length) { lukkArk(); toast("Ferdig – ingen flere forslag"); visAktiv(); }
      } catch (e) { feil(e); }
    };
    const merke = { "høy": "ny", middels: "pris", lav: "borte" };
    const tegn = () => {
      boks.replaceChildren(
        el("p", { class: "forklaring" }, `${liste.length} ${liste.length === 1 ? "mottaker" : "mottakere"}. Godtar dere et forslag, gjelder det alle kjøp hos mottakeren – også nye.`),
        el("ul", { class: "liste", style: "margin-top:8px" }, liste.map((f) => {
          const sel = katSelect(kats, f.kategori_id, `Kategori for ${f.motpart}`);
          return el("li", { class: "ai-forslag" },
            el("div", { class: "tx-navn" }, f.motpart, " ", el("span", { class: `merke ${merke[f.sikkerhet] || ""}` }, f.sikkerhet)),
            el("div", { class: "tx-under" }, `${f.antall} ${f.antall === 1 ? "kjøp" : "kjøp"} · nå: ${f.forrige ? `${f.forrige_ikon} ${f.forrige}` : "ingen kategori"}${f.grunn ? ` · «${f.grunn}»` : ""}`),
            el("div", { class: "ai-valg" }, sel,
              el("button", { class: "knapp liten", onclick: () => svar([f.nokkel], true, Number(sel.value)) }, ikon("sjekk"), "Godta"),
              el("button", { class: "knapp liten noytral", title: "Behold kategorien som står der nå", onclick: () => svar([f.nokkel], false) }, "Nei")));
        })));
    };
    tegn();
    const sikre = () => liste.filter((f) => f.sikkerhet === "høy").map((f) => f.nokkel);
    visArk(
      el("h3", {}, "🤖 AI-en er usikker på disse"),
      boks,
      el("div", { class: "ark-knapper" },
        el("button", { class: "knapp noytral", onclick: () => { lukkArk(); visAktiv(); } }, "Lukk"),
        el("button", { class: "knapp sekundaer", onclick: () => { const n = sikre(); if (n.length) svar(n, true); else toast("Ingen sikre forslag igjen"); } }, "Godta alle sikre")));
  }
  // Alt AI-en har gjort på egen hånd. Velg en annen kategori for å flytte – da er mottakeren låst for AI-en.
  async function aiLoggArk() {
    const d = await api("ai/logg");
    await lastKategorier();
    const kats = d.valg.filter((k) => k.gruppe !== "overforing");
    const sok = el("input", { type: "search", placeholder: "Søk etter mottaker eller kategori", "aria-label": "Søk" });
    const liste = el("ul", { class: "liste" });
    let grense = 50;
    const bestem = async (f, li, data, tekst) => {
      try {
        await api("ai/forslag", { metode: "POST", data: { nokler: [f.nokkel], ...data } });
        d.mottakere = d.mottakere.filter((x) => x !== f);
        li.remove();
        toast(tekst);
      } catch (e) { feil(e); }
    };
    const tegn = () => {
      const q = sok.value.trim().toLowerCase();
      const treff = d.mottakere.filter((f) => !q || `${f.motpart} ${f.kategori}`.toLowerCase().includes(q));
      liste.replaceChildren(...treff.slice(0, grense).map((f) => {
        const sel = katSelect(kats, f.kategori_id, `Kategori for ${f.motpart}`);
        const li = el("li", { class: "ai-forslag" },
          el("div", { class: "tx-navn" }, f.motpart),
          el("div", { class: "tx-under" }, `${f.antall} kjøp · før: ${f.forrige ? `${f.forrige_ikon} ${f.forrige}` : "ingen kategori"}${f.grunn ? ` · «${f.grunn}»` : ""}`),
          el("div", { class: "ai-valg" }, sel,
            el("button", { class: "knapp liten noytral", title: "Tilbake til det som sto der før", onclick: () => bestem(f, li, { godta: false }, "Satt tilbake") }, "Angre")));
        sel.addEventListener("change", () => bestem(f, li, { godta: true, kategori_id: Number(sel.value) }, `${f.motpart} er flyttet`));
        return li;
      }), treff.length > grense ? el("li", {}, el("button", { class: "vis-mer", onclick: () => { grense += 100; tegn(); } }, `Vis flere (${treff.length - grense})`)) : "",
        treff.length ? "" : el("li", {}, el("p", { class: "tom" }, q ? "Ingen treff." : "Ingenting å se på.")));
    };
    sok.addEventListener("input", () => { grense = 50; tegn(); });
    tegn();
    visArk(
      el("h3", {}, "🤖 Dette har AI-en gjort"),
      el("p", { class: "forklaring" }, "Velg en annen kategori for å flytte mottakeren. Da gjelder valget deres for alle kjøp der, også nye, og AI-en rører den ikke igjen."),
      d.kategorier.length ? [el("div", { class: "ark-etikett" }, "Underkategorier den har laget"),
        el("div", { class: "katvalg" }, d.kategorier.map((k) => el("button", { onclick: () => redigerKategori(k, () => aiLoggArk().catch(feil)) },
          el("span", {}, k.ikon), el("div", {}, k.navn, el("small", {}, `${k.hoved || ""} · ${k.antall} kjøp`)))))] : null,
      el("div", { class: "ark-etikett" }, `Mottakere (${d.mottakere.length})`),
      sok, liste,
      el("div", { class: "ark-knapper" }, el("button", { class: "knapp", onclick: () => { lukkArk(); visAktiv(); } }, "Ferdig")));
  }
  function visAktiv() {
    if (S.fane === "innstillinger") visInnstillinger().catch(feil);
    else if (S.fane === "oversikt") visOversikt().catch(feil);
  }

  async function visInnstillinger() {
    const v = $("v-innstillinger");
    const d = await api("kontoer");
    const kontoRad = (k) => el("li", {}, el("button", { class: "txrad", onclick: () => kontoArk(k, () => visInnstillinger().catch(feil)) },
      el("span", { class: "k-ikon" }, { felles: "👨‍👩‍👧", bruk: "💳", kreditt: "💳", sparing: "🐷", lan: "🏦", annet: "📁" }[k.type] || "📁"),
      el("span", { class: "tx-tekst" },
        el("div", { class: "tx-navn" }, k.navn, " ", k.skjult ? el("span", { class: "merke skjult" }, "Skjult") : null),
        el("div", { class: "tx-under" }, `${k.type_navn} · ${k.antall} transaksjoner${k.til ? ` · siste ${dato(k.til, true)}` : ""}`)),
      ikon("hoyre")));
    v.replaceChildren(el("div", { class: "rutenett" },
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Kontoer")),
        d.kontoer.length ? el("ul", { class: "liste" }, d.kontoer.map(kontoRad)) : el("p", { class: "tom" }, "Ingen kontoer ennå."),
        el("button", { class: "knapp noytral bred", style: "margin-top:10px", onclick: () => kontoArk(null, () => visInnstillinger().catch(feil)) }, ikon("pluss"), "Ny konto")),
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Egne regler")),
        el("p", { class: "forklaring" }, "Laget når dere velger «Gjelder alle fra …» på en transaksjon. Reglene går foran de innebygde."),
        d.regler.length ? el("ul", { class: "liste", style: "margin-top:6px" }, d.regler.map((r) => el("li", {}, el("div", { class: "txrad" },
          el("span", { class: "k-ikon" }, r.ikon),
          el("span", { class: "tx-tekst" }, el("div", { class: "tx-navn" }, `«${r.monster}»`), el("div", { class: "tx-under" }, `${r.kategori} · ${r.treff} treff${r.laget_av ? ` · laget av ${r.laget_av}` : ""}`)),
          el("button", { class: "ikonknapp flat", "aria-label": "Slett regel", onclick: async () => {
            try { await api(`regler/${r.id}`, { metode: "DELETE" }); visInnstillinger().catch(feil); } catch (e) { feil(e); }
          } }, ikon("kryss"))))))
          : el("p", { class: "tom" }, "Ingen egne regler ennå.")),
      bankKort(await api("bank").catch(() => null), d.kontoer),
      matplanKort(await api("matplan").catch(() => null)),
      aiKort(await api("ai?oppgaver=1").catch(() => null)),
      el("div", { class: "kort" },
        el("div", { class: "kort-hode" }, el("h2", {}, "Data")),
        el("p", { class: "forklaring" }, "Alt lagres bare i denne appen i Home Assistant. Den kontakter bare Enable Banking (hvis automatisk henting er satt opp), Matplan og – hvis dere har valgt en – AI-oppgaven i Home Assistant. Da sendes mottaker, banktekst, antall og typisk beløp per mottaker, aldri saldo eller kontonumre. Husk passord på sikkerhetskopiene."),
        el("a", { class: "knapp noytral bred", style: "margin-top:12px", href: "api/eksport.csv", download: "pengeboka.csv" }, ikon("last-ned"), "Last ned alt som CSV"))));
  }

  // ------------------------------------------------------------ tastatur (PC)
  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || !$("ark").hidden) return;
    if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
    if (e.key === "/") {
      e.preventDefault();
      if (S.fane !== "transaksjoner") byttFane("transaksjoner");
      setTimeout(() => document.querySelector('#v-transaksjoner input[type="search"]')?.focus(), 150);
    } else if (S.fane === "oversikt" && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
      document.querySelector(`#v-oversikt button[data-steg="${e.key === "ArrowLeft" ? "-1" : "1"}"]:not([disabled])`)?.click();
    } else if (/^[1-5]$/.test(e.key)) {
      byttFane(["oversikt", "transaksjoner", "budsjett", "faste", "import"][+e.key - 1]);
    }
  });

  // ------------------------------------------------------------ start
  byttFane("oversikt");
})();
