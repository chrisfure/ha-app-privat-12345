# Endringslogg

## 0.8.2

- Ny tegning og forslag: «Tanntråd».

## 0.8.0

- Lite kryss på hvert aktivt bilde: «Fjern for i dag». Oppgaven forsvinner for denne gang uten stjerne, men teller som gjort – så «Alt ferdig» og feiringslyset kommer likevel når resten er gjort.
- Små bilder øverst hos hvert barn med det som er gjort i økta (⭐ gjort, ⏳ venter, ✕ fjernet). Trykk for å angre – også etter at angrefristen på to minutter er ute, så lenge det er samme økt.
- Historikken viser fjernede oppgaver som «Fjernet for i dag».

## 0.7.2

- Talemotoren kan også være en eldre tts-tjeneste som slutter på `_say` (f.eks. `tts.google_translate_say`), med eget språkvalg (standard «no»).

## 0.7.1

- Søk i Historikk: skriv f.eks. «do» og få alle ganger med dato og klokkeslett, for valgt barn eller alle, med antall per barn. Søket treffer ord som begynner med det du skriver, i hele historikken.

## 0.7.0

- Ny fane **Historikk**: dag for dag (I dag, I går, …) med sum per barn, delt i morgen/dag/kveld, og én rad per barn med små bilder og klokkeslett. Filter per barn, «Vis eldre» 14 dager av gangen, og trykk på et bilde for detaljer (tid, status, hvor det ble registrert, temperatur) og «Fjern».
- Oversikt er ryddigere: den lange listen med siste registreringer er erstattet av en knapp til Historikk.

## 0.6.2

- Trykker barnet på iPad eller mobil, åpnes barnesiden på veggskjermen og feiringen vises der også.
- En nettopp åpnet barneside viser helt ferske feiringer (også etter NFC-kort), og ingen feiring vises to ganger på samme skjerm.

## 0.6.1

- På nettbrett vises barna side om side (veggskjermen viser dem fortsatt over hverandre).

## 0.6.0

- Barnesiden passer på iPad og iPhone: hele skjermhøyden i Safari, trygg avstand til kanter og hakk, og kan legges på Hjem-skjermen som en egen app.
- Velger øverst («Alle / barn 1 / barn 2») på nettbrett og mobil, husket per enhet. På mobil vises ett barn om gangen. `?barn=Navn` i adressen låser enheten til ett barn. Enheten viser bare feiringer for barnet den viser.
- Aktive oppgaver «rister» litt innimellom, hver i sin egen takt.

## 0.5.4

- Når et barn ikke har flere oppgaver igjen, fyller en stor «Alt ferdig!» med sol/måne og dagens stjerner hele feltet.

## 0.5.3

- Hvert barn får like stor del av skjermen hele tiden (halvparten hver med to barn), og bildene blir større jo færre oppgaver som er igjen.
- Hjelpeoppgaver ligger i samme rutenett, med stiplet kant og stjerner i hjørnet.

## 0.5.2

- Oppgaver som er gjort (eller har nådd grensen for i dag) forsvinner fra skjermen. De kommer tilbake når de kan gjøres igjen.

## 0.5.1

- Barnesiden viser igjen alle bildene like store som standard. «Én stor Nå og små Etterpå» kan velges under Innstillinger → Veggskjermen. Engangsoppgaver vises alene som før.

## 0.5.0

- Engangsoppgaver: ta et bilde med mobilen, skriv hva som skal gjøres, velg barn, stjerner og hvor lenge den gjelder. Oppgaven vises alene på skjermen for de valgte barna til den er gjort (eller utløper), og skjermen åpnes med en beskjed på høyttaleren.
- Bildet gjøres mindre på mobilen før opplasting.
- Aktive engangsoppgaver vises øverst i Oversikt med status per barn og en «Fjern»-knapp.

## 0.4.2

- Lengden på lysfeiringen kan stilles (2–60 sekunder, standard 6) under Innstillinger → Feiringslys. Test-knappen bruker samme lengde.

