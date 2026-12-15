# Gideon's Stammbaum

Windows-Desktop-Software zum einfachen Erfassen, Gestalten und Drucken des eigenen Familienstammbaums.

## Installation unter Windows (empfohlen)

1. Im Bereich **[Releases](../../releases)** die neueste Datei **`Gideons-Stammbaum-Setup-1.9.0.exe`** herunterladen.
2. Doppelklicken und dem Installations-Assistenten folgen (keine Python-Installation und standardmäßig keine Administratorrechte nötig).
3. Über das Startmenü oder die Desktop-Verknüpfung starten.

Alternativ steht im Release auch eine **Portable-ZIP-Version** bereit (einfach entpacken und `GideonsStammbaum.exe` starten).

## Neu in Version 1.9.0

- **🔍 KI-Recherche (fehlende Daten finden & prüfen)**:
  - Neuer 3-Tab-Dialog **„🔍 KI-Recherche (fehlende Daten suchen)…“** (über *KI-Assistent*, *Werkzeuge*, Werkzeugleiste sowie als 1-Klick-Button direkt im Personen-Inspektor) mit automatischer **Lücken-Übersicht** (fehlende Lebensdaten, Orte, Beruf, Eltern), optionalem **Zusatzhinweis** und wählbarem Familienkontext.
  - **Prompt für beliebige KI (Copy & Paste)**: Erzeugt live einen strukturierten deutschen Recherche-Prompt inkl. Anti-Halluzinations- & Quellenregeln und kompaktem JSON-Schema zum Einfügen in ChatGPT, Claude, Gemini, Perplexity oder Mistral.
  - **Angebundene KI direkt aus der App**: Startet die Recherche per 1-Klick über den konfigurierten KI-Anbieter (Mistral / Gemini / Antigravity) im Hintergrund-Thread mit Fortschrittsbalken & Laufzeitanzeige und lädt die Ergebnisse direkt in die Prüfansicht.
  - **Sicherer Import mit Überschreibschutz & Undo**: Strukturierte Vorschau aller gefundenen Personendaten, Ereignisse, neuen Verwandten (Eltern, Partner, Kinder, Geschwister) und Archiv-Tipps mit Konfidenz-Ampel (`🟢 sicher` / `🟡 wahrscheinlich` / `🔴 unsicher`), Quellenangabe, optionaler Sicherung der Quellenhinweise in den Notizen (`[KI-Recherche] Quelle: …`) und vollem Rückgängig/Undo. Bestehende Werte werden niemals automatisch überschrieben (`⚠️ Überschreibt vorhandenen Wert`, standardmäßig abgewählt).
  - **1-Klick Archiv-Suche**: Direkt-Links mit vorausgefüllten Suchparametern für **FamilySearch**, **CompGen / GEDBAS**, **Matricula Online**, **Archion**, **Find a Grave** und **Wikipedia (DE)**.

## Neu in Version 1.8.0

- **Partnerschaften verwalten & leere Einträge löschen**:
  - Neuer Dialog **„Partnerschaften verwalten…“** (über *Bearbeiten*, *Werkzeuge*, den *Familie*-Inspektor und die *Plausibilitätsprüfung*) zeigt alle Partnerschaften inkl. leerer oder partnerloser Einträge (`[LEER]`, `[OHNE PARTNER]`) mit direktem **„🗑 Partnerschaft löschen“**-Button (Personen bleiben erhalten, inkl. Rückgängig/Undo).
  - Ein-Klick-Bereinigung **„✨ Leere Partnerschaften bereinigen“** im Inspektor, in der Plausibilitätsprüfung und im Partnerschaften-Dialog entfernt verwaiste, kinderlose Partnerschaften sicher.
  - Automatische Vermeidung neuer leerer Partnerschaften beim Löschen von Personen oder Lösen des letzten Kindes sowie gezielte Warnungen in der Plausibilitätsprüfung.
