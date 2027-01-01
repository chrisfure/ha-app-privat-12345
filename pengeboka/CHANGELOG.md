# Endringslogg

## 0.10.0

- **Hoved- og underkategorier.** Ni hovedkategorier med underkategorier. Alt som er sortert, flyttes ved første oppstart: valg gjort for hånd, egne regler, AI-svar og budsjetter. Er det uklart hvilken underkategori som passer, legges det rett på hovedkategorien. Egne kategorier blir hovedkategorier. Databasen kopieres først til `pengeboka-for-0.10.0.db`.
- Kategorier kan flyttes, få nytt navn og slås sammen. Budsjett og filter virker på begge nivåer.
- **AI-en kan jobbe selvstendig** og lage egne underkategorier innenfor faste grenser. Alt den gjør, står i en logg der dere kan flytte eller angre. Det dere retter, rører den ikke igjen.
- Får AI-en ikke til å svare på en del av mottakerne, spørres det om dem igjen neste gang.
- Rettet: kategorier med nytt navn mistet kjente butikker.
- CSV-filen har fått en egen kolonne for underkategori.

## 0.9.1

- Rettet: AI-hjelpen fikk ikke kontakt med Home Assistant («mangler tilgang»).

## 0.9.0

- **Valgfri AI-hjelp til kategorier** gjennom en AI-oppgave i Home Assistant, for eksempel en lokal modell. AI-en ser på hver mottaker én gang; sikre svar for mottakere uten kategori brukes med en gang, resten blir forslag dere godtar eller avviser. Godtatte forslag gjelder også nye kjøp. Kategorier satt for hånd og egne regler røres aldri.
- Nye mottakere kan sendes til AI-en hver natt etter bankhentingen.
- «Angre alt fra AI» tilbakestiller alt AI-en har gjort.
- Appen ber nå om tilgang til Home Assistant (brukes bare til AI-hjelpen).

## 0.8.0

- **Rettet: kjøp og inntekter fra banken ble ført dobbelt.** Banken sender av og til samme transaksjon på nytt med ny id og litt annen tekst («Visa 100022, Nok 34,00 …» blir «Visa, Nok 34,00 …»). Det gjenkjennes nå, og duplikatene som allerede er hentet, slås sammen automatisk ved oppstart. Kategori, notat og kvittering gjort for hånd beholdes.
- Kvitteringer fra Matplan kobles oftere: datoen kan være opptil fem dager unna (Oda: åtte), kjøpsdatoen i bankteksten brukes når banken fører kjøpet senere, og Oda-betalinger delt i to kobles til samme kvittering.
- Koblinger gjort for hånd i Matplan brukes foran Pengebokas egen gjetting.

## 0.7.0

- Oversikten kan vise **Måned, Kvartal, År eller siste 12 måneder**. Pilene blar en hel periode om gangen.
- Trykk på periodenavnet for å hoppe rett til en måned, et kvartal eller et år.
- Lengre perioder viser hva som ble igjen, snitt per måned, en graf med inn og ut måned for måned, og hver kategori med sum, snitt, budsjett for perioden og en liten trendgraf. Inneværende måned holdes utenfor hovedtallet til den er ferdig.
- Trykk på en kategori i en lengre periode for å se alle transaksjonene i perioden. Transaksjoner kan også filtreres på et helt år.

## 0.6.1

- Dagligvarekjøp uten kvittering sendes til Matplan, som viser dem i kvitteringslista og teller dem med i snittet (krever Matplan 0.25.0).
- Kvitteringer kobles også når beløpet avviker litt (samme kjede, innen 20 kr eller 3 %), så Oda-kjøp ikke telles dobbelt.

## 0.6.0

- Automatisk henting fra banken via Enable Banking (open banking, bare lesetilgang): oppsett under Innstillinger, tilkobling med BankID, henting hver natt og på «Hent nå».
- Kontoer kobles på kontonummer. Kjøp som allerede er importert fra fil, blir ikke dobbelt – heller ikke når en fil importeres etter banken.
- Varsel under «Trenger dere» før samtykket går ut, og hvis hentingen feiler.

## 0.5.1

- Kategorisering og import går omtrent fem ganger raskere.

## 0.5.0

- Flere kategorier: Kollektivtransport, Hus og hage, Klær og sko, Personlig pleie, Kafé og kiosk, Renter og gebyrer, Gaver og Kjæledyr. «Hjem og klær» heter nå «Hjem og interiør», og «Bil og transport» heter «Bil».
- Kjenner igjen rundt 100 flere butikker og tjenester, også når banken kutter navnet («Clas ohl», «7Eleven», «Mcd») eller betalingen går via Vipps, PayPal eller Zettle.
- Steder som «… trelast», «… bar» og «… spiseri» får kategori, men beholder sitt eget navn.
- Ved oppgradering sorteres det appen har kategorisert på nytt. Det dere har valgt selv og egne regler, beholdes.

## 0.4.0

- Kobling mot Matplan: dagligvarekjøp får «🧾 Kvittering» eller «Ingen kvittering», med varene fra kvitteringen når du åpner kjøpet.
- Nytt filter for kvittering i Transaksjoner, og «X av Y med kvittering» under Dagligvarer i Oversikt.
- Matplan får vite hvilken konto hver kvittering ble betalt fra. Bankdataene blir i Pengeboka.

## 0.3.0

- Egen PC-visning: sidemeny, oversikten i to kolonner med kommende faste trekk, transaksjoner som tabell, budsjett og faste trekk i to kolonner, redigering i et panel til høyre og tydelige hover-effekter.
- Hurtigtaster: 1–5 for fanene, / for søk og piltaster for måned.

## 0.2.0

- Importer flere filer på én gang. Appen finner kontoen selv: fra kontonummeret i filen (eller filnavnet), ellers fra transaksjoner den har importert før. Ukjente kontonumre gir forslag til ny konto med navn og type.
- Kontonummeret lagres på kontoen, og en fil som ikke passer kontoen stoppes.
- Overføringer til egne kontoer kjennes igjen på kontonummeret, også før den andre kontoen er importert.
- Utført dato brukes foran bokført dato, og reserverte kjøp hoppes over til de er bokført.

## 0.1.0

- Første versjon: import av kontoutskrifter (CSV og Excel) med automatisk kolonnegjenkjenning, forhåndsvisning og duplikatsjekk.
- Rydder banktekst til pene navn og sorterer i kategorier med innebygde regler for vanlige norske butikker og regninger, pluss egne regler.
- Kjenner igjen overføringer mellom egne kontoer, også skjulte. Sparing telles som sparing, kredittkortbetaling telles ikke dobbelt.
- Oversikt per måned, «Trenger dere»-liste, budsjett med forslag ut fra snitt, prognose for måneden og faste trekk med varsel om prisendring.
