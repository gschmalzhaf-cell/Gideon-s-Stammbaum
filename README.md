# Gideon's Stammbaum

Windows-Desktop-Software zum einfachen Erfassen, Gestalten und Drucken des eigenen Familienstammbaums.

## Installation unter Windows (empfohlen)

1. Im Bereich **[Releases](../../releases)** die neueste Datei **`Gideons-Stammbaum-Setup-1.5.2.exe`** herunterladen.
2. Doppelklicken und dem Installations-Assistenten folgen (keine Python-Installation und standardmäßig keine Administratorrechte nötig).
3. Über das Startmenü oder die Desktop-Verknüpfung starten.

Alternativ steht im Release auch eine **Portable-ZIP-Version** bereit (einfach entpacken und `GideonsStammbaum.exe` starten).

## Neu in Version 1.5.2

- **Neues Design-System „Chronik & Aquarell“** (15. Theme, direkt in der Werkzeugleiste wählbar):
  warmes Archivpapier (`#FCF9F2`), Sepia-Tinte (`#2A231D`), botanisches Salbeigrün (`#51634F`),
  Terrakotta-Akzent (`#A04028`), feine Haarlinien und **scharfe Ecken** statt Rundungen –
  mit Aquarell-Vignetten und fließenden Verbindungslinien in Kartenansicht, PDF und SVG.
  Die **HTML-Familienchronik** nutzt im passenden Theme die Typografie des Design-Systems:
  **Bodoni Moda** (Titel), **Crimson Pro** (Fließtext) und **Spline Sans Mono** mit
  `tabular-nums` für Lebensdaten, Badges und Archiv-Signaturen.

## Neu in Version 1.5.1

- **Trauvers pro Partnerschaft**: In jeder Ehe-Box im Editor kann ein Trauvers / Spruch zur Hochzeit hinterlegt werden (erscheint als Zitat in der HTML-Familienchronik).
- **Spruch/Vers & Bilder pro Ereignis**: Ereignisse (inkl. neuer Typen *Konfirmation* und *Lebensweisheit*) unterstützen jetzt einen Spruch/Vers (z. B. Taufspruch, Konfirmationsspruch, Lebensweisheit) und beliebig viele Bilder – direkt im Ereignis-Dialog (neu mit „Ereignis bearbeiten…“), als ❝/🖼 in der Ereignisliste, als Zitat + Thumbnails in der Familienchronik und automatisch im portablen Medien-Bundle (`.stammbaum.zip`).
- **CI auf Node.js 24 aktualisiert** (`checkout@v6`, `setup-python@v6`, `upload-artifact@v5`) – keine Deprecation-Warnungen mehr.

## Neu in Version 1.5.0

- **Dynamischere Ansicht**: Sanfte Einblend-Animation beim Neuzeichnen des Baums (abschaltbar über **✨ Animationen** in der Werkzeugleiste).
- **KI-Designvorschlag einfügen**: Im KI-Design-Dialog kann ein extern erstellter Designvorschlag (JSON aus dem KI-Chat) per Copy & Paste eingefügt und direkt in der Vorschau geprüft sowie übernommen werden (**📋 Einfügen & übernehmen**).
- **Neues Poster-Artwork „Festlich“**: Konfetti & Funkeln – deterministisch aus dem Familien-Monogramm generiert – für die Kartenansicht, PDF, SVG und den Druck.
- **Verbindungslinien klar erkennbar**: Alle Linien (Ansicht, PDF, SVG) erhalten einen hellen Halo und stechen so zuverlässig vom Hintergrund und von Karten ab.
- **Hochzeitsdatum, Zwillinge & Relations-Badges immer sichtbar**: Die Badges (`oo 12.06.1974`, „Zwillinge“, „adopt.“ …) werden in Ansicht, PDF und SVG erst nach allen Personenkarten gezeichnet und können nicht mehr verdeckt werden. Inhalte von Checkboxen im Editor (z. B. Geburtsvorname, aktueller Familienname) scrollen automatisch in den sichtbaren Bereich.
- **Kein Software-Name in Ausdrucken & Exporten**: PDF, SVG, HTML-Familienchronik, Geburtstagskalender (`.ics` & HTML) und GEDCOM-Export erscheinen ohne Produktnamen; Standard-Titel im Druckdialog ist „Familienstammbaum“.

## Neu in Version 1.4.0