- **Wählbare Buchformate für PDF- & HTML-Familienbuch**:
  - 8 vorkonfigurierte Buchformate direkt im Druck- & Familienbuch-Dialog wählbar: **A4 Querformat**, **A4 Hochformat**, **A5 Hochformat**, **A5 Querformat**, **A3 Großformat**, **Fotobuch Quadratisch (210 × 210 mm)** sowie **US Letter Quer- & Hochformat** (zusätzlich zu Posterformaten und benutzerdefinierten mm-Maßen).
  - Exakte PDF-Seitenmaße (`/MediaBox`) und formatangepasstes `@page`-Drucklayout im HTML-Familienbuch.
- **Dynamisches, immer lesbares Stammbaum-Layout**:
  - Intelligente Seitenanpassung komprimiert zuerst Abstände mehrstufig, bevor Schrift verkleinert wird, und garantiert eine lesbare Mindestschriftgröße im PDF-Export (keine unleserliche Mikroschrift).
  - Formatabhängige, layout-verifizierte Seitenaufteilung passt die Dichte automatisch an das gewählte Buchformat an (z. B. kompaktes A5 vs. großes A3) – wählbar zwischen *Dynamisch lesbar auf Seiten aufteilen (empfohlen)*, *Alles optimal auf eine Seite anpassen*, *Nach Generationen aufteilen* und *Poster-Kacheln*.

## Neu in Version 1.7.0

- **Botanisches Heritage-Artwork & App-Icon-Set (`assets/`)**: 7 abgestimmte Illustrationen – neues App-Icon (`icon.ico` / `icon.png`), Familienwappen (`crest.png`), Aquarell-Willkommensbanner (`gui_banner.png`), Kupferstich-Lebensbaum-Wasserzeichen (`tree_watermark.png`), gespiegelte Eck-Ornamente (`corner_ornament.png`) und Buchdeckel-Medaillon (`book_cover_art.png`) – mit automatischem Fallback und vollständiger Bündelung im Windows-Installer.
- **GUI-Update („Familienatelier“)**: Wappen-Header, gerahmtes Aquarell-Willkommensbanner mit Tastenkürzel-Karte, Tooltips für Werkzeugleisten-Menüs & Zoom, einheitliches Theme-Styling für alle Dialoge sowie umschaltbare Dekor-Ornamente (`🌿 Dekor`) und Übersichtskarte.
- **Anzeigen-Update (Stammbaum-Ansicht)**: Dezentes Lebensbaum-Wasserzeichen (auch für Dark-Mode-Themes eingefärbt), 4 gespiegelte botanische Eck-Ornamente, Wappen-Plakette, reichhaltige Personen-Hover-Tooltip-Karten sowie eine interaktive **Übersichtskarte (Minimap)** unten rechts mit Klick- und Zieh-Navigation.
- **Export-Update (PDF, SVG & HTML-Familienbuch)**: Erbstück-Qualität in PDF, SVG und dem neuen druckfertigen HTML-Familienbuch (`stammbaum/htmlexport.py`) mit illustriertem Deckblatt, eingebettetem SVG-Stammbaum, gespiegelten Eck-Ornamenten, Wasserzeichen, Wappen-Medaillon, PDF-Bild-Deduplizierung und weiterhin komplett ohne Software-Branding.
- **Mistral KI-Design Timeout-Fix**: Höhere Standard-Timeouts (90 s für Designvorschläge), automatische Wiederholungsversuche mit Backoff bei Timeouts/HTTP 429/5xx, kompakteres JSON-Schema mit `max_tokens`-Begrenzung, URL-Normalisierung sowie nicht-blockierender Hintergrund-Thread mit Fortschrittsbalken & Laufzeitanzeige im Dialog.
- **Technische Updates**: Gemeinsame PyInstaller/Dev-Ressourcenauflösung (`resource_path` / `asset_path` / `list_assets`), atomares Speichern (JSON & `.stammbaum.zip`), reparierte Ereignis-Bild-Auflösung beim Bundle-Import inkl. Zip-Bomb-Schutz, Erhalt von Trauversen in Teilbäumen & Mehrseiten-Splits, gehärtete & gecachte Datums-Sortierung (inkl. `ca.` / `um` / `vor` / `nach` / `~`), GEDCOM-Roundtrip für Sprüche & mehrzeilige Familiennotizen, Familienereignisse in Statistik/Zeitstrahl sowie erweiterte CI-Tests (inkl. Python 3.13 & Asset-Bündelungsprüfung).

