# Gideon's Stammbaum

Windows-Desktop-Software zum Erfassen und Drucken des eigenen Stammbaums.
Umgesetzt mit Python 3 und Tkinter (liegt dem Python-Installationsprogramm für
Windows bereits bei – keine Zusatzpakete nötig).

## Start (Windows)

```powershell
python main.py
# oder ohne Konsolenfenster:
pythonw main.py
```

Zum Ausführen ohne Installation: Python 3.10+ von python.org installieren
(„Add Python to PATH" aktivieren) und `main.py` per Doppelklick bzw. Kommandozeile starten.

## Funktionen

- **Stammbaum erfassen**: Personen mit Vorname, **Geburtsname**, **Familienname**,
  Geschlecht, Geburts-/Sterbedatum und -ort, Notizen und beliebig vielen weiteren
  Ereignissen (Hochzeit, Scheidung, Adoption, Umzug, Beruf …) pro Person.
- **Beziehungen**: Partner, Kinder und Elternteile per Klick anlegen
  („+ Partner“, „+ Kind“, „+ Elternteil“); Hochzeits-/Scheidungsdaten je Familie.
- **Bild je Person**: PNG/GIF/PPM-Datei als Foto hinterlegen (wird auf der Karte
  und im Editor angezeigt).
- **Designauswahl**: mehrere Themes (Klassisch, Modern, Natur, Elegant).
- **Frei wählbarer Hintergrund**: Farbe per Farbdialog oder Bilddatei (gekachelt).
- **Druck / Export als PDF**: Poster (A0–A3, eine Seite), Buch (A4/A5/US-Letter,
  mehrseitig gekachelt) oder beliebiges Format; Druck über den Windows-Druckdialog.
- ** Teilbaum-Ansicht und -Druck**: Ansicht und Export begrenzbar auf alle
  Nachfahren, alle Vorfahren oder einen Nebenzweig ab der ausgewählten Person.
- **Speichern/Laden** als JSON (`*.stammbaum.json`), Beispiel siehe
  `examples/musterfamilie.stammbaum.json`.

## Aufbau

```
main.py                  Einstiegspunkt
stammbaum/
  app.py                 Tkinter-GUI (Karte, Editor, Dialoge)
  model.py               Datenmodell + JSON-Persistenz (testbar, GUI-frei)
  layout.py              Nachfahren-/Ahnen-Layout (GUI-frei)
  pdfexport.py           PDF-Export Poster/Buch/Teilbaum (GUI-frei, nur Stdlib)
  themes.py              Designs + Seitenformate
tests/test_core.py       Unit-Tests für Modell, Layout, PDF-Export
examples/                Beispiel-Stammbaum
```

## Tests

```bash
python -m unittest discover -s tests -v
```

## Hinweise

- Fotos im GUI: Tkinter zeigt ohne Zusatzbibliotheken PNG, GIF, PPM/PGM an
  (JPEG nur mit installiertem Pillow). Im PDF-Export werden JPEGs direkt eingebettet.
- Datumsangaben sind Freitext (z. B. „12.06.1974“, „1974“ oder „März 1974“);
  maschinenlesbare Formen werden zusätzlich für Sortierung/Altersberechnung genutzt.
