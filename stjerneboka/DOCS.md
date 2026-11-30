# Stjerneboka

Stjerner for rutiner og poeng for å hjelpe til hjemme – med en barneside på veggskjermen og ukepenger når dere er klare for det.

Appen har to deler:

| Del | Hvor | Hvem |
|---|---|---|
| **Administrasjon** | Stjerneboka i sidemenyen (ingress) | De voksne: oppgaver, barn, godkjenning, kort og innstillinger |
| **Barnesiden** | `http://<home-assistant>:8210/` på hjemmenettet | Barna – på veggskjermen eller et nettbrett |

## Kom i gang

1. Åpne Stjerneboka fra sidemenyen.
2. **Barn**: legg inn barna med navn, farge og gjerne en emoji.
3. **Oppgaver**: legg til fra forslagene eller lag egne. Velg hvilke barn som har hver oppgave.
4. **Innstillinger**: velg høyttaler og talemotor, og eventuelt veggskjermen (Browser Mod) og hvem som skal få godkjenningsvarsler.
5. Vis barnesiden på veggskjermen (se under).

Alt lagres lokalt i appens egen database. Ingen navn ligger i koden.

## Tre slags oppgaver

| Type | Eksempler | Gir |
|---|---|---|
| **Rutine** | Tannpuss, do, kle på seg | En stjerne – aldri penger |
| **Familiebidrag** | Ta av bordet, dekke bordet | 1–3 poeng, kan bli pengeoppgave |
| **Ekstra innsats** | Tømme oppvaskmaskinen | 1–3 poeng, gjerne med godkjenning |

Rutinene belønnes med ros og stjerner, ikke penger. Pengene knyttes til at barna bidrar i familien.

**Poeng** (1–3) sier hvor krevende oppgaven er: lett, middels eller krevende.

**Når vises den**: morgen, dag, kveld eller hele dagen. Tidene settes under Innstillinger (standard 04, 12 og 16).

**Hvor ofte kan den gjøres**:

* én gang per morgen/dag/kveld (tannpuss),
* én gang per dag (rydde rommet),
* med pause mellom (do – f.eks. 30 minutter),
* så ofte de vil.

I tillegg kan du sette **maks antall ganger per dag** – f.eks. «pause på 30 minutter, maks 3 ganger per dag». Barnesiden viser hvor mange ganger som er brukt (1/3), og når grensen er nådd får oppgaven stjerne resten av dagen.

**Godkjenning**: barnet trykker, og oppgaven står som «⏳ Venter på voksen» til en voksen godkjenner – i appen eller med knappene i varselet på mobilen. «Ikke helt ennå» lar barnet prøve igjen.

## Ukepenger

Ukepenger er av til dere slår dem på under **Innstillinger → Ukepenger**.

1. Gjør familiebidrag eller ekstra innsats om til pengeoppgaver med «💰 Teller i ukepenger».
2. Sett kroner per poeng.
3. Oversikten viser beløpet per barn og uke. Trykk «Betal ut» når pengene er gitt.

Ukepenger = poeng fra pengeoppgaver × kroner per poeng. Endrer dere kronebeløpet senere, trenger ingen oppgaver endres.

## Barnesiden og veggskjermen

Barnesiden viser oppgavene som gjelder nå, med ett felt per barn i barnets farge. Den følger «først – så»-prinsippet fra visuelle dagsplaner: neste rutine vises stort under **Nå**, resten som små bilder under **Etterpå** (i rekkefølgen fra Oppgaver-fanen), og en stjernesti viser hvor langt barnet har kommet. Alle bildene kan trykkes, så rekkefølgen er en hjelp og ikke en tvang. Hjelpeoppgaver ligger i en egen rad, «Vil du hjelpe til?».

Et trykk gir feiring på skjermen og «Bra jobba!» fra høyttaleren. Et feiltrykk kan angres i to minutter.

Vis den på veggskjermen på én av disse måtene:

* et **nettsidekort** (iframe) i dashbordet med adressen `http://<ip-til-home-assistant>:8210/`,
* en **knapp som åpner en Browser Mod-popup** med samme adresse,
* eller la appen åpne den selv når et kort skannes (Innstillinger → Veggskjermen).

Barnesiden er bare for hjemmenettet. Ikke åpne porten mot internett. Porten (8210 som standard) kan endres under appens Nettverk-innstillinger i Home Assistant – husk da å endre adressen under Innstillinger → Veggskjermen.

## Feiringslys

Under **Innstillinger → Feiringslys** velger du lys som skal feire med, og når de skal feire: når et barn er ferdig med alle rutinene for morgenen/kvelden (standard, én gang per økt), eller ved hver stjerne. Da går de gjennom regnbuens farger i noen sekunder mens feiringen vises på skjermen – noen ganger likt, andre ganger «jager» fargene hverandre mellom lysene. Lysene tas et øyeblikksbilde av først og settes tilbake etterpå, også hvis de var av. I stille tid brukes lavere lysstyrke.

## iPad og iPhone

Barnesiden kan også brukes på nettbrett og mobil, f.eks. et iPad på badet. Åpne barnesidens adresse (samme som på veggskjermen, f.eks. `http://<ha-ip>:8210/`) i Safari på hjemmenettet, og velg **Del → Legg til på Hjem-skjerm**. Da åpnes den i fullskjerm som en egen app.

