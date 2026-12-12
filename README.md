# Pflanzenpflege Kalender (Home Assistant Integration)

HACS-kompatible Home-Assistant-Custom-Integration zur Verwaltung von Pflanzen und Rasenflächen mit Saison- & Intervall-Pflegeplänen, nativer Kalender- & ToDo-Listen-Synchronisation, Einzelpflanzen-Abfragen und eigenem Sidebar-Panel.

## Features
- **Eigenes Sidebar-Panel („Pflanzenpflege“)**: Übersicht über fällige/überfällige Aufgaben, Bereichsverwaltung, Pflanzen-Editor mit Flächen- & Dosier-Rechner ($\text{m}^2 \times \text{g/m}^2$), Pflanzen-Detailseite inkl. **12-Monats-Pflegeplan-Matrix** und Pflegehistorie.
- **Kombinierte Planungslogik**:
  - **Saisonfenster** (z. B. Rasen *Vertikutieren* im April & September, *Sanden* im April, *Kalken* im November/Februar)
  - **Wiederkehrende Intervalle mit Saisonpausen** (z. B. *alle 6 Wochen düngen, nur März–Oktober*), Neuberechnung ab dem tatsächlichen Erledigungsdatum
- **Home-Assistant-Entitäten**:
  - `calendar.pflanzenpflege` (Jahres- & Saisonübersicht)
  - `todo.pflanzenpflege` (bidirektional: Abhaken dokumentiert Erledigung & berechnet nächsten Termin; Löschen überspringt den Zyklus)
  - Globale Sensoren (`fällige Aufgaben`, `überfällige Aufgaben`, `nächste Aufgabe`)
  - Optionale **Geräte & Sensoren je Pflanze** (`sensor.<pflanze>_naechste_aufgabe`, `sensor.<pflanze>_faellige_aufgaben`)
- **Actions (Services) & Blueprint**:
  - `plant_care_calendar.get_tasks` (mit `response_variable`, filterbar nach Pflanze, Bereich, Pflegeart, Status, Zeitraum & Historie)
  - `plant_care_calendar.complete_task` & `plant_care_calendar.skip_task`
  - Mitgelieferter Automation-Blueprint unter `blueprints/automation/plant_care_calendar/plant_care_reminder.yaml`
- **Kuratierte Vorlagen & Backups**: Offline-Vorlagenbibliothek für Rasen, Hecken, Rosen, Hortensien, Obstbäume, Beeren, Kräuter & Zimmerpflanzen plus JSON-Backup und Planpaket-Import.

## Tests
```bash
.venv/bin/pytest
```