- **Komfortables Mausrad-Scrollen im gesamten Editor**: Alle drei Editor-Tabs (*Person*, *Familie & Ereignisse*, *Foto & Dokumente*) scrollen jetzt flüssig per Mausrad – auch wenn der Mauszeiger direkt über Eingabefeldern, Rahmen oder Buttons liegt, ohne mehrzeilige Textfelder oder den Karten-Zoom zu stören.
- **Geburtstagsliste & druckbarer Geburtstagskalender (`🎂 Kalender`)**: Neuer Schnellzugriff direkt in der Werkzeugleiste mit 2-Tab-Ansicht (*Nächste Geburtstage & Jubiläen* sowie *Jahres-Geburtstagsliste Januar – Dezember* inkl. Option für Verstorbene/Gedenktage), **druckbarem HTML-Geburtstagskalender** im gewählten Design sowie **`.ics`-Kalenderexport** für Outlook, Apple und Google Kalender.
- **Chronologische Kindersortierung & klare Abstammungslinien**: Kinder werden sowohl im Baum als auch in den Partnerschaftskarten des Editors automatisch von ältestem nach jüngstem Kind sortiert dargestellt.

## Neu in Version 1.3.0

- **4 dynamische Layout-Stile (statt starrer Rechteck-Gitter)**: Direkt in der Werkzeugleiste
  und im Druckdialog wählbar – *Klassisch (oben → unten)*, *Lebensbaum (Wurzeln unten → Krone oben)*,
  *Kompakt quer (links → rechts, ideal für Hochformat)* und *Fächer / Kreis-Stammbaum* (radial,
  garantiert überlappungsfrei).
- **14 künstlerische Designs & verspielte Darstellung**: Zwei neue organische Themen
  (*Lebensbaum* und *Familienfest*), sanft abgerundete Karten, runde Pastell-Monogramm-Avatare
  ohne Foto, geschwungene Bézier-Verbindungslinien, lesbare Hochzeitsdaten-Pills (`oo 12.06.1974`)
  sowie 6 Poster-Artworks (*Botanisch, Aquarell, Floral, Vintage, Sternenhimmel, Minimal*).
- **KI-Designvorschlag (nach Familienname)**: Erstellt per Klick (`🎨 KI-Design`) ein
  individuelles Farb-, Dekor-, Motto- und Layout-Konzept – inspiriert von den Familiennamen,
  Orten und dem gewünschten Anlass. Funktioniert sowohl mit KI-Modell (Mistral/Gemini/Antigravity)
  als auch sofort offline!
- **Intelligenter Mehrseiten-Druck & Familienbuch-Export**: Automatische Querformat-Wahl bei
  breiten Bäumen, *Intelligentes Familienbuch* (Übersichtsseite + einzelne Zweig-Seiten mit
  Seitenverweisen `→ S. 2`), Generationen-Aufteilung (2 Generationen/Seite) sowie
  Poster-Kacheln mit Schnittmarken (`+`) zum passgenauen Zusammenkleben.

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
  (Geburt, Taufe, **Konfirmation**, Hochzeit, Scheidung, Adoption, Umzug, Beruf,
  **Lebensweisheit** …) – je Ereignis optional mit **Spruch/Vers** (z. B. Taufspruch,
  Konfirmationsspruch) und **beliebig vielen Bildern**. Verheirateten Paaren kann ein
  **Trauvers** hinterlegt werden. Sprüche & Bilder erscheinen in der HTML-Familienchronik
  und landen über das Medien-Bundle automatisch im `.stammbaum.zip`.
- **Flexible Eltern-, Mehrfachehen- & Zwillingsverwaltung**:
  - Beliebige zwei (oder ein) Elternteile pro Kind zuordnen – **auch unverheiratete
    Eltern**, Patchwork-Familien, **2./3. Ehe**, Alleinerziehende sowie **Adoptiv-,
    Pflege- und Stiefkinder** (`Eltern festlegen / ändern…` im Editor & Kontextmenü).
  - **Zwillinge & Mehrlinge** mit gemeinsamer Chevron-Linie (`⋀`), Badge und
    automatischer Berücksichtigung in Layout, Export, Verwandtschaftsrechner & GEDCOM.
  - Beziehungsarten pro Partnerschaft: *Verheiratet (`oo`)*, *Unverheiratet / Eltern (`♥`)*,
    *Lebenspartnerschaft (`∞`)*, *Geschieden (`o|o`)*, *Getrennt (`o/o`)* und *Verwitwet (`†`)*
    mit eigener Linienart, Farbcodierung, vollen Hochzeitsdaten-Pills und Legende.
  - Vorhandene Personen nachträglich als Partner oder Kinder verknüpfen.
- **Foto & Monogramm-Avatar je Person**: JPG, PNG, GIF, BMP, WEBP als Foto hinterlegen –
  ohne Foto erscheint automatisch ein charmanter runder Pastell-Monogramm-Avatar auf Karte,
  PDF und SVG.