## Neu in Version 1.6.1

- **Frei wählbares Kalenderjahr (`🎂 Kalender`)**: Im Geburtstags- & Jubiläums-Kalender kann nun ein beliebiges Jahr eingegeben oder per Schnellwahl (*Dieses Jahr* / *Nächstes Jahr*) gewählt werden – ideal, um schon heute einen Familienkalender für nächstes Jahr zu erstellen.
- **Jahresgenaue Wochentage, Alter & Jubiläen**: Sowohl die Kalender-Ansichten im Dialog als auch der **druckbare HTML-Wandkalender** (inkl. kurzem Wochentag `Mo`–`So` an jedem Datum) und der **`.ics`-Kalenderexport** berechnen Alter, Hochzeitsjubiläen und Startdatum exakt für das gewählte Kalenderjahr.

## Neu in Version 1.6.0

- **Gemütliches & intuitives „Familienatelier“ (Storybook GUI)**:
  - Zweizeilige Studio-Werkzeugleiste mit **Live-Farbvorschau** (*Theme-Swatch*) direkt neben der Design-Auswahl, Schnellzugriff **📖 Familienbuch** (1-Klick zur illustrierten HTML-Familienchronik), konsolidiertem **🖼 Hintergrund ▾**-Menü und erklärenden Tooltips.
  - Herzliche **Willkommens-Ansicht** im leeren Zustand (*Familienatelier* mit Direktstart für Beispiel-Familie, erste Person oder Datei öffnen).
  - Modernisierter **Personen-Inspektor** mit rundem Porträt-Medaillon bzw. Pastell-Monogramm, Lebensdaten- & Ereignis-Chips, Direkt-Schnellaktionen, klar gruppierten Abschnitten und Doppelklick-Bearbeitung für Ereignisse.
- **Verspieltere, gemütliche Baum-Ansicht (Canvas)**:
  - Warmer Bilderbuch-Rahmen mit Ziernaht (bei *Chronik & Aquarell* weiterhin mit präzisen scharfen Ecken), schwebendes Familien-Banner über dem Stammbaum sowie liebevoll verfeinerte Dekor-Artworks (u. a. pastellfarbene **Wimpelkette** bei *Festlich*, goldene **Mondsichel** & Sternbilder bei *Nachthimmel*, wilde **Blütensträuße** bei *Floral* und Blätterdach/Wurzeln bei *Botanisch*).
  - **Runde Porträt-Medaillons** bzw. zweifach umrandete Pastell-Monogramme, warme Serif-Namen, dezente Story-Badges (`❝` / `🖼` / `✎`), organische **Zweig-Knospen** an Verästelungen, weiche **Herz-Paar-Pills**, Pill-Legende und sanftes **Hover-Highlight**.
- **Bilder & Verse direkt auf den einzelnen Familienseiten (PDF-Buch & HTML-Chronik)**:
  - Im PDF-Druck (*Intelligentes Familienbuch* & *Generationen*, im Druckdialog optional zu-/abschaltbar) sowie in der **HTML-Familienchronik** erscheinen Trauverse, Ereignis-Sprüche (z. B. Tauf- oder Konfirmationsspruch) und Polaroid-Fotos direkt auf der jeweiligen Familienseite.
  - Erinnerungen, die keinen Platz mehr auf einer Familienseite finden, werden im PDF automatisch auf zusätzlichen **Familienalbum-Seiten** am Buchende angehängt – alle Seitenverweise (`→ S. 2`) bleiben exakt erhalten.
