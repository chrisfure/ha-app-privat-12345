# Endringslogg

## 0.2.0

- Nye valg per legemiddel: «Uten dose» (neseskylling, neseolje, krem o.l. – registreres bare som «gjort») og «Daglig rutine» (teller ikke som sykdom og lager ingen sykdomsperiode).
- Registrering fra Home Assistant kan ha en `ref`, og kan fjernes igjen med `handling: slett`. Brukes av Stjerneboka.

## 0.1.1

- Retting: appen fant ikke tilgangsnøkkelen til Home Assistant, så sensorer, hendelser og kalenderimport virket ikke.

## 0.1.0

- Første versjon: barneprofiler, registrering av temperatur, medisin, symptomer og notat.
- Legemidler per barn med vanlig dose, minste intervall, maks døgndose og kur. Døgndose summeres per virkestoff (rullerende 24 t).
- Automatiske sykdomsepisoder med feberkurve, oppsummering per dag og utskrift.
- Import fra kalendere i Home Assistant med duplikatfjerning, sammenslåing og gjennomgang.
- Sensor per barn, skjermtekst, hendelser og valgfri varsling.