- **15 künstlerische Designs, 5 Kartenstile & 7 Poster-Artworks (inkl. Dark Mode)**:
  *Klassisch, Modern, Natur, Elegant, Pergament, Ozean, Königlich, Aquarell, Nachthimmel,
  Kirschblüte, Bauhaus, Antik-Urkunde, Lebensbaum, Familienfest* und das neue
  ***Chronik & Aquarell*** (Design-System: warmes Archivpapier `#FCF9F2`, Sepia-Tinte,
  Salbeigrün, Terrakotta-Akzent, scharfe Ecken, Aquarell-Vignetten; die HTML-Familienchronik
  nutzt dann Bodoni Moda / Crimson Pro / Spline Sans Mono) – mit abgerundeten
  Karten, geschwungenen oder rechtwinkligen Linien, vollständig abgestimmter App-Oberfläche
  sowie frei wählbarer Hintergrundfarbe oder eigenem Hintergrundbild.
- **4 dynamische Layouts & 5 Ansichten**: *Klassisch*, *Lebensbaum*, *Kompakt quer* und
  *Fächer / Kreis-Stammbaum*, kombinierbar mit Gesamter Stammbaum, Nachfahren, Vorfahren,
  **Sanduhr-Ansicht (Vorfahren + Nachfahren ab Auswahl)** und Nebenzweig.
- **Druck / Export als PDF, SVG & HTML-Familienchronik**:
  - **Intelligentes Familienbuch** (Übersicht + Zweig-Seiten mit `→ S. …`-Verweisen),
    **Generationen-Aufteilung**, **1-Seiten-Poster (A0–A3)**, **Poster-Kacheln mit
    Schnittmarken**, Buchformate (A4/A5/US-Letter) oder **beliebiges Format in mm**
    mit automatischer Querformat-Erkennung, eigenem Titel, Motto, Dekor-Artwork und Linienstil.
  - Druckfertiges **HTML-Familienchronik-Buch** mit Deckblatt, Inhaltsverzeichnis,
    Personenkarten und Zeitstrahl.
- **Analyse-Werkzeuge**:
  - **Verwandtschaftsrechner**: Berechnet den Verwandtschaftsgrad beliebiger zwei
    Personen inkl. klickbarem Verbindungspfad.
  - **Plausibilitätsprüfung**: Erkennt Datumsfehler, ungewöhnliche Eltern-Alter,
    mögliche Duplikate und isolierte Personen (Doppelklick springt zur Person).
  - **Geburtstags- & Jubiläumskalender**: Zeigt anstehende Geburtstage und
    Hochzeitsjubiläen (inkl. Namen wie Silber-/Goldhochzeit).
- **KI-Assistent (Mistral / Gemini / Antigravity + Offline-Designgenerator)**:
  - **KI-Designvorschlag**: Schlägt passend zu Familiennamen, Orten und Anlass ein
    maßgeschneidertes Design mit Farbpalette, Motto, Monogramm und Layout vor (online mit
    KI oder sofort offline).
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
  app.py                 Tkinter-GUI (Karte, 14 Themes, 4 Layouts, KI-Design, Tab-Editor, Dialoge)
  model.py               Datenmodell, flexible Beziehungen, Teilbaum-Filter & JSON
  layout.py              Klassisch-, Lebensbaum-, Horizontal-, Radial-, Ahnen- & Sanduhr-Layout + Seiten-Splitter
  pdfexport.py           PDF- & SVG-Export (Familienbuch, Generationen, Poster, Kacheln, Artworks, Kurven)
  analysis.py            Verwandtschaftsrechner, Plausibilitätsprüfung & Kalender
  ai_assistant.py        KI-Bridge (Mistral/Gemini/Antigravity), KI-Designvorschlag & HTML-Familienchronik
  bundle.py              Portables Medien-Paket (.stammbaum.zip) Export & Import
  gedcom.py              GEDCOM-Import/Export (inkl. Beziehungs- & Kind-Typen)
  crypto.py              Kennwortschutz (PBKDF2 + HMAC)
  stats.py               Statistik + Zeitstrahl
  i18n.py                Sprachpakete (Deutsch/Englisch)
  themes.py              14 Designs, 5 Kartenstile, 6 Artworks, 4 Layouts, Custom-Themes & Seitenformate
tests/test_core.py       Unit-Tests
examples/                Beispiel-Stammbaum (Musterfamilie)
```

## Tests

```bash
python -m unittest discover -s tests -v
```