- **Gemütlichere Exporte (PDF, SVG, HTML-Chronik & Geburtstagskalender)**:
  - Warme Serif-Typografie (`Times` in PDF, `Georgia` in SVG/GUI), weiche Schatten, runde Porträt-Ausschnitte in PDF & SVG, Polaroid-Karten & Kapitel-Leiste in der HTML-Chronik sowie ein **saisonal gestalteter HTML-Geburtstagskalender** (`❄️` Winter, `🌸` Frühling, `☀️` Sommer, `🍂` Herbst).
- **2 neue Themes *Bilderbuch* & *Kuschelig* (jetzt 17 Designs)**:
  - ***Bilderbuch*** ist das neue Standard-Theme (warmes Papier `#FBF4E6`, Salbeigrün, Terrakotta, abgerundete Banner-Karten & botanisches Artwork); ***Kuschelig*** ergänzt ein warmes florales Doppelrahmen-Design.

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
  **Trauvers** hinterlegt werden. Sprüche & Bilder erscheinen direkt auf den
  Familienseiten der **HTML-Familienchronik** und des **PDF-Familienbuchs** (inkl.
  angehängter Familienalbum-Seiten) und landen über das Medien-Bundle automatisch im `.stammbaum.zip`.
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
  erscheint als **rundes Porträt-Medaillon** (oder ohne Foto als charmanter runder
  Pastell-Monogramm-Avatar) in App, Inspektor, PDF und SVG.
- **17 künstlerische Designs, 5 Kartenstile & 7 Poster-Artworks (inkl. Dark Mode)**:
  ***Bilderbuch*** (neuer Standard), ***Kuschelig***, *Klassisch, Modern, Natur, Elegant,
  Pergament, Ozean, Königlich, Aquarell, Nachthimmel, Kirschblüte, Bauhaus, Antik-Urkunde,
  Lebensbaum, Familienfest* und ***Chronik & Aquarell*** (Design-System: warmes
  Archivpapier `#FCF9F2`, Sepia-Tinte, Salbeigrün, Terrakotta-Akzent, scharfe Ecken,
  Aquarell-Vignetten; die HTML-Familienchronik nutzt dann Bodoni Moda / Crimson Pro /
  Spline Sans Mono) – mit Bilderbuch-Zierrahmen, abgerundeten (oder bei *Chronik & Aquarell*
  scharfen) Karten, geschwungenen oder rechtwinkligen Linien, vollständig abgestimmter
  App-Oberfläche („Familienatelier“) sowie frei wählbarer Hintergrundfarbe oder eigenem Hintergrundbild.
- **4 dynamische Layouts & 5 Ansichten**: *Klassisch*, *Lebensbaum*, *Kompakt quer* und
  *Fächer / Kreis-Stammbaum*, kombinierbar mit Gesamter Stammbaum, Nachfahren, Vorfahren,
  **Sanduhr-Ansicht (Vorfahren + Nachfahren ab Auswahl)** und Nebenzweig.
- **Druck / Export als PDF, SVG & HTML-Familienchronik**:
  - **Intelligentes Familienbuch** (Übersicht + Zweig-Seiten mit `→ S. …`-Verweisen,
    optional inkl. **Bildern & Versen direkt auf den Familienseiten** sowie angehängten
    **Familienalbum-Seiten**), **Generationen-Aufteilung**, **1-Seiten-Poster (A0–A3)**,
    **Poster-Kacheln mit Schnittmarken**, Buchformate (A4/A5/US-Letter) oder **beliebiges
    Format in mm** mit automatischer Querformat-Erkennung, eigenem Titel, Motto, Dekor-Artwork und Linienstil.
  - Druckfertiges **HTML-Familienchronik-Buch** (1-Klick über **📖 Familienbuch**) mit
    Deckblatt, Inhaltsverzeichnis, Kapitel-Leiste, reich gestalteten **Familienseiten**
    (inkl. Trauvers, Ereignis-Sprüchen & Polaroid-Fotos), Personenkarten und illustriertem Zeitstrahl.
