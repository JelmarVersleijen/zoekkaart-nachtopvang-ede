# Zoekkaart nachtopvang Ede

Een kaart waarop je de eisen voor een nachtopvang zelf instelt en meteen ziet wat er in de gemeente Ede voldoet.
Op dezelfde site staan het rapport en de infographic van het Buurtcomité Prins Mauritskazerne over De Majoor.

**Naar de site: <https://jelmarversleijen.github.io/zoekkaart-nachtopvang-ede/>**

![De zoekkaart, met links de schuifjes en rechts de gebouwen die voldoen](voorbeeld.png)

De kaart begint met vier eisen van de gemeente: hooguit 30 minuten lopen naar de dagopvang, minstens 10 meter tot
woningen (0 meter in gemengd gebied), minstens 441 m² vloeroppervlak, en geen school of kinderopvang langs de
looproutes. Dat laatste noemt de gemeente "niet wenselijk", zonder afstand. De kaart rekent met 50 meter.

Bovenaan kies je waar je zoekt:

- **Bestaande gebouwen:** de kaart telt hoeveel gebouwen voldoen. Of ze vrij zijn, staat er niet op.
- **Andere plekken**, bijvoorbeeld voor nieuwbouw of tijdelijke units: de kaart verdeelt de hele gemeente in zones van 25
  bij 25 meter en laat zien hoeveel km² voldoet. In plaats van vloeroppervlak telt hier de grond: minstens 441 m² zonder
  straat, water of gebouw. Of bouwen er mag of kan, staat niet op de kaart.

## Welke gebouwen tellen mee?

De gebouwen komen uit de Basisregistratie Adressen en Gebouwen (BAG) van het Kadaster. Een pand telt mee als er minstens
één verblijfsobject (adres) van 300 m² of meer in zit met een andere functie dan alleen wonen.

| Wat er volgens de BAG in het pand zit | Telt mee? |
|---|---|
| Geen woningen, en een adres van minstens 300 m² | Ja, welke functie het ook heeft |
| Woningen en een ander adres van minstens 300 m², zoals een winkel onder appartementen | Ja, met 0 meter tot een woning |
| Een adres van minstens 300 m² met wonen en een andere functie, zoals een boerderij | Ja. Dat adres telt niet als woning voor het pand zelf |
| Alleen adressen met een woonfunctie | Nee |
| Woonfunctie en overige gebruiksfunctie, zoals een garage of berging | Nee |
| Een school of kinderopvang | Nee |
| Geen adres, of alleen kleinere adressen | Nee |

Gebouw 85/86 en Klinkenbergerweg 4 zijn woongebouwen, maar tellen mee omdat ze op de longlist van de gemeente staan. Het
vloeroppervlak is dat van het grootste adres. Adressen in hetzelfde pand worden niet opgeteld.

Van de 84.586 panden in de gemeente hebben er 45.149 een adres. Daarvan zijn er 9.475 geen woongebouw, en daarvan hebben
er 1.796 een adres van minstens 300 m². Wat dan afvalt, zijn vooral vakantiehuisjes en losse garages. Zonder de panden met
een school of kinderopvang (95) en met de twee uitzonderingen blijven er 1.703 over.

De regel staat in [`code/webmap/places.py`](code/webmap/places.py), bij `takes_part` en `candidate_buildings`.

## Wat staat waar

| | |
|---|---|
| `index.html` | De startpagina |
| `rapport.pdf` | Het rapport |
| `infographic.pdf` | De infographic voor de gemeenteraad, een samenvatting op één blad |
| `kaart/` | De kaart. De eisen en de uitleg staan in `criteria.js`, de looproutes in `walking.js` |
| `code/` | De Python-code die de afstanden en aantallen vooraf uitrekent, met de invoer in `code/inputs/` |
| `METHODE.md` | Hoe er gemeten is |

De kaart rekent in de browser verder met `kaart/data.js`, dat Python maakt. Er staan geen adressen op, op een paar namen
van kandidaatlocaties na. In de invoer staan ze wel.

## Gegevens

Kadaster (BAG, BGT, BRT en ruimtelijke plannen), CBS, © OpenStreetMap-bijdragers (ODbL), DUO, Landelijk Register
Kinderopvang en RVO, opgehaald in december 2026. Op de kaart staat bij elk schuifje achter de i wat er gebruikt is, en per
bestand staat de bron in [`code/inputs/sources.json`](code/inputs/sources.json). De kaart is niet van de gemeente Ede.

## Versies

Elke wijziging staat in de [lijst met commits](../../commits). Het versienummer van het rapport staat op het voorblad.
