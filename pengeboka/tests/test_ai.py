"""AI-hjelp til kategorier – uten ekte AI: Home Assistant og modellen byttes ut med en falsk server."""
from __future__ import annotations

import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ai  # noqa: E402
from test_pengeboka import _b, konto, pb  # noqa: E402,F401


def _id(pb, navn):
    return pb.db.verdi("SELECT id FROM kategorier WHERE navn = ?", (navn,))


def _fyll(pb):
    k = konto(pb, "Brukskonto", "bruk")
    pb.importer_bank(k, [
        _b("2026-12-01", -12900, "Visa, Bakeriet Lille Torg", "1"),
        _b("2026-12-05", -14900, "Visa, Bakeriet Lille Torg", "2"),
        _b("2026-12-03", -49900, "Visa, Sportsbutikken Storgata", "3"),
        _b("2026-12-04", -30000, "Overføring, Kari Nordmann, Tpp: Vipps Mobilepay As", "4"),
        _b("2026-12-06", -8000, "Visa, Kiwi 100 Sentrum", "5"),
    ], "DNB", None)
    return k


def test_tolk_taaler_pakket_svar():
    assert ai.tolk('Her er svaret:\n```json\n[{"nr": 1, "kategori": 3, "sikkerhet": "høy"},]\n```') == [
        {"nr": 1, "kategori": 3, "sikkerhet": "høy"}]
    assert ai.tolk('{"svar": [{"nr": 2, "kategori": null}]}') == [{"nr": 2, "kategori": None}]
    with pytest.raises(ai.AIfeil):
        ai.tolk("beklager, jeg vet ikke")


def test_grupper_og_svar(pb):
    _fyll(pb)
    g = pb.ai_grupper()
    nr = {x["motpart"].split()[0]: i + 1 for i, x in enumerate(g)}
    nk = {x["motpart"].split()[0]: x["nokkel"] for x in g}
    mat, kafe, fritid = _id(pb, "Gaver"), _id(pb, "Kafé og kiosk"), _id(pb, "Sport og utstyr")
    assert next(x for x in g if x["nokkel"] == nk["Bakeriet"])["antall"] == 2
    r = pb.lagre_ai_svar(g, [
        {"nr": nr["Bakeriet"], "kategori": mat, "sikkerhet": "middels"},    # bytte av kjent hovedkategori krever høy → forslag
        {"nr": nr["Sportsbutikken"], "kategori": fritid, "sikkerhet": "høy"},  # uten kategori, sikker → brukes
        {"nr": nr["Kiwi"], "kategori": _id(pb, "Dagligvarer"), "sikkerhet": "høy"},  # enig → godtatt uten å spørre
        {"nr": nr["Overføring"], "kategori": None, "sikkerhet": "lav"}])
    assert r == {"forslag": 1, "brukt": 1}
    assert pb.db.verdi("SELECT kilde FROM transaksjoner WHERE tekst LIKE '%Sports%'") == "ai"
    assert pb.db.verdi("SELECT kategori_id FROM transaksjoner WHERE tekst LIKE '%Bakeriet%'") == kafe
    assert [f["nokkel"] for f in pb.ai_forslag()] == [nk["Bakeriet"]]
    assert pb.ai_grupper() == []                                       # alle er besvart
    assert len(pb.ai_grupper(alle=True)) == 4
    # Godta forslaget – det gjelder alle kjøp hos mottakeren, også nye
    assert pb.svar_ai([nk["Bakeriet"]], True, None, "Kari") == 1
    assert {t["kategori_id"] for t in pb.db.rader("SELECT kategori_id FROM transaksjoner WHERE tekst LIKE '%Bakeriet%'")} == {mat}
    k = pb.db.verdi("SELECT id FROM kontoer")
    pb.importer_bank(k, [_b("2026-12-20", -9900, "Visa, Bakeriet Lille Torg", "9")], "DNB", None)
    assert pb.db.verdi("SELECT kategori_id FROM transaksjoner WHERE bank_ref = '9'") == mat
    # Valg gjort for hånd vinner alltid
    tid = pb.db.verdi("SELECT id FROM transaksjoner WHERE bank_ref = '9'")
    pb.endre_transaksjon(tid, {"kategori_id": fritid}, "Ola")
    pb.kategoriser_alle()
    rad = pb.db.rad("SELECT kategori_id, kilde FROM transaksjoner WHERE id = ?", (tid,))
    assert (rad["kategori_id"], rad["kilde"]) == (fritid, "manuell")
    # Angre alt: tilbake til innebygde kategorier
    assert pb.angre_ai() == 2   # Sportsbutikken og Kiwi. Bakeriet har Kari bestemt, og det beholdes
    assert pb.db.verdi("SELECT kategori_id FROM transaksjoner WHERE bank_ref = '1'") == mat
    assert [r["nokkel"] for r in pb.db.rader("SELECT nokkel FROM ai_forslag")] == [nk["Bakeriet"]]


def test_feil_retning_og_ukjent_kategori_avvises(pb):
    _fyll(pb)
    g = pb.ai_grupper()
    lonn = pb.db.verdi("SELECT id FROM kategorier WHERE gruppe = 'inntekt' LIMIT 1")
    r = pb.lagre_ai_svar(g, [{"nr": 1, "kategori": lonn, "sikkerhet": "høy"}, {"nr": 2, "kategori": 99999, "sikkerhet": "høy"}])
    assert r == {"forslag": 0, "brukt": 0}
    assert pb.db.verdi("SELECT COUNT(*) FROM ai_forslag WHERE status = 'ukjent'") == len(g)


class _FalskHA(BaseHTTPRequestHandler):
    svar = "[]"
    sett: list = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        self._send([{"entity_id": "ai_task.lokal", "attributes": {"friendly_name": "Lokal"}}, {"entity_id": "light.x"}])

    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).sett.append((self.path, self.headers["Authorization"], d))
        self._send({"changed_states": [], "service_response": {"conversation_id": "x", "data": type(self).svar}})

    def _send(self, d):
        b = json.dumps(d).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def test_hele_jobben_via_home_assistant(pb, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _FalskHA)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(ai, "HA_URL", f"http://127.0.0.1:{srv.server_port}")
    monkeypatch.setenv("SUPERVISOR_TOKEN", "hemmelig")
    _fyll(pb)
    assert ai.oppgaver() == [{"entity_id": "ai_task.lokal", "navn": "Lokal"}]
    g = pb.ai_grupper()
    mat = _id(pb, "Diverse")
    _FalskHA.svar = "```json\n" + json.dumps([{"nr": i + 1, "kategori": mat, "sikkerhet": "høy", "grunn": "test"}
                                             for i in range(len(g))]) + "\n```"
    with pytest.raises(ai.AIfeil):
        ai.JOBB.start(pb)                                    # ingen oppgave valgt ennå
    pb.db.sett_innstilling("ai_oppgave", "ai_task.lokal")
    ai.JOBB.start(pb)
    for _ in range(100):
        if not ai.JOBB.info()["kjorer"]:
            break
        time.sleep(0.05)
    info = ai.JOBB.info()
    assert info["feil"] is None and info["gjort"] == len(g)
    sti, auth, body = _FalskHA.sett[-1]
    assert sti == "/services/ai_task/generate_data?return_response" and auth == "Bearer hemmelig"
    assert body["entity_id"] == "ai_task.lokal" and "JSON" in body["instructions"]
    assert pb.ai_tall()["transaksjoner"] >= 3
    srv.shutdown()
