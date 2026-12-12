# Pflanzenpflege Kalender (`plant_care_calendar`) – Spezifikation & Architekturplan

Spezifikation für eine HACS-kompatible Home-Assistant-Custom-Integration zur Verwaltung von Pflanzen und Rasenflächen, zur saisonalen und intervallbasierten Pflegeplanung sowie zur automatischen Bereitstellung eines Home-Assistant-Kalenders, einer Pflege-ToDo-Liste, einzelpflanzenbezogener Abfragen und eines eigenen Sidebar-Panels.

Verwandte Dokumente:
- Fachbegriffe: [GLOSSARY.md](../GLOSSARY.md)

---

## 1. Ziele, Projektort & Systemgrenze

### 1.1 Projektort & Rahmenbedingungen
- **Projektverzeichnis**: `/home/christian/Projects/plant_care_calendar` (eigenes Repository, getrennt von `pv_energy_report`).
- **Integrations-Domain**: `plant_care_calendar`
- **UI-Titel**: **Pflanzenpflege** (DE) / **Plant Care** (EN)
- **Sprachen**: Deutsch (`de`) und Englisch (`en`) für Config Flow, Options Flow, Entitäten, Services, Vorlagen und Frontend-Panel.
- **Home-Assistant-Kompatibilität**: HACS-kompatibel (`hacs.json`, `manifest.json`), mindestens HA `2024.10.0+` (für moderne Automation-Blueprint-Syntax und aktuelle `TodoListEntity` / `CalendarEntity` / `SupportsResponse`-APIs).

### 1.2 Systemgrenze
Die Integration arbeitet **vollständig lokal und offline-fähig** (keine Pflicht-Cloud, kein API-Key). Alle Pflanzen, **Pflegeregeln** und die **Pflegehistorie** werden persistent im Home-Assistant-Storage (`.storage/plant_care_calendar.<entry_id>`) gespeichert. Externe Datenquellen beschränken sich optional auf:
1. Eine bereits in Home Assistant vorhandene Temperatur- oder Wetter-Entität für **Frost-/Witterungshinweise**.
2. Vom Nutzer aktiv angestoßene JSON-Importe von **Planpaketen** (Datei oder URL) bzw. Backups.

---

## 2. Datenmodell & Pflegeplan-Logik

### 2.1 Kernobjekte

#### `Area` (Bereich)
- `area_id`: stabile UUID/Slug-ID
- `name`: Anzeigename (z. B. *Hauptgarten, Vorgarten, Terrasse, Wohnzimmer*)
- `icon`: optionales MDI-Icon (z. B. `mdi:grass`, `mdi:flower`, `mdi:sofa`)

#### `Plant` (Pflanze / Rasenfläche)
- `plant_id`: stabile ID (Slug/UUID)
- `name`: Anzeigename (z. B. *Hauptrasen, Bauernhortensie Vorgarten, Apfelbaum Elstar*)
- `plant_type`: `lawn` | `hedge` | `tree` | `shrub` | `perennial` | `vegetable` | `houseplant` | `custom`
- `area_id`: Referenz auf `Area`
- `area_sqm`: optionale Fläche in $\text{m}^2$ (z. B. `180.0` für Rasen oder Beet; Basis für den Dosier-Rechner)
- `notes`: freie Standort-/Pflegenotizen
- `source_template_id`: optionaler Verweis auf die Herkunftsvorlage (rein informativ; es entsteht beim Anlegen immer eine **unabhängige Kopie**)
- `rules`: Liste von `CareRule`

#### `CareRule` (Pflegeregel)
- `rule_id`: stabile ID
- `care_type`: `fertilize` (Düngen), `prune` (Schneiden), `scarify` (Vertikutieren), `topdress_sand` (Sanden), `lime` (Kalken), `water` (Gießen), `repot` (Umtopfen), `overseed` (Nachsäen), `protect` (Winterschutz/Pflanzenschutz), `custom`
- `title`: lesbarer Maßnahmentitel (z. B. *Frühjahrsdüngung*, *Vertikutieren*, *Rückschnitt*)
- `schedule_mode`:
  - `seasonal_windows` (feste Saison-/Monatsfenster)
  - `interval` (wiederkehrendes Intervall mit optionaler Saison-Grenze)
  - `hybrid` (Saisonfenster + Mindesterledigungsabstand / Intervall innerhalb einer Saison)
