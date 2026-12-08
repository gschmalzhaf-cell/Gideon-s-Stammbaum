"""Sprachumschaltung (Deutsch/Englisch) für die Oberfläche."""

from __future__ import annotations

STRINGS = {
    "de": {
        "app_title": "Gideon's Stammbaum",
        "file": "Datei", "new": "Neu", "open": "Öffnen…", "save": "Speichern",
        "save_as": "Speichern unter…", "save_encrypted": "Verschlüsselt speichern…",
        "import_gedcom": "GEDCOM importieren…", "export_gedcom": "GEDCOM exportieren…",
        "quit": "Beenden",
        "view": "Ansicht", "search": "Suche / Personenliste…", "timeline": "Zeitstrahl…",
        "statistics": "Statistik…",
        "add": "Hinzufügen", "add_person": "+ Person", "add_partner": "+ Partner",
        "add_child": "+ Kind", "add_parent": "+ Elternteil", "delete": "Löschen",
        "design": "Design:", "bg_color": "Hintergrundfarbe…", "bg_image": "Hintergrundbild…",
        "bg_reset": "Hintergrund zurücksetzen", "view_label": "Ansicht:", "apply": "Anwenden",
        "print_export": "Drucken / Export (PDF)…",
        "edit_person": "Person bearbeiten", "click_hint": "Person auf der Karte anklicken\nor „+ Person“ verwenden.",
        "given_names": "Vornamen", "birth_name": "Geburtsname", "surname": "Familienname",
        "title": "Titel", "nickname": "Spitzname", "gender": "Geschlecht",
        "birth_date": "Geburtsdatum", "birth_place": "Geburtsort",
        "death_date": "Sterbedatum", "death_place": "Sterbeort",
        "photo": "Bild (PNG/GIF)", "choose_photo": "Bild auswählen…",
        "notes": "Notizen", "events": "Ereignisse", "add_event": "+ Ereignis",
        "remove_event": "− Ereignis", "documents": "Dokumente / Urkunden",
        "add_document": "+ Dokument", "remove_document": "− Dokument",
        "apply_changes": "Änderungen übernehmen",
        "ready": "Bereit", "new_tree": "Neuer Stammbaum angelegt",
        "loaded": "Geladen", "saved": "Gespeichert", "selected": "Ausgewählt",
        "persons_in_view": "Person(en) in der Ansicht",
        "language": "Language / Sprache",
    },
    "en": {
        "app_title": "Gideon's Family Tree",
        "file": "File", "new": "New", "open": "Open…", "save": "Save",
        "save_as": "Save as…", "save_encrypted": "Save encrypted…",
        "import_gedcom": "Import GEDCOM…", "export_gedcom": "Export GEDCOM…",
        "quit": "Quit",
        "view": "View", "search": "Search / person list…", "timeline": "Timeline…",
        "statistics": "Statistics…",
        "add": "Add", "add_person": "+ Person", "add_partner": "+ Partner",
        "add_child": "+ Child", "add_parent": "+ Parent", "delete": "Delete",
        "design": "Design:", "bg_color": "Background color…", "bg_image": "Background image…",
        "bg_reset": "Reset background", "view_label": "View:", "apply": "Apply",
        "print_export": "Print / Export (PDF)…",
        "edit_person": "Edit person", "click_hint": "Click a person on the map\nor use “+ Person”.",
        "given_names": "Given names", "birth_name": "Birth name", "surname": "Surname",
        "title": "Title", "nickname": "Nickname", "gender": "Gender",
        "birth_date": "Birth date", "birth_place": "Birth place",
        "death_date": "Death date", "death_place": "Place of death",
        "photo": "Photo (PNG/GIF)", "choose_photo": "Choose photo…",
        "notes": "Notes", "events": "Events", "add_event": "+ Event",
        "remove_event": "− Event", "documents": "Documents / records",
        "add_document": "+ Document", "remove_document": "− Document",
        "apply_changes": "Apply changes",
        "ready": "Ready", "new_tree": "New family tree created",
        "loaded": "Loaded", "saved": "Saved", "selected": "Selected",
        "persons_in_view": "person(s) in view",
        "language": "Language / Sprache",
    },
}

_current = "de"


def set_language(lang: str) -> None:
    global _current
    if lang in STRINGS:
        _current = lang


def get_language() -> str:
    return _current


def tr(key: str) -> str:
    return STRINGS[_current].get(key, STRINGS["de"].get(key, key))
