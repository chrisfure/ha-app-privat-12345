"""Valgfri AI-hjelp til kategorier, gjennom en AI-oppgave (ai_task) i Home Assistant.

Pengeboka kaller selv tjenesten ai_task.generate_data i Home Assistant. Hvilken modell som svarer,
bestemmer dere der – er AI-oppgaven en lokal modell (f.eks. Ollama), forlater ingenting huset.

Slik virker det:
  * Transaksjonene samles per mottaker («Kiwi», «Vipps: Ola Nordmann» …), så AI-en vurderer hver
    mottaker én gang, ikke hver transaksjon.
  * Bare det som ikke er satt for hånd eller av en egen regel, sendes. Overføringer sendes ikke.
  * AI-en svarer med kategori og hvor sikker den er. Er den sikker nok, brukes svaret med en gang
    (kan slås av) og havner i loggen; er den usikker, spør den dere.
  * Den kan ønske seg nye underkategorier. De lages først når flere mottakere trenger dem, og bare
    innenfor grensene i logikk.py. Hovedkategorier lager den aldri.
  * Det dere retter, er låst: AI-en rører det ikke igjen, og får se det som eksempel neste gang.
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

log = logging.getLogger("pengeboka.ai")

HA_URL = os.environ.get("PENGEBOKA_HA_URL", "http://supervisor/core/api")
PORSJON = 20          # mottakere per spørsmål til AI-en
TIDSAVBRUDD = 900     # sekunder per spørsmål – lokale modeller kan være trege
SIKKERHET = ("høy", "middels", "lav")


class AIfeil(Exception):
    pass


def _token() -> str:
    # Under s6-overlay får ikke selve programmet miljøvariablene til containeren – nøkkelen ligger i en fil
    t = os.environ.get("SUPERVISOR_TOKEN") or os.environ.get("HASSIO_TOKEN")
    if t:
        return t
    for sti in ("/run/s6/container_environment/SUPERVISOR_TOKEN", "/var/run/s6/container_environment/SUPERVISOR_TOKEN"):
        try:
            with open(sti, encoding="utf-8") as f:
                t = f.read().strip()
            if t:
                return t
        except OSError:
            continue
    return ""


def _ha(metode: str, sti: str, data=None, tidsavbrudd: int = 20):
    if not _token():
        raise AIfeil("Pengeboka får ikke kontakt med Home Assistant (mangler tilgang). Oppdater appen og start den på nytt.")
    req = urllib.request.Request(HA_URL + sti, method=metode,
                                 data=json.dumps(data).encode() if data is not None else None,
                                 headers={"Authorization": f"Bearer {_token()}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=tidsavbrudd) as r:
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        tekst = e.read().decode("utf-8", "replace")[:300]
        raise AIfeil(f"Home Assistant svarte {e.code}: {tekst}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AIfeil(f"Fikk ikke svar fra Home Assistant: {e}") from None


def oppgaver() -> list[dict]:
    """AI-oppgavene som finnes i Home Assistant (ai_task.*)."""
    stater = _ha("GET", "/states") or []
    return sorted(({"entity_id": s["entity_id"], "navn": (s.get("attributes") or {}).get("friendly_name") or s["entity_id"]}
                   for s in stater if str(s.get("entity_id", "")).startswith("ai_task.")), key=lambda x: x["navn"].lower())


def spor(entity_id: str, instruksjon: str) -> str:
    svar = _ha("POST", "/services/ai_task/generate_data?return_response",
               {"entity_id": entity_id, "task_name": "Pengeboka: kategorier", "instructions": instruksjon},
               tidsavbrudd=TIDSAVBRUDD)
    data = (svar or {}).get("service_response", svar) if isinstance(svar, dict) else None
    data = (data or {}).get("data") if isinstance(data, dict) else data
    if isinstance(data, (list, dict)):
        return json.dumps(data, ensure_ascii=False)
    if not isinstance(data, str) or not data.strip():
        raise AIfeil("AI-oppgaven svarte ikke med tekst")
    return data


def tolk(tekst: str) -> list[dict]:
    """Finner JSON-lista i svaret, også når modellen pakker den inn i ```json … ``` eller tekst."""
    t = re.sub(r"```(?:json)?", "", tekst or "")
    start, slutt = t.find("["), t.rfind("]")
    if start < 0 or slutt <= start:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                d = json.loads(m.group(0))
                for v in d.values() if isinstance(d, dict) else []:
                    if isinstance(v, list):
                        return [x for x in v if isinstance(x, dict)]
            except ValueError:
                pass
        raise AIfeil("Forstod ikke svaret fra AI-en")
    try:
        d = json.loads(t[start:slutt + 1])
    except ValueError:
        # Siste forsøk: fjern komma foran ] og }
        try:
            d = json.loads(re.sub(r",\s*([\]}])", r"\1", t[start:slutt + 1]))
        except ValueError:
            raise AIfeil("Forstod ikke svaret fra AI-en") from None
    return [x for x in d if isinstance(x, dict)]


def instruksjon(kategorier: list[dict], grupper: list[dict], laerdom: list[dict] = (), onsker: list[str] = (), lag: bool = True) -> str:
    kat = "\n".join(f"{'   - ' if k['forelder_id'] else ''}{k['id']}: {k['navn']}{'' if k['forelder_id'] else ' (' + k['gruppe'] + ')'}"
                    for k in kategorier)
    linjer = []
    for i, g in enumerate(grupper, 1):
        retning = "penger inn" if g["typisk_ore"] > 0 else "penger ut"
        linjer.append(f"{i}. {g['motpart']} | eksempel: {g['eksempel'][:90]} | {g['antall']} stk, typisk "
                      f"{abs(g['typisk_ore']) / 100:.0f} kr {retning} | nå: {g['naa'] or 'ingen kategori'}")
    t = ("Du hjelper en norsk familie å sortere banktransaksjoner i kategorier i husholdningsbudsjettet.\n"
         "Hver linje under er én mottaker eller avsender, med et eksempel på bankteksten.\n\n"
         f"Kategorier (id: navn). Underkategorier er rykket inn under hovedkategorien:\n{kat}\n\n")
    if laerdom:
        t += ("Familien har selv bestemt dette. Følg samme tankegang for lignende mottakere:\n"
              + "\n".join(f"- {x['motpart']} → {x['kategori_id']}: {x['kategori']}" for x in laerdom) + "\n\n")
    t += ("Mottakere:\n" + "\n".join(linjer) + "\n\n"
          "Velg den kategorien som passer best for hver linje. Regler:\n"
          "- Velg en underkategori når en passer. Passer ingen, bruk id-en til hovedkategorien.\n"
          "- Penger ut skal ha en utgift eller sparing, penger inn en inntekt.\n"
          "- Kjente butikker og tjenester: velg ut fra hva de selger.\n"
          "- Matbutikker skal alltid være Dagligvarer.\n"
          "- Vipps eller overføring til en privatperson er ofte uklart: bruk lav sikkerhet, eller null hvis du ikke vet.\n"
          "- Gjett ikke. Bruk null som kategori når du er usikker.\n"
          "- sikkerhet er \"høy\" bare når du er helt sikker, ellers \"middels\" eller \"lav\".\n")
    if lag:
        t += ("- Mangler det en underkategori som flere mottakere ville hatt nytte av, kan du foreslå et kort norsk navn i \"ny\". "
              "\"kategori\" skal da være id-en til hovedkategorien den hører under. Gjør det sjelden, aldri for bare én butikk, "
              "og aldri når en som finnes, er god nok.\n")
        if onsker:
            t += f"  Allerede foreslått (bruk nøyaktig samme navn når det passer): {', '.join(onsker)}\n"
    return t + ("\nSvar bare med en JSON-liste, én rad per linje, uten annen tekst:\n"
                '[{"nr": 1, "kategori": 12, "ny": null, "sikkerhet": "høy", "grunn": "kort grunn"}]')


# ---------------------------------------------------------------- jobben som går gjennom alt
class Jobb:
    def __init__(self):
        self.lås = threading.Lock()
        self.status: dict = {"kjorer": False}
        self._stopp = threading.Event()

    def info(self) -> dict:
        with self.lås:
            return dict(self.status)

    def stopp(self) -> None:
        self._stopp.set()

    def start(self, pb, alle: bool = False, av: str | None = None, stille: bool = False) -> dict:
        with self.lås:
            if self.status.get("kjorer"):
                raise AIfeil("AI-en jobber allerede")
            entity = pb.db.innstilling("ai_oppgave")
            if not entity:
                raise AIfeil("Velg en AI-oppgave først")
            grupper = pb.ai_grupper(alle=alle)
            self._stopp.clear()
            self.status = {"kjorer": True, "totalt": len(grupper), "gjort": 0, "nye": 0, "brukt": 0, "feil": None, "hoppet": 0, "kategorier": [],
                           "startet": datetime.now().astimezone().isoformat(timespec="seconds"), "av": av, "stille": stille}
        threading.Thread(target=self._kjor, args=(pb, entity, grupper), daemon=True, name="ai-kategorier").start()
        return self.info()

    def _kjor(self, pb, entity: str, grupper: list[dict]) -> None:
        kategorier = [k for k in pb.kategorier(alle=False) if k["gruppe"] in ("utgift", "inntekt", "sparing")]
        lag = bool(pb.db.innstilling("ai_auto", True) and pb.db.innstilling("ai_lag", True))
        feil_pa_rad = 0
        try:
            for i in range(0, len(grupper), PORSJON):
                if self._stopp.is_set():
                    break
                del_ = grupper[i:i + PORSJON]
                try:
                    svar = tolk(spor(entity, instruksjon(kategorier, del_, pb.ai_laerdom(), pb.ai_onsker(), lag)))
                    feil_pa_rad = 0
                except AIfeil as e:
                    feil_pa_rad += 1
                    log.warning("AI-porsjon feilet: %s", e)
                    if feil_pa_rad >= 3:
                        raise
                    with self.lås:          # ikke lagret – disse spørres det om igjen neste gang
                        self.status["gjort"] += len(del_)
                        self.status["hoppet"] += len(del_)
                    continue
                r = pb.lagre_ai_svar(del_, svar)
                with self.lås:
                    self.status["gjort"] += len(del_)
                    self.status["nye"] += r["forslag"]
                    self.status["brukt"] += r["brukt"]
            nye = pb.lag_ai_kategorier()
            with self.lås:
                self.status["kategorier"] = nye
        except Exception as e:  # noqa: BLE001 – vises i appen
            log.exception("AI-gjennomgangen stoppet")
            with self.lås:
                self.status["feil"] = str(e)
        finally:
            with self.lås:
                self.status["kjorer"] = False
                self.status["ferdig"] = datetime.now().astimezone().isoformat(timespec="seconds")
                self.status["avbrutt"] = self._stopp.is_set()
            pb.db.sett_innstilling("ai_sist", self.info())


JOBB = Jobb()


def start_nattlig(pb) -> None:
    """Én gang i døgnet (etter bankhentingen om natta): spør bare om mottakere AI-en ikke har sett."""
    def loop():
        while True:
            time.sleep(600)
            try:
                na = datetime.now()
                if na.hour < 6 or not pb.db.innstilling("ai_oppgave") or not pb.db.innstilling("ai_nye", True):
                    continue
                if pb.db.innstilling("ai_nattlig_dato") == na.date().isoformat():
                    continue
                pb.db.sett_innstilling("ai_nattlig_dato", na.date().isoformat())
                if pb.ai_grupper(alle=False) and not JOBB.info().get("kjorer"):
                    JOBB.start(pb, stille=True)
            except Exception:  # noqa: BLE001
                log.exception("Nattlig AI-kjøring feilet")
    threading.Thread(target=loop, daemon=True, name="ai-nattlig").start()