- **Für `seasonal_windows`**:
  - `months`: Liste von Monaten `1..12` (z. B. `[4, 9]` für April und September)
  - `preferred_day`: konfigurierbarer Zieltag im Monat (z. B. `1` oder `15`, Standard `1`) bzw. Darstellung als Monatsblock (`window_display: "span"` vs. `"target_day"`)
- **Für `interval`**:
  - `interval_days`: Wiederholungsabstand in Tagen (in UI auch bequem als Wochen/Monate eingebbar, z. B. `42` = 6 Wochen)
  - `active_months`: erlaubte Aktivmonate (z. B. `3..10` für März–Oktober; außerhalb herrscht **Saisonpause**)
  - `anchor_date`: Start-/Referenzdatum bis zur ersten Erledigung
- `lead_days`: **Vorlaufzeit** in Tagen vor Fälligkeit für die Übernahme in die **Pflege-ToDo-Liste** (bei Monatsfenstern wahlweise `0` = ab 1. des Zielmonats oder explizite Tage)
- `product`: optionaler Produkt-/Düngertyp (z. B. *Organischer Rasendünger NPK 10-4-6*, *Quarzsand 0–2 mm*, *Kohlensaurer Rasenkalk*)
- `dosage_per_sqm`: optionale Dosierung in $\text{g/m}^2$ (z. B. `35.0`) oder freie Mengenangabe `dosage_text`
- `notes`: Pflegehinweise (z. B. *Vorher auf 3 cm mähen; Boden darf nicht zu nass sein*)
- `enabled`: Boolean (Regel pausierbar, ohne sie zu löschen)

#### `HistoryEntry` (Pflegehistorie)
- `entry_id`: ID
- `plant_id`, `rule_id`
- `action`: `completed` | `skipped`
- `scheduled_for`: ursprünglich geplantes Zieldatum / Saisonfenster (`YYYY-MM` oder `YYYY-MM-DD`)
- `performed_at`: tatsächliches Erledigungs- bzw. Überspringdatum (`YYYY-MM-DD`)
- `amount_used`: optional berechnete oder manuell korrigierte Menge (z. B. `6.3 kg`)
- `note`: optionale Durchführungsnotiz

---

## 3. Terminberechnung, Saisonpausen & Überfälligkeit

### 3.1 Berechnung je Regeltyp

1. **Saisonfenster (`seasonal_windows`)**:
   - Für jedes konfigurierte Fenster `(Jahr, Monat)` existiert genau ein geplanter Termin.
   - Wurde das Fenster `(Jahr, Monat)` bereits `completed` oder `skipped`, springt die nächste Fälligkeit auf das nächste kommende Fenster in `months` (ggf. im Folgejahr).
   - **Kalenderdarstellung**:
     - Modus `span` (Standard für Saisonfenster): ganztägiges Ereignis vom 1. des Monats bis Monatsende (oder vom bevorzugten Start bis Monatsende) — nach Erledigung/Überspringen verschwindet das aktuelle Fenster aus der offenen Planung bzw. zeigt den nächsten Zyklus.
     - Modus `target_day`: Einzeltermin am `preferred_day` (z. B. 1. oder 15. des Monats).
   - **ToDo-Aktivierung**: Standardmäßig ab Monatsbeginn (oder `lead_days` vor dem Zieldatum, falls `preferred_day` gesetzt ist).

2. **Intervall mit Saison-Grenzen (`interval`)**:
   - Basis der Berechnung ist immer das **tatsächliche Erledigungsdatum (`performed_at`)** des letzten `completed`- oder `skipped`-Eintrags (oder `anchor_date`, falls noch kein Eintrag vorliegt):
     `raw_next = last_date + timedelta(days=interval_days)`
   - **Saisonpausen-Prüfung**:
     - Liegt `raw_next` in einem erlaubten Monat (`active_months`), ist `next_due = raw_next`.
     - Fällt `raw_next` in die **Saisonpause** (z. B. November–Februar), wird `next_due` automatisch auf den **1. Tag des nächsten erlaubten Aktivmonats** geschoben (z. B. `1. März` des Folgejahres).
   - **ToDo-Aktivierung**: Sobald `today >= next_due - timedelta(days=lead_days)` gilt, erscheint die Aufgabe in `todo.pflanzenpflege`.