- **Analyse-Werkzeuge**:
  - **Verwandtschaftsrechner**: Berechnet den Verwandtschaftsgrad beliebiger zwei
    Personen inkl. klickbarem Verbindungspfad.
  - **Plausibilitätsprüfung**: Erkennt Datumsfehler, ungewöhnliche Eltern-Alter,
    mögliche Duplikate und isolierte Personen (Doppelklick springt zur Person).
  - **Geburtstags- & Jubiläumskalender**: Zeigt anstehende Geburtstage und
    Hochzeitsjubiläen (inkl. Namen wie Silber-/Goldhochzeit) mit **saisonalem, druckbarem
    HTML-Geburtstagskalender** (`❄️`/`🌸`/`☀️`/`🍂`) und **`.ics`-Export**.
- **KI-Assistent (Mistral / Gemini / Antigravity + Offline-Designgenerator)**:
  - **KI-Recherche**: Erkennt fehlende Daten einer Person, erzeugt einen strukturierten Recherche-Prompt für beliebige KIs (oder startet die angebundene KI direkt), importiert Ergebnisse selektiv mit Überschreibschutz, Quellen-Notizen & Undo und bietet 1-Klick-Archivlinks (FamilySearch, CompGen, Matricula, Archion, Find a Grave, Wikipedia).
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
assets/                  App-Icons & botanische Heritage-Illustrationen (icon.ico/png, crest, gui_banner, tree_watermark, corner_ornament, book_cover_art)
packaging/installer.iss  Inno-Setup-Skript für den Windows-Installer
stammbaum/
  __init__.py            Version, App-Metadaten & gemeinsame PyInstaller/Dev-Ressourcenauflösung
  app.py                 Tkinter-GUI (Familienatelier, Karte mit Minimap & Dekor, 17 Themes, 4 Layouts, KI-Design, KI-Recherche, Tab-Editor, Dialoge)
  model.py               Datenmodell, flexible Beziehungen, Teilbaum-Filter & atomares JSON-Speichern
  layout.py              Klassisch-, Lebensbaum-, Horizontal-, Radial-, Ahnen- & Sanduhr-Layout + Seiten-Splitter
  pdfexport.py           PDF- & SVG-Export (Familienbuch mit Bildern/Versen & Familienalbum, Generationen, Poster, Kacheln, Heritage-Artwork, Kurven)
  htmlexport.py          Druckfertiges HTML-Familienbuch mit illustriertem Deckblatt, Inline-SVG-Baum & Polaroid-Karten
  analysis.py            Verwandtschaftsrechner, Plausibilitätsprüfung & saisonaler Geburtstagskalender
  ai_assistant.py        KI-Bridge (Mistral/Gemini/Antigravity mit Retry/Backoff), KI-Designvorschlag & HTML-Familienchronik
  ai_research.py         KI-Recherche-Engine (Lücken-Scanner, Prompt-Builder, JSON-Parser mit Überschreibschutz, selektiver Import & Archiv-Links)
  bundle.py              Portables Medien-Paket (.stammbaum.zip) Export & Import (inkl. Ereignis-Bilder & Zip-Bomb-Schutz)
  gedcom.py              GEDCOM-Import/Export (inkl. Beziehungs-/Kind-Typen & Verse)
  crypto.py              Kennwortschutz (PBKDF2 + HMAC)
  stats.py               Statistik + Zeitstrahl
  i18n.py                Sprachpakete (Deutsch/Englisch)
  themes.py              17 Designs, Theme-Tokens, 5 Kartenstile, 7 Artworks, 4 Layouts, Custom-Themes & Seitenformate
tests/                   Unit-Tests (test_core.py, test_ai_assistant.py, test_ai_research.py, test_export_update.py, test_tech_updates.py, test_family_cleanup.py, test_book_export.py)
examples/                Beispiel-Stammbaum (Musterfamilie)
```

## Tests

```bash
python -m unittest discover -s tests -v
```
