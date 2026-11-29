"""Veggskjermen: store knapper for å registrere rett fra skjermen.

Skjermen kjører på en egen port på hjemmenettet (som barnesiden i Stjerneboka).
Den kan bare vise status, registrere med de faste handlingene og angre det
den selv nettopp registrerte. Alt annet gjøres i appen i sidemenyen.

Oppsettet (hvilke knapper, rekkefølge, størrelse og tekst) lagres under
innstillingen «skjerm» og redigeres under Innstillinger → Veggskjermen.
"""
from __future__ import annotations

from datetime import timedelta

from db import fra_iso, naa

AV = "Veggskjermen"
ANGRE_MIN = 5

# id: (standardtekst, handling, størrelse, kreves mating)
KNAPPER: dict[str, dict] = {
    "sovn":     {"tekst": "Sover",       "handling": "sovn_veksle",  "storrelse": "stor"},
    "amming_v": {"tekst": "Venstre",     "handling": "amming_start", "storrelse": "vanlig", "mating": "amming", "side": "V"},
    "amming_h": {"tekst": "Høyre",       "handling": "amming_start", "storrelse": "vanlig", "mating": "amming", "side": "H"},
    "flaske":   {"tekst": "Flaske",      "handling": "flaske",       "storrelse": "stor",   "mating": "flaske"},
    "tiss":     {"tekst": "Tiss",        "handling": "tiss",         "storrelse": "liten"},
    "baesj":    {"tekst": "Bæsj",        "handling": "baesj",        "storrelse": "liten"},
    "begge":    {"tekst": "Tiss + bæsj", "handling": "begge",        "storrelse": "liten"},
}
STORRELSER = ("stor", "vanlig", "liten")
TEMAER = ("auto", "lys", "mork")

# Handlinger skjermen får lov til å sende (i tillegg til knappene over)
TILLATT = {"sovn_veksle", "sovn_start", "sovn_slutt", "amming_start", "amming_bytt", "amming_slutt",
           "flaske", "tiss", "baesj", "begge"}

STANDARD = {
    "knapper": [{"id": k, "synlig": True, "storrelse": v["storrelse"], "tekst": ""} for k, v in KNAPPER.items()],
    "flaske_valg": [60, 90, 120, 150],
    "vis_prognose": True,
    "vis_i_dag": True,
    "tema": "auto",
}


class UgyldigSkjermoppsett(ValueError):
    pass


def standard() -> dict:
    return {**STANDARD, "knapper": [dict(k) for k in STANDARD["knapper"]],
            "flaske_valg": list(STANDARD["flaske_valg"])}


def rens_oppsett(d: dict | None, gammelt: dict | None = None) -> dict:
    """Valider oppsettet. Ukjente knapper fjernes, manglende legges til bakerst."""
    gammelt = gammelt or standard()
    d = d if isinstance(d, dict) else {}
    ut = {**standard(), **{k: v for k, v in gammelt.items() if k in STANDARD}}

    if "knapper" in d:
        if not isinstance(d["knapper"], list):
            raise UgyldigSkjermoppsett("Ugyldig knappeliste")
        knapper, sett = [], set()
        for k in d["knapper"]:
            if not isinstance(k, dict) or k.get("id") not in KNAPPER or k["id"] in sett:
                continue
            storrelse = k.get("storrelse") if k.get("storrelse") in STORRELSER else KNAPPER[k["id"]]["storrelse"]
            tekst = str(k.get("tekst") or "").strip()
            if len(tekst) > 24:
                raise UgyldigSkjermoppsett("Knappeteksten kan være maks 24 tegn")
            knapper.append({"id": k["id"], "synlig": bool(k.get("synlig", True)), "storrelse": storrelse,
                            "tekst": tekst})
            sett.add(k["id"])
        for kid, v in KNAPPER.items():
            if kid not in sett:
                knapper.append({"id": kid, "synlig": True, "storrelse": v["storrelse"], "tekst": ""})
        ut["knapper"] = knapper

    if "flaske_valg" in d:
        try:
            valg = sorted({int(x) for x in (d["flaske_valg"] or [])})
        except (TypeError, ValueError):
            raise UgyldigSkjermoppsett("Ugyldig flaskemengde")
        if any(not 10 <= x <= 400 for x in valg):
            raise UgyldigSkjermoppsett("Flaskemengdene må være mellom 10 og 400 ml")
        if len(valg) > 6:
            raise UgyldigSkjermoppsett("Maks seks hurtigvalg for flaske")
        ut["flaske_valg"] = valg

    for felt in ("vis_prognose", "vis_i_dag"):
        if felt in d:
            ut[felt] = bool(d[felt])
    if "tema" in d:
        if d["tema"] not in TEMAER:
            raise UgyldigSkjermoppsett("Ugyldig tema")
        ut["tema"] = d["tema"]
    return ut


def synlige_knapper(oppsett: dict, mating: str) -> list[dict]:
    """Knappene som skal vises, i rekkefølge – amming/flaske etter valgt mating."""
    ut = []
    for k in oppsett["knapper"]:
        mal = KNAPPER[k["id"]]
        if not k["synlig"]:
            continue
        if mal.get("mating") and mating not in (mal["mating"], "begge"):
            continue
        ut.append({"id": k["id"], "storrelse": k["storrelse"], "tekst": k["tekst"] or mal["tekst"],
                   "handling": mal["handling"], **({"side": mal["side"]} if mal.get("side") else {})})
    return ut