### 3.2 Statusmodell einer `CareTask` (Pflegeaufgabe)
- `scheduled`: zukünftig geplant, noch vor der **Vorlaufzeit**.
- `upcoming`: innerhalb der **Vorlaufzeit** (`today >= due_date - lead_days`, aber `today < due_date` bzw. laufendes Monatsfenster).
- `due`: heute fällig (oder innerhalb eines aktiven Saisonfensters im aktuellen Monat).
- `overdue`: Fälligkeitsdatum (bzw. Monatsende des Saisonfensters) liegt in der Vergangenheit, ohne dass ein `completed`/`skipped`-Eintrag für diesen Zyklus vorliegt.
- `completed` / `skipped`: abgeschlossen in der **Pflegehistorie**.

### 3.3 Überfälligkeit & Überspringen
- Überfällige Aufgaben werden **nicht stillschweigend gelöscht**. Sie bleiben in `todo.pflanzenpflege` (mit `due`-Datum und Hinweis `[Überfällig]` in Beschreibung/UI) und im Sidebar-Panel sichtbar.
- Der Nutzer kann sie entweder:
  1. **Abhaken** (`completed` mit heutigem Datum → nächster Intervalltermin ab heute bzw. nächstes Saisonfenster), oder
  2. **Bewusst überspringen** (`skipped` → protokolliert in der Historie, Aufgabe verschwindet aus der offenen ToDo-Liste, nächster Zyklus wird berechnet).

### 3.4 Flächen- & Dosier-Rechner
- Besitzt die Pflanze `area_sqm` (z. B. `180 m²`) und die Regel `dosage_per_sqm` (z. B. `35 g/m²`):
  - Berechneter Gesamtbedarf: `total_grams = area_sqm * dosage_per_sqm` → automatisch formatiert (`6.300 g` bzw. `6,3 kg` ab $1000\text{ g}$).
  - Der berechnete Bedarf erscheint im ToDo-Beschreibungstext, auf der Pflanzen-Detailseite, im Rückgabewert von `get_tasks` und in den Attributen der Pflanzen-Sensoren.

---

## 4. Home-Assistant-Entitäten, Services & Blueprint

### 4.1 Zentrale Entitäten

| Entität | Plattform | Beschreibung |
| :--- | :--- | :--- |
| `calendar.pflanzenpflege` | `calendar` | Gemeinsamer **Pflegekalender**. Liefert alle anstehenden/überfälligen Termine und Saisonfenster im abgefragten Zeitraum (inkl. `[Bereich] Pflanze – Maßnahme` und Produkt-/Mengenbeschreibung). |
| `todo.pflanzenpflege` | `todo` | Zentrale **Pflege-ToDo-Liste**. Enthält alle Aufgaben im Status `upcoming`, `due` und `overdue`. Unterstützt `NEEDS_ACTION` / `COMPLETED`, `DUE_DATE` und `DESCRIPTION`. Das Abhaken in der nativen HA-ToDo-Card ruft intern `complete_task` auf und berechnet den nächsten Termin. Löschen eines generierten Eintrags in der HA-ToDo-UI wird als `skip_task` behandelt (konfigurierbar, damit nichts unbemerkt verschwindet). Manuelle Ad-hoc-Einträge auf der Liste bleiben optional zulässig oder die Liste bleibt strikt regelgesteuert (Standard: regelgesteuert + Status-Sync). |
| `sensor.pflanzenpflege_faellige_aufgaben` | `sensor` | Anzahl aktuell fälliger + überfälliger Aufgaben; Attribute: `tasks` (kompakte Liste), `upcoming_count`. |
| `sensor.pflanzenpflege_ueberfaellige_aufgaben` | `sensor` | Anzahl überfälliger Aufgaben; Attribute: `tasks`. |
| `sensor.pflanzenpflege_naechste_aufgabe` | `sensor` | Titel der zeitlich nächsten Aufgabe; Attribute: `due_date`, `plant_name`, `area_name`, `care_type`, `product`, `calculated_amount`, `frost_warning`. |

