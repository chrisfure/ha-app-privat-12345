"""Hoved- og underkategorier: flytting fra gammel inndeling, summer, og AI-ens egne kategorier."""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from db import Database  # noqa: E402
from logikk import AI_MAKS_NYE, Feil, Pengeboka, _kategorinavn, _ligner  # noqa: E402
from test_pengeboka import _b, konto, pb  # noqa: E402,F401

GAMLE = ["Dagligvarer", "Bolig", "Lån", "Renter og gebyrer", "Strøm", "Bil", "Kollektivtransport", "Barn", "Forsikring", "Abonnementer",
         "Helse", "Personlig pleie", "Klær og sko", "Hjem og interiør", "Hus og hage", "Mat ute og kos", "Kafé og kiosk",
         "Fritid og ferie", "Gaver", "Kjæledyr", "Annet"]


def _id(pb, navn):
    return pb.db.verdi("SELECT id FROM kategorier WHERE navn = ?", (navn,))


def _plass(pb, tekst):
    r = pb.db.rad("SELECT c.navn, h.navn AS hoved, t.kilde FROM transaksjoner t LEFT JOIN kategorier c ON c.id = t.kategori_id "
                  "LEFT JOIN kategorier h ON h.id = c.forelder_id WHERE t.tekst = ?", (tekst,))
    return r["hoved"], r["navn"], r["kilde"]


def _gammel(sti):
    db = Database(sti)
    for i, n in enumerate(GAMLE):
        db.kjor("INSERT INTO kategorier(navn, gruppe, rekkefolge) VALUES(?, 'utgift', ?)", (n, i))
    for n, g in (("Lønn", "inntekt"), ("Sparing", "sparing"), ("Overføring", "overforing"), ("Hytta", "utgift"), ("transport", "utgift")):
        db.kjor("INSERT INTO kategorier(navn, gruppe, rekkefolge) VALUES(?, ?, 50)", (n, g))
    db.sett_innstilling("kategori_versjon", 2)
    db.kjor("INSERT INTO kontoer(navn, opprettet) VALUES('Felles', '2026-01-01')")
    k = {r["navn"]: r["id"] for r in db.rader("SELECT id, navn FROM kategorier")}
    db.kjor("INSERT INTO regler(monster, kategori_id, opprettet) VALUES('bilvask', ?, 'x')", (k["Bil"],))
    db.kjor("INSERT INTO regler(monster, kategori_id, opprettet) VALUES('esso sentrum', ?, 'x')", (k["Bil"],))
    for n, kr in (("Strøm", 2000), ("Bolig", 3000), ("Bil", 1500)):
        db.kjor("UPDATE kategorier SET budsjett_ore = ? WHERE id = ?", (kr * 100, k[n]))
    for i, (tekst, kat, kilde) in enumerate([
            ("Circle K Byen", "Bil", "kjent"), ("Easypark", "Bil", "manuell"), ("Ola Hansen", "Bil", "manuell"),
            ("Bilvask Byen", "Bil", "regel"), ("Esso Sentrum", "Bil", "regel"), ("Netflix.com", "Abonnementer", "kjent"),
            ("Tibber", "Strøm", "kjent"), ("Ukjent Pizzeria X", "Mat ute og kos", "manuell"), ("Snekker Hytta", "Hytta", "manuell"),
            ("Butikken Rar", "Annet", "ai"), ("Diverse Greier", "Barn", "manuell")]):
        rid = db.verdi("SELECT id FROM regler WHERE monster = ?", (tekst.lower() if "Esso" in tekst else "bilvask",)) if kilde == "regel" else None
        db.kjor("INSERT INTO transaksjoner(konto_id, dato, belop_ore, tekst, motpart, kategori_id, kilde, regel_id, fingeravtrykk) "
                "VALUES(1, '2026-10-01', ?, ?, ?, ?, ?, ?, ?)", (-1000 * (i + 1), tekst, tekst, k[kat], kilde, rid, tekst))
    db.kjor("INSERT INTO ai_forslag(nokkel, motpart, kategori_id, status, laget, avgjort_av) VALUES('butikken rar','Butikken Rar',?,'godtatt','x','AI')",
            (k["Annet"],))
    return db, k