def status(bu) -> dict:
    """Det skjermen trenger – lite og uten hele dagboken."""
    cfg = bu.cfg
    oppsett = cfg.skjerm
    st = bu.status()
    dag = bu.oppsummering()
    prog = bu.prognose.beregn() if oppsett["vis_prognose"] else None
    forslag = bu.lyd.forslag("venter", 1) if bu.lyd.oppsett["aktiv"] else []

    def kort(h):
        if not h:
            return None
        return {"start": h["start"], "slutt": h["slutt"], "detaljer": h["detaljer"]}

    return {
        "navn": cfg.baby_navn,
        "alder": (bu.alder() or {}).get("tekst"),
        "natt": bu.prognose._er_natt(naa()),
        "tema": oppsett["tema"],
        "mating": cfg.mating,
        "standard_ml": cfg.standard_flaske_ml,
        "flaske_valg": oppsett["flaske_valg"] or [cfg.standard_flaske_ml],
        "vis_i_dag": oppsett["vis_i_dag"],
        "knapper": synlige_knapper(oppsett, cfg.mating),
        "tilstand": st["tilstand"],
        "siden": st["siden"],
        "amming": kort(st["amming"]),
        "neste_side": st["neste_side"],
        "siste": {k: kort(v) for k, v in st["siste"].items()},
        "i_dag": {k: dag[k] for k in ("sovn_sek", "lurer", "maltider", "ml", "tiss", "baesj", "bleier")},
        "prognose": {k: prog.get(k) for k in ("type", "klar", "fra", "til", "forbi", "sikkerhet")} if prog else None,
        "forslag": {"id": forslag[0]["id"], "tid": forslag[0]["tid"]} if forslag else None,
        "naa": st["naa"],
    }


def registrer(bu, handling: str, data: dict) -> dict:
    """Registrer fra skjermen. Returnerer melding og hva som kan angres."""
    from logikk import Feil

    handling = str(handling or "").strip().lower()
    if handling not in TILLATT:
        raise Feil("Ukjent handling")
    rent = {}
    if data.get("side") in ("V", "H"):
        rent["side"] = data["side"]
    if data.get("ml") not in (None, ""):
        rent["ml"] = data["ml"]

    # Hva fantes før, så vi vet hva «angre» skal gjøre
    sovn_for = bu.db.pagaende("sovn")
    amming_for = bu._amming_pagaende()

    res = bu.handling(handling, rent, av=AV)
    h = res["hendelse"] or {}
    angre = None
    tidligere = {x["id"]: x for x in (sovn_for, amming_for) if x}
    if h.get("id") in tidligere:
        # Noe som pågikk, ble avsluttet → angre åpner det igjen. Uendret («sover allerede») → ingenting.
        if h.get("slutt"):
            angre = {"type": "gjenapne", "id": h["id"]}
    elif h.get("id"):
        # Ny registrering → angre sletter den. Ved sidebytte åpnes forrige side igjen.
        angre = {"type": "slett", "id": h["id"]}
        if amming_for and handling in ("amming_start", "amming_bytt"):
            angre["gjenapne"] = amming_for["id"]
    return {"melding": res["melding"], "angre": angre}


def angre(bu, d: dict) -> dict:
    """Angre en registrering skjermen selv gjorde for under ANGRE_MIN minutter siden."""
    from logikk import Feil

    try:
        hid = int(d.get("id"))
    except (TypeError, ValueError):
        raise Feil("Ugyldig forespørsel")
    h = bu.db.hent(hid)
    if not h:
        raise Feil("Fant ikke registreringen")
    if d.get("type") != "gjenapne" and h.get("av") != AV:
        raise Feil("Kan bare angre det som ble registrert på skjermen")
    if naa() - fra_iso(h["endret"]) > timedelta(minutes=ANGRE_MIN):
        raise Feil("For sent å angre – endre i appen")
    if d.get("type") == "gjenapne":
        if h["kategori"] not in ("sovn", "mat") or not h["slutt"]:
            raise Feil("Kan ikke angre dette")
        if bu.db.pagaende(h["kategori"]):
            raise Feil("Noe annet pågår allerede")
        detaljer = {k: v for k, v in (h["detaljer"] or {}).items() if k != "slutt_kilde"}
        bu.db.oppdater(hid, slutt=None, detaljer=detaljer)
        melding = "Angret – søvnen fortsetter" if h["kategori"] == "sovn" else "Angret – ammingen fortsetter"
    else:
        bu.db.slett(hid)
        melding = "Angret"
        if d.get("gjenapne"):
            try:
                forrige = bu.db.hent(int(d["gjenapne"]))
            except (TypeError, ValueError):
                forrige = None
            if forrige and forrige["kategori"] == "mat" and forrige["slutt"] and not bu.db.pagaende("mat"):
                bu.db.oppdater(forrige["id"], slutt=None)
    bu._endret("angre", None)
    return {"melding": melding}