### 4.2 Einzelpflanzen-Devices (optional abschaltbar)
Über eine Option im Config/Options Flow (**„Eigene HA-Geräte je Pflanze anlegen“**, Standard: `true`) erhält jede hinterlegte **Pflanze** ein eigenes Home-Assistant-Device (`via_device` auf die Integration) mit zwei kompakten Entitäten:
- `sensor.<pflanze>_naechste_aufgabe`:
  - **State**: nächste anstehende Maßnahme (z. B. `Düngen` oder `Keine geplanten Aufgaben`).
  - **Attribute**: `due_date`, `days_until_due`, `status`, `product`, `calculated_amount`, `notes`, `upcoming_tasks` (Liste aller künftigen Aufgaben dieser Pflanze).
- `sensor.<pflanze>_faellige_aufgaben`:
  - **State**: Anzahl fälliger/überfälliger Aufgaben dieser Pflanze (`int`).
  - **Attribute**: `due_tasks` (inkl. überfälliger/bald fälliger Details).

### 4.3 Home Assistant Actions (Services)
Alle Actions unterstützen `entity_id` / `plant_id` / Namen und sind direkt in Automationen, Dashboards (Markdown/Button) und Assist nutzbar:

1. **`plant_care_calendar.get_tasks`** (`SupportsResponse.ONLY`):
   - **Filterparameter**:
     - `plant_id` oder `plant_name` (optional)
     - `area_id` oder `area_name` (optional)
     - `care_type` (optional)
     - `status` (optional: `all` | `open` | `overdue` | `due` | `upcoming` | `scheduled` | `history`)
     - `days_ahead` (optional, z. B. `7`, `30`, `365`)
     - `include_history` (Boolean, optional)
   - **Rückgabe**: strukturierte Liste von Pflanzenaufgaben mit `task_id`, `plant_id`, `plant_name`, `area_name`, `title`, `care_type`, `status`, `due_date`, `days_until_due`, `product`, `calculated_amount`, `notes`, `weather_hint` sowie optional `history`.
2. **`plant_care_calendar.complete_task`**:
   - Parameter: `plant_id` + `rule_id` (oder `task_id`), optional `performed_at` (Standard: heute), `amount_used`, `note`.
   - Markiert die Aufgabe als erledigt, schreibt in die **Pflegehistorie**, aktualisiert Kalender, ToDo-Liste und Sensoren.
3. **`plant_care_calendar.skip_task`**:
   - Parameter: `plant_id` + `rule_id` (oder `task_id`), optional `note`.
   - Protokolliert `skipped` in der Historie und plant den nächsten Zyklus.

### 4.4 Wetter-/Frost-Hinweis
- Im Config/Options Flow kann optional eine bestehende HA-Entität gewählt werden:
  - `weather.*` Entität und/oder `sensor.*` (`device_class: temperature`)
- **Regelwerk für Hinweise** (rein informativ, blockiert keine Aufgaben):
  - Temperatur `< 2 °C` (oder Vorhersage-Tiefsttemperatur `< 0 °C`): Hinweis *„Frostgefahr – Düngen, Schneiden und Vertikutieren möglichst verschieben“*.
  - Temperatur `> 28 °C` oder starker Regen (falls `weather`-Status `rainy`/`pouring`): passender Pflegehinweis in UI & `weather_hint`-Attribut (z. B. *„Bei Hitze nicht schneiden/düngen“* bzw. *„Bei Nässe nicht vertikutieren“*).

### 4.5 Notification-Blueprint
Mitgeliefert unter `blueprints/automation/plant_care_calendar/plant_care_reminder.yaml` (HA `min_version: "2024.10.0"`):
- Getypte Selectors (`entity` für `sensor.pflanzenpflege_faellige_aufgaben`, `time` für Erinnerungszeit, `boolean` für Wochenend-Modus / Überfälligkeits-Eskalation, `action` oder `notify`-Ziel für flexible Mobile-App- oder Persistent-Notification-Aktionen).
- Nutzt `plant_care_calendar.get_tasks` mit `response_variable`, um eine saubere, gruppierte Übersicht der anstehenden Aufgaben auf das Smartphone zu senden.

