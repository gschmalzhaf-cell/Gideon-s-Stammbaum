# Gideon's Stammbaum

Windows-Desktop-Software zum einfachen Erfassen, Gestalten und Drucken des eigenen Familienstammbaums.

## Installation unter Windows (empfohlen)

1. Im Bereich **[Releases](../../releases)** die neueste Datei **`Gideons-Stammbaum-Setup-1.2.0.exe`** herunterladen.
2. Doppelklicken und dem Installations-Assistenten folgen (keine Python-Installation und standardmäßig keine Administratorrechte nötig).
3. Über das Startmenü oder die Desktop-Verknüpfung starten.

Alternativ steht im Release auch eine **Portable-ZIP-Version** bereit (einfach entpacken und `GideonsStammbaum.exe` starten).

## Neu in Version 1.2.0

- **Modernes, vollständig Theme-gesteuertes UI (inkl. Dark Mode)**: Die gesamte
  Programmoberfläche (Werkzeugleiste, Editor-Seitenleiste, Tabs, Eingabefelder,
  Buttons, Status- und Legendenleiste) passt sich dynamisch an alle 12 Designs an –
  einschließlich echtem Dark Mode bei *Modern* und *Nachthimmel*.
- **Erweiterte Namensfelder & Namensänderungen**: Rufname/Vorname, **Weitere Vornamen**,
  optionaler **Geburtsvorname / früherer Vorname** (`ehem. …`), **Geburtsname** als
  primärer Standard-Nachname sowie optionaler **abweichender aktueller Familienname**
  (`geb. …`) – sichtbar auf Karten, im PDF/SVG-Export, in der HTML-Chronik und in GEDCOM.
- **Verbesserte Mehrfach-Partnerschaften / 2. Ehe**: Klare Nummerierung aller
  Partnerschaften, eigene `+ Kind`-Aktion je Partnerschaft, gezielter Auswahldialog
  beim Hinzufügen eines Kindes bei mehreren Ehen sowie saubere Darstellung von 2, 3
  oder mehr Partnerschaften nebeneinander ohne Linien-Kollisionen.
- **Zwillinge & Mehrlinge**: Direkte Funktion `+ Zwilling hinzufügen` (Editor &
  Kontextmenü), Mehrlings-Verwaltung pro Familie (`Zwillinge…`), gemeinsame
  Chevron-Spitze (`⋀`) mit `Zwillinge`/`Drillinge`-Badge auf Karte & PDF/SVG,
  Erkennung im Verwandtschaftsrechner und Plausibilitätsprüfung.

## Start aus dem Quellcode (Entwickler)

```powershell
pip install -r requirements.txt
python main.py
# oder ohne Konsolenfenster:
pythonw main.py
```

*(Auch ohne Pillow lauffähig – dann unterstützt Tkinter standardmäßig PNG/GIF-Bilder.)*

## Funktionen

- **Stammbaum erfassen**: Personen mit Rufname/Vorname, **weiteren Vornamen**,
  optionalem **Geburtsvorname** (`ehem. …`), **Geburtsname** (Standard-Nachname),
  optionalem **abweichendem Familiennamen** (`geb. …`), Titel, Spitzname, Geschlecht,
  Geburts-/Sterbedatum und -ort, Notizen und beliebig vielen weiteren Ereignissen
  (Hochzeit, Scheidung, Adoption, Umzug, Beruf …).
- **Flexible Eltern-, Mehrfachehen- & Zwillingsverwaltung**:
  - Beliebige zwei (oder ein) Elternteile pro Kind zuordnen – **auch unverheiratete
    Eltern**, Patchwork-Familien, **2./3. Ehe**, Alleinerziehende sowie **Adoptiv-,
    Pflege- und Stiefkinder** (`Eltern festlegen / ändern…` im Editor & Kontextmenü).
  - **Zwillinge & Mehrlinge** mit gemeinsamer Chevron-Linie (`⋀`), Badge und
    automatischer Berücksichtigung in Layout, Export, Verwandtschaftsrechner & GEDCOM.
  - Beziehungsarten pro Partnerschaft: *Verheiratet (`oo`)*, *Unverheiratet / Eltern (`♥`)*,
    *Lebenspartnerschaft (`∞`)*, *Geschieden (`o|o`)*, *Getrennt (`o/o`)* und *Verwitwet (`†`)*
    mit eigener Linienart, Farbcodierung und Legende.
  - Vorhandene Personen nachträglich als Partner oder Kinder verknüpfen.
- **Foto je Person**: JPG, PNG, GIF, BMP, WEBP als Foto hinterlegen – sichtbar
  im Editor, auf der Stammbaum-Karte, in der HTML-Chronik und im PDF-Ausdruck.
- **12 künstlerische Designs & 5 Kartenstile (inkl. Dark Mode)**: *Klassisch, Modern,
  Natur, Elegant, Pergament, Ozean, Königlich, Aquarell, Nachthimmel, Kirschblüte,
  Bauhaus* und *Antik-Urkunde* mit individuellen Kartenstilen (`classic`, `modern`,
  `double_border`, `banner`, `ornate`), vollständig abgestimmter App-Oberfläche sowie
  frei wählbarer Hintergrundfarbe oder eigenem Hintergrundbild.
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
