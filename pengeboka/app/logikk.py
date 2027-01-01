"""Pengeboka – all logikk. Bare regler og enkel statistikk, ingen AI.

Kort om tallene:
- Overføringer mellom egne kontoer (også skjulte) telles aldri som forbruk.
- Oversikten bruker bare kontoer som ikke er skjult.
- «Brukt» i en kategori = penger ut minus refusjoner inn.
"""
from __future__ import annotations

import calendar
import csv
import io
import os
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from statistics import median
from zoneinfo import ZoneInfo

import bank
import fil
import matplan
import regler
from ai import SIKKERHET
from db import Database, naa_iso

KONTOTYPER = {"bruk": "Brukskonto", "felles": "Felleskonto", "kreditt": "Kredittkort",
              "sparing": "Sparekonto", "lan": "Lån", "annet": "Annet"}
OVERFORING_DAGER = 4          # maks dager mellom de to halvdelene av en overføring
IMPORT_PAMINNELSE_DAGER = 35  # «på tide å importere» etter så mange dager


class Feil(Exception):
    pass


def kr(ore: int | float) -> str:
    """12345600 → «123 456 kr»"""
    n = round(ore / 100)
    return f"{n:,}".replace(",", " ").replace("-", "−") + " kr"


def _ym(d: str | date) -> str:
    return (d.isoformat() if isinstance(d, date) else d)[:7]


def _forrige_maned(ym: str, n: int = 1) -> str:
    y, m = map(int, ym.split("-"))
    m -= n
    while m < 1:
        m += 12
        y -= 1
    return f"{y:04d}-{m:02d}"


def _dager_i(ym: str) -> int:
    y, m = map(int, ym.split("-"))
    return calendar.monthrange(y, m)[1]


# Grenser for AI-en: hva som skal til før den får lage en underkategori selv
AI_VERSJON = 2            # økes når inndelingen endres, så AI-en ser på alt én gang til
AI_MIN_MOTTAKERE = 2
AI_MIN_KJOP = 4
AI_MAKS_NYE = 5           # per gjennomgang
AI_MAKS_TOTALT = 15
AI_MAKS_UNDER = 10        # underkategorier under én hovedkategori


def _kategorinavn(v) -> str | None:
    """Et brukbart kategorinavn fra AI-en, eller None."""
    navn = re.sub(r"\s+", " ", str(v or "")).strip(" .,\"'«»")
    if not re.fullmatch(r"[A-Za-zÆØÅæøåÉéÜüÖöÄä][A-Za-zÆØÅæøåÉéÜüÖöÄä &/-]{2,29}", navn) or navn.lower() in ("null", "none", "ingen", "ukjent"):
        return None
    return navn[0].upper() + navn[1:]


def _ligner(a: str, b: str) -> bool:
    a, b = (re.sub(r"[^a-zæøå]", "", x.lower().replace("&", "og")) for x in (a, b))
    return bool(a and b) and (a == b or SequenceMatcher(None, a, b).ratio() >= 0.85)