---

## 5. Kuratierte Vorlagen-Bibliothek & Planpakete

### 5.1 Vorlagen-Prinzip
- Beim Anlegen einer Pflanze wählt der Nutzer entweder eine **Vorlage** aus der kuratierten Bibliothek (oder eine eigene gespeicherte Vorlage) oder startet leer.
- Jede erzeugte Pflanze erhält eine **eigenständige Kopie** aller **Pflegeregeln**. Spätere Updates der Integrations-Vorlagen überschreiben niemals bestehende Pflanzen des Nutzers.
- Jede konfigurierte Pflanze kann umgekehrt per Klick **„Als eigene Vorlage speichern“** wiederverwendet werden.

### 5.2 Mitgelieferte Standard-Vorlagen (Auszug, DACH-Klima)
Ausgeliefert als strukturierte JSON-Datei (`custom_components/plant_care_calendar/data/templates_de.json` & `templates_en.json`):
1. **Rasen (Gebrauchsrasen / Zierrasen / Schattenrasen)**:
   - *Frühjahrsdüngung* (Saisonfenster März/April, $30\text{–}40\text{ g/m}^2$)
   - *Vertikutieren* (Saisonfenster April und optional September)
   - *Sanden / Topdressing* (Saisonfenster April/Mai, $2\text{–}4\text{ kg/m}^2$ Quarzsand)
   - *Sommerdüngung* (Intervall 6–8 Wochen, aktive Saison Mai–August)
   - *Herbstdüngung (Kaliumbetont)* (Saisonfenster September/Oktober)
   - *Kalken* (Saisonfenster November–Februar / Spätherbst, $100\text{ g/m}^2$)
   - *Nachsäen* (Saisonfenster April/Mai & September, $20\text{–}30\text{ g/m}^2$)
2. **Hecken & Gehölze**:
   - *Kirschlorbeer / Liguster / Hainbuche / Thuja*: *Formschnitt* (Juni & August/September), *Düngen* (April)
3. **Rosen & Ziersträucher**:
   - *Beet-/Strauchrosen*: *Hauptschnitt* (März/April zur Forsythienblüte), *Sommerschnitt*, *Düngen* (April & Juni), *Anhäufeln/Winterschutz* (November)
   - *Bauernhortensie / Rispenhortensie*, *Lavendel*, *Flieder*, *Rhododendron*
4. **Obstbäume & Beeren**:
   - *Apfel-/Birnbaum*: *Winterschnitt* (Januar–März, frostfrei), *Sommerschnitt* (Juli/August), *Düngen* (März/April)
   - *Kirsch-/Pflaumenbaum*: *Schnitt nach Ernte* (Juli–September)
   - *Himbeeren (Sommer/Herbst)*, *Johannisbeeren*, *Erdbeeren*, *Heidelbeeren*
5. **Gemüse & Kräuter**:
   - *Tomaten* (Düngen alle 14 Tage Mai–August, Ausgeizen), *Hochbeet-Grunddüngung*, *Rosmarin/Salbei/Thymian*
6. **Zimmerpflanzen**:
   - *Monstera / Ficus / Grünlilie / Orchidee*: *Gießen* (Intervall mit längerer Winterpause), *Flüssigdüngen* (März–September alle 14 Tage), *Umtopfen* (alle 2 Jahre, Frühjahr)

### 5.3 Planpakete & JSON-Backup
- **Voll-Backup Export/Import**: Exportiert Bereiche, Pflanzen, Regeln, eigene Vorlagen und komplette Pflegehistorie als JSON-Datei; Import unterstützt *Zusammenführen (Merge)* oder *Ersetzen*.
- **Planpaket-Import (Datei oder HTTPS-URL)**: Importiert fremde oder geteilte JSON-Planpakete als neue Einträge in die eigene Vorlagen-Bibliothek (mit Vorschau vor dem Übernehmen).

