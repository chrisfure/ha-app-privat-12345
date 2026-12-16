"""Tester for regler, sperrer, godkjenning og ukepenger. Kjør: python3 -m pytest stjerneboka/tests"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

from db import Database  # noqa: E402
from logikk import MALER, Feil, Sperret, Stjerneboka  # noqa: E402

TZ = ZoneInfo("Europe/Oslo")


def kl(dag: int, t: int, m: int = 0) -> datetime:
    """Tidspunkt i uke 48 2026 (mandag 23. nov = dag 0)."""
    return datetime(2026, 11, 23 + dag, t, m, tzinfo=TZ)


@pytest.fixture
def sb(tmp_path):
    s = Stjerneboka(Database(tmp_path / "t.db"))
    a = s.lagre_barn({"navn": "Ola", "farge": "blaa"})
    b = s.lagre_barn({"navn": "Kari", "farge": "rosa"})
    s.a, s.b = a["id"], b["id"]
    s.tann = s.lagre_oppgave({**MALER[0], "barn": [a["id"], b["id"]]})["id"]
    s.do = s.lagre_oppgave({**MALER[1], "barn": [a["id"]]})["id"]
    s.bord = s.lagre_oppgave({"navn": "Ta av bordet", "type": "familie", "poeng": 1, "penger": 1,
                              "nar": "hele_dagen", "sperre": "intervall", "intervall_min": 120,
                              "barn": [a["id"]]})["id"]
    s.oppvask = s.lagre_oppgave({"navn": "Oppvask", "type": "ekstra", "poeng": 3, "penger": 1,
                                 "godkjenning": 1, "sperre": "dag", "barn": [a["id"]]})["id"]
    return s


def test_okter(sb):
    assert sb.okt(kl(0, 7)) == "morgen"
    assert sb.okt(kl(0, 13)) == "dag"
    assert sb.okt(kl(0, 19)) == "kveld"
    assert sb.okt(kl(1, 2)) == "kveld"
    assert sb.okt_start(kl(1, 2)) == kl(0, 16)


def test_tannpuss_en_gang_per_okt(sb):
    sb.registrer(sb.a, sb.tann, t=kl(0, 7))
    with pytest.raises(Sperret):
        sb.registrer(sb.a, sb.tann, t=kl(0, 8))
    sb.registrer(sb.a, sb.tann, t=kl(0, 19))   # ny økt
    sb.registrer(sb.b, sb.tann, t=kl(0, 19))   # annet barn
    assert sb.stjerner_i_dag(sb.a, kl(0, 20)) == 2


def test_do_intervall(sb):
    sb.registrer(sb.a, sb.do, t=kl(0, 10))
    with pytest.raises(Sperret):
        sb.registrer(sb.a, sb.do, t=kl(0, 10, 20))
    sb.registrer(sb.a, sb.do, t=kl(0, 10, 31))


def test_ikke_tildelt(sb):
    with pytest.raises(Feil):
        sb.registrer(sb.b, sb.do, t=kl(0, 10))


def test_godkjenning_og_ukepenger(sb):
    r = sb.registrer(sb.a, sb.oppvask, t=kl(1, 17))["registrering"]
    assert r["status"] == "venter"
    with pytest.raises(Sperret):  # venter allerede
        sb.registrer(sb.a, sb.oppvask, t=kl(1, 17, 5))
    s = sb.ukesum(sb.a, sb.uke_start(kl(1, 18)))
    assert s["stjerner"] == 0 and s["kroner"] is None
    sb.godkjenn(r["id"], av="Voksen")
    sb.registrer(sb.a, sb.bord, t=kl(1, 18))
    sb.registrer(sb.a, sb.tann, t=kl(1, 19))   # rutine – ingen penger
    sb.lagre_innstillinger({"ukepenger_aktiv": "1", "kr_per_poeng": "2,5"})
    s = sb.ukesum(sb.a, sb.uke_start(kl(1, 20)))
    assert s["stjerner"] == 3 and s["poeng_penger"] == 4 and s["kroner"] == 10.0


def test_avvist_kan_proves_igjen(sb):
    r = sb.registrer(sb.a, sb.oppvask, t=kl(2, 17))["registrering"]
    sb.godkjenn(r["id"], godkjent=False)
    sb.registrer(sb.a, sb.oppvask, t=kl(2, 17, 30))


def test_rutine_kan_ikke_gi_penger(sb):
    o = sb.lagre_oppgave({"navn": "Test", "type": "rutine", "penger": 1})
    assert o["penger"] == 0
    with pytest.raises(Feil):
        sb.lagre_oppgave({"penger": 1}, sb.tann)
    # men kan flyttes til familiebidrag og bli pengeoppgave
    assert sb.lagre_oppgave({"type": "familie", "penger": 1}, sb.tann)["penger"] == 1


def test_barnevisning_mangler(sb):
    v = sb.barnevisning(kl(3, 19))
    ola = next(b for b in v["barn"] if b["navn"] == "Ola")
    assert "Tannpuss" in ola["mangler"] and not ola["alt_ferdig"]
    sb.registrer(sb.a, sb.tann, t=kl(3, 19))
    sb.registrer(sb.a, sb.do, t=kl(3, 19))
    ola = next(b for b in sb.barnevisning(kl(3, 19, 1))["barn"] if b["navn"] == "Ola")
    assert ola["alt_ferdig"] and {k["navn"] for k in ola["hjelpe"]} == {"Ta av bordet", "Oppvask"}


def test_kort(sb):
    assert sb.skann("04a1b2c3")["handling"] == "ukjent"
    assert sb.db.ukjente_kort()[0]["uid"] == "04A1B2C3"
    sb.lagre_kort("04a1b2c3", {"barn_id": sb.b, "oppgave_id": sb.tann})
    assert not sb.db.ukjente_kort()
    assert sb.skann("04A1B2C3")["handling"] == "registrert"
    assert sb.skann("04A1B2C3")["handling"] == "sperret"
    with pytest.raises(Feil):
        sb.lagre_kort("XYZ12345", {"barn_id": sb.b, "oppgave_id": sb.do})  # ikke tildelt Kari


def test_angre_tidsgrense(sb):
    # Fra skjermen kan noe angres i økta det ble gjort i – ikke noe fra en tidligere dag
    t0 = datetime.now(TZ) - timedelta(days=2)
    r = sb.registrer(sb.a, sb.bord, t=t0)["registrering"]
    with pytest.raises(Feil):
        sb.angre(r["id"])
    sb.angre(r["id"], fra_skjerm=False)


def test_sensorer(sb):
    s = sb.sensorer()
    assert "sensor.stjerneboka_ola" in s and "sensor.stjerneboka_venter_godkjenning" in s


def test_lesere_og_musikk(sb):
    hendelser = []
    sb.ved_endring(lambda hva, d: hendelser.append((hva, d)))
    # ukjent kort på en leser registrerer leseren
    assert sb.skann("aa-bb-cc-dd", leser_id="dev1", leser_navn="NFC stue", leser_rom="Stue")["handling"] == "ukjent"
    assert sb.db.en_leser("dev1")["navn"] == "NFC stue"
    assert sb.db.ukjente_kort()[0]["leser_id"] == "dev1"
    # musikk uten høyttaler gir beskjed
    sb.lagre_kort("AA-BB-CC-DD", {"handling": "musikk", "media_id": "Dilla på", "media_type": "track"})
    assert sb.skann("AA-BB-CC-DD", leser_id="dev1")["handling"] == "mangler_hoyttaler"
    # med høyttaler på leseren spilles det der
    sb.lagre_leser("dev1", {"hoyttaler": "media_player.stue"})
    res = sb.skann("AA-BB-CC-DD", leser_id="dev1")
    assert res["handling"] == "musikk" and res["hoyttaler"] == "media_player.stue"
    assert hendelser[-1][0] == "musikk"
    # samme kort på en annen leser spiller i det rommet
    sb.skann("AA-BB-CC-DD", leser_id="dev2", leser_navn="NFC rom", leser_rom="Barnerom")
    sb.lagre_leser("dev2", {"hoyttaler": "media_player.barnerom"})
    assert sb.skann("AA-BB-CC-DD", leser_id="dev2")["hoyttaler"] == "media_player.barnerom"
    with pytest.raises(Feil):
        sb.lagre_kort("AA-BB-CC-DD", {"handling": "musikk", "media_id": ""})


def test_leser_uten_stjerner_og_ha(sb):
    sb.skann("11-22-33-44", leser_id="rom", leser_navn="Rom")
    sb.lagre_leser("rom", {"gir_stjerner": False})
    sb.lagre_kort("11-22-33-44", {"barn_id": sb.a, "oppgave_id": sb.bord})
    assert sb.skann("11-22-33-44", leser_id="rom")["handling"] == "ikke_her"
    assert sb.skann("11-22-33-44")["handling"] == "registrert"   # leser uten id (MQTT) gir stjerner
    sb.lagre_kort("55-66-77-88", {"handling": "ha", "entity": "automation.lys_rosa"})
    assert sb.skann("55-66-77-88", leser_id="rom")["handling"] == "ha"
    with pytest.raises(Feil):
        sb.lagre_kort("55-66-77-88", {"handling": "ha", "entity": "light.x"})


def test_maks_per_dag_med_pause(sb):
    sb.lagre_oppgave({"sperre": "intervall", "intervall_min": 30, "maks_per_dag": 2}, sb.do)
    sb.registrer(sb.a, sb.do, t=kl(4, 8))
    with pytest.raises(Sperret):                       # pausen
        sb.registrer(sb.a, sb.do, t=kl(4, 8, 10))
    sb.registrer(sb.a, sb.do, t=kl(4, 9))
    with pytest.raises(Sperret, match="2 ganger i dag"):  # dagsgrensen, selv etter pausen
        sb.registrer(sb.a, sb.do, t=kl(4, 12))
    st = sb.oppgavestatus(sb.a, sb.db.en_oppgave(sb.do), kl(4, 12))
    assert st["ferdig"] and st["dagsgrense"] and st["brukt_i_dag"] == 2
    sb.registrer(sb.a, sb.do, t=kl(5, 8))              # ny dag


def test_maks_per_dag_fri(sb):
    o = sb.lagre_oppgave({"navn": "Hjelpe til", "type": "familie", "sperre": "fri", "maks_per_dag": 3,
                          "barn": [sb.a]})["id"]
    for m in range(3):
        sb.registrer(sb.a, o, t=kl(6, 10, m))
    with pytest.raises(Sperret):
        sb.registrer(sb.a, o, t=kl(6, 10, 5))


def test_plasterboka_legemiddel_sendes_bare_nar_godkjent(sb):
    a = sb.db.barn()[0]["id"]
    o = sb.lagre_oppgave({"navn": "Neseolje", "godkjenning": 1, "sperre": "fri", "barn": [a],
                          "plasterboka": {"hva": "legemiddel", "legemiddel": "Neseolje"}})
    r = sb.registrer(a, o["id"])["registrering"]
    assert sb.plasterboka_hendelse(r) is None          # venter på voksen
    r = sb.godkjenn(r["id"])
    ev = sb.plasterboka_hendelse(r)
    assert ev == {"barn": "Ola", "ref": f"stjerneboka:{r['id']}", "av": "Stjerneboka", "legemiddel": "Neseolje"}


def test_plasterboka_temperatur_og_validering(sb):
    a = sb.db.barn()[0]["id"]
    o = sb.lagre_oppgave({"navn": "Måle temperatur", "sperre": "fri", "barn": [a], "plasterboka": {"hva": "temperatur"}})
    assert any(k["spor_temperatur"] for k in sb.barnevisning()["barn"][0]["rutiner"])
    r = sb.registrer(a, o["id"], temperatur="38,4")["registrering"]
    assert sb.plasterboka_hendelse(r)["temperatur"] == 38.4
    r2 = sb.registrer(a, o["id"])["registrering"]
    assert "notat" in sb.plasterboka_hendelse(r2)
    with pytest.raises(Feil):
        sb.registrer(a, o["id"], temperatur=50)
    with pytest.raises(Feil):
        sb.lagre_oppgave({"navn": "X", "plasterboka": {"hva": "legemiddel", "legemiddel": ""}})
    assert sb.plasterboka_hendelse(sb.registrer(a, sb.tann)["registrering"]) is None


def test_fullforte_okt_bare_nar_siste_rutine_er_gjort(sb):
    t = kl(0, 19)
    # Ola har tannpuss (kveld) og «gå på do» (hele dagen); Kari har bare tannpuss
    r1 = sb.registrer(sb.a, sb.tann, t=t)["registrering"]
    assert sb.fullforte_okt(r1, t) is None
    r2 = sb.registrer(sb.a, sb.do, t=t)["registrering"]
    assert sb.fullforte_okt(r2, t)
    r3 = sb.registrer(sb.b, sb.tann, t=t)["registrering"]
    assert sb.fullforte_okt(r3, t) and sb.fullforte_okt(r3, t) != sb.fullforte_okt(r2, t)


def test_stemmen_sier_ikke_antall_stjerner(sb):
    m = sb.registrer(sb.a, sb.tann)["melding"]
    assert "stjerne" not in m and "nummer" not in m


def test_engangsoppgave_vises_alene_og_forsvinner_nar_gjort(sb):
    t = kl(1, 10)
    o = sb.lag_engang({"navn": "Bær inn veden", "barn": [sb.a, sb.b], "poeng": 2, "varighet": "i_dag"}, t)
    v = {b["id"]: b for b in sb.barnevisning(t)["barn"]}
    assert [e["navn"] for e in v[sb.a]["engang"]] == ["Bær inn veden"]
    assert all(h["id"] != o["id"] for h in v[sb.a]["hjelpe"])
    sb.registrer(sb.a, o["id"], t=t)
    with pytest.raises(Sperret):
        sb.registrer(sb.a, o["id"], t=kl(1, 11))
    v = {b["id"]: b for b in sb.barnevisning(kl(1, 10, 1))["barn"]}
    assert v[sb.a]["engang"] == [] and len(v[sb.b]["engang"]) == 1
    # Utløper ved midnatt
    assert sb.barnevisning(kl(2, 8))["barn"][1]["engang"] == []
    assert not sb.db.en_oppgave(o["id"])["aktiv"]


def test_engangsoppgave_krever_barn(sb):
    with pytest.raises(Feil):
        sb.lag_engang({"navn": "X", "barn": []})


def test_historikk_grupperes_per_dag_og_okt(sb):
    sb.registrer(sb.a, sb.tann, t=kl(1, 7))
    sb.registrer(sb.a, sb.tann, t=kl(1, 19))
    sb.registrer(sb.b, sb.tann, t=kl(2, 7))
    h = sb.historikk(t=kl(2, 12))
    assert [d["dager_siden"] for d in h["dager"]] == [0, 1]
    assert [o["okt"] for o in h["dager"][1]["okter"]] == ["morgen", "kveld"]
    assert h["dager"][1]["barn"][0]["stjerner"] == 2
    assert len(sb.historikk(barn_id=sb.b, t=kl(2, 12))["dager"]) == 1


def test_sok_finner_ord_som_begynner_med_soket(sb):
    sb.registrer(sb.a, sb.do, t=kl(1, 7))
    sb.registrer(sb.a, sb.do, t=kl(2, 8))
    sb.registrer(sb.a, sb.tann, t=kl(1, 7))
    sb.registrer(sb.b, sb.tann, t=kl(1, 7))
    s = sb.sok("do", t=kl(2, 12))
    assert s["antall"] == 2 and [x["dager_siden"] for x in s["treff"]] == [0, 1]
    assert sb.sok("tann", barn_id=sb.b, t=kl(1, 12))["antall"] == 1
    assert sb.sok("tann", t=kl(1, 12))["antall"] == 2
    assert sb.sok("  ")["antall"] == 0


def test_hopp_over_gir_ingen_stjerne_men_teller_som_gjort(sb):
    t = kl(0, 19)
    r = sb.hopp_over(sb.a, sb.tann, t)
    assert r["status"] == "hoppet"
    assert sb.stjerner_i_dag(sb.a, t) == 0
    v = {b["id"]: b for b in sb.barnevisning(t)["barn"]}
    assert "Tannpuss" not in v[sb.a]["mangler"]
    assert [g["status"] for g in v[sb.a]["gjort"]] == ["hoppet"]
    with pytest.raises(Feil):
        sb.hopp_over(sb.a, sb.tann, t)
    r2 = sb.registrer(sb.a, sb.do, t=t)["registrering"]
    assert sb.fullforte_okt(r2, t)   # siste rutine gjort → alt ferdig, selv om tannpuss ble hoppet over
