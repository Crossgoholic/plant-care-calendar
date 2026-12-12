# Pflanzenpflege Kalender – Domänen-Glossar

Verbindliche Fachbegriffe für die Planung, Terminberechnung, Pflege-ToDo-Steuerung und Vorlagenverwaltung der Home-Assistant-Integration **Pflanzenpflege Kalender** (`plant_care_calendar`).

## Begriffe

**Pflanze**:
Ein individuell gepflegtes Objekt im Bestand des Nutzers (z. B. Einzelpflanze, Beet, Hecke, Obstbaum oder eine **Rasenfläche**), das einem **Bereich** zugeordnet ist und eigene **Pflegeregeln** besitzt.
_Avoid_: Exemplar, Asset

**Rasenfläche**:
Eine **Pflanze** vom Typ Rasen (z. B. Gebrauchsrasen, Zierrasen, Schattenrasen), für die typischerweise Maßnahmen wie *Düngen, Vertikutieren, Sanden* und *Kalken* sowie eine optionale **Fläche** in $\text{m}^2$ hinterlegt werden.
_Avoid_: Wiese, Grünfläche

**Bereich**:
Ein benannter Standort oder Gartenabschnitt zur Gruppierung von **Pflanzen** (z. B. *Vorgarten, Hauptgarten, Terrasse, Wohnzimmer*).
_Avoid_: Zone, Raum (im Kontext der HA-Systembegriffe)

**Pflegeart**:
Die fachliche Kategorie einer Maßnahme (z. B. *Düngen, Schneiden, Vertikutieren, Sanden, Kalken, Gießen, Umtopfen, Nachsäen, Pflanzenschutz* oder frei definiert).
_Avoid_: Aktivitätstyp, Jobtyp

**Pflegeregel**:
Die bei einer **Pflanze** hinterlegte wiederkehrende Planungsvorschrift für eine **Pflegeart**, bestehend aus Auslöselogik (**Saisonfenster** und/oder **Pflegeintervall**), **Vorlaufzeit** sowie optionalen Produkt-, Dosier- und Notizangaben.
_Avoid_: Zeitplan, Cron, Template-Regel

**Saisonfenster**:
Ein kalendarischer Zeitraum, definiert über erlaubte Zielmonate oder Monatsbereiche (z. B. *April* und *September* für *Rasen vertikutieren*), in dem eine Maßnahme genau einmal pro Fenster vorgesehen ist.
_Avoid_: Monatsblock, Zeitfenster

**Pflegeintervall**:
Eine wiederkehrende Dauer in Tagen oder Wochen (z. B. *alle 6 Wochen*), deren nächster Fälligkeitstermin ausgehend vom tatsächlichen **Erledigungsdatum** berechnet wird.
_Avoid_: Zyklus, Frequenz

**Saisonpause**:
Der kalendarisch gesperrte Zeitraum außerhalb der aktiven Saison eines **Pflegeintervalls** (z. B. *November–Februar* bei *März–Oktober*), in dem keine neue Aufgabe fällig wird.
_Avoid_: Winterruhe (technisch zu eng), Sperrzeit

**Vorlaufzeit**:
Die Anzahl Tage vor der Fälligkeit (bzw. der Beginn des Monats bei einem **Saisonfenster**), ab der eine geplante **Pflegeaufgabe** automatisch in der **Pflege-ToDo-Liste** erscheint.
_Avoid_: Puffer, Erinnerungsfrist

**Pflegeaufgabe**:
Eine konkrete, terminierte Instanz einer **Pflegeregel** für eine bestimmte **Pflanze** mit Status (*geplant, bald fällig, fällig, überfällig, erledigt, übersprungen*).
_Avoid_: Ticket, Item

**Pflegehistorie**:
Das chronologische Protokoll aller abgehakten oder bewusst **übersprungenen** **Pflegeaufgaben** inklusive Datum, optionaler Notiz und ggf. eingesetzter Produktmenge.
_Avoid_: Logbuch, Audit-Trail

**Pflege-ToDo-Liste**:
Die zentrale native Home-Assistant-ToDo-Entität (`todo.pflanzenpflege`), in der fällige und in der **Vorlaufzeit** liegende **Pflegeaufgaben** abgehakt werden können.
_Avoid_: Aufgabenliste, Checkliste

**Pflegekalender**:
Die zentrale native Home-Assistant-Kalender-Entität (`calendar.pflanzenpflege`), die alle geplanten **Pflegeaufgaben** und **Saisonfenster** als Planungsübersicht darstellt.
_Avoid_: Terminplan

**Vorlage**:
Ein wiederverwendbares **Pflegeprofil** aus der lokalen Vorlagen-Bibliothek oder aus eigenen gespeicherten Pflanzen, aus dem beim Anlegen einer neuen **Pflanze** eine unabhängige Kopie aller **Pflegeregeln** erzeugt wird.
_Avoid_: Blaupause (kollidiert mit HA Blueprint), Preset

**Planpaket**:
Eine exportier- und importierbare JSON-Datei (lokal oder per URL) mit einer oder mehreren **Vorlagen** zum Sichern, Teilen oder Nachladen ganzer Garten- oder Rasen-Pflegepläne.
_Avoid_: Backup-Bundle, Rezept

**Frost-/Witterungshinweis**:
Ein unverbindlicher Hinweis in der Benutzeroberfläche und in Sensor-Attributen auf Basis einer optional verknüpften Home-Assistant-Temperatur- oder Wetter-Entität (ohne automatische Terminblockade).
_Avoid_: Wettersperre, Frostschutz-Automatik
