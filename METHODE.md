# Hoe er gemeten is

De kaart meet op dezelfde manier als het rapport, zie bijlage B daarvan. Voor De Majoor en dertien andere locaties geeft de
kaart dezelfde waarden. Dat staat als test in [`code/tests/test_report.py`](code/tests/test_report.py).

- **Lopen:** de kortste route over het looproutenetwerk van OpenStreetMap naar de dagopvang, met 5 km per uur. De
  dagopvang begint op De Halte 83. Je kunt hem op de kaart verslepen.
- **Drie looproutes:** de kortste route en hooguit twee andere (k kortste routes met beperkte overlap, MultiPass). Een
  andere route is hooguit 30% langer dan de kortste. Theta is 0,5: hooguit de helft van een eerdere route mag gedeeld zijn,
  en een straat binnen 25 meter telt als gedeeld. Voor de veertien locaties hierboven zijn het dezelfde routes als in het
  rapport. De methode komt uit: Chondrogiannis, T., Bouros, P., Gamper, J., Leser, U., & Blumenthal, D. B. (2020). Finding
  k-shortest paths with limited overlap. *The VLDB Journal, 29*(5), 1023–1047.
  <https://doi.org/10.1007/s00778-020-00604-x>
- **Langs de looproutes:** de kaart telt scholen en kinderopvang binnen 50 meter van een van de drie routes. De gemeente
  noemt zo'n route niet wenselijk, maar geeft geen afstand. De 50 meter is een eigen keuze, net als in het rapport. De
  browser rekent dit per gebouw uit. Bij zones en bij gebouwen verder dan 45 minuten lopen telt alleen de kortste route,
  want voor duizenden zones duurt het te lang.
- **Woningen:** van gevel tot gevel. Staan er woningen in het gebouw zelf, dan is de afstand 0. Een zone meet vanaf de
  rand van het vak.
- **Gemengd gebied** (0 meter volgens de gemeente): de bestemming Centrum of Gemengd in het laatst vastgestelde plan. Van
  de 17 locaties op de longlist van de gemeente staan er 16 als gebouw op de kaart, want Poggenbeekstraat 30 is volgens de
  BAG gesloopt. Bij 15 daarvan komt de uitkomst voor deze eis overeen met die van de gemeente. De uitzondering is Hoorn 24,
  waar woningen in het gebouw zelf zitten. Van 64 gebouwen staat er geen plan in PDOK. Die tellen niet als gemengd.
- **Vloeroppervlak:** het grootste adres in het gebouw volgens de BAG, zonder de garages en bergingen van een pand met
  woningen. Dat is gebruiksoppervlakte. De gemeente rekent met bruto vloeroppervlak, dat is iets groter.
- **Kinderen en inwoners:** CBS-vierkanten van 100 meter (2025), naar rato van het deel binnen de cirkel. De cirkel is 250
  meter, zoals in het rapport. Voor kinderen kun je ook 100 meter kiezen. Een geheim getal is 0 tot 4. Een plek valt pas af
  als het laagste getal al boven de grens ligt.
- **School, kinderopvang en speelplek:** hemelsbreed vanaf het adres. In de stad Ede zijn het de punten uit het rapport.
  Voor de dorpen en de strook langs de gemeentegrens komen ze uit dezelfde bronnen: DUO, het Landelijk Register
  Kinderopvang en OpenStreetMap.
- **Speelplekken:** speelplekken uit OpenStreetMap, en open veldjes om te voetballen, basketballen of skaten tot 2.000 m².
  Grotere velden zijn van een sportclub. Het voetbalveldje tegenover het Drafveld staat niet in OpenStreetMap en komt net
  als in het rapport uit de BGT. Het rapport telt alleen de speelplekken en dat ene veldje. Bij andere locaties kan de
  afstand hier dus kleiner zijn.
- **Struiken en bos:** BGT-vlakken met struiken, houtwal, bos, heesters of bosplantsoen, zoals "onoverzichtelijk groen" in
  het rapport.
- **Lichtmasten:** alle 21.005 lichtmasten in de BGT binnen de gemeente en 25 meter daaromheen. Voor het rapport zijn ze
  rond de 17 locaties handmatig gevalideerd en aangevuld. Die aanvulling zit hier niet in.
- **Andere plekken:** alle zones van 25 bij 25 meter in de gemeente, gemeten vanaf het midden (de afstand tot woningen
  vanaf de rand). In plaats van vloeroppervlak telt hier de grond. Van de 625 m² moet minstens 441 m² overblijven zonder
  straat, water of gebouw. Dat is het vloeroppervlak uit eis 6, in één bouwlaag. Of bouwen er mag of kan, is niet
  nagegaan.
- **Straat, water en gebouwen:** de lagen wegdeel, ondersteunend wegdeel, waterdeel, pand en overig bouwwerk uit de BGT,
  geteld per vierkante meter en zonder plannen. Stoepen, fietspaden, parkeerplaatsen, bermen en spoor horen dus bij de
  straat, en sloten bij het water. Tuinen, weilanden en bos tellen als grond.
- **Gebouwen:** welke gebouwen meetellen, staat in de [README](README.md#welke-gebouwen-tellen-mee). Een adres met wonen en
  een andere functie telt niet als woning voor het pand zelf, wel voor andere plekken. Gebouw 85/86 bestaat uit twee panden
  en telt net als in het rapport als één gebouw.

De eisen komen uit "Bijlage 2 Selectiecriteria nachtopvang" van de gemeente (november 2025): eis 3 (30 minuten lopen), eis
4 (10 meter, in gemengd gebied 0), eis 6 (441 m²) en criterium 2 bij Locatie (een looproute langs een school of
kinderopvang is niet wenselijk). Beschikbaarheid, eigendom, parkeren, een eigen ingang en buitenruimte zijn niet uit open
gegevens te halen.

Leaflet en het lettertype Source Sans 3 zijn vrij te gebruiken, de licenties staan ernaast. De luchtfoto is van
Beeldmateriaal Nederland (CC BY 4.0).