def test_flytting_til_ny_inndeling(tmp_path):
    sti = tmp_path / "pengeboka.db"
    db, k = _gammel(sti)
    db.con.close()
    pb = Pengeboka(Database(sti))
    assert _plass(pb, "Circle K Byen") == ("transport", "Lading og drivstoff", "kjent") or \
        _plass(pb, "Circle K Byen") == ("Transport", "Lading og drivstoff", "kjent")
    assert _plass(pb, "Easypark")[1:] == ("Bom og parkering", "manuell")         # valgt for hånd, butikken er kjent
    assert _plass(pb, "Ola Hansen") == (None, "Transport", "manuell")            # uklart → rett på hovedkategorien
    assert _plass(pb, "Bilvask Byen") == (None, "Transport", "regel")
    assert _plass(pb, "Esso Sentrum")[1:] == ("Lading og drivstoff", "regel")
    assert _plass(pb, "Netflix.com") == ("Abonnementer", "Strømming", "kjent")
    assert _plass(pb, "Tibber") == ("Hus og hjem", "Strøm", "kjent")
    assert _plass(pb, "Ukjent Pizzeria X") == ("Mat og drikke", "Restaurant og takeaway", "manuell")
    assert _plass(pb, "Snekker Hytta") == (None, "Hytta", "manuell")
    assert _plass(pb, "Butikken Rar") == ("Annet", "Diverse", "ai")
    assert _plass(pb, "Diverse Greier") == (None, "Barn", "manuell")
    m = pb.maned("2026-10")
    assert m["ut"] == sum(1000 * i for i in range(1, 12)) == sum(x["brukt"] for x in m["kategorier"])
    bud = {x["navn"]: x["budsjett_ore"] for x in pb.kategorier()}
    assert (bud["Strøm"], bud["Hus og hjem"], bud["Transport"]) == (200000, 500000, 150000)   # 3000 + strømmen på 2000
    assert m["budsjett_sum"] == 650000
    # Maks to nivåer, og en kopi av databasen fra før
    assert not pb.db.rader("SELECT 1 FROM kategorier a JOIN kategorier b ON a.forelder_id = b.id WHERE b.forelder_id IS NOT NULL")
    kopi = sqlite3.connect(tmp_path / "pengeboka-for-0.10.0.db")
    assert kopi.execute("SELECT COUNT(*) FROM kategorier WHERE navn = 'Bil'").fetchone()[0] == 1
    # Kjøres bare én gang
    for_ = pb.kategorier()
    assert Pengeboka(pb.db).kategorier() == for_