## 0.4.1

- Bildet i «Nå» er mye større og fyller kortet bedre; «Etterpå»-bildene er mindre og roligere.

## 0.4.0

- Ny barneside etter «først – så»-prinsippet: én stor «Nå»-oppgave, de neste som små bilder under «Etterpå», og en stjernesti som fylles opp («3 av 5»). Når alt er gjort, vises «Alt ferdig».
- Hjelpeoppgaver (familiebidrag/ekstra) ligger i en egen, mindre rad: «Vil du hjelpe til?». Er det bare hjelpeoppgaver i økta, vises de som før.
- Siden tegnes bare på nytt når noe er endret, så animasjonene ikke starter om igjen.

## 0.3.1

- Feiringslys kommer nå som standard når et barn er ferdig med alle rutinene for morgenen/kvelden (én gang per økt). «Ved hver stjerne» kan velges under Innstillinger → Feiringslys.
- Stemmen sier ikke lenger hvor mange stjerner barnet har. I stedet stemples like mange stjerner som oppgaven gir (1–3) inn på skjermen under bildet.

## 0.3.0

- Kobling til Plasterboka: oppgaver kan føres som legemiddel/behandling, temperatur eller notat på riktig barn når stjernen er godkjent – og fjernes igjen ved angre.
- Temperaturvelger på barnesiden for «Måle temperatur».
- Nye tegninger og forslag: «Neseolje», «Ta medisin» og «Måle temperatur». «Neseskylling» føres i Plasterboka som standard.

## 0.2.4

- Feiringslys: valgte lys går gjennom regnbuens farger når en stjerne godkjennes, med variasjon i mønster og rekkefølge, og settes tilbake etterpå. Svakere i stille tid.

## 0.2.3

- Ny feiring: «Godt jobba!» med tegningen av oppgaven i stort format, en stor stjerne som stemples på, og en tilfeldig animasjon oppå – konfetti, stjerneregn, fyrverkeri, raketter, ballonger eller glitterspiral.

## 0.2.2

- Ny tegning og nytt forslag: «Rydde leker».

## 0.2.1

- Ny regel: maks antall ganger per dag. Kan kombineres med pause mellom, én gang per morgen/dag/kveld eller «så ofte de vil». Barnesiden viser f.eks. 1/3.

## 0.2.0

- NFC-lesere i Home Assistant (ESPHome «tag skannet»): appen vet hvilken leser som skannet kortet.
- Ny liste over lesere: velg om leseren gir stjerner og hvilken høyttaler den spiller musikk på.
- Musikk-kort: spill en sang, spilleliste, album, radio eller lydbok fra Music Assistant på høyttaleren i rommet der kortet skannes – eventuelt bare når en av/på-bryter er på.
- Kort kan kjøre en automasjon, et skript eller en scene.

## 0.1.2

- Barnesiden åpnes i fullskjerm på veggskjermen når et kort skannes.

## 0.1.1

- Barnesiden bruker port 8210 som standard (8097 var opptatt hos mange).

## 0.1.0

- Første versjon: barn, oppgaver med tegning/emoji/eget bilde, tre typer (rutine, familiebidrag, ekstra innsats) og 1–3 poeng.
- Barneside på egen port for veggskjermen: store bilder, stor stjerne når noe er gjort, rakett og angre-knapp.
- Godkjenning av krevende oppgaver – i appen eller med knapper i varselet på mobilen.
- Ukepenger som kan slås på senere: oppgaver kan gjøres om til pengeoppgaver, kroner per poeng og «betal ut» per uke.
- NFC-kort: skann et nytt kort og koble det til barn og oppgave inne i appen.
- Fanfare og stemme via Music Assistant eller tekst-til-tale, og barnesiden kan åpnes på veggskjermen med Browser Mod.
- Sensor per barn og hendelsen «stjerneboka_hendelse» til egne automasjoner.