Øverst er det en velger for hvilket barn enheten viser (huskes på enheten). På mobil vises ett barn om gangen. Vil du låse en enhet til ett barn, legg til `?barn=Navn` i adressen. Enheten viser bare feiringer for barnet den viser; stemmen kommer fortsatt fra høyttaleren som er valgt i innstillingene.

## Engangsoppgaver

Øverst i **Oversikt** ligger **📸 Send en engangsoppgave til skjermen**. Ta et bilde (eller velg et), skriv hva som skal gjøres, og velg hvilke barn den gjelder for, hvor mange stjerner den gir, om en voksen må godkjenne og hvor lenge den gjelder (resten av dagen, 24 timer, 3 dager eller en uke).

For de valgte barna vises oppgaven alene på skjermen, med bildet stort, til den er gjort. Deretter kommer rutinene tilbake. Barn som ikke er valgt, ser sine vanlige oppgaver. Med «Åpne skjermen og si fra» åpnes barnesiden på veggskjermen og høyttaleren sier fra om den nye oppgaven. Aktive engangsoppgaver står øverst i Oversikt, der de også kan fjernes.

## Plasterboka

I oppgaveeditoren kan **🩹 Før i Plasterboka** slås på. Når stjernen er godkjent (med en gang, eller når en voksen godkjenner), føres den på riktig barn i Plasterboka. Angres stjernen, fjernes den der også. Barnets navn må være likt i begge appene.

- **Som legemiddel / behandling** – skriv navnet akkurat som det heter i Plasterboka, f.eks. «Neseskylling». For neseskylling, neseolje o.l.: slå på «Uten dose» og «Daglig rutine» på legemiddelet i Plasterboka. Ekte medisin bør ha «En voksen må godkjenne» og bruker barnets vanlige dose fra Plasterboka.
- **Som temperaturmåling** – barnet får opp en stor temperaturvelger (− / +) når det trykker, og temperaturen føres i Plasterboka. Fra NFC-kort føres bare et notat om at temperaturen er målt.
- **Som notat** – føres som et notat.

Forslagene «Neseolje», «Ta medisin» og «Måle temperatur» har egne tegninger.

## NFC-kort og lesere

Et kort kan

* gi stjerne for en oppgave,
* spille musikk fra Music Assistant (sang, spilleliste, album, radio, lydbok),
* kjøre en automasjon, et skript eller en scene,
* åpne barnesiden på veggskjermen.

**Lesere.** Appen lytter på Home Assistants egen hendelse `tag_scanned`, som NFC-lesere med ESPHome sender. Da vet appen hvilken leser som leste kortet. Hver leser dukker opp under **NFC-kort → Lesere** første gang den skanner. Der velger du

* om leseren gir stjerner (f.eks. ja i gangen, nei på soverommet),
* hvilken høyttaler musikk-kort skal spille på.

Samme musikk-kort spiller dermed i rommet det skannes i. Et kort kan også ha en fast høyttaler, og en av/på-bryter (`input_boolean`) som må være på.

ESPHome-oppsett for en RC522-leser:

```yaml
api:
  encryption:
    key: !secret api_nokkel

spi:
  clk_pin: D5
  miso_pin: D6
  mosi_pin: D7

rc522_spi:
  cs_pin: D8
  update_interval: 1s
  on_tag:
    then:
      - homeassistant.tag_scanned: !lambda 'return x;'
```

Bytt pinnene til slik leseren er koblet. Legg leseren i riktig rom i Home Assistant.

**Lesere uten Home Assistant-tagger** (f.eks. MQTT) kan sende kort-ID-en til hendelsen `stjerneboka_skann` med feltet `uid`. De regnes som én leser som gir stjerner.

Skann et nytt kort – det dukker opp under **NFC-kort → Nye kort**. Trykk «Koble» og velg hva kortet skal gjøre.

## Til Home Assistant

**Sensorer**

* `sensor.stjerneboka_<navn>` – stjerner i dag. Attributter: `stjerner_uke`, `poeng_uke`, `kroner_uke`, `okt`, `mangler` (rutiner som gjenstår nå), `alt_ferdig`, `venter_godkjenning`.
* `sensor.stjerneboka_venter_godkjenning` – antall oppgaver som venter.

**Hendelser**

* `stjerneboka_hendelse` sendes ved hver stjerne (`handling: registrert`), oppgave som venter (`venter`), godkjenning (`godkjent`/`avvist`), sperre (`sperret`) og ukjent kort (`ukjent_kort`). Data: `barn`, `oppgave`, `poeng`, `stjerner_i_dag`, `melding`, `kilde`.
* Send `stjerneboka_registrer` med `barn` og `oppgave` (navn) for å registrere fra en knapp eller automasjon.

Eksempel – påminnelse ved leggetid hvis noe mangler:

```yaml
triggers:
  - trigger: time
    at: "19:30:00"
conditions:
  - condition: state
    entity_id: sensor.stjerneboka_<navn>
    attribute: alt_ferdig
    state: false
actions:
  - action: tts.speak
    ...
```

## Bilder

Oppgavene kan bruke de innebygde tegningene, en emoji eller et eget bilde (PNG, JPG, WEBP eller GIF, maks 5 MB). SVG brukes ikke på barnesiden fordi enkelte veggskjermer tegner flere SVG-bilder feil.