---

## 6. Sidebar-Panel („Pflanzenpflege“) – UI-Aufbau

Eigenes Web-Component-Panel (`custom_components/plant_care_calendar/frontend/plant-care-panel.js`), registriert über `panel_custom`:

### Tabs / Ansichten
1. **Übersicht (Heute & Demnächst)**
   - Optionales **Witterungs-/Frost-Banner** (wenn Temperatur-/Wetter-Entität verknüpft).
   - KPI-Karten: *Überfällig*, *Heute/Diesen Monat fällig*, *Nächste 14 Tage*, *Gepflegte Pflanzen*.
   - Gruppierte Aufgabenliste mit Direkt-Aktionen: **Erledigt** (inkl. optionaler Notiz & automatischer Anzeige der berechneten Menge) und **Überspringen**.
   - Filter nach Bereich, Pflegeart und Suchfeld.
2. **Pflanzen & Bereiche**
   - Verwaltung der Bereiche (anlegen, umbenennen, löschen).
   - Übersichtskarten aller Pflanzen (nach Bereich gruppiert, Anzeige von Fläche $\text{m}^2$ und nächster fälliger Aufgabe).
   - **Pflanze anlegen / bearbeiten**: Wahl aus Vorlage oder leer, Regeln frei hinzufügen/bearbeiten, Fläche $\text{m}^2$ & $\text{g/m}^2$-Rechner mit Live-Vorschau des Gesamtbedarfs.
3. **Pflanzen-Detailseite** *(Klick auf eine beliebige Pflanze)*
   - **Sektion 1 – Anstehende & überfällige Aufgaben**: direkt abhakbar oder überspringbar, inkl. berechnetem Mengenbedarf und Produktinfo.
   - **Sektion 2 – 12-Monats-Pflegeplan (Monatsmatrix)**: kompaktes Raster (`Jan` bis `Dez` × alle Pflegeregeln der Pflanze), markiert aktive Saisonfenster, Intervall-Saison und bereits erledigte Monate auf einen Blick.
   - **Sektion 3 – Pflegehistorie & Notizen**: chronologisches Protokoll mit Datum, Status (`erledigt`/`übersprungen`), verwendeter Menge und Notizen (inkl. Möglichkeit zum nachträglichen Eintragen).
4. **Jahreskalender**
   - Visuelle Monats-/Jahresvorschau über alle Pflanzen hinweg (ergänzend zur nativen `calendar.pflanzenpflege`-Entität).
5. **Vorlagen & Backup**
   - Durchsuchen der kuratierten Vorlagen-Bibliothek + eigene Vorlagen.
   - JSON-Backup (Export/Import) und Planpaket-Import (Datei oder URL).

---

## 7. Technische Architektur & Geplante Dateistruktur

### 7.1 Backend-Architektur
- **Pure-Python Planungs- & Berechnungs-Engine** (`scheduler.py`) ohne harte HA-Abhängigkeit → schnell und isoliert mit `pytest` testbar (Zeitzonen, Schaltjahre, Saisonübergänge Nov→März, Dosierung, Überfälligkeit).
- **Storage-Schicht** (`storage.py`) über `homeassistant.helpers.storage.Store` (Schema-Versionierung + Migrationspfad).
- **Coordinator** (`coordinator.py`): hält den berechneten Zustand im Speicher, reagiert auf:
  - Tageswechsel (Mitternachts-Timer),
  - Änderungen über WebSocket-API / UI,
  - Abhaken/Löschen in `todo.pflanzenpflege`,
  - Zustandsänderungen der optional verknüpften Wetter-/Temperatur-Entität.
- **WebSocket-API** (`websocket_api.py`): sauberes CRUD für Bereiche, Pflanzen, Regeln, Vorlagen, Historie, manuelle Nachbuchung, Backup-Export/-Import und Planpaket-URL-Import.

### 7.2 Geplante Verzeichnisstruktur (`/home/christian/Projects/plant_care_calendar`)

