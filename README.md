# Gideon's Stammbaum

Windows-Desktop-Software zum einfachen Erfassen, Gestalten und Drucken des eigenen Familienstammbaums.

## Installation unter Windows (empfohlen)

1. Im Bereich **[Releases](../../releases)** die neueste Datei **`Gideons-Stammbaum-Setup-1.0.0.exe`** herunterladen.
2. Doppelklicken und dem Installations-Assistenten folgen (keine Python-Installation und standardmäßig keine Administratorrechte nötig).
3. Über das Startmenü oder die Desktop-Verknüpfung starten.

Alternativ steht im Release auch eine **Portable-ZIP-Version** bereit (einfach entpacken und `GideonsStammbaum.exe` starten).

## Start aus dem Quellcode (Entwickler)

```powershell
pip install -r requirements.txt
python main.py
# oder ohne Konsolenfenster:
pythonw main.py
```

*(Auch ohne Pillow lauffähig – dann unterstützt Tkinter standardmäßig PNG/GIF-Bilder.)*

## Funktionen

- **Stammbaum erfassen**: Personen mit Vorname, **Geburtsname**, **Familienname**,
  Titel, Spitzname, Geschlecht, Geburts-/Sterbedatum und -ort, Notizen und beliebig
  vielen weiteren Ereignissen (Hochzeit, Scheidung, Adoption, Umzug, Beruf …).
- **Beziehungen & Familien**: Partner, Kinder und Elternteile per Klick oder
  Rechtsklick-Kontextmenü anlegen; Hochzeits- und Scheidungsdaten direkt pro
  Partnerschaft bearbeitbar; mehrere Partner/Ehen pro Person möglich.
- **Foto je Person**: JPG, PNG, GIF, BMP, WEBP als Foto hinterlegen – sichtbar
  im Editor, auf der Stammbaum-Karte und im PDF-Ausdruck.
- **Designauswahl**: 6 abgestimmte Themes (*Klassisch, Modern, Natur, Elegant,
  Pergament, Ozean*).
- **Frei wählbarer Hintergrund**: Beliebige Hintergrundfarbe per Farbdialog oder
  eigenes Hintergrundbild.
- **Druck / Export als PDF & SVG**: Poster (A0–A3, auf 1 Seite eingepasst), Buch
  (A4/A5/US-Letter, mehrseitig gekachelt) oder **beliebiges Format in mm** im
  Hoch- oder Querformat; direkter Aufruf des Windows-Druckdialogs.
- **Teilbaum-Ansicht und -Druck**: Ansicht und Export begrenzbar auf alle
  Nachfahren, alle Vorfahren oder einen Nebenzweig ab der ausgewählten Person.
- **Komfortfunktionen**: Rückgängig/Wiederholen (`Strg+Z` / `Strg+Y`), stufenloser
  Zoom & Einpassen, Suche/Personenliste (`Strg+F`), chronologischer Zeitstrahl,
  Familienstatistik, Dokumenten-/Urkundenarchiv, Beispiel-Stammbaum.
- **Sicherheit & Austausch**: JSON-Speicherformat mit automatischen Backups,
  optionaler Kennwortschutz (`*.stammbaum.enc`, PBKDF2-HMAC-SHA256 + HMAC),
  GEDCOM-Import/Export (Version 5.5.1), Deutsch & Englisch.

## Aufbau

```
main.py                  Einstiegspunkt (inkl. Datei-Parameter)
assets/                  Windows-Anwendungssymbol (icon.ico / icon.png)
packaging/installer.iss  Inno-Setup-Skript für den Windows-Installer
stammbaum/
  app.py                 Tkinter-GUI (Karte, Tab-Editor, Dialoge, Undo/Redo)
  model.py               Datenmodell, Teilbaum-Filter & JSON-Persistenz
  layout.py              Nachfahren- & Ahnen-Layout mit orthogonalen Linien
  pdfexport.py           PDF- & SVG-Export (Poster/Buch/Benutzerdefiniert/Teilbaum)
  gedcom.py              GEDCOM-Import/Export
  crypto.py              Kennwortschutz (PBKDF2 + HMAC)
  stats.py               Statistik + Zeitstrahl
  i18n.py                Sprachpakete (Deutsch/Englisch)
  themes.py              6 Designs + Seitenformate
tests/test_core.py       Unit-Tests
examples/                Beispiel-Stammbaum (Musterfamilie)
```

## Tests

```bash
python -m unittest discover -s tests -v
```