class Pengeboka:
    def __init__(self, db: Database, tz: str | None = None):
        self.db = db
        self.tz = ZoneInfo(tz or os.environ.get("TZ") or "Europe/Oslo")
        self._standard()

    def i_dag(self) -> date:
        return datetime.now(self.tz).date()

    # ------------------------------------------------------------ oppstart
    def _standard(self) -> None:
        if not self.db.verdi("SELECT COUNT(*) FROM kategorier"):
            self._lag_inndeling()
            self.db.sett_innstilling("kategori_versjon", regler.KATEGORI_VERSJON)
            return
        if (self.db.innstilling("kategori_versjon") or 1) < regler.KATEGORI_VERSJON:
            self._oppgrader_kategorier()

    def _lag_inndeling(self) -> None:
        """Lager hoved- og underkategoriene som mangler, og setter plass og rekkefølge på de innebygde."""
        c = self.db.con
        finnes = {r[1].casefold(): (r[0], r[2]) for r in c.execute("SELECT id, navn, gruppe FROM kategorier")}
        ider: dict[str, int] = {}
        for i, (navn, ikon, gruppe, hoved) in enumerate(regler.KATEGORIER):
            kid, g = finnes.get(navn.casefold(), (None, None))
            if kid and g != gruppe:  # samme navn i en annen gruppe: den gamle viker
                c.execute("UPDATE kategorier SET navn = ? WHERE id = ?", (f"{navn} ({g})", kid))
                kid = None
            if kid:
                c.execute("UPDATE kategorier SET navn = ?, forelder_id = ?, rekkefolge = ? WHERE id = ?",
                          (navn, ider.get(hoved), i, kid))
            else:
                kid = c.execute("INSERT INTO kategorier(navn, ikon, gruppe, forelder_id, rekkefolge) VALUES(?,?,?,?,?)",
                                (navn, ikon, gruppe, ider.get(hoved), i)).lastrowid
            ider[navn] = kid

    def _oppgrader_kategorier(self) -> None:
        """Flytter alt til den nye inndelingen. Valg gjort for hånd, egne regler, AI-svar og budsjetter følger med.
        Databasen kopieres først, og alt skjer i én transaksjon: enten flyttes alt, eller ingenting."""
        gammel_versjon = self.db.innstilling("kategori_versjon") or 1
        self.db.sikkerhetskopi("pengeboka-for-0.10.0.db")
        ikoner = {n: i for n, i, _, _ in regler.KATEGORIER}
        with self.db.transaksjon():
            c = self.db.con
            if gammel_versjon < 2:
                for gammel, ny in regler.NYTT_NAVN.items():
                    if c.execute("SELECT 1 FROM kategorier WHERE navn = ?", (gammel,)).fetchone() and \
                            not c.execute("SELECT 1 FROM kategorier WHERE navn = ?", (ny,)).fetchone():
                        c.execute("UPDATE kategorier SET navn = ? WHERE navn = ?", (ny, gammel))
                self._bedre_navn()
            # Raden beholdes og får nytt navn, så alt som peker på den, følger med av seg selv
            for gammel, ny in regler.FLYTT.items():
                rad = c.execute("SELECT id, budsjett_ore FROM kategorier WHERE navn = ? AND gruppe = 'utgift'", (gammel,)).fetchone()
                if not rad:
                    continue
                opptatt = next((r for r in c.execute("SELECT id, navn, gruppe, budsjett_ore FROM kategorier").fetchall()
                                if r["navn"].casefold() == ny.casefold()), None)
                if opptatt and opptatt["gruppe"] == "utgift":  # dere hadde laget en med det navnet selv
                    self._flytt_innhold(rad["id"], opptatt["id"])
                    c.execute("DELETE FROM kategorier WHERE id = ?", (rad["id"],))
                elif not opptatt:
                    c.execute("UPDATE kategorier SET navn = ?, ikon = ? WHERE id = ?", (ny, ikoner[ny], rad["id"]))
            self._lag_inndeling()
            # Egne kategorier blir hovedkategorier etter de innebygde
            innebygd = {n for n, _, _, _ in regler.KATEGORIER}
            for kid, navn in c.execute("SELECT id, navn FROM kategorier").fetchall():
                if navn not in innebygd:
                    c.execute("UPDATE kategorier SET rekkefolge = ? WHERE id = ?", (1000 + kid, kid))
            # Et budsjett på en hovedkategori gjelder alt under den: legg til det underkategoriene allerede har
            c.execute("""UPDATE kategorier SET budsjett_ore = budsjett_ore + (
                             SELECT COALESCE(SUM(u.budsjett_ore), 0) FROM kategorier u WHERE u.forelder_id = kategorier.id)
                         WHERE forelder_id IS NULL AND budsjett_ore IS NOT NULL""")
            c.execute("UPDATE kategorier SET skjult = 0 WHERE id IN (SELECT forelder_id FROM kategorier WHERE skjult = 0)")
            self._finere_plass()
            c.execute("INSERT INTO innstillinger(nokkel, verdi) VALUES('kategori_versjon', ?) "
                      "ON CONFLICT(nokkel) DO UPDATE SET verdi = excluded.verdi", (str(regler.KATEGORI_VERSJON),))
        self.kategoriser_alle()

    def _finere_plass(self) -> None:
        """Det som ligger rett på en hovedkategori, får underkategori når butikken er kjent og hører hjemme der."""
        c = self.db.con
        under = {r["navn"]: (r["id"], r["forelder_id"]) for r in
                 c.execute("SELECT id, navn, forelder_id FROM kategorier WHERE forelder_id IS NOT NULL")}

        def finn(tekst, hoved):
            k = regler.kjent(regler.rydd(tekst))
            kid, f = under.get(k[1], (None, None)) if k else (None, None)
            return kid if f == hoved else None
        for tabell, nokkel, felt, hvor in (("transaksjoner", "id", "tekst", "AND kilde = 'manuell'"),
                                           ("regler", "id", "monster", ""), ("ai_forslag", "nokkel", "motpart", "")):
            for r in c.execute(f"SELECT {nokkel} AS n, {felt} AS tekst, kategori_id FROM {tabell} WHERE kategori_id IN "
                               f"(SELECT forelder_id FROM kategorier WHERE forelder_id IS NOT NULL) {hvor}").fetchall():
                ny = finn(r["tekst"], r["kategori_id"])
                if ny:
                    c.execute(f"UPDATE {tabell} SET kategori_id = ? WHERE {nokkel} = ?", (ny, r["n"]))

    def _bedre_navn(self) -> None:
        """Bedre navn på mottakere (f.eks. «Vipps: Ruter» → «Ruter»); valg for faste trekk følger med."""
        c = self.db.con
        bytte: dict[str, set[str]] = {}
        for tid, tekst, gml in c.execute("SELECT id, tekst, motpart FROM transaksjoner").fetchall():
            ny = regler.motpart(tekst)[:80]
            bytte.setdefault(gml, set()).add(ny)
            if ny != gml:
                c.execute("UPDATE transaksjoner SET motpart = ? WHERE id = ?", (ny, tid))
        for gml, nye in bytte.items():
            if len(nye) == 1 and gml not in nye:
                c.execute("UPDATE OR IGNORE merknader SET nokkel = ? WHERE nokkel = ?", (f"fast:{next(iter(nye))}", f"fast:{gml}"))

    # ------------------------------------------------------------ kontoer
    def kontoer(self) -> list[dict]:
        rader = self.db.rader("""
            SELECT k.*, COUNT(t.id) AS antall, MIN(t.dato) AS fra, MAX(t.dato) AS til,
                   (SELECT MAX(i.tid) FROM importer i WHERE i.konto_id = k.id) AS sist_importert
            FROM kontoer k LEFT JOIN transaksjoner t ON t.konto_id = k.id
            GROUP BY k.id ORDER BY k.skjult, k.rekkefolge, k.id""")
        for r in rader:
            r["type_navn"] = KONTOTYPER.get(r["type"], r["type"])
            r["nummer_vis"] = fil.vis_nummer(r.get("nummer"))
        return rader

    def _sett_nummer(self, kid: int, nummer: str | None) -> None:
        nr = fil.kontonummer(nummer) if nummer else None
        if nummer and not nr:
            raise Feil("Kontonummeret må ha 11 siffer")
        if nr and self.db.verdi("SELECT id FROM kontoer WHERE nummer = ? AND id != ?", (nr, kid)):
            raise Feil("En annen konto har allerede det kontonummeret")
        self.db.kjor("UPDATE kontoer SET nummer = ? WHERE id = ?", (nr, kid))

    def lagre_konto(self, d: dict, kid: int | None = None) -> dict:
        navn = str(d.get("navn") or "").strip()[:60]
        typ = d.get("type") or "bruk"
        if typ not in KONTOTYPER:
            raise Feil("Ukjent kontotype")
        if kid is None:
            if not navn:
                raise Feil("Gi kontoen et navn")
            kid = self.db.kjor("INSERT INTO kontoer(navn, type, skjult, rekkefolge, opprettet) VALUES(?,?,?,?,?)",
                               (navn, typ, 1 if d.get("skjult") else 0,
                                (self.db.verdi("SELECT MAX(rekkefolge) FROM kontoer") or 0) + 1, naa_iso()))
            if d.get("nummer"):
                try:
                    self._sett_nummer(kid, d["nummer"])
                except Feil:
                    self.db.kjor("DELETE FROM kontoer WHERE id = ?", (kid,))
                    raise
        else:
            gml = self.db.rad("SELECT * FROM kontoer WHERE id = ?", (kid,))
            if not gml:
                raise Feil("Fant ikke kontoen")
            self.db.kjor("UPDATE kontoer SET navn = ?, type = ?, skjult = ? WHERE id = ?",
                         (navn or gml["navn"], typ, 1 if d.get("skjult", gml["skjult"]) else 0, kid))
            if "nummer" in d:
                self._sett_nummer(kid, d["nummer"])
            if typ != gml["type"] or ("nummer" in d and fil.kontonummer(d["nummer"]) != gml["nummer"]):
                self.finn_overforinger(nullstill=True)
        return next(k for k in self.kontoer() if k["id"] == kid)

    def slett_konto(self, kid: int) -> None:
        self.db.kjor("DELETE FROM kontoer WHERE id = ?", (kid,))
        self.finn_overforinger(nullstill=True)

    # ------------------------------------------------------------ kategorier
    def kategorier(self, alle: bool = True) -> list[dict]:
        """Hovedkategoriene i rekkefølge, hver fulgt av underkategoriene sine."""
        rader = self.db.rader("SELECT k.*, h.navn AS hoved FROM kategorier k LEFT JOIN kategorier h ON h.id = k.forelder_id"
                              + ("" if alle else " WHERE k.skjult = 0") + " ORDER BY k.rekkefolge, k.id")
        ider = {k["id"] for k in rader}
        under: dict[int, list[dict]] = defaultdict(list)
        for k in rader:
            if k["forelder_id"] in ider:
                under[k["forelder_id"]].append(k)
        return [x for k in rader if k["forelder_id"] not in ider for x in (k, *under[k["id"]])]

    def _kat_map(self) -> dict[str, int]:
        """Innebygd navn → id. Husker kategorier dere har gitt nytt navn eller slått sammen med en annen."""
        gyldige = {r["navn"]: r["id"] for r in self.db.rader("SELECT id, navn FROM kategorier")}
        ider = set(gyldige.values())
        return {**{n: i for n, i in (self.db.innstilling("kategori_alias") or {}).items() if i in ider}, **gyldige}

    def _familie(self, kid: int) -> list[int]:
        """Kategorien selv og underkategoriene dens."""
        return [kid, *(r["id"] for r in self.db.rader("SELECT id FROM kategorier WHERE forelder_id = ?", (kid,)))]

    def _flytt_innhold(self, fra: int, til: int) -> None:
        c = self.db.con
        for tabell, felt in (("transaksjoner", "kategori_id"), ("regler", "kategori_id"), ("ai_forslag", "kategori_id"),
                             ("ai_forslag", "forrige_id"), ("ai_forslag", "onske_under")):
            c.execute(f"UPDATE {tabell} SET {felt} = ? WHERE {felt} = ?", (til, fra))
        sum_ = c.execute("SELECT SUM(budsjett_ore) FROM kategorier WHERE id IN (?, ?)", (fra, til)).fetchone()[0]
        c.execute("UPDATE kategorier SET budsjett_ore = ? WHERE id = ?", (sum_, til))

    def _husk_alias(self, navn: str, fra: int, til: int) -> None:
        alias = {n: (til if i == fra else i) for n, i in (self.db.innstilling("kategori_alias") or {}).items()}
        alias[navn] = til
        self.db.sett_innstilling("kategori_alias", alias)

    def slaa_sammen(self, fra: int, til: int) -> None:
        """Flytter alt fra en kategori til en annen og fjerner den første."""
        a = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (fra,))
        b = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (til,))
        if not a or not b or fra == til:
            raise Feil("Velg en annen kategori å flytte til")
        if a["gruppe"] != b["gruppe"] or a["gruppe"] == "overforing":
            raise Feil("Kategoriene må være av samme type")
        if a["navn"] == regler.DAGLIGVARER:
            raise Feil("Dagligvarer brukes av Matplan og kan ikke slås sammen med en annen")
        if self.db.verdi("SELECT 1 FROM kategorier WHERE forelder_id = ?", (fra,)):
            raise Feil("Flytt underkategoriene først")
        with self.db.transaksjon():
            self._flytt_innhold(fra, til)
            self._husk_alias(a["navn"], fra, til)
            self.db.con.execute("DELETE FROM kategorier WHERE id = ?", (fra,))
        self.kategoriser_alle()

    def _kat_id(self, navn: str) -> int | None:
        return self.db.verdi("SELECT id FROM kategorier WHERE navn = ?", (navn,))

    def lagre_kategori(self, d: dict, kid: int | None = None) -> dict:
        navn = str(d.get("navn") or "").strip()[:40]
        ikon = str(d.get("ikon") or "").strip()[:8] or "📦"
        gruppe = d.get("gruppe") or "utgift"
        if gruppe not in ("utgift", "inntekt", "sparing"):
            raise Feil("Ukjent gruppe")
        budsjett = d.get("budsjett")
        budsjett_ore = None if budsjett in (None, "") else int(round(float(str(budsjett).replace(",", ".").replace(" ", "")) * 100))
        if budsjett_ore is not None and budsjett_ore < 0:
            raise Feil("Budsjettet kan ikke være negativt")
        forelder = int(d["forelder_id"]) if d.get("forelder_id") not in (None, "") else None
        if forelder is not None:
            f = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (forelder,))
            if not f or f["forelder_id"] or forelder == kid:
                raise Feil("Velg en hovedkategori å legge den under")
            egen = self.db.verdi("SELECT gruppe FROM kategorier WHERE id = ?", (kid,)) if kid else gruppe
            if f["gruppe"] != "utgift" or egen != "utgift":
                raise Feil("Bare utgifter kan ha underkategorier")
            if kid and self.db.verdi("SELECT 1 FROM kategorier WHERE forelder_id = ?", (kid,)):
                raise Feil("Kategorien har egne underkategorier og må være en hovedkategori")
        if kid is None:
            if not navn:
                raise Feil("Gi kategorien et navn")
            if self._kat_id(navn):
                raise Feil("Det finnes allerede en kategori med det navnet")
            kid = self.db.kjor("INSERT INTO kategorier(navn, ikon, gruppe, budsjett_ore, forelder_id, rekkefolge) VALUES(?,?,?,?,?,?)",
                               (navn, ikon, gruppe, budsjett_ore, forelder, (self.db.verdi("SELECT MAX(rekkefolge) FROM kategorier") or 0) + 1))
        else:
            gml = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (kid,))
            if not gml:
                raise Feil("Fant ikke kategorien")
            if gml["gruppe"] == "overforing":
                raise Feil("Overføring kan ikke endres")
            if navn and navn != gml["navn"] and self._kat_id(navn):
                raise Feil("Det finnes allerede en kategori med det navnet")
            if navn and navn != gml["navn"]:
                if gml["navn"] == regler.DAGLIGVARER:
                    raise Feil("Dagligvarer brukes av Matplan og må beholde navnet")
                self._husk_alias(gml["navn"], kid, kid)
            self.db.kjor("UPDATE kategorier SET navn = ?, ikon = ?, budsjett_ore = ?, skjult = ?, forelder_id = ? WHERE id = ?",
                         (navn or gml["navn"], ikon if d.get("ikon") else gml["ikon"],
                          budsjett_ore if "budsjett" in d else gml["budsjett_ore"],
                          1 if d.get("skjult", gml["skjult"]) else 0,
                          forelder if "forelder_id" in d else gml["forelder_id"], kid))
        return self.db.rad("SELECT * FROM kategorier WHERE id = ?", (kid,))

    def lagre_budsjett(self, budsjett: dict) -> None:
        """{kategori_id: kroner eller None}"""
        with self.db.transaksjon():
            for kid, kroner in budsjett.items():
                ore = None if kroner in (None, "") else int(round(float(str(kroner).replace(",", ".").replace(" ", "")) * 100))
                self.db.con.execute("UPDATE kategorier SET budsjett_ore = ? WHERE id = ? AND gruppe != 'overforing'",
                                    (ore if ore is None or ore >= 0 else None, int(kid)))

    # ------------------------------------------------------------ regler
    def regler(self) -> list[dict]:
        return self.db.rader("""
            SELECT r.*, k.navn AS kategori, k.ikon,
                   (SELECT COUNT(*) FROM transaksjoner t WHERE t.regel_id = r.id) AS treff
            FROM regler r JOIN kategorier k ON k.id = r.kategori_id ORDER BY r.monster""")

    def _egne_regler(self) -> list[dict]:
        return sorted(self.regler(), key=lambda r: -len(r["monster"]))

    def lag_regel(self, monster: str, kategori_id: int, av: str | None) -> dict:
        m = regler.rydd(monster) or monster.strip().lower()
        if len(m) < 2:
            raise Feil("Mønsteret er for kort")
        if not self.db.rad("SELECT id FROM kategorier WHERE id = ?", (kategori_id,)):
            raise Feil("Ukjent kategori")
        self.db.kjor("INSERT INTO regler(monster, kategori_id, laget_av, opprettet) VALUES(?,?,?,?) "
                     "ON CONFLICT(monster) DO UPDATE SET kategori_id = excluded.kategori_id, laget_av = excluded.laget_av",
                     (m, kategori_id, av, naa_iso()))
        self.kategoriser_alle()
        return self.db.rad("SELECT * FROM regler WHERE monster = ?", (m,))

    def slett_regel(self, rid: int) -> None:
        self.db.kjor("UPDATE transaksjoner SET kategori_id = NULL, kilde = NULL, regel_id = NULL WHERE regel_id = ?", (rid,))
        self.db.kjor("DELETE FROM regler WHERE id = ?", (rid,))
        self.kategoriser_alle()

    # ------------------------------------------------------------ import
    def _les(self, data: bytes, oppsett: dict | None) -> tuple[list, dict]:
        try:
            rader = fil.les(data)
            if not oppsett or not oppsett.get("kolonner"):
                oppsett = fil.gjett_oppsett(rader)
            return rader, oppsett
        except fil.Filfeil as e:
            raise Feil(str(e)) from None

    @staticmethod
    def _fingeravtrykk(tx: list[dict]) -> list[str]:
        """dato|beløp|tekst – med løpenummer når samme kjøp står flere ganger samme dag."""
        teller: dict[str, int] = defaultdict(int)
        ut = []
        for t in tx:
            grunn = f"{t['dato']}|{t['belop_ore']}|{regler.rydd(t['tekst'])}"
            teller[grunn] += 1
            ut.append(f"{grunn}#{teller[grunn]}")
        return ut

    def _gjett_konto(self, nummer: str | None, fa: list[str]) -> dict | None:
        """Hvilken konto filen hører til: kontonummeret, ellers transaksjoner som er importert før."""
        if nummer:
            k = self.db.rad("SELECT id FROM kontoer WHERE nummer = ?", (nummer,))
            if k:
                return {"id": k["id"], "grunn": "kontonummer"}
        if not fa:
            return None
        beste = None
        for k in self.db.rader("SELECT id, nummer FROM kontoer"):
            if nummer and k["nummer"]:
                continue  # en konto med et annet nummer kan ikke være denne
            fins = {r["fingeravtrykk"] for r in self.db.rader(
                "SELECT fingeravtrykk FROM transaksjoner WHERE konto_id = ?", (k["id"],))}
            treff = sum(1 for f in fa if f in fins)
            if treff and (beste is None or treff > beste[1]):
                beste = (k["id"], treff)
        if beste and beste[1] >= min(3, len(fa)) and beste[1] >= 0.2 * len(fa):
            return {"id": beste[0], "grunn": "tidligere"}
        return None

    def forhandsvis(self, data: bytes, konto_id: int | None, oppsett: dict | None = None, filnavn: str = "") -> dict:
        rader, oppsett = self._les(data, oppsett)
        svar = {"oppsett": oppsett, "overskrifter": fil.overskrifter(rader, oppsett),
                "radeksempel": [[str(x) for x in r] for r in rader[max(0, oppsett.get("overskrift", -1) + 1):][:5]]}
        try:
            tolket = fil.tolk_rader(rader, oppsett)
        except fil.Filfeil as e:
            return {**svar, "feil": str(e)}
        tx = tolket["transaksjoner"]
        if not tx:
            return {**svar, "feil": "Fant ingen transaksjoner med disse kolonnene. Sjekk valgene under."}
        fa = self._fingeravtrykk(tx)
        nummer = fil.finn_kontonummer(rader, tx, filnavn)
        gjettet = self._gjett_konto(nummer, fa)
        if not konto_id and gjettet:
            konto_id = gjettet["id"]
        fins = set()
        if konto_id:
            fins = {r["fingeravtrykk"] for r in self.db.rader(
                "SELECT fingeravtrykk FROM transaksjoner WHERE konto_id = ?", (konto_id,))}
        nye = sum(1 for f in fa if f not in fins)
        datoer = sorted(t["dato"] for t in tx)
        return {**svar, "antall": len(tx), "nye": nye, "duplikater": len(tx) - nye, "hoppet": tolket["hoppet"],
                "reservert": tolket.get("reservert", 0), "konto": gjettet, "konto_id": konto_id,
                "kontonummer": nummer, "kontonummer_vis": fil.vis_nummer(nummer),
                "kontotype": self._gjett_type(tx),
                "fra": datoer[0], "til": datoer[-1],
                "eksempel": [{**t, "motpart": regler.motpart(t["tekst"])} for t in tx[:6]],
                "sum_inn": sum(t["belop_ore"] for t in tx if t["belop_ore"] > 0),
                "sum_ut": -sum(t["belop_ore"] for t in tx if t["belop_ore"] < 0)}

    @staticmethod
    def _gjett_type(tx: list[dict]) -> str:
        """Grovt forslag til kontotype for en ny konto: mange kortkjøp = brukskonto, få store inn = sparing."""
        ut = [t for t in tx if t["belop_ore"] < 0]
        inn = [t for t in tx if t["belop_ore"] > 0]
        if tx and len(ut) >= 0.8 * len(tx) and any("innbetaling" in t["tekst"].lower() or "betaling" in t["tekst"].lower() for t in inn):
            if len(inn) <= max(2, len(tx) // 10):
                return "kreditt"
        if len(tx) <= 30 and len(ut) <= len(inn) and all(regler.ser_ut_som_overforing(t["tekst"]) or abs(t["belop_ore"]) >= 50000 for t in tx):
            return "sparing"
        return "bruk"

    def importer(self, data: bytes, filnavn: str, konto_id: int | None, oppsett: dict | None, av: str | None) -> dict:
        rader, oppsett = self._les(data, oppsett)
        try:
            tx = fil.tolk_rader(rader, oppsett)["transaksjoner"]
        except fil.Filfeil as e:
            raise Feil(str(e)) from None
        if not tx:
            raise Feil("Fant ingen transaksjoner i filen")
        nummer = fil.finn_kontonummer(rader, tx, filnavn)
        if not konto_id:
            gjettet = self._gjett_konto(nummer, self._fingeravtrykk(tx))
            konto_id = gjettet["id"] if gjettet else None
        konto = self.db.rad("SELECT * FROM kontoer WHERE id = ?", (konto_id,)) if konto_id else None
        if not konto:
            raise Feil("Velg hvilken konto filen gjelder")
        if nummer and konto["nummer"] and konto["nummer"] != nummer:
            raise Feil(f"Filen gjelder konto {fil.vis_nummer(nummer)}, men {konto['navn']} har {fil.vis_nummer(konto['nummer'])}")
        if nummer and not konto["nummer"] and not self.db.verdi("SELECT id FROM kontoer WHERE nummer = ?", (nummer,)):
            self.db.kjor("UPDATE kontoer SET nummer = ? WHERE id = ?", (nummer, konto_id))  # lær nummeret
        r = self._lagre(konto_id, tx, filnavn, av, bank=False)
        self.db.sett_innstilling("sist_oppsett", oppsett)
        return r

    def importer_bank(self, konto_id: int, tx: list[dict], navn: str, av: str | None) -> dict:
        """Transaksjoner hentet automatisk fra banken (se bank.py). tx har i tillegg «ref» fra banken."""
        if not self.db.verdi("SELECT 1 FROM kontoer WHERE id = ?", (konto_id,)):
            raise Feil("Fant ikke kontoen")
        r = self._lagre(konto_id, tx, navn, av, bank=True)
        fjernet = self.rydd_duplikater(konto_id)
        return {**r, "nye": max(0, r["nye"] - fjernet)}

    def rydd_duplikater(self, konto_id: int | None = None) -> int:
        """Slår sammen kjøp som er hentet fra banken to ganger fordi banken byttet id og tekst.

        To rader regnes som samme kjøp bare når alt dette stemmer: begge kom fra banken, i hver sin
        henting, på samme konto, med samme beløp, innen en dag, med ulik tekst som likevel har de
        samme ordene (bare tall, referanser og rekkefølge skiller). To like kjøp på samme dag kommer
        i samme henting og med lik tekst, og blir derfor aldri slått sammen.
        Raden med valg gjort for hånd beholdes; den får bankens nyeste id."""
        sql = ("SELECT t.id, t.konto_id, t.import_id, t.dato, t.belop_ore, t.tekst, t.bank_ref, t.kilde, t.kategori_id, "
               "t.regel_id, t.notat, t.endret_av, t.endret, t.ikke_overforing, kk.matplan_id FROM transaksjoner t "
               "LEFT JOIN kvittering_kobling kk ON kk.transaksjon_id = t.id WHERE t.bank_ref IS NOT NULL")
        rader = self.db.rader(sql + (" AND t.konto_id = ?" if konto_id else "") + " ORDER BY t.id", (konto_id,) if konto_id else ())
        grupper: dict[tuple[int, int], list[dict]] = defaultdict(list)
        for r in rader:
            grupper[(r["konto_id"], r["belop_ore"])].append(r)
        par = []
        borte: set[int] = set()
        for liste in grupper.values():
            if len(liste) < 2:
                continue
            for i, b in enumerate(liste):
                if b["id"] in borte:
                    continue
                for a in liste[:i]:
                    if a["id"] in borte or a["import_id"] == b["import_id"] or a["tekst"] == b["tekst"]:
                        continue
                    if abs((date.fromisoformat(a["dato"]) - date.fromisoformat(b["dato"])).days) > 1:
                        continue
                    if regler.lik_tekst(a["tekst"], b["tekst"]) < 0.6:
                        continue
                    par.append((a, b))
                    borte.update((a["id"], b["id"]))
                    break
        if not par:
            return 0

        def verdi(r):  # hvor mye som er gjort for hånd på raden
            return (r["matplan_id"] is not None, r["kilde"] == "manuell", bool(r["notat"]), r["ikke_overforing"], -r["id"])
        with self.db.transaksjon():
            c = self.db.con
            for a, b in par:
                behold, fjern = (a, b) if verdi(a) >= verdi(b) else (b, a)
                nyeste = max((a, b), key=lambda r: r["id"])
                endr = {"bank_ref": nyeste["bank_ref"], "tekst": nyeste["tekst"]}
                if not behold["notat"] and fjern["notat"]:
                    endr["notat"] = fjern["notat"]
                if fjern["kilde"] == "manuell" and behold["kilde"] != "manuell":
                    endr.update(kategori_id=fjern["kategori_id"], kilde="manuell", regel_id=None,
                                endret_av=fjern["endret_av"], endret=fjern["endret"])
                if fjern["ikke_overforing"]:
                    endr["ikke_overforing"] = 1
                c.execute("UPDATE transaksjoner SET par_id = NULL WHERE par_id = ?", (fjern["id"],))
                c.execute("DELETE FROM transaksjoner WHERE id = ?", (fjern["id"],))
                c.execute(f"UPDATE transaksjoner SET {', '.join(f'{k} = ?' for k in endr)} WHERE id = ?",
                          (*endr.values(), behold["id"]))
        self.finn_overforinger()
        return len(par)

    def _lagre(self, konto_id: int, tx: list[dict], filnavn: str, av: str | None, bank: bool) -> dict:
        """Felles for fil og bank. Det samme kjøpet kan komme både fra en fil og fra banken, med litt
        ulik tekst og dato. Da regnes det som samme transaksjon når beløpet er likt og datoen er innen
        tre dager, og raden får begge kjennetegnene – så verken ny fil eller ny henting dobbeltfører."""
        fa = [f"bank:{t['ref']}" for t in tx] if bank else self._fingeravtrykk(tx)
        datoer = sorted(t["dato"] for t in tx)
        nye = 0
        with self.db.transaksjon():
            c = self.db.con
            iid = c.execute(
                "INSERT INTO importer(konto_id, filnavn, tid, av, fra, til) VALUES(?,?,?,?,?,?)",
                (konto_id, (filnavn or "")[:120], naa_iso(), av, datoer[0], datoer[-1])).lastrowid
            fins = {r[0] for r in c.execute("SELECT fingeravtrykk FROM transaksjoner WHERE konto_id = ?", (konto_id,))}
            refs = {r[0] for r in c.execute("SELECT bank_ref FROM transaksjoner WHERE konto_id = ? AND bank_ref IS NOT NULL",
                                            (konto_id,))}
            # Rader fra den andre kilden som ikke er paret ennå
            andre: dict[int, list[tuple[date, int]]] = defaultdict(list)
            sql = ("SELECT id, dato, belop_ore FROM transaksjoner WHERE konto_id = ? AND bank_ref IS NULL" if bank else
                   "SELECT id, dato, belop_ore FROM transaksjoner WHERE konto_id = ? AND fingeravtrykk LIKE 'bank:%'")
            for rid, dato, belop in c.execute(sql + " AND dato BETWEEN ? AND ?", (konto_id,
                                              (date.fromisoformat(datoer[0]) - timedelta(days=3)).isoformat(),
                                              (date.fromisoformat(datoer[-1]) + timedelta(days=3)).isoformat())):
                andre[belop].append((date.fromisoformat(dato), rid))
            # Banken bytter av og til id og tekst på et kjøp den har sendt før («Visa 100022, Nok 34,00 …»
            # blir «Visa, Nok 34,00 …»). Et kjøp vi har fra banken, men som banken ikke lenger sender med
            # sin gamle id, er da det samme kjøpet – ikke et nytt.
            borte: dict[int, list[tuple[date, int, str]]] = defaultdict(list)
            if bank:
                denne = {t["ref"] for t in tx}
                for rid, dato, belop, ref, tekst in c.execute(
                        "SELECT id, dato, belop_ore, bank_ref, tekst FROM transaksjoner WHERE konto_id = ? "
                        "AND bank_ref IS NOT NULL AND dato BETWEEN ? AND ?", (konto_id, datoer[0], datoer[-1])):
                    if ref not in denne:
                        borte[belop].append((date.fromisoformat(dato), rid, tekst))
            brukt: set[int] = set()
            for t, f in zip(tx, fa):
                if (bank and t["ref"] in refs) or f in fins:
                    continue
                d = date.fromisoformat(t["dato"])
                kandidater = sorted((abs((d - kd).days), rid) for kd, rid in andre.get(t["belop_ore"], [])
                                    if rid not in brukt and abs((d - kd).days) <= 3)
                if bank and not kandidater:
                    kandidater = sorted((abs((d - kd).days), rid) for kd, rid, tekst in borte.get(t["belop_ore"], [])
                                        if rid not in brukt and abs((d - kd).days) <= 3
                                        and (kd == d or regler.lik_tekst(tekst, t["tekst"]) >= 0.5))
                if kandidater:
                    rid = kandidater[0][1]
                    brukt.add(rid)
                    if bank:
                        # Bankens nyeste tekst tas også med, så et nytt, likt kjøp senere får lik tekst
                        # og aldri forveksles med dette (kategori og notat beholdes)
                        c.execute("UPDATE transaksjoner SET bank_ref = ?, tekst = ? WHERE id = ? AND fingeravtrykk LIKE 'bank:%'",
                                  (t["ref"], t["tekst"][:300], rid))
                        c.execute("UPDATE transaksjoner SET bank_ref = ? WHERE id = ? AND fingeravtrykk NOT LIKE 'bank:%'",
                                  (t["ref"], rid))
                        refs.add(t["ref"])
                    else:
                        c.execute("UPDATE transaksjoner SET fingeravtrykk = ? WHERE id = ?", (f, rid))
                    continue
                cur = c.execute(
                    "INSERT OR IGNORE INTO transaksjoner(konto_id, import_id, dato, belop_ore, tekst, motpart, motkonto, "
                    "fingeravtrykk, bank_ref) VALUES(?,?,?,?,?,?,?,?,?)",
                    (konto_id, iid, t["dato"], t["belop_ore"], t["tekst"][:300], regler.motpart(t["tekst"])[:80],
                     t.get("motkonto"), f, t.get("ref") if bank else None))
                nye += cur.rowcount
                fins.add(f)
                if bank:
                    refs.add(t["ref"])
            c.execute("UPDATE importer SET nye = ?, duplikater = ? WHERE id = ?", (nye, len(tx) - nye, iid))
        if nye == 0:
            self.db.kjor("DELETE FROM importer WHERE id = ?", (iid,))
        else:
            self.finn_overforinger()
            self.kategoriser_alle()
        return {"nye": nye, "duplikater": len(tx) - nye, "fra": datoer[0], "til": datoer[-1], "konto_id": konto_id,
                "ukategorisert": self.db.verdi(
                    "SELECT COUNT(*) FROM transaksjoner WHERE import_id = ? AND kategori_id IS NULL", (iid,)) or 0}

    def importer_liste(self) -> list[dict]:
        return self.db.rader("""SELECT i.*, k.navn AS konto FROM importer i JOIN kontoer k ON k.id = i.konto_id
                                ORDER BY i.tid DESC LIMIT 30""")

    def angre_import(self, iid: int) -> int:
        n = self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE import_id = ?", (iid,)) or 0
        self.db.kjor("DELETE FROM importer WHERE id = ?", (iid,))
        self.finn_overforinger(nullstill=True)
        return n

    # ------------------------------------------------------------ kategorisering
    def kategoriser_alle(self) -> None:
        """Gir kategori til alt som ikke er satt for hånd eller er en overføring.
        Rekkefølge: egne regler → godtatte AI-forslag (per mottaker) → innebygde regler."""
        egne = self._egne_regler()
        kat = self._kat_map()
        bare_inn = {k["id"] for k in self.kategorier() if k["gruppe"] == "inntekt"}
        ai_kat = {r["nokkel"]: r["kategori_id"] for r in self.db.rader(
            "SELECT nokkel, kategori_id FROM ai_forslag WHERE status = 'godtatt' AND kategori_id IS NOT NULL")}
        rader = self.db.rader("SELECT id, tekst, motpart, belop_ore, kategori_id, kilde, regel_id FROM transaksjoner "
                              "WHERE kilde IS NULL OR kilde IN ('regel', 'kjent', 'ai')")
        with self.db.transaksjon():
            for t in rader:
                navn, rid = regler.kategoriser(t["tekst"], t["belop_ore"], egne)
                kid = kat.get(navn) if navn else None
                kilde = ("regel" if rid else "kjent") if kid else None
                fra_ai = None if rid else ai_kat.get((t["motpart"] or "").lower())
                if fra_ai and not (t["belop_ore"] < 0 and fra_ai in bare_inn):  # penger ut er aldri inntekt
                    kid, kilde = fra_ai, "ai"
                if (kid, kilde, rid) != (t["kategori_id"], t["kilde"], t["regel_id"]):
                    self.db.con.execute("UPDATE transaksjoner SET kategori_id = ?, kilde = ?, regel_id = ? WHERE id = ?",
                                        (kid, kilde, rid, t["id"]))

    # ------------------------------------------------------------ AI-hjelp (se ai.py)
    LAAST = "(a.status IN ('godtatt', 'avvist') AND a.avgjort_av IS NOT 'AI')"   # bestemt av dere – AI-en rører den aldri

    def ai_grupper(self, alle: bool = False) -> list[dict]:
        """Mottakere AI-en kan se på: transaksjoner som ikke er satt for hånd, av egen regel eller er overføringer.
        Mottakere dere har bestemt selv, er aldri med. alle=False hopper også over dem AI-en har svart på."""
        rader = self.db.rader("""
            SELECT lower(t.motpart) AS nokkel, t.motpart, t.tekst, t.belop_ore, t.kategori_id, t.kilde, c.navn AS kat
            FROM transaksjoner t LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE (t.kilde IS NULL OR t.kilde IN ('kjent', 'ai')) AND t.par_id IS NULL
              AND (c.gruppe IS NULL OR c.gruppe != 'overforing') ORDER BY t.dato DESC""")
        sett = {r["nokkel"] for r in self.db.rader(
            f"SELECT nokkel FROM ai_forslag a WHERE {self.LAAST}" + ("" if alle else " OR a.versjon >= ?"),
            () if alle else (AI_VERSJON,))}
        grupper: dict[str, dict] = {}
        for r in rader:
            if r["nokkel"] in sett or not r["nokkel"]:
                continue
            g = grupper.setdefault(r["nokkel"], {"nokkel": r["nokkel"], "motpart": r["motpart"], "eksempel": regler.rydd(r["tekst"]) or r["tekst"],
                                                 "belop": [], "kat": defaultdict(int), "navn": {}, "fra_ai": False})
            g["belop"].append(r["belop_ore"])
            g["fra_ai"] = g["fra_ai"] or r["kilde"] == "ai"
            if r["kategori_id"]:
                g["kat"][r["kategori_id"]] += 1
                g["navn"][r["kategori_id"]] = r["kat"]
        ut = []
        for g in grupper.values():
            b = sorted(g["belop"])
            naa = max(g["kat"], key=g["kat"].get) if g["kat"] else None
            ut.append({"nokkel": g["nokkel"], "motpart": g["motpart"], "eksempel": g["eksempel"], "antall": len(b),
                       "typisk_ore": b[len(b) // 2], "naa_id": naa, "naa": g["navn"].get(naa), "fra_ai": g["fra_ai"]})
        ut.sort(key=lambda g: -g["antall"])
        return ut

    def ai_laerdom(self) -> list[dict]:
        """Det dere har bestemt selv – AI-en får se det som eksempler, så den retter seg etter dere."""
        return self.db.rader(f"""
            SELECT a.motpart, a.kategori_id, k.navn AS kategori FROM ai_forslag a JOIN kategorier k ON k.id = a.kategori_id
            WHERE a.status = 'godtatt' AND {self.LAAST} UNION ALL
            SELECT r.monster, r.kategori_id, k.navn FROM regler r JOIN kategorier k ON k.id = r.kategori_id LIMIT 30""")

    def ai_onsker(self) -> list[str]:
        return [r["onske"] for r in self.db.rader(
            "SELECT onske, COUNT(*) AS n FROM ai_forslag WHERE onske IS NOT NULL GROUP BY onske ORDER BY n DESC LIMIT 20")]

    def lagre_ai_svar(self, grupper: list[dict], svar: list[dict]) -> dict:
        """Lagrer AI-ens svar for en porsjon. Jobber AI-en selvstendig (ai_auto), brukes svaret med en gang når den er
        sikker nok; ellers blir det et forslag. Kravet er høyest når den vil bytte ut en kategori appen kjenner."""
        kats = {k["id"]: k for k in self.kategorier() if k["gruppe"] in ("utgift", "inntekt", "sparing")}
        auto = self.db.innstilling("ai_auto", True)
        lag = auto and self.db.innstilling("ai_lag", True)
        dagligvarer = self._kat_map().get(regler.DAGLIGVARER)
        per_nr = {}
        for x in svar:
            try:
                per_nr[int(x.get("nr"))] = x
            except (TypeError, ValueError):
                continue

        def hoved(kid):
            return (kats[kid]["forelder_id"] or kid) if kid in kats else None
        n = {"forslag": 0, "brukt": 0}
        with self.db.transaksjon():
            c = self.db.con
            for i, g in enumerate(grupper, 1):
                if c.execute(f"SELECT 1 FROM ai_forslag a WHERE a.nokkel = ? AND {self.LAAST}", (g["nokkel"],)).fetchone():
                    continue  # rettet av dere mens AI-en tenkte
                x = per_nr.get(i) or {}
                try:
                    kid = int(x.get("kategori")) if x.get("kategori") not in (None, "", "null") else None
                except (TypeError, ValueError):
                    kid = None
                k, naa = kats.get(kid), g["naa_id"]
                # Inn skal være inntekt, ut skal være utgift eller sparing – ellers har AI-en bommet
                if k and ((g["typisk_ore"] > 0) != (k["gruppe"] == "inntekt")):
                    k = None
                # Matbutikker appen kjenner, blir stående: Matplan kobler kvitteringer mot dem
                if k and naa and naa == dagligvarer and not g.get("fra_ai"):
                    k, x = kats[naa], {**x, "ny": None}
                sikkerhet = str(x.get("sikkerhet") or "lav").lower().replace("hoy", "høy")
                sikkerhet = sikkerhet if sikkerhet in SIKKERHET else "lav"
                onske = _kategorinavn(x.get("ny")) if lag and k and k["gruppe"] == "utgift" and sikkerhet != "lav" else None
                onske_under = hoved(k["id"]) if onske else None
                # Et svar på hovedkategorien skal ikke ta bort en underkategori vi allerede har der
                if k and naa and not k["forelder_id"] and hoved(naa) == k["id"]:
                    k = kats[naa]
                kjent_annen = naa is not None and not g.get("fra_ai") and k and hoved(naa) != hoved(k["id"])
                nok = sikkerhet == "høy" or (sikkerhet == "middels" and not kjent_annen)
                if not k:
                    status = "ukjent"
                elif k["id"] == naa:
                    status = "godtatt"          # enig med det som står der allerede
                elif auto and nok:
                    status = "godtatt"
                    n["brukt"] += 1
                else:
                    status = "forslag"
                    n["forslag"] += 1
                if onske and status != "godtatt":
                    onske = onske_under = None
                # Var kategorien fra AI-en selv, husker vi fortsatt den som sto der opprinnelig. Et vagt nytt svar
                # fjerner ikke et godt gammelt.
                if g.get("fra_ai") and status in ("ukjent", "forslag"):
                    n["forslag"] -= status == "forslag"
                    c.execute("UPDATE ai_forslag SET versjon = ? WHERE nokkel = ?", (AI_VERSJON, g["nokkel"]))
                    continue
                c.execute("""
                    INSERT INTO ai_forslag(nokkel, motpart, kategori_id, forrige_id, sikkerhet, grunn, antall, status, laget,
                                           avgjort_av, onske, onske_under, versjon)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(nokkel) DO UPDATE SET kategori_id = excluded.kategori_id,
                        forrige_id = CASE WHEN ? THEN ai_forslag.forrige_id ELSE excluded.forrige_id END,
                        sikkerhet = excluded.sikkerhet, grunn = excluded.grunn, antall = excluded.antall, status = excluded.status,
                        laget = excluded.laget, avgjort_av = excluded.avgjort_av, onske = excluded.onske,
                        onske_under = excluded.onske_under, versjon = excluded.versjon""",
                          (g["nokkel"], g["motpart"], k["id"] if k else None, naa, sikkerhet, str(x.get("grunn") or "")[:120],
                           g["antall"], status, naa_iso(), "AI" if status == "godtatt" else None, onske, onske_under, AI_VERSJON,
                           1 if g.get("fra_ai") else 0))
        if n["brukt"]:
            self.kategoriser_alle()
        return n

    def lag_ai_kategorier(self) -> list[str]:
        """Lager underkategoriene AI-en har ønsket seg, innenfor faste grenser. Ønsker som ikke når opp, blir liggende
        og teller med neste gang. Hovedkategorier lager den aldri."""
        if not (self.db.innstilling("ai_auto", True) and self.db.innstilling("ai_lag", True)):
            return []
        onsker: dict[tuple[int, str], list[dict]] = defaultdict(list)
        for r in self.db.rader("SELECT * FROM ai_forslag WHERE onske IS NOT NULL AND avgjort_av = 'AI' ORDER BY antall DESC"):
            lik = next((n for u, n in onsker if u == r["onske_under"] and _ligner(n, r["onske"])), r["onske"])
            onsker[(r["onske_under"], lik)].append(r)
        nye, brukt = [], False
        for (under, navn), rader in sorted(onsker.items(), key=lambda x: -sum(r["antall"] for r in x[1])):
            kats = self.kategorier()
            h = next((k for k in kats if k["id"] == under and not k["forelder_id"]), None)
            if not h:
                continue
            # Finnes den alt (også under et navn dere har endret eller slått sammen)? Da brukes den
            alias = next((i for n, i in self._kat_map().items() if _ligner(n, navn)), None)
            finnes = next((k for k in kats if k["id"] == alias), None)
            if finnes:
                kid = finnes["id"] if finnes["gruppe"] == "utgift" else None
            else:
                fra_ai = sum(1 for k in kats if k["laget_av"] == "AI")
                barn = sum(1 for k in kats if k["forelder_id"] == under)
                if (len(rader) < AI_MIN_MOTTAKERE or sum(r["antall"] for r in rader) < AI_MIN_KJOP or len(nye) >= AI_MAKS_NYE
                        or fra_ai >= AI_MAKS_TOTALT or barn >= AI_MAKS_UNDER
                        or any(_ligner(navn, r["motpart"]) for r in rader)):  # en butikk er ikke en kategori
                    continue
                kid = self.db.kjor("INSERT INTO kategorier(navn, ikon, gruppe, forelder_id, laget_av, rekkefolge) VALUES(?,?,'utgift',?,'AI',?)",
                                   (navn, h["ikon"], under, (self.db.verdi("SELECT MAX(rekkefolge) FROM kategorier") or 0) + 1))
                nye.append(navn)
            with self.db.transaksjon():
                for r in rader:
                    self.db.con.execute("UPDATE ai_forslag SET kategori_id = COALESCE(?, kategori_id), onske = NULL, onske_under = NULL "
                                        "WHERE nokkel = ? AND avgjort_av = 'AI'", (kid, r["nokkel"]))
            brukt = True
        if brukt:
            self.kategoriser_alle()
        return nye

    def ai_forslag(self) -> list[dict]:
        return self._ai_rader("a.status = 'forslag'", "CASE a.sikkerhet WHEN 'høy' THEN 0 WHEN 'middels' THEN 1 ELSE 2 END, a.antall DESC")

    def ai_logg(self) -> dict:
        """Det AI-en har gjort på egen hånd, nyeste først – så dere kan se over og flytte."""
        return {"mottakere": self._ai_rader("a.status = 'godtatt' AND a.avgjort_av = 'AI' AND a.kategori_id IS NOT a.forrige_id",
                                            "a.laget DESC, a.antall DESC"),
                "kategorier": [{**k, "antall": self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE kategori_id = ?", (k["id"],))}
                               for k in self.kategorier() if k["laget_av"] == "AI"]}

    def _ai_rader(self, hvor: str, orden: str) -> list[dict]:
        return self.db.rader(f"""
            SELECT a.*, k.navn AS kategori, k.ikon, f.navn AS forrige, f.ikon AS forrige_ikon
            FROM ai_forslag a JOIN kategorier k ON k.id = a.kategori_id LEFT JOIN kategorier f ON f.id = a.forrige_id
            WHERE {hvor} ORDER BY {orden}""")

    def ai_tall(self) -> dict:
        t = {r["status"]: r["n"] for r in self.db.rader("SELECT status, COUNT(*) AS n FROM ai_forslag GROUP BY status")}
        t["transaksjoner"] = self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE kilde = 'ai'") or 0
        t["gjenstar"] = len(self.ai_grupper(alle=False))
        t["egne"] = self.db.verdi("SELECT COUNT(*) FROM kategorier WHERE laget_av = 'AI'") or 0
        return t

    def svar_ai(self, nokler: list[str], godta: bool, kategori_id: int | None, av: str | None) -> int:
        """Dere bestemmer for en mottaker: godta/flytt (kategori_id), eller tilbake til appens egen kategori."""
        if kategori_id is not None and not self.db.verdi(
                "SELECT 1 FROM kategorier WHERE id = ? AND gruppe IN ('utgift', 'inntekt', 'sparing')", (kategori_id,)):
            raise Feil("Ukjent kategori")
        av = av if av and av != "AI" else "Dere"
        with self.db.transaksjon():
            n = 0
            for nk in nokler[:500]:
                c = self.db.con.execute(
                    "UPDATE ai_forslag SET status = ?, avgjort_av = ?, kategori_id = COALESCE(?, kategori_id), onske = NULL, "
                    "onske_under = NULL WHERE nokkel = ?",
                    ("godtatt" if godta else "avvist", av, kategori_id if godta else None, str(nk)))
                n += c.rowcount
        self.kategoriser_alle()
        return n

    def angre_ai(self) -> int:
        """Fjerner det AI-en har gjort på egen hånd, også kategoriene den har laget. Det dere har bestemt, beholdes."""
        for k in [k for k in self.kategorier() if k["laget_av"] == "AI" and k["forelder_id"]]:
            with self.db.transaksjon():
                self._flytt_innhold(k["id"], k["forelder_id"])
                self.db.con.execute("DELETE FROM kategorier WHERE id = ?", (k["id"],))
        n = self.db.verdi("SELECT COUNT(*) FROM transaksjoner t JOIN ai_forslag a ON a.nokkel = lower(t.motpart) "
                          "WHERE t.kilde = 'ai' AND a.avgjort_av = 'AI'") or 0
        self.db.kjor(f"DELETE FROM ai_forslag AS a WHERE NOT {self.LAAST}")
        self.kategoriser_alle()
        return n

    def finn_overforinger(self, nullstill: bool = False) -> int:
        """Parer penger ut av én egen konto med samme beløp inn på en annen egen konto innen noen dager."""
        kontoer = self.db.rader("SELECT id, type, nummer FROM kontoer")
        kontotype = {k["id"]: k["type"] for k in kontoer}
        nummer_til = {k["nummer"]: k["id"] for k in kontoer if k["nummer"]}
        kat = self._kat_map()

        def kategorier_for(fra_t, til_t):
            # Penger til sparing/lån teller som sparing/lån; uttak fra sparing gir «negativ sparing».
            ut_kat, inn_kat = regler.OVERFORING, regler.OVERFORING
            if til_t == "sparing" and fra_t != "sparing":
                ut_kat = regler.SPARING
            elif til_t == "lan" and fra_t != "lan":
                ut_kat = regler.LAN
            elif fra_t == "sparing" and til_t != "sparing":
                inn_kat = regler.SPARING
            return ut_kat, inn_kat
        with self.db.transaksjon():
            if nullstill:
                self.db.con.execute("UPDATE transaksjoner SET par_id = NULL, kategori_id = NULL, kilde = NULL "
                                    "WHERE kilde = 'overforing'")
            rader = [dict(r) for r in self.db.con.execute(
                "SELECT id, konto_id, dato, belop_ore, tekst, motkonto FROM transaksjoner "
                "WHERE par_id IS NULL AND ikke_overforing = 0 AND (kilde IS NULL OR kilde IN ('regel', 'kjent', 'ai', 'overforing')) "
                "ORDER BY dato, id").fetchall()]
            inn: dict[int, list[dict]] = defaultdict(list)
            for r in rader:
                if r["belop_ore"] > 0:
                    inn[r["belop_ore"]].append(r)
            brukt: set[int] = set()
            par = 0
            for ut in (r for r in rader if r["belop_ore"] < 0):
                d0 = date.fromisoformat(ut["dato"])
                kandidater = []
                for m in inn.get(-ut["belop_ore"], []):
                    if m["id"] in brukt or m["konto_id"] == ut["konto_id"]:
                        continue
                    avstand = abs((date.fromisoformat(m["dato"]) - d0).days)
                    if avstand <= OVERFORING_DAGER:
                        hint = regler.ser_ut_som_overforing(ut["tekst"]) or regler.ser_ut_som_overforing(m["tekst"])
                        sikker = nummer_til.get(ut["motkonto"]) == m["konto_id"] or nummer_til.get(m["motkonto"]) == ut["konto_id"]
                        kandidater.append((avstand - (0.5 if hint else 0) - (10 if sikker else 0), m["id"], m))
                if not kandidater:
                    continue
                _, _, m = min(kandidater, key=lambda x: (x[0], x[1]))
                brukt.add(m["id"])
                brukt.add(ut["id"])
                ut_kat, inn_kat = kategorier_for(kontotype.get(ut["konto_id"]), kontotype.get(m["konto_id"]))
                self.db.con.execute("UPDATE transaksjoner SET par_id = ?, kategori_id = ?, kilde = 'overforing', regel_id = NULL "
                                    "WHERE id = ?", (m["id"], kat.get(ut_kat), ut["id"]))
                self.db.con.execute("UPDATE transaksjoner SET par_id = ?, kategori_id = ?, kilde = 'overforing', regel_id = NULL "
                                    "WHERE id = ?", (ut["id"], kat.get(inn_kat), m["id"]))
                par += 1
            # Filen sier at pengene gikk til/kom fra en av deres egne kontoer, men den andre halvdelen
            # er ikke importert (ennå): da er det likevel en overføring.
            for r in rader:
                if r["id"] in brukt or not r["motkonto"]:
                    continue
                annen = nummer_til.get(r["motkonto"])
                if not annen or annen == r["konto_id"]:
                    if self.db.con.execute("SELECT kilde FROM transaksjoner WHERE id = ?", (r["id"],)).fetchone()[0] == "overforing":
                        self.db.con.execute("UPDATE transaksjoner SET kategori_id = NULL, kilde = NULL WHERE id = ?", (r["id"],))
                    continue
                if r["belop_ore"] < 0:
                    navn = kategorier_for(kontotype.get(r["konto_id"]), kontotype.get(annen))[0]
                else:
                    navn = kategorier_for(kontotype.get(annen), kontotype.get(r["konto_id"]))[1]
                self.db.con.execute("UPDATE transaksjoner SET kategori_id = ?, kilde = 'overforing', regel_id = NULL "
                                    "WHERE id = ?", (kat.get(navn), r["id"]))
        if nullstill:
            self.kategoriser_alle()  # det som ikke lenger er overføringer, trenger kategori igjen
        return par

    # ------------------------------------------------------------ transaksjoner
    def _synlige(self) -> list[int]:
        return [r["id"] for r in self.db.rader("SELECT id FROM kontoer WHERE skjult = 0")]

    def transaksjoner(self, q: dict) -> dict:
        hvor, args = [], []
        if q.get("konto"):
            hvor.append("t.konto_id = ?")
            args.append(int(q["konto"]))
        elif not q.get("skjulte"):
            hvor.append("k.skjult = 0")
        if q.get("maned"):
            # «2026-03» eller en periode «2026-01:2026-12»
            fra, _, til = str(q["maned"]).partition(":")
            hvor.append("substr(t.dato, 1, 7) BETWEEN ? AND ?")
            args += [min(fra, til or fra), max(fra, til or fra)]
        if q.get("kategori") == "ingen":
            hvor.append("t.kategori_id IS NULL")
        elif str(q.get("kategori") or "").startswith("bare:"):  # rett på hovedkategorien, uten underkategori
            hvor.append("t.kategori_id = ?")
            args.append(int(q["kategori"][5:]))
        elif q.get("kategori"):
            hvor.append("? IN (c.id, c.forelder_id)")
            args.append(int(q["kategori"]))
        if q.get("motpart"):
            hvor.append("t.motpart = ?")
            args.append(q["motpart"])
        if not q.get("overforinger") and q.get("kategori") in (None, "", "ingen"):
            hvor.append("(t.kilde IS NULL OR t.kilde != 'overforing' OR c.gruppe != 'overforing')")
        # Kvittering fra Matplan: «har» = koblet, «mangler» = dagligvarekjøp i perioden Matplan har kvitteringer for
        forste_kv = self._forste_kvittering()
        if q.get("kvittering") == "har":
            hvor.append("kk.matplan_id IS NOT NULL")
        elif q.get("kvittering") == "mangler":
            hvor.append("kk.matplan_id IS NULL AND t.belop_ore < 0 AND c.navn = 'Dagligvarer' AND t.dato >= ?")
            args.append(forste_kv or "9999")
        sok = str(q.get("sok") or "").strip().lower()
        if sok:
            hvor.append("(lower(t.tekst) LIKE ? OR lower(t.motpart) LIKE ? OR lower(coalesce(t.notat,'')) LIKE ?)")
            args += [f"%{sok}%"] * 3
        sql_hvor = (" WHERE " + " AND ".join(hvor)) if hvor else ""
        grense = min(int(q.get("grense") or 300), 2000)
        fra = """FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id LEFT JOIN kategorier c ON c.id = t.kategori_id
                 LEFT JOIN kategorier h ON h.id = c.forelder_id
                 LEFT JOIN kvittering_kobling kk ON kk.transaksjon_id = t.id"""
        rader = self.db.rader(f"""
            SELECT t.id, t.konto_id, t.dato, t.belop_ore, t.tekst, t.motpart, t.kategori_id, t.kilde, t.par_id,
                   t.notat, t.endret_av, k.navn AS konto, k.skjult AS konto_skjult, c.navn AS kategori, c.ikon, c.gruppe,
                   h.navn AS hoved, kk.matplan_id AS kvittering
            {fra} {sql_hvor} ORDER BY t.dato DESC, t.id DESC LIMIT ?""", (*args, grense + 1))
        sum_ = self.db.verdi(f"SELECT COALESCE(SUM(t.belop_ore), 0) {fra} {sql_hvor}", args)
        for r in rader:
            # Vis «mangler kvittering» bare der Matplan faktisk har kvitteringer fra den perioden
            r["kvittering_mangler"] = bool(forste_kv and not r["kvittering"] and r["belop_ore"] < 0
                                           and r["kategori"] == "Dagligvarer" and r["dato"] >= forste_kv)
        return {"transaksjoner": rader[:grense], "flere": len(rader) > grense, "sum": sum_,
                "matplan": bool(forste_kv)}

    def _forste_kvittering(self) -> str | None:
        if not matplan.tilkoblet(self.db):
            return None
        return self.db.verdi("SELECT MIN(dato) FROM kvitteringer")

    def transaksjon(self, tid: int) -> dict:
        t = self.db.rad("""SELECT t.*, k.navn AS konto, c.navn AS kategori, c.ikon, c.gruppe
                           FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                           LEFT JOIN kategorier c ON c.id = t.kategori_id WHERE t.id = ?""", (tid,))
        if not t:
            raise Feil("Fant ikke transaksjonen")
        if t["par_id"]:
            t["par"] = self.db.rad("SELECT t.dato, t.belop_ore, k.navn AS konto FROM transaksjoner t "
                                   "JOIN kontoer k ON k.id = t.konto_id WHERE t.id = ?", (t["par_id"],))
        t["like"] = self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE motpart = ? AND id != ?",
                                  (t["motpart"], tid)) or 0
        t["kvittering"] = self.db.rad("""SELECT kv.* FROM kvittering_kobling kk JOIN kvitteringer kv ON kv.matplan_id = kk.matplan_id
                                         WHERE kk.transaksjon_id = ?""", (tid,)) if matplan.tilkoblet(self.db) else None
        forste = self._forste_kvittering()
        t["kvittering_mangler"] = bool(forste and not t["kvittering"] and t["belop_ore"] < 0
                                       and t["kategori"] == "Dagligvarer" and t["dato"] >= forste)
        # «Gjelder alle» er på som standard – men ikke for generiske tekster som «Overføring Innland»
        t["regel_anbefalt"] = bool(t["like"]) and not regler.ser_ut_som_overforing(t["tekst"])
        t["regelforslag"] = regler.rydd(t["motpart"]) if not t["motpart"].lower().startswith("vipps") \
            else regler.rydd(t["tekst"])
        return t

    def endre_transaksjon(self, tid: int, d: dict, av: str | None) -> dict:
        t = self.transaksjon(tid)
        if "notat" in d:
            self.db.kjor("UPDATE transaksjoner SET notat = ?, endret_av = ?, endret = ? WHERE id = ?",
                         (str(d["notat"] or "").strip()[:300] or None, av, naa_iso(), tid))
        if d.get("ikke_overforing") and t["par_id"]:
            for x in (tid, t["par_id"]):
                self.db.kjor("UPDATE transaksjoner SET par_id = NULL, ikke_overforing = 1, kategori_id = NULL, kilde = NULL "
                             "WHERE id = ?", (x,))
            self.kategoriser_alle()
        if "kategori_id" in d:
            kid = d["kategori_id"]
            if kid in (None, ""):
                self.db.kjor("UPDATE transaksjoner SET kategori_id = NULL, kilde = NULL, regel_id = NULL, endret_av = ?, "
                             "endret = ? WHERE id = ?", (av, naa_iso(), tid))
                self.kategoriser_alle()
            else:
                kid = int(kid)
                k = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (kid,))
                if not k:
                    raise Feil("Ukjent kategori")
                if d.get("regel"):
                    monster = str(d.get("monster") or t["regelforslag"]).strip()
                    self.lag_regel(monster, kid, av)
                if t["par_id"] and k["gruppe"] not in ("overforing", "sparing") and not d.get("ikke_overforing"):
                    # En overføring som faktisk var et kjøp: løs opp paret
                    for x in (tid, t["par_id"]):
                        self.db.kjor("UPDATE transaksjoner SET par_id = NULL, ikke_overforing = 1 WHERE id = ?", (x,))
                    other = self.db.rad("SELECT kilde FROM transaksjoner WHERE id = ?", (t["par_id"],))
                    if other and other["kilde"] == "overforing":
                        self.db.kjor("UPDATE transaksjoner SET kategori_id = NULL, kilde = NULL WHERE id = ?", (t["par_id"],))
                self.db.kjor("UPDATE transaksjoner SET kategori_id = ?, kilde = 'manuell', regel_id = NULL, "
                             "endret_av = ?, endret = ? WHERE id = ?", (kid, av, naa_iso(), tid))
                self.kategoriser_alle()
        return self.transaksjon(tid)

    # ------------------------------------------------------------ måned og budsjett
    def _maned_tall(self, ym: str, til_dag: int | None = None) -> dict[int | None, int]:
        """Netto per kategori (øre, fortegn som i banken) for synlige kontoer, uten rene overføringer."""
        args: list = [ym]
        ekstra = ""
        if til_dag:
            ekstra = " AND t.dato <= ?"
            args.append(f"{ym}-{til_dag:02d}")
        rader = self.db.rader(f"""
            SELECT t.kategori_id, SUM(t.belop_ore) AS sum
            FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND substr(t.dato, 1, 7) = ? {ekstra}
              AND (c.gruppe IS NULL OR c.gruppe != 'overforing')
            GROUP BY t.kategori_id""", args)
        return {r["kategori_id"]: r["sum"] for r in rader}

    def _ukategorisert(self, ym: str) -> tuple[int, int]:
        r = self.db.rad("""SELECT COALESCE(SUM(CASE WHEN belop_ore > 0 THEN belop_ore END), 0) AS inn,
                                  COALESCE(SUM(CASE WHEN belop_ore < 0 THEN -belop_ore END), 0) AS ut
                           FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                           WHERE k.skjult = 0 AND t.kategori_id IS NULL AND substr(t.dato, 1, 7) = ?""", (ym,))
        return r["inn"], r["ut"]

    def maneder(self) -> list[str]:
        r = self.db.rad("SELECT MIN(dato) AS fra, MAX(dato) AS til FROM transaksjoner")
        if not r or not r["fra"]:
            return [_ym(self.i_dag())]
        ut, ym, slutt = [], _ym(r["fra"]), max(_ym(r["til"]), _ym(self.i_dag()))
        while ym <= slutt:
            ut.append(ym)
            y, m = map(int, ym.split("-"))
            ym = f"{y + (m == 12):04d}-{m % 12 + 1:02d}"
        return ut

    def snitt(self, ym: str, n: int = 3) -> dict[int, float]:
        """Snitt brukt per utgiftskategori de n hele månedene før ym (bare måneder med data teller)."""
        sum_: dict[int, int] = defaultdict(int)
        med_data = 0
        for i in range(1, n + 1):
            m = _forrige_maned(ym, i)
            tall = self._maned_tall(m)
            if not tall:
                continue
            med_data += 1
            for kid, s in tall.items():
                if kid is not None:
                    sum_[kid] += s
        return {kid: -s / med_data for kid, s in sum_.items()} if med_data else {}

    def _andel_brukt_innen(self, ider: list[int], ym: str, dag: int, n: int = 3) -> float | None:
        """Hvor stor del av månedsforbruket i kategoriene som pleier å være brukt innen dag X."""
        andeler = []
        inn = f"({','.join('?' * len(ider))})"
        for i in range(1, n + 1):
            m = _forrige_maned(ym, i)
            hele = self.db.verdi(f"""SELECT SUM(t.belop_ore) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                    WHERE k.skjult = 0 AND t.kategori_id IN {inn} AND substr(t.dato, 1, 7) = ?""", (*ider, m))
            if not hele or hele >= 0:
                continue
            dag_m = min(dag, _dager_i(m))
            innen = self.db.verdi(f"""SELECT SUM(t.belop_ore) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                     WHERE k.skjult = 0 AND t.kategori_id IN {inn} AND t.dato >= ? AND t.dato <= ?""",
                                  (*ider, f"{m}-01", f"{m}-{dag_m:02d}")) or 0
            andeler.append(max(0.0, min(1.0, innen / hele)))
        return sum(andeler) / len(andeler) if andeler else None

    def maned(self, ym: str | None = None) -> dict:
        i_dag = self.i_dag()
        ym = ym or _ym(i_dag)
        if not re.fullmatch(r"\d{4}-\d{2}", ym):
            raise Feil("Ugyldig måned")
        forste_kv = self._forste_kvittering()
        tall = self._maned_tall(ym)
        kats = self.kategorier()
        snitt = self.snitt(ym)
        faste = {f["motpart"] for f in self.faste(intern=True)}
        pagar = ym == _ym(i_dag)
        dag, dager = (i_dag.day, _dager_i(ym)) if pagar else (_dager_i(ym), _dager_i(ym))
        inn = ut = sparing = 0
        for k in kats:
            belop = tall.get(k["id"], 0)
            if k["gruppe"] == "inntekt":
                inn += belop
            elif k["gruppe"] == "sparing":
                sparing += -belop
            elif k["gruppe"] == "utgift":
                ut += -belop

        def rad(k, ider):
            """Én linje i oversikten: kategorien alene, eller hovedkategorien med alt under."""
            brukt = -sum(tall.get(i, 0) for i in ider)
            vanlig = sum(snitt.get(i, 0) for i in ider)
            prognose = None
            if pagar:
                prognose = brukt
                if vanlig > 0:
                    andel = self._andel_brukt_innen(ider, ym, dag)
                    andel = dag / dager if andel is None else andel
                    prognose = max(brukt, brukt + vanlig * (1 - andel))
            kv = None
            if k["navn"] == regler.DAGLIGVARER and forste_kv:
                kv = self.db.rad("""SELECT COUNT(*) AS av, COUNT(kk.matplan_id) AS har
                    FROM transaksjoner t JOIN kontoer ko ON ko.id = t.konto_id
                    LEFT JOIN kvittering_kobling kk ON kk.transaksjon_id = t.id
                    WHERE ko.skjult = 0 AND t.kategori_id = ? AND t.belop_ore < 0 AND substr(t.dato, 1, 7) = ? AND t.dato >= ?""",
                                 (k["id"], ym, forste_kv))
            return {"kvitteringer": kv, "id": k["id"], "navn": k["navn"], "ikon": k["ikon"], "brukt": brukt, "budsjett": k["budsjett_ore"],
                    "snitt": round(vanlig), "prognose": round(prognose) if prognose is not None else None, "skjult": k["skjult"]}

        def synlig(r):
            return r["brukt"] or r["budsjett"] or r["snitt"] or not r["skjult"]
        rader = []
        for k in kats:
            if k["gruppe"] != "utgift" or k["forelder_id"]:
                continue
            barn = [x for x in kats if x["forelder_id"] == k["id"]]
            r = rad(k, [k["id"], *(x["id"] for x in barn)])
            r["under"] = sorted((u for u in (rad(x, [x["id"]]) for x in barn) if synlig(u)), key=lambda u: -u["brukt"])
            direkte = -tall.get(k["id"], 0)
            if barn and direkte:
                r["under"].append({**rad(k, [k["id"]]), "id": f"bare:{k['id']}", "navn": "Uten underkategori", "budsjett": None})
            if synlig(r) or r["under"]:
                rader.append(r)
        ukat_inn, ukat_ut = self._ukategorisert(ym)
        inn += ukat_inn
        ut += ukat_ut
        faste_sum = -(self.db.verdi(f"""
            SELECT COALESCE(SUM(t.belop_ore), 0) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
            LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND substr(t.dato, 1, 7) = ? AND t.belop_ore < 0 AND (c.gruppe IS NULL OR c.gruppe = 'utgift')
              AND t.motpart IN ({','.join('?' * len(faste)) or "''"})""", (ym, *faste)) or 0)
        # Et budsjett på hovedkategorien gjelder alt under den; ellers summeres underkategoriene
        budsjett_sum = sum(r["budsjett"] or sum(u["budsjett"] or 0 for u in r["under"]) for r in rader)
        rader.sort(key=lambda r: (-(r["brukt"] or 0)))
        return {
            "maned": ym, "pagar": pagar, "dag": dag, "dager": dager,
            "inn": inn, "ut": ut, "sparing": sparing, "igjen": inn - ut - sparing, "faste": faste_sum,
            "ukategorisert": {"inn": ukat_inn, "ut": ukat_ut,
                              "antall": self.db.verdi("""SELECT COUNT(*) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                                         WHERE k.skjult = 0 AND t.kategori_id IS NULL AND substr(t.dato,1,7) = ?""", (ym,)) or 0},
            "budsjett_sum": budsjett_sum,
            "prognose_ut": round(sum((r["prognose"] if r["prognose"] is not None else r["brukt"]) for r in rader) + ukat_ut) if pagar else None,
            "kategorier": rader,
        }

    def periode(self, fra: str, til: str) -> dict:
        """Samlet oversikt over flere måneder: summer, snitt per måned og utviklingen måned for måned."""
        if not (re.fullmatch(r"\d{4}-\d{2}", fra or "") and re.fullmatch(r"\d{4}-\d{2}", til or "")):
            raise Feil("Ugyldig periode")
        if fra > til:
            fra, til = til, fra
        na = _ym(self.i_dag())
        alle = [m for m in self.maneder() if fra <= m <= til]
        rader = self.db.rader("""
            SELECT substr(t.dato, 1, 7) AS ym, t.kategori_id, c.gruppe,
                   COALESCE(SUM(CASE WHEN t.belop_ore > 0 THEN t.belop_ore END), 0) AS pluss,
                   COALESCE(SUM(CASE WHEN t.belop_ore < 0 THEN -t.belop_ore END), 0) AS minus,
                   SUM(t.belop_ore) AS netto
            FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND substr(t.dato, 1, 7) BETWEEN ? AND ?
              AND (c.gruppe IS NULL OR c.gruppe != 'overforing')
            GROUP BY ym, t.kategori_id""", (fra, til))
        serie = {m: {"maned": m, "inn": 0, "ut": 0, "sparing": 0, "data": False} for m in alle}
        per_kat: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        ukat_ut = 0
        for r in rader:
            s = serie.setdefault(r["ym"], {"maned": r["ym"], "inn": 0, "ut": 0, "sparing": 0, "data": False})
            s["data"] = True
            if r["kategori_id"] is None:  # som i maned(): inn teller som inn, ut som ut
                s["inn"] += r["pluss"]
                s["ut"] += r["minus"]
                ukat_ut += r["minus"]
            elif r["gruppe"] == "inntekt":
                s["inn"] += r["netto"]
            elif r["gruppe"] == "sparing":
                s["sparing"] += -r["netto"]
            elif r["gruppe"] == "utgift":
                s["ut"] += -r["netto"]
                per_kat[r["kategori_id"]][r["ym"]] += -r["netto"]
        maneder = sorted(serie.values(), key=lambda s: s["maned"])
        for s in maneder:
            s["igjen"] = s["inn"] - s["ut"] - s["sparing"]
            s["pagar"] = s["maned"] == na
        med_data = [s for s in maneder if s["data"]]
        # Snittet regnes av hele måneder når det finnes, så en halv inneværende måned ikke drar det ned
        hele = [s for s in med_data if not s["pagar"]] or med_data
        n = len(hele) or 1
        inn = sum(s["inn"] for s in maneder)
        ut = sum(s["ut"] for s in maneder)
        sparing = sum(s["sparing"] for s in maneder)
        def rad(k, ider):
            pm: dict[str, int] = defaultdict(int)
            for i in ider:
                for m, b in per_kat.get(i, {}).items():
                    pm[m] += b
            brukt = sum(pm.values())
            topp = max(pm.items(), key=lambda x: x[1]) if pm else None
            return {"id": k["id"], "navn": k["navn"], "ikon": k["ikon"], "brukt": brukt,
                    "snitt": round(sum(pm.get(s["maned"], 0) for s in hele) / n),
                    "budsjett": k["budsjett_ore"] * len(med_data) if k["budsjett_ore"] else None,
                    "topp": {"maned": topp[0], "brukt": topp[1]} if topp and len(med_data) > 1 else None,
                    "serie": [pm.get(s["maned"], 0) for s in maneder]}
        alle_kat = self.kategorier()
        kats = []
        for k in alle_kat:
            if k["gruppe"] != "utgift" or k["forelder_id"]:
                continue
            barn = [x for x in alle_kat if x["forelder_id"] == k["id"]]
            r = rad(k, [k["id"], *(x["id"] for x in barn)])
            r["under"] = sorted((u for u in (rad(x, [x["id"]]) for x in barn) if u["brukt"] or u["budsjett"]), key=lambda u: -u["brukt"])
            if barn and per_kat.get(k["id"]):
                r["under"].append({**rad(k, [k["id"]]), "id": f"bare:{k['id']}", "navn": "Uten underkategori", "budsjett": None})
            if r["brukt"] or r["budsjett"] or r["under"]:
                kats.append(r)
        kats.sort(key=lambda r: -r["brukt"])
        return {
            "fra": fra, "til": til, "maneder": maneder, "antall": len(med_data), "hele": len(hele),
            "med_pagar": any(s["pagar"] and s["data"] for s in maneder),
            "inn": inn, "ut": ut, "sparing": sparing, "igjen": inn - ut - sparing,
            "snitt": {"inn": round(sum(s["inn"] for s in hele) / n), "ut": round(sum(s["ut"] for s in hele) / n),
                      "sparing": round(sum(s["sparing"] for s in hele) / n), "igjen": round(sum(s["igjen"] for s in hele) / n)},
            "ukategorisert": ukat_ut, "kategorier": kats,
        }

    def budsjett(self) -> dict:
        ym = _ym(self.i_dag())
        snitt = self.snitt(ym)
        kats = [k for k in self.kategorier() if k["gruppe"] != "overforing"]
        for k in kats:
            ider = [k["id"], *(x["id"] for x in kats if x["forelder_id"] == k["id"])]
            k["snitt"] = round(sum(snitt.get(i, 0) for i in ider)) if k["gruppe"] == "utgift" else None
        return {"kategorier": kats, "maneder_grunnlag": sum(
            1 for i in range(1, 4) if self._maned_tall(_forrige_maned(ym, i)))}

    def foresla_budsjett(self) -> dict[int, int]:
        """Snittet per hovedkategori de tre siste hele månedene, rundet opp til nærmeste 100 kr (500 kr over 5000)."""
        ut = {}
        for k in self.budsjett()["kategorier"]:
            if k["gruppe"] != "utgift" or k["forelder_id"] or k["snitt"] <= 0:
                continue
            kroner = k["snitt"] / 100
            steg = 500 if kroner > 5000 else 100
            ut[k["id"]] = int(-(-kroner // steg) * steg)
        return ut

    # ------------------------------------------------------------ faste trekk
    def faste(self, intern: bool = False) -> list[dict]:
        """Finner abonnementer og regninger: samme mottaker, jevnt mellomrom, omtrent samme beløp."""
        i_dag = self.i_dag()
        fra = (i_dag - timedelta(days=400)).isoformat()
        merk = self.db.merknader()
        mat = {r["navn"] for r in self.db.rader(
            "SELECT navn FROM kategorier WHERE ? IN (id, forelder_id)", (self._kat_map().get("Mat og drikke", 0),))}
        rader = self.db.rader("""
            SELECT t.motpart, t.dato, t.belop_ore, t.kategori_id, c.navn AS kategori, c.ikon
            FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND t.belop_ore < 0 AND t.dato >= ? AND (c.gruppe IS NULL OR c.gruppe IN ('utgift'))
            ORDER BY t.dato""", (fra,))
        per: dict[str, list[dict]] = defaultdict(list)
        for r in rader:
            per[r["motpart"]].append(r)
        forste_data = self.db.verdi("""SELECT MIN(t.dato) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                       WHERE k.skjult = 0""")
        forste_data = date.fromisoformat(forste_data) if forste_data else i_dag
        ut = []
        for navn, liste in per.items():
            valg = merk.get(f"fast:{navn}")
            if valg == "nei" or navn.lower().startswith("vipps") and valg != "ja":
                continue
            # Slå sammen trekk samme dag (f.eks. to linjer på samme regning)
            dager: dict[str, int] = defaultdict(int)
            for r in liste:
                dager[r["dato"]] += -r["belop_ore"]
            datoer = sorted(dager)
            if len(datoer) < 3 and valg != "ja":
                continue
            d = [date.fromisoformat(x) for x in datoer]
            intervaller = [(b - a).days for a, b in zip(d, d[1:])]
            if not intervaller:
                continue
            mid = median(intervaller)
            if 25 <= mid <= 35:
                hyppighet, lengde = "måned", 30.4
            elif 6 <= mid <= 8:
                hyppighet, lengde = "uke", 7
            elif 80 <= mid <= 100:
                hyppighet, lengde = "kvartal", 91
            elif 350 <= mid <= 380:
                hyppighet, lengde = "år", 365
            else:
                if valg != "ja":
                    continue
                hyppighet, lengde = "uregelmessig", mid
            jevn = sum(1 for x in intervaller if abs(x - lengde) <= max(5, lengde * 0.2)) / len(intervaller)
            if jevn < 0.7 and valg != "ja":
                continue
            belop = [dager[x] for x in datoer]
            typisk = median(belop[-6:])
            avvik = median(abs(b - typisk) for b in belop[-6:]) / typisk if typisk else 1
            fast_belop = avvik <= 0.08
            if not fast_belop and hyppighet == "uke" and valg != "ja":
                continue  # ukentlige butikkbesøk er ikke et abonnement
            if not fast_belop and avvik > 0.6 and valg != "ja":
                continue
            # Ukentlige dagligvarekjøp o.l. hører ikke hjemme her
            if hyppighet == "uke" and liste[-1]["kategori"] in mat and valg != "ja":
                continue
            siste = d[-1]
            neste = siste + timedelta(days=round(lengde))
            forrige_typisk = median(belop[-7:-1]) if len(belop) >= 3 else None
            endring = None
            if forrige_typisk and len(belop) >= 3:
                stabil_for = median(abs(b - forrige_typisk) for b in belop[-7:-1]) / forrige_typisk <= 0.05
                diff = belop[-1] - forrige_typisk
                if stabil_for and abs(diff) >= 1000 and abs(diff) / forrige_typisk >= 0.04:
                    endring = {"fra": round(forrige_typisk), "til": belop[-1]}
            ut.append({
                "motpart": navn, "kategori": liste[-1]["kategori"], "ikon": liste[-1]["ikon"],
                "hyppighet": hyppighet, "typisk": round(typisk), "fast_belop": fast_belop,
                "per_maned": round(typisk * 30.4 / lengde), "siste": siste.isoformat(), "siste_belop": belop[-1],
                "neste": neste.isoformat(), "antall": len(datoer), "forst": datoer[0],
                "endring": endring, "bekreftet": valg == "ja",
                # «Ny» bare når vi har data fra før uten dette trekket – ellers er alt nytt etter første import
                "ny": (i_dag - d[0]).days <= 100 and (d[0] - forste_data).days >= 45,
                "uteblitt": (i_dag - neste).days > max(10, lengde * 0.3),
            })
        ut.sort(key=lambda f: (f["uteblitt"], -f["per_maned"]))
        return ut

    def merk_fast(self, motpart: str, valg: str | None) -> None:
        if valg not in ("ja", "nei", None):
            raise Feil("Ugyldig valg")
        self.db.merk(f"fast:{motpart}", valg)

    # ------------------------------------------------------------ trenger dere
    def avvik(self, dager: int = 45) -> list[dict]:
        """Uvanlig store beløp: mer enn dobbelt så mye som vanlig hos samme mottaker, eller store engangsbeløp."""
        i_dag = self.i_dag()
        nylige = self.db.rader("""
            SELECT t.id, t.dato, t.belop_ore, t.motpart, c.navn AS kategori
            FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND t.belop_ore < 0 AND t.dato >= ? AND (c.gruppe IS NULL OR c.gruppe = 'utgift')""",
                               ((i_dag - timedelta(days=dager)).isoformat(),))
        ut = []
        for t in nylige:
            hist = [-r["belop_ore"] for r in self.db.rader(
                "SELECT belop_ore FROM transaksjoner WHERE motpart = ? AND belop_ore < 0 AND dato < ? ORDER BY dato DESC LIMIT 12",
                (t["motpart"], t["dato"]))]
            belop = -t["belop_ore"]
            if len(hist) >= 3:
                vanlig = median(hist)
                if belop > 2 * vanlig and belop - vanlig >= 100000:
                    ut.append({**t, "vanlig": round(vanlig), "grunn": "storre"})
            elif not hist and belop >= 500000:
                ut.append({**t, "vanlig": None, "grunn": "stort"})
        return ut

    def trenger(self) -> list[dict]:
        """Det dere bør se på. Tom liste = alt i orden."""
        merk = self.db.merknader()
        i_dag = self.i_dag()
        ym = _ym(i_dag)
        ut = []
        n = self.db.verdi("""SELECT COUNT(*) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                             WHERE k.skjult = 0 AND t.kategori_id IS NULL""") or 0
        if n:
            ut.append({"nokkel": None, "type": "ukategorisert", "antall": n,
                       "tekst": f"{n} {'transaksjon' if n == 1 else 'transaksjoner'} uten kategori"})
        n_ai = self.db.verdi("SELECT COUNT(*) FROM ai_forslag WHERE status = 'forslag'") or 0
        if n_ai:
            ut.append({"nokkel": None, "type": "ai", "antall": n_ai,
                       "tekst": f"AI-en er usikker på {n_ai} {'mottaker' if n_ai == 1 else 'mottakere'}"})
        for f in self.faste(intern=True):
            if f["endring"]:
                k = f"pris:{f['motpart']}:{f['siste']}"
                if k not in merk:
                    ret = "økt" if f["endring"]["til"] > f["endring"]["fra"] else "satt ned"
                    ut.append({"nokkel": k, "type": "pris", "motpart": f["motpart"],
                               "tekst": f"{f['motpart']} har {ret} prisen fra {kr(f['endring']['fra'])} til {kr(f['endring']['til'])}"})
            if f["ny"] and not f["bekreftet"]:
                k = f"ny:{f['motpart']}"
                if k not in merk:
                    ut.append({"nokkel": k, "type": "ny_fast", "motpart": f["motpart"],
                               "tekst": f"Nytt fast trekk: {f['motpart']}, ca. {kr(f['typisk'])} per {f['hyppighet']}"})
        for a in self.avvik():
            k = f"avvik:{a['id']}"
            if k in merk:
                continue
            tekst = (f"Uvanlig stort beløp hos {a['motpart']}: {kr(-a['belop_ore'])} (vanligvis {kr(a['vanlig'])})"
                     if a["vanlig"] else f"Stort beløp: {kr(-a['belop_ore'])} hos {a['motpart']}")
            ut.append({"nokkel": k, "type": "avvik", "id": a["id"], "tekst": tekst, "dato": a["dato"]})
        m = self.maned(ym)
        for kat in (x for h in m["kategorier"] for x in (h, *h["under"])):
            b = kat["budsjett"]
            if not b:
                continue
            if kat["brukt"] > b:
                k = f"over:{kat['id']}:{ym}"
                if k not in merk:
                    ut.append({"nokkel": k, "type": "over", "kategori_id": kat["id"],
                               "tekst": f"{kat['ikon']} {kat['navn']} er {kr(kat['brukt'] - b)} over budsjett"})
            elif kat["prognose"] and kat["prognose"] > b * 1.15 and kat["prognose"] - b >= 50000 and m["dag"] >= 10:
                # Bare tydelige tilfeller – små avvik fra prognosen er støy
                k = f"kurs:{kat['id']}:{ym}"
                if k not in merk:
                    ut.append({"nokkel": k, "type": "kurs", "kategori_id": kat["id"],
                               "tekst": f"{kat['ikon']} {kat['navn']} ligger an til ca. {kr(kat['prognose'])} – budsjett {kr(b)}"})
        for konto in self.kontoer():
            if konto["skjult"] or not konto["sist_importert"]:
                continue
            siden = (i_dag - date.fromisoformat((konto["til"] or konto["sist_importert"])[:10])).days
            if siden > IMPORT_PAMINNELSE_DAGER:
                k = f"import:{konto['id']}:{ym}"
                if k not in merk:
                    ut.append({"nokkel": k, "type": "import", "konto_id": konto["id"],
                               "tekst": f"{konto['navn']}: siste transaksjon er {siden} dager gammel – på tide å importere"})
        ut += [v for v in bank.varsler(self.db) if v["nokkel"] not in merk]
        return ut

    def avvis(self, nokkel: str) -> None:
        if not nokkel or len(nokkel) > 200:
            raise Feil("Ugyldig")
        self.db.merk(nokkel, "sett")

    # ------------------------------------------------------------ samlet
    def oversikt(self, ym: str | None = None, fra: str | None = None, til: str | None = None) -> dict:
        del_ = {"periode": self.periode(fra, til)} if fra and til else {"maned": self.maned(ym)}
        return {**del_, "trenger": self.trenger(), "maneder": self.maneder(),
                "kontoer": self.kontoer(), "har_data": bool(self.db.verdi("SELECT COUNT(*) FROM transaksjoner"))}

    def eksport_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";")
        w.writerow(["Dato", "Konto", "Mottaker", "Tekst", "Beløp", "Kategori", "Underkategori", "Notat"])
        for r in self.db.rader("""SELECT t.dato, k.navn AS konto, t.motpart, t.tekst, t.belop_ore, c.navn AS kategori, h.navn AS hoved, t.notat
                                  FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                  LEFT JOIN kategorier c ON c.id = t.kategori_id
                                  LEFT JOIN kategorier h ON h.id = c.forelder_id ORDER BY t.dato, t.id"""):
            w.writerow([r["dato"], r["konto"], r["motpart"], r["tekst"], f"{r['belop_ore'] / 100:.2f}".replace(".", ","),
                        r["hoved"] or r["kategori"] or "", r["kategori"] if r["hoved"] else "", r["notat"] or ""])
        return buf.getvalue()