```text
plant_care_calendar/
├── hacs.json
├── pyproject.toml
├── README.md
├── GLOSSARY.md
├── docs/
│   └── SPECIFICATION.md
├── blueprints/
│   └── automation/
│       └── plant_care_calendar/
│           └── plant_care_reminder.yaml
├── custom_components/
│   └── plant_care_calendar/
│       ├── __init__.py
│       ├── manifest.json
│       ├── const.py
│       ├── models.py
│       ├── scheduler.py
│       ├── storage.py
│       ├── coordinator.py
│       ├── config_flow.py
│       ├── calendar.py
│       ├── todo.py
│       ├── sensor.py
│       ├── services.py
│       ├── services.yaml
│       ├── templates_loader.py
│       ├── websocket_api.py
│       ├── strings.json
│       ├── translations/
│       │   ├── de.json
│       │   └── en.json
│       ├── data/
│       │   ├── templates_de.json
│       │   └── templates_en.json
│       └── frontend/
│           └── plant-care-panel.js
└── tests/
    ├── test_scheduler.py
    ├── test_templates_and_backup.py
    └── test_ha_integration.py
```

---

## 8. Test- & Verifikationsplan (vor Implementierungsstart abgestimmt)

1. **Unit-Tests (`tests/test_scheduler.py`)**:
   - Saisonfenster-Berechnung inkl. Jahreswechsel (z. B. Rasen kalken Nov–Feb).
   - Intervall-Neuberechnung ab Erledigungsdatum inkl. Saisonpausen-Sprung (z. B. Erledigung am 15. Okt + 6 Wochen → 1. März Folgejahr).
   - Vorlaufzeit-Steuerung, Überfälligkeit und `skip_task`.
   - Flächen-/Dosier-Rechner ($\text{m}^2 \times \text{g/m}^2$).
2. **Vorlagen & Backup-Tests (`tests/test_templates_and_backup.py`)**:
   - Schema-Validierung aller `templates_de.json` / `templates_en.json`-Vorlagen.
   - Unabhängigkeit der Pflanzen-Kopie nach Vorlagen-Änderung.
   - JSON-Backup-Roundtrip und Planpaket-Import.
3. **HA-Integrationstests (`tests/test_ha_integration.py`)**:
   - Config/Options Flow (inkl. Umschalten von „Eigene HA-Geräte je Pflanze anlegen“).
   - `calendar.pflanzenpflege` Event-Abfrage (`async_get_events`).
   - Bidirektionaler `todo.pflanzenpflege`-Test: Aufgabe fällig → erscheint in ToDo → Abhaken per `todo.update_item` → Historie + nächster Termin + ToDo-Refresh.
   - `plant_care_calendar.get_tasks`, `complete_task`, `skip_task` inkl. Response-Daten.
   - Frost-/Wetter-Hinweis bei verknüpfter Temperatur-Entität `< 2 °C`.
4. **Visuelle / Frontend-Verifikation**:
   - Syntax- & Rendering-Prüfung von `plant-care-panel.js` in einer lokalen HA-Testinstanz (Übersicht, Pflanzen-Anlage mit Vorlage, Einzelpflanzen-Detailseite mit 12-Monats-Matrix).

---

## 9. Umsetzungsphasen (nach Freigabe dieser Spezifikation)

1. **Phase 1 – Grundgerüst, Datenmodell & Planungs-Engine**: `models.py`, `scheduler.py`, `storage.py`, `templates_loader.py`, kuratierte Vorlagen (`templates_de.json` / `templates_en.json`) + Unit-Tests.
2. **Phase 2 – Home-Assistant-Integration & Entitäten**: `config_flow.py`, `coordinator.py`, `calendar.py`, `todo.py`, `sensor.py`, `services.py`, Übersetzungen (`de`/`en`), Notification-Blueprint + HA-Integrationstests.
3. **Phase 3 – WebSocket-API & Sidebar-Frontend**: `websocket_api.py` und `frontend/plant-care-panel.js` inkl. Pflanzen-Detailseite (12-Monats-Matrix), Dosier-Rechner, Backup & Planpaket-Import.
4. **Phase 4 – End-to-End-Prüfung & Dokumentation**: Gesamte Test-Suite, `README.md`, HACS-Metadaten (`hacs.json`) und finale Abnahme.