def test_feil_underveis_endrer_ingenting(tmp_path, monkeypatch):
    sti = tmp_path / "pengeboka.db"
    db, _ = _gammel(sti)
    monkeypatch.setattr(Pengeboka, "_finere_plass", lambda self: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        Pengeboka(db)
    assert db.verdi("SELECT COUNT(*) FROM kategorier WHERE navn = 'Bil'") == 1
    assert db.innstilling("kategori_versjon") == 2


def test_summer_og_filter_paa_to_nivaaer(pb):
    k = konto(pb, "Felles")
    pb.importer_bank(k, [_b("2026-10-01", -10000, "Kiwi 100", "1"), _b("2026-10-02", -5000, "Narvesen", "2"),
                         _b("2026-10-03", -700, "Ukjent Sted", "3")], "DNB", None)
    mat = _id(pb, "Mat og drikke")
    pb.endre_transaksjon(pb.db.verdi("SELECT id FROM transaksjoner WHERE bank_ref='3'"), {"kategori_id": mat}, "A")
    r = next(x for x in pb.maned("2026-10")["kategorier"] if x["id"] == mat)
    assert r["brukt"] == 15700
    assert {u["navn"]: u["brukt"] for u in r["under"] if u["brukt"]} == {"Dagligvarer": 10000, "Kafé og kiosk": 5000, "Uten underkategori": 700}
    p = next(x for x in pb.periode("2026-09", "2026-10")["kategorier"] if x["id"] == mat)
    assert p["brukt"] == 15700 == sum(u["brukt"] for u in p["under"])

    def antall(f):
        return len(pb.transaksjoner({"kategori": f})["transaksjoner"])
    assert (antall(str(mat)), antall(f"bare:{mat}"), antall(str(_id(pb, "Dagligvarer")))) == (3, 1, 1)
    assert ";Mat og drikke;Dagligvarer;" in pb.eksport_csv()


def test_flytte_og_slaa_sammen(pb):
    k = konto(pb, "Felles")
    pb.importer_bank(k, [_b("2026-10-02", -5000, "Narvesen", "1")], "DNB", None)
    kiosk, rest, mat = _id(pb, "Kafé og kiosk"), _id(pb, "Restaurant og takeaway"), _id(pb, "Mat og drikke")
    pb.lagre_kategori({"navn": "Kaffe"}, kiosk)                       # nytt navn: kjente butikker følger fortsatt med
    pb.kategoriser_alle()
    assert _plass(pb, "Narvesen")[1] == "Kaffe"
    pb.slaa_sammen(kiosk, rest)
    assert _plass(pb, "Narvesen")[1] == "Restaurant og takeaway"
    pb.importer_bank(k, [_b("2026-10-05", -4000, "Starbucks", "2")], "DNB", None)
    assert _plass(pb, "Starbucks")[1] == "Restaurant og takeaway"
    with pytest.raises(Feil):
        pb.lagre_kategori({"navn": "For dypt", "forelder_id": rest})   # aldri tre nivåer
    with pytest.raises(Feil):
        pb.lagre_kategori({"forelder_id": _id(pb, "Annet")}, mat)      # har egne underkategorier
    with pytest.raises(Feil):
        pb.slaa_sammen(mat, _id(pb, "Annet"))
    with pytest.raises(Feil):
        pb.slaa_sammen(_id(pb, "Dagligvarer"), rest)
    pb.lagre_kategori({"forelder_id": _id(pb, "Annet")}, rest)
    assert _plass(pb, "Narvesen")[0] == "Annet"


def _mange(pb, navn):
    k = pb.db.verdi("SELECT id FROM kontoer") or konto(pb, "Felles")
    pb.importer_bank(k, [_b(f"2026-10-{d:02d}", -1000 * d - sum(map(ord, n)), n, f"{n}{d}") for n in navn for d in (2, 12)], "DNB", None)


def _svar(pb, g, svar):
    return pb.lagre_ai_svar(g, [{"nr": i + 1, "sikkerhet": "høy", **svar(x["motpart"])} for i, x in enumerate(g)])


def test_ai_lager_underkategori_innenfor_grensene(pb):
    _mange(pb, ["Golfbanen Lia", "Golfhuset Vest", "Modellbua"])
    fritid = _id(pb, "Fritid og ferie")
    _svar(pb, pb.ai_grupper(), lambda m: {"kategori": fritid, "ny": "Golf" if "Golfb" in m else "golf" if "Golfh" in m else "Modellbygging"})
    assert pb.ai_onsker()
    assert pb.lag_ai_kategorier() in (["Golf"], ["golf"])             # to mottakere → lages; én butikk → nei
    assert _plass(pb, "Golfbanen Lia")[0] == "Fritid og ferie" and _plass(pb, "Golfbanen Lia")[1].lower() == "golf"
    assert _plass(pb, "Modellbua") == (None, "Fritid og ferie", "ai")
    assert pb.lag_ai_kategorier() == []
    _mange(pb, ["Modellbutikken Sør"])                                 # neste gang er det nok til den også
    _svar(pb, pb.ai_grupper(), lambda m: {"kategori": fritid, "ny": "Modellbygging"})
    assert pb.lag_ai_kategorier() == ["Modellbygging"]
    assert len(pb.ai_logg()["kategorier"]) == 2
    # Dere slår den sammen med en annen: AI-en får ikke laget den på nytt
    sport = _id(pb, "Sport og utstyr")
    pb.slaa_sammen(_id(pb, "Modellbygging"), sport)
    _mange(pb, ["Modellbyen", "Modelltoget"])
    _svar(pb, pb.ai_grupper(), lambda m: {"kategori": fritid, "ny": "Modellbygging"})
    assert pb.lag_ai_kategorier() == [] and _plass(pb, "Modellbyen")[1] == "Sport og utstyr"
    # Angre alt: kategoriene AI-en laget, forsvinner, ingen transaksjoner blir borte
    n = pb.db.verdi("SELECT COUNT(*) FROM transaksjoner")
    pb.angre_ai()
    assert pb.ai_logg() == {"mottakere": [], "kategorier": []} and pb.db.verdi("SELECT COUNT(*) FROM transaksjoner") == n


def test_ai_maks_nye_per_gang(pb):
    bokst = ["Fisking", "Dykking", "Seiling", "Klatring", "Maling", "Strikking", "Astronomi"]
    _mange(pb, [f"{t} {b}" for t in ("Abc", "Xyz") for b in bokst])
    fritid = _id(pb, "Fritid og ferie")
    _svar(pb, pb.ai_grupper(), lambda m: {"kategori": fritid, "ny": m.split()[1]})
    assert len(pb.lag_ai_kategorier()) == AI_MAKS_NYE


def test_det_dere_retter_er_laast(pb):
    _mange(pb, ["Butikken Lia", "Kiwi 100"])
    g = pb.ai_grupper()
    gaver, diverse, mat = _id(pb, "Gaver"), _id(pb, "Diverse"), _id(pb, "Dagligvarer")
    _svar(pb, g, lambda m: {"kategori": gaver})
    assert _plass(pb, "Kiwi 100") is not None and pb.db.verdi("SELECT COUNT(*) FROM transaksjoner WHERE kategori_id = ?", (mat,)) == 2
    nk = next(x["nokkel"] for x in g if "Lia" in x["motpart"])
    assert [x["nokkel"] for x in pb.ai_logg()["mottakere"]] == [nk]
    pb.svar_ai([nk], True, diverse, None)
    assert nk not in {x["nokkel"] for x in pb.ai_grupper(alle=True)}
    _svar(pb, g, lambda m: {"kategori": gaver})                        # et svar som var på vei, overstyrer ikke
    assert pb.db.verdi("SELECT kategori_id FROM transaksjoner WHERE tekst = 'Butikken Lia'") == diverse
    assert pb.ai_laerdom()[0]["kategori"] == "Diverse"
    assert pb.ai_logg()["mottakere"] == []


def test_navn_fra_ai():
    assert _kategorinavn(" golf ") == "Golf" and _kategorinavn("Hage & uteplass") == "Hage & uteplass"
    assert not any(_kategorinavn(x) for x in (None, "null", "<b>x</b>", "x", "a" * 40, "Nr 123"))
    assert _ligner("Mat og drikke", "mat & drikke") and not _ligner("Golf", "Gaver")
