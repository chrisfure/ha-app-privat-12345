"""Tester for veggskjermen: oppsett, registrering og angre."""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import innstillinger  # noqa: E402
import skjerm  # noqa: E402
from db import Database, naa, til_iso  # noqa: E402
from logikk import Babyuret, Feil  # noqa: E402


@pytest.fixture
def bu(tmp_path):
    cfg = innstillinger.Innstillinger(data_dir=tmp_path)
    return Babyuret(Database(tmp_path / "t.db"), cfg, tz="Europe/Oslo")


def test_standardoppsett_har_alle_knapper(bu):
    ids = [k["id"] for k in bu.cfg.skjerm["knapper"]]
    assert ids == list(skjerm.KNAPPER)
    st = skjerm.status(bu)
    assert [k["id"] for k in st["knapper"]] == ids  # mating = begge


def test_mating_styrer_knappene(bu):
    bu.lagre_innstillinger({"mating": "amming"})
    ids = [k["id"] for k in skjerm.status(bu)["knapper"]]
    assert "flaske" not in ids and "amming_v" in ids
    bu.lagre_innstillinger({"mating": "flaske"})
    ids = [k["id"] for k in skjerm.status(bu)["knapper"]]
    assert "flaske" in ids and "amming_v" not in ids


def test_rekkefolge_storrelse_tekst_og_skjult_lagres(bu):
    bu.lagre_innstillinger({"skjerm": {"knapper": [
        {"id": "tiss", "storrelse": "stor", "tekst": "Våt bleie"},
        {"id": "sovn", "synlig": False},
        {"id": "ukjent"},
        {"id": "tiss"},  # duplikat ignoreres
    ], "flaske_valg": [120, 60, 60], "tema": "mork"}})
    sk = bu.cfg.skjerm
    assert [k["id"] for k in sk["knapper"]][:2] == ["tiss", "sovn"]
    assert len(sk["knapper"]) == len(skjerm.KNAPPER)  # manglende lagt til bakerst
    assert sk["flaske_valg"] == [60, 120] and sk["tema"] == "mork"
    synlige = skjerm.status(bu)["knapper"]
    assert synlige[0] == {"id": "tiss", "storrelse": "stor", "tekst": "Våt bleie", "handling": "tiss"}
    assert "sovn" not in [k["id"] for k in synlige]
    # Overlever omstart (lest fra databasen)
    bu2 = Babyuret(bu.db, innstillinger.Innstillinger(data_dir=bu.cfg.data_dir), tz="Europe/Oslo")
    assert bu2.cfg.skjerm["knapper"][0]["tekst"] == "Våt bleie"


def test_ugyldig_oppsett_avvises(bu):
    with pytest.raises(Feil):
        bu.lagre_innstillinger({"skjerm": {"flaske_valg": [5]}})
    with pytest.raises(Feil):
        bu.lagre_innstillinger({"skjerm": {"tema": "rosa"}})
    with pytest.raises(Feil):
        bu.lagre_innstillinger({"skjerm": {"knapper": [{"id": "tiss", "tekst": "x" * 30}]}})


def test_ukjent_handling_avvises(bu):
    with pytest.raises(Feil):
        skjerm.registrer(bu, "slett_alt", {})


def test_bleie_kan_angres(bu):
    res = skjerm.registrer(bu, "tiss", {})
    assert res["angre"]["type"] == "slett"
    assert bu.db.hent(res["angre"]["id"])["av"] == skjerm.AV
    skjerm.angre(bu, res["angre"])
    assert bu.db.hent(res["angre"]["id"]) is None


def test_sovn_veksle_og_angre_vaaknet(bu):
    start = skjerm.registrer(bu, "sovn_veksle", {})
    assert start["angre"]["type"] == "slett"
    assert skjerm.status(bu)["tilstand"] == "sover"
    slutt = skjerm.registrer(bu, "sovn_veksle", {})
    assert slutt["angre"] == {"type": "gjenapne", "id": start["angre"]["id"]}
    assert skjerm.status(bu)["tilstand"] == "vaaken"
    skjerm.angre(bu, slutt["angre"])
    assert skjerm.status(bu)["tilstand"] == "sover"


def test_angre_vaaknet_virker_selv_om_sovnen_ble_startet_paa_mobilen(bu):
    h, _ = bu._sovn_start(naa() - timedelta(hours=1), {}, "Mobilen")
    res = skjerm.registrer(bu, "sovn_veksle", {})
    assert res["angre"]["type"] == "gjenapne"
    skjerm.angre(bu, res["angre"])
    assert bu.db.pagaende("sovn")["id"] == h["id"]


def test_sidebytte_angres_tilbake_til_forrige_side(bu):
    v = skjerm.registrer(bu, "amming_start", {"side": "V"})
    h = skjerm.registrer(bu, "amming_start", {"side": "H"})
    assert h["angre"]["gjenapne"] == v["angre"]["id"]
    skjerm.angre(bu, h["angre"])
    pag = bu._amming_pagaende()
    assert pag["id"] == v["angre"]["id"] and pag["detaljer"]["side"] == "V"


def test_sover_allerede_gir_ingen_angre(bu):
    skjerm.registrer(bu, "sovn_start", {})
    assert skjerm.registrer(bu, "sovn_start", {})["angre"] is None


def test_kan_ikke_angre_andres_eller_gamle_registreringer(bu):
    h = bu.db.opprett("bleie", naa(), naa(), {"tiss": True}, "Mobilen")
    with pytest.raises(Feil):
        skjerm.angre(bu, {"type": "slett", "id": h["id"]})
    res = skjerm.registrer(bu, "baesj", {})
    gammel = til_iso(naa() - timedelta(minutes=skjerm.ANGRE_MIN + 1))
    bu.db.con.execute("UPDATE hendelser SET endret = ? WHERE id = ?", (gammel, res["angre"]["id"]))
    with pytest.raises(Feil):
        skjerm.angre(bu, res["angre"])


def test_flaske_med_mengde(bu):
    res = skjerm.registrer(bu, "flaske", {"ml": 120})
    assert bu.db.hent(res["angre"]["id"])["detaljer"] == {"type": "flaske", "ml": 120}
    assert skjerm.status(bu)["i_dag"]["ml"] == 120
