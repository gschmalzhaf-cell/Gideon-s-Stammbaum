# Gideon's Stammbaum

Windows-Desktop-Software zum einfachen Erfassen, Gestalten und Drucken des eigenen Familienstammbaums.

## Installation unter Windows (empfohlen)

1. Im Bereich **[Releases](../../releases)** die neueste Datei **`Gideons-Stammbaum-Setup-1.1.0.exe`** herunterladen.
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
- **Flexible Eltern- & Beziehungsverwaltung**:
  - Beliebige zwei (oder ein) Elternteile pro Kind zuordnen – **auch unverheiratete
    Eltern**, Patchwork-Familien, Alleinerziehende sowie **Adoptiv-, Pflege- und
    Stiefkinder** (`Eltern festlegen / ändern…` im Editor & Kontextmenü).
  - Beziehungsarten pro Partnerschaft: *Verheiratet (`oo`)*, *Unverheiratet / Eltern (`♥`)*,
    *Lebenspartnerschaft (`∞`)*, *Geschieden (`o|o`)*, *Getrennt (`o/o`)* und *Verwitwet (`†`)*
    mit eigener Linienart, Farbcodierung und Legende.
  - Vorhandene Personen nachträglich als Partner oder Kinder verknüpfen.
- **Foto je Person**: JPG, PNG, GIF, BMP, WEBP als Foto hinterlegen – sichtbar
  im Editor, auf der Stammbaum-Karte, in der HTML-Chronik und im PDF-Ausdruck.
- **12 künstlerische Designs & 5 Kartenstile**: *Klassisch, Modern, Natur, Elegant,
  Pergament, Ozean, Königlich, Aquarell, Nachthimmel, Kirschblüte, Bauhaus* und
  *Antik-Urkunde* mit individuellen Kartenstilen (`classic`, `modern`, `double_border`,
  `banner`, `ornate`) sowie frei wählbarer Hintergrundfarbe oder eigenem Hintergrundbild.
- **Ansichten inkl. Sanduhr-Ansicht**: Gesamter Stammbaum, Nachfahren, Vorfahren,
  **Sanduhr-Ansicht (Vorfahren + Nachfahren ab Auswahl)** und Nebenzweig – direkt
  auf der Karte sowie im PDF-/SVG-Export.
- **Druck / Export als PDF, SVG & HTML-Familienchronik**: Poster (A0–A3, auf 1 Seite
  eingepasst), Buch (A4/A5/US-Letter, mehrseitig gekachelt) oder **beliebiges Format
  in mm** im Hoch- oder Querformat; druckfertiges **HTML-Familienchronik-Buch** mit
  Deckblatt, Inhaltsverzeichnis, Personenkarten und Zeitstrahl.
- **Analyse-Werkzeuge**:
  - **Verwandtschaftsrechner**: Berechnet den Verwandtschaftsgrad beliebiger zwei
    Personen inkl. klickbarem Verbindungspfad.
  - **Plausibilitätsprüfung**: Erkennt Datumsfehler, ungewöhnliche Eltern-Alter,
    mögliche Duplikate und isolierte Personen (Doppelklick springt zur Person).
  - **Geburtstags- & Jubiläumskalender**: Zeigt anstehende Geburtstage und
    Hochzeitsjubiläen (inkl. Namen wie Silber-/Goldhochzeit).
- **KI-Assistent (Mistral / Gemini / Antigravity)**:
  - **KI-Schnellerfassung**: Freitext-Beschreibungen automatisch in Personen und
    Familien strukturieren und mit Vorschau & Undo übernehmen.
  - **KI-Biografie**: Formuliert aus den erfassten Daten einer Person eine
    einfühlsame Kurzbiografie für die Notizen.
  - **KI-angereicherte Familienchronik**: Optionales Vorwort und Erzähltexte für
    das HTML-Buch.
- **Komfort, Sicherheit & Portabilität**: Rückgängig/Wiederholen (`Strg+Z` / `Strg+Y`),
  stufenloser Zoom & Einpassen, Suche/Personenliste (`Strg+F`), chronologischer
  Zeitstrahl, Familienstatistik, Dokumenten-/Urkundenarchiv, JSON mit automatischen
  Backups, **Portables Medien-Paket (`.stammbaum.zip`)** inkl. aller Fotos/Dokumente,
  optionaler Kennwortschutz (`*.stammbaum.enc`, PBKDF2-HMAC-SHA256 + HMAC),
  GEDCOM 5.5.1 Import/Export (inkl. `_RELTYPE` & `PEDI`), Deutsch & Englisch.

## Aufbau

```
main.py                  Einstiegspunkt (inkl. Datei-Parameter)
assets/                  Windows-Anwendungssymbol (icon.ico / icon.png)
packaging/installer.iss  Inno-Setup-Skript für den Windows-Installer
stammbaum/
  app.py                 Tkinter-GUI (Karte, 12 Themes, Tab-Editor, Dialoge, Undo/Redo)
  model.py               Datenmodell, flexible Beziehungen, Teilbaum-Filter & JSON
  layout.py              Nachfahren-, Ahnen- & Sanduhr-Layout mit orthogonalen Linien
  pdfexport.py           PDF- & SVG-Export (Poster/Buch/Benutzerdefiniert/Sanduhr/Legende)
  analysis.py            Verwandtschaftsrechner, Plausibilitätsprüfung & Kalender
  ai_assistant.py        KI-Bridge (Mistral/Gemini/Antigravity) & HTML-Familienchronik
  bundle.py              Portables Medien-Paket (.stammbaum.zip) Export & Import
  gedcom.py              GEDCOM-Import/Export (inkl. Beziehungs- & Kind-Typen)
  crypto.py              Kennwortschutz (PBKDF2 + HMAC)
  stats.py               Statistik + Zeitstrahl
  i18n.py                Sprachpakete (Deutsch/Englisch)
  themes.py              12 Designs, 5 Kartenstile, Beziehungs-Visuals & Seitenformate
tests/test_core.py       Unit-Tests
examples/                Beispiel-Stammbaum (Musterfamilie)
```

## Tests

```bash
python -m unittest discover -s tests -v
```
