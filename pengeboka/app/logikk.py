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
            for i, (navn, ikon, gruppe) in enumerate(regler.KATEGORIER):
                self.db.kjor("INSERT INTO kategorier(navn, ikon, gruppe, rekkefolge) VALUES(?,?,?,?)", (navn, ikon, gruppe, i))
            self.db.sett_innstilling("kategori_versjon", regler.KATEGORI_VERSJON)
            return
        if (self.db.innstilling("kategori_versjon") or 1) < regler.KATEGORI_VERSJON:
            self._oppgrader_kategorier()

    def _oppgrader_kategorier(self) -> None:
        """Nye kategorier og flere kjente butikker i en database fra en eldre versjon.
        Valg gjort for hånd og egne regler beholdes; resten sorteres på nytt."""
        ikoner = {n: i for n, i, _ in regler.KATEGORIER}
        with self.db.transaksjon():
            c = self.db.con
            for gammel, ny in regler.NYTT_NAVN.items():
                if c.execute("SELECT 1 FROM kategorier WHERE navn = ?", (gammel,)).fetchone() and \
                        not c.execute("SELECT 1 FROM kategorier WHERE navn = ?", (ny,)).fetchone():
                    c.execute("UPDATE kategorier SET navn = ?, ikon = ? WHERE navn = ?", (ny, ikoner[ny], gammel))
            finnes = {r[0] for r in c.execute("SELECT navn FROM kategorier")}
            for navn, ikon, gruppe in regler.KATEGORIER:
                if navn not in finnes:
                    c.execute("INSERT INTO kategorier(navn, ikon, gruppe) VALUES(?,?,?)", (navn, ikon, gruppe))
            orden = {n: i for i, (n, _, _) in enumerate(regler.KATEGORIER)}
            for kid, navn in c.execute("SELECT id, navn FROM kategorier").fetchall():
                c.execute("UPDATE kategorier SET rekkefolge = ? WHERE id = ?", (orden.get(navn, 100 + kid), kid))
            # Bedre navn på mottakere (f.eks. «Vipps: Ruter» → «Ruter»); valg for faste trekk følger med
            gamle = c.execute("SELECT id, tekst, motpart FROM transaksjoner").fetchall()
            bytte: dict[str, set[str]] = {}
            for tid, tekst, gml in gamle:
                ny = regler.motpart(tekst)[:80]
                bytte.setdefault(gml, set()).add(ny)
                if ny != gml:
                    c.execute("UPDATE transaksjoner SET motpart = ? WHERE id = ?", (ny, tid))
            for gml, nye in bytte.items():
                if len(nye) == 1 and gml not in nye:
                    ny = next(iter(nye))
                    c.execute("UPDATE OR IGNORE merknader SET nokkel = ? WHERE nokkel = ?", (f"fast:{ny}", f"fast:{gml}"))
        self.kategoriser_alle()
        self.db.sett_innstilling("kategori_versjon", regler.KATEGORI_VERSJON)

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
        sql = "SELECT * FROM kategorier" + ("" if alle else " WHERE skjult = 0") + " ORDER BY rekkefolge, id"
        return self.db.rader(sql)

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
        if kid is None:
            if not navn:
                raise Feil("Gi kategorien et navn")
            if self._kat_id(navn):
                raise Feil("Det finnes allerede en kategori med det navnet")
            kid = self.db.kjor("INSERT INTO kategorier(navn, ikon, gruppe, budsjett_ore, rekkefolge) VALUES(?,?,?,?,?)",
                               (navn, ikon, gruppe, budsjett_ore, (self.db.verdi("SELECT MAX(rekkefolge) FROM kategorier") or 0) + 1))
        else:
            gml = self.db.rad("SELECT * FROM kategorier WHERE id = ?", (kid,))
            if not gml:
                raise Feil("Fant ikke kategorien")
            if gml["gruppe"] == "overforing":
                raise Feil("Overføring kan ikke endres")
            if navn and navn != gml["navn"] and self._kat_id(navn):
                raise Feil("Det finnes allerede en kategori med det navnet")
            self.db.kjor("UPDATE kategorier SET navn = ?, ikon = ?, budsjett_ore = ?, skjult = ? WHERE id = ?",
                         (navn or gml["navn"], ikon if d.get("ikon") else gml["ikon"],
                          budsjett_ore if "budsjett" in d else gml["budsjett_ore"],
                          1 if d.get("skjult", gml["skjult"]) else 0, kid))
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
        kat = {k["navn"]: k["id"] for k in self.kategorier()}
        ai_kat = {r["nokkel"]: r["kategori_id"] for r in self.db.rader(
            "SELECT nokkel, kategori_id FROM ai_forslag WHERE status = 'godtatt' AND kategori_id IS NOT NULL")}
        rader = self.db.rader("SELECT id, tekst, motpart, belop_ore, kategori_id, kilde, regel_id FROM transaksjoner "
                              "WHERE kilde IS NULL OR kilde IN ('regel', 'kjent', 'ai')")
        with self.db.transaksjon():
            for t in rader:
                navn, rid = regler.kategoriser(t["tekst"], t["belop_ore"], egne)
                kid = kat.get(navn) if navn else None
                kilde = ("regel" if rid else "kjent") if kid else None
                if not rid and (t["motpart"] or "").lower() in ai_kat:
                    kid, kilde = ai_kat[(t["motpart"] or "").lower()], "ai"
                if (kid, kilde, rid) != (t["kategori_id"], t["kilde"], t["regel_id"]):
                    self.db.con.execute("UPDATE transaksjoner SET kategori_id = ?, kilde = ?, regel_id = ? WHERE id = ?",
                                        (kid, kilde, rid, t["id"]))

    # ------------------------------------------------------------ AI-hjelp (se ai.py)
    def ai_grupper(self, alle: bool = False) -> list[dict]:
        """Mottakere AI-en kan se på: transaksjoner som ikke er satt for hånd, av egen regel eller er
        overføringer. alle=False hopper over mottakere AI-en allerede har svart på."""
        rader = self.db.rader("""
            SELECT lower(t.motpart) AS nokkel, t.motpart, t.tekst, t.belop_ore, t.kategori_id, c.navn AS kat
            FROM transaksjoner t LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE (t.kilde IS NULL OR t.kilde IN ('kjent', 'ai')) AND t.par_id IS NULL
              AND (c.gruppe IS NULL OR c.gruppe != 'overforing') ORDER BY t.dato DESC""")
        sett = set() if alle else {r["nokkel"] for r in self.db.rader("SELECT nokkel FROM ai_forslag")}
        grupper: dict[str, dict] = {}
        for r in rader:
            if r["nokkel"] in sett or not r["nokkel"]:
                continue
            g = grupper.setdefault(r["nokkel"], {"nokkel": r["nokkel"], "motpart": r["motpart"], "eksempel": regler.rydd(r["tekst"]) or r["tekst"],
                                                 "belop": [], "kat": defaultdict(int), "navn": {}})
            g["belop"].append(r["belop_ore"])
            if r["kategori_id"]:
                g["kat"][r["kategori_id"]] += 1
                g["navn"][r["kategori_id"]] = r["kat"]
        ut = []
        for g in grupper.values():
            b = sorted(g["belop"])
            naa = max(g["kat"], key=g["kat"].get) if g["kat"] else None
            ut.append({"nokkel": g["nokkel"], "motpart": g["motpart"], "eksempel": g["eksempel"], "antall": len(b),
                       "typisk_ore": b[len(b) // 2], "naa_id": naa, "naa": g["navn"].get(naa)})
        ut.sort(key=lambda g: -g["antall"])
        return ut

    def lagre_ai_svar(self, grupper: list[dict], svar: list[dict]) -> dict:
        """Lagrer AI-ens svar for en porsjon. Sikre svar for mottakere uten kategori brukes med en gang
        (hvis ai_auto er på); alt som ville endret en kategori blir et forslag."""
        gyldige = {k["id"]: k for k in self.kategorier() if k["gruppe"] in ("utgift", "inntekt", "sparing")}
        auto = self.db.innstilling("ai_auto", True)
        per_nr = {}
        for x in svar:
            try:
                per_nr[int(x.get("nr"))] = x
            except (TypeError, ValueError):
                continue
        n = {"forslag": 0, "brukt": 0}
        with self.db.transaksjon():
            for i, g in enumerate(grupper, 1):
                x = per_nr.get(i) or {}
                try:
                    kid = int(x.get("kategori")) if x.get("kategori") not in (None, "", "null") else None
                except (TypeError, ValueError):
                    kid = None
                k = gyldige.get(kid)
                # Inn skal være inntekt, ut skal være utgift eller sparing – ellers har AI-en bommet
                if k and ((g["typisk_ore"] > 0) != (k["gruppe"] == "inntekt")):
                    k = None
                sikkerhet = str(x.get("sikkerhet") or "lav").lower().replace("hoy", "høy")
                sikkerhet = sikkerhet if sikkerhet in SIKKERHET else "lav"
                if not k:
                    status = "ukjent"
                elif k["id"] == g["naa_id"]:
                    status = "godtatt"          # enig med det som står der allerede
                elif auto and sikkerhet == "høy" and g["naa_id"] is None:
                    status = "godtatt"
                    n["brukt"] += 1
                else:
                    status = "forslag"
                    n["forslag"] += 1
                self.db.con.execute("""
                    INSERT INTO ai_forslag(nokkel, motpart, kategori_id, forrige_id, sikkerhet, grunn, antall, status, laget, avgjort_av)
                    VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(nokkel) DO UPDATE SET kategori_id = excluded.kategori_id, forrige_id = excluded.forrige_id,
                        sikkerhet = excluded.sikkerhet, grunn = excluded.grunn, antall = excluded.antall,
                        status = CASE WHEN ai_forslag.status = 'avvist' AND ai_forslag.kategori_id IS excluded.kategori_id
                                      THEN 'avvist' ELSE excluded.status END,
                        laget = excluded.laget, avgjort_av = excluded.avgjort_av""",
                    (g["nokkel"], g["motpart"], k["id"] if k else None, g["naa_id"], sikkerhet,
                     str(x.get("grunn") or "")[:120], g["antall"], status, naa_iso(), "AI" if status == "godtatt" else None))
        if n["brukt"]:
            self.kategoriser_alle()
        return n

    def ai_forslag(self) -> list[dict]:
        return self.db.rader("""
            SELECT a.*, k.navn AS kategori, k.ikon, f.navn AS forrige, f.ikon AS forrige_ikon
            FROM ai_forslag a JOIN kategorier k ON k.id = a.kategori_id LEFT JOIN kategorier f ON f.id = a.forrige_id
            WHERE a.status = 'forslag'
            ORDER BY CASE a.sikkerhet WHEN 'høy' THEN 0 WHEN 'middels' THEN 1 ELSE 2 END, a.antall DESC""")

    def ai_tall(self) -> dict:
        t = {r["status"]: r["n"] for r in self.db.rader("SELECT status, COUNT(*) AS n FROM ai_forslag GROUP BY status")}
        t["transaksjoner"] = self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE kilde = 'ai'") or 0
        t["gjenstar"] = len(self.ai_grupper(alle=False))
        return t

    def svar_ai(self, nokler: list[str], godta: bool, kategori_id: int | None, av: str | None) -> int:
        if kategori_id is not None and not self.db.verdi(
                "SELECT 1 FROM kategorier WHERE id = ? AND gruppe IN ('utgift', 'inntekt', 'sparing')", (kategori_id,)):
            raise Feil("Ukjent kategori")
        with self.db.transaksjon():
            n = 0
            for nk in nokler[:500]:
                c = self.db.con.execute(
                    "UPDATE ai_forslag SET status = ?, avgjort_av = ?, kategori_id = COALESCE(?, kategori_id) WHERE nokkel = ?",
                    ("godtatt" if godta else "avvist", av, kategori_id if godta else None, str(nk)))
                n += c.rowcount
        self.kategoriser_alle()
        return n

    def angre_ai(self) -> int:
        """Fjerner alt AI-en har gjort. Transaksjonene får tilbake kategorien fra reglene."""
        n = self.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE kilde = 'ai'") or 0
        with self.db.transaksjon():
            self.db.con.execute("DELETE FROM ai_forslag")
            self.db.con.execute("UPDATE transaksjoner SET kategori_id = NULL, kilde = NULL WHERE kilde = 'ai'")
        self.kategoriser_alle()
        return n

    def finn_overforinger(self, nullstill: bool = False) -> int:
        """Parer penger ut av én egen konto med samme beløp inn på en annen egen konto innen noen dager."""
        kontoer = self.db.rader("SELECT id, type, nummer FROM kontoer")
        kontotype = {k["id"]: k["type"] for k in kontoer}
        nummer_til = {k["nummer"]: k["id"] for k in kontoer if k["nummer"]}
        kat = {k["navn"]: k["id"] for k in self.kategorier()}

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
        elif q.get("kategori"):
            hvor.append("t.kategori_id = ?")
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
                 LEFT JOIN kvittering_kobling kk ON kk.transaksjon_id = t.id"""
        rader = self.db.rader(f"""
            SELECT t.id, t.konto_id, t.dato, t.belop_ore, t.tekst, t.motpart, t.kategori_id, t.kilde, t.par_id,
                   t.notat, t.endret_av, k.navn AS konto, k.skjult AS konto_skjult, c.navn AS kategori, c.ikon, c.gruppe,
                   kk.matplan_id AS kvittering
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

    def _andel_brukt_innen(self, kid: int, ym: str, dag: int, n: int = 3) -> float | None:
        """Hvor stor del av en kategoris månedsforbruk som pleier å være brukt innen dag X."""
        andeler = []
        for i in range(1, n + 1):
            m = _forrige_maned(ym, i)
            hele = self.db.verdi("""SELECT SUM(t.belop_ore) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                    WHERE k.skjult = 0 AND t.kategori_id = ? AND substr(t.dato, 1, 7) = ?""", (kid, m))
            if not hele or hele >= 0:
                continue
            dag_m = min(dag, _dager_i(m))
            innen = self.db.verdi("""SELECT SUM(t.belop_ore) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                     WHERE k.skjult = 0 AND t.kategori_id = ? AND t.dato >= ? AND t.dato <= ?""",
                                  (kid, f"{m}-01", f"{m}-{dag_m:02d}")) or 0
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
        rader = []
        for k in kats:
            s = tall.get(k["id"], 0)
            if k["gruppe"] == "inntekt":
                inn += s
            elif k["gruppe"] == "sparing":
                sparing += -s
            elif k["gruppe"] == "utgift":
                ut += -s
            if k["gruppe"] != "utgift":
                continue
            brukt = -s
            prognose = None
            if pagar:
                if snitt.get(k["id"], 0) > 0:
                    andel = self._andel_brukt_innen(k["id"], ym, dag)
                    andel = dag / dager if andel is None else andel
                    prognose = max(brukt, brukt + snitt[k["id"]] * (1 - andel))
                else:
                    prognose = brukt
            if brukt == 0 and not k["budsjett_ore"] and not snitt.get(k["id"]) and k["skjult"]:
                continue
            kv = None
            if k["navn"] == "Dagligvarer" and forste_kv:
                kv = self.db.rad("""SELECT COUNT(*) AS av, COUNT(kk.matplan_id) AS har
                    FROM transaksjoner t JOIN kontoer ko ON ko.id = t.konto_id
                    LEFT JOIN kvittering_kobling kk ON kk.transaksjon_id = t.id
                    WHERE ko.skjult = 0 AND t.kategori_id = ? AND t.belop_ore < 0 AND substr(t.dato, 1, 7) = ? AND t.dato >= ?""",
                                 (k["id"], ym, forste_kv))
            rader.append({"kvitteringer": kv, "id": k["id"], "navn": k["navn"], "ikon": k["ikon"], "brukt": brukt, "budsjett": k["budsjett_ore"],
                          "snitt": round(snitt.get(k["id"], 0)), "prognose": round(prognose) if prognose is not None else None,
                          "skjult": k["skjult"]})
        ukat_inn, ukat_ut = self._ukategorisert(ym)
        inn += ukat_inn
        ut += ukat_ut
        faste_sum = -(self.db.verdi(f"""
            SELECT COALESCE(SUM(t.belop_ore), 0) FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
            LEFT JOIN kategorier c ON c.id = t.kategori_id
            WHERE k.skjult = 0 AND substr(t.dato, 1, 7) = ? AND t.belop_ore < 0 AND (c.gruppe IS NULL OR c.gruppe = 'utgift')
              AND t.motpart IN ({','.join('?' * len(faste)) or "''"})""", (ym, *faste)) or 0)
        budsjett_sum = sum(r["budsjett"] or 0 for r in rader)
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
        kats = []
        for k in self.kategorier():
            if k["gruppe"] != "utgift":
                continue
            pm = per_kat.get(k["id"], {})
            brukt = sum(pm.values())
            if not brukt and not k["budsjett_ore"]:
                continue
            topp = max(pm.items(), key=lambda x: x[1]) if pm else None
            kats.append({"id": k["id"], "navn": k["navn"], "ikon": k["ikon"], "brukt": brukt,
                         "snitt": round(sum(pm.get(s["maned"], 0) for s in hele) / n),
                         "budsjett": k["budsjett_ore"] * len(med_data) if k["budsjett_ore"] else None,
                         "topp": {"maned": topp[0], "brukt": topp[1]} if topp and len(med_data) > 1 else None,
                         "serie": [pm.get(s["maned"], 0) for s in maneder]})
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
            k["snitt"] = round(snitt.get(k["id"], 0)) if k["gruppe"] == "utgift" else None
        return {"kategorier": kats, "maneder_grunnlag": sum(
            1 for i in range(1, 4) if self._maned_tall(_forrige_maned(ym, i)))}

    def foresla_budsjett(self) -> dict[int, int]:
        """Snittet av de tre siste hele månedene, rundet opp til nærmeste 100 kr (500 kr over 5000)."""
        snitt = self.snitt(_ym(self.i_dag()))
        ut = {}
        for k in self.kategorier():
            if k["gruppe"] != "utgift" or snitt.get(k["id"], 0) <= 0:
                continue
            kroner = snitt[k["id"]] / 100
            steg = 500 if kroner > 5000 else 100
            ut[k["id"]] = int(-(-kroner // steg) * steg)
        return ut

    # ------------------------------------------------------------ faste trekk
    def faste(self, intern: bool = False) -> list[dict]:
        """Finner abonnementer og regninger: samme mottaker, jevnt mellomrom, omtrent samme beløp."""
        i_dag = self.i_dag()
        fra = (i_dag - timedelta(days=400)).isoformat()
        merk = self.db.merknader()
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
            if hyppighet == "uke" and liste[-1]["kategori"] in ("Dagligvarer", "Mat ute og kos", "Kafé og kiosk") and valg != "ja":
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
                       "tekst": f"AI-en har {n_ai} {'forslag' if n_ai == 1 else 'forslag'} til kategorier"})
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
        for kat in m["kategorier"]:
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
        w.writerow(["Dato", "Konto", "Mottaker", "Tekst", "Beløp", "Kategori", "Notat"])
        for r in self.db.rader("""SELECT t.dato, k.navn AS konto, t.motpart, t.tekst, t.belop_ore, c.navn AS kategori, t.notat
                                  FROM transaksjoner t JOIN kontoer k ON k.id = t.konto_id
                                  LEFT JOIN kategorier c ON c.id = t.kategori_id ORDER BY t.dato, t.id"""):
            w.writerow([r["dato"], r["konto"], r["motpart"], r["tekst"], f"{r['belop_ore'] / 100:.2f}".replace(".", ","),
                        r["kategori"] or "", r["notat"] or ""])
        return buf.getvalue()
