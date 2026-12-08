"""KI-Assistent und Familienchronik-Export für Gideon's Stammbaum.

Verwendet ausschließlich die Python-Standardbibliothek (keine externen Pakete).
Unterstützt Mistral AI, Google Gemini sowie Antigravity / OpenAI-kompatible Endpunkte.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

from .model import EVENT_KINDS, GENDER_LABELS, Event, Family, FamilyTree, Person, date_sort_key
from .themes import ARTWORK_STYLES, DEFAULT_THEME, LAYOUT_STYLES, THEMES, get_theme

# ---------------------------------------------------------------------------
# Provider-Konfiguration
# ---------------------------------------------------------------------------

PROVIDERS: dict[str, dict[str, str]] = {
    "mistral": {
        "label": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1/chat/completions",
        "model": "mistral-small-latest",
        "env_var": "MISTRAL_API_KEY",
    },
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "model": "gemini-2.5-flash",
        "env_var": "GEMINI_API_KEY",
    },
    "antigravity": {
        "label": "Antigravity / OpenAI-kompatibel",
        "base_url": "http://localhost:8080/v1/chat/completions",
        "model": "gpt-4o-mini",
        "env_var": "ANTIGRAVITY_API_KEY",
    },
}

VALID_RELATION_TYPES = {
    "married",
    "unmarried",
    "partnership",
    "divorced",
    "separated",
    "widowed",
}

RELATION_TYPE_LABELS: dict[str, str] = {
    "married": "Verheiratet",
    "unmarried": "Unverheiratet",
    "partnership": "Partnerschaft",
    "divorced": "Geschieden",
    "separated": "Getrennt",
    "widowed": "Verwitwet",
}

_VIEW_LABELS: dict[str, str] = {
    "all": "Gesamter Stammbaum",
    "ancestors": "Vorfahren",
    "descendants": "Nachfahren",
    "branch": "Familienzweig",
}


@dataclass
class AIConfig:
    """Konfiguration für den KI-Anbieter."""

    provider: str = "mistral"
    api_key: str = ""
    base_url: str = ""
    model: str = ""

    def effective_provider(self) -> str:
        return self.provider if self.provider in PROVIDERS else "mistral"

    def effective_api_key(self) -> str:
        if self.api_key and self.api_key.strip():
            return self.api_key.strip()
        env_var = PROVIDERS[self.effective_provider()]["env_var"]
        return os.environ.get(env_var, "").strip()

    def effective_base_url(self) -> str:
        if self.base_url and self.base_url.strip():
            return self.base_url.strip()
        return PROVIDERS[self.effective_provider()]["base_url"]

    def effective_model(self) -> str:
        if self.model and self.model.strip():
            return self.model.strip()
        return PROVIDERS[self.effective_provider()]["model"]

    def has_api_key(self) -> bool:
        return bool(self.effective_api_key())

    def to_dict(self) -> dict[str, str]:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "AIConfig":
        provider = str(data.get("provider", "mistral"))
        if provider not in PROVIDERS:
            provider = "mistral"
        return AIConfig(
            provider=provider,
            api_key=str(data.get("api_key", "")),
            base_url=str(data.get("base_url", "")),
            model=str(data.get("model", "")),
        )


def _config_file_path() -> Path:
    if os.name == "nt" or sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / "GideonsStammbaum" / "ai_config.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "gideons_stammbaum" / "ai_config.json"


def load_ai_config() -> AIConfig:
    """Lädt die gespeicherte KI-Konfiguration (mit Standardwerten als Fallback)."""
    cfg_path = _config_file_path()
    if cfg_path.is_file():
        try:
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return AIConfig.from_dict(raw)
        except (OSError, json.JSONDecodeError):
            pass
    return AIConfig()


def save_ai_config(config: AIConfig) -> Path:
    """Speichert die KI-Konfiguration im Benutzer-Konfigurationsverzeichnis."""
    cfg_path = _config_file_path()
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(
        json.dumps(config.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return cfg_path


# ---------------------------------------------------------------------------
# Kern-LLM-Aufruf
# ---------------------------------------------------------------------------

def _extract_error_detail(body: str) -> str:
    if not body:
        return ""
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                msg = err.get("message") or err.get("status") or ""
                if msg:
                    return str(msg)
            elif isinstance(err, str) and err:
                return err
            for key in ("message", "detail", "error_description"):
                val = parsed.get(key)
                if val:
                    return str(val)
    except json.JSONDecodeError:
        pass
    snippet = body.strip().replace("\n", " ")
    return snippet[:240]


def _openai_endpoint(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url:
        return PROVIDERS["mistral"]["base_url"]
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return url + "/chat/completions"
    return url


def call_llm(
    config: AIConfig,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    timeout: int = 45,
) -> str:
    """Sendet eine Anfrage an den konfigurierten KI-Anbieter und liefert die Antwort."""
    provider = config.effective_provider()
    meta = PROVIDERS[provider]
    api_key = config.effective_api_key()
    base_url = config.effective_base_url()
    model = config.effective_model()

    if not api_key:
        raise RuntimeError(
            f"Kein API-Schlüssel für {meta['label']} konfiguriert. "
            f"Bitte in den KI-Einstellungen eintragen oder die Umgebungsvariable "
            f"{meta['env_var']} setzen."
        )

    if provider == "gemini":
        encoded_model = urllib.parse.quote(model, safe="")
        encoded_key = urllib.parse.quote(api_key, safe="")
        url = f"{base_url.rstrip('/')}/models/{encoded_model}:generateContent?key={encoded_key}"
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "GideonsStammbaum/1.0",
        }
        payload: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}],
                }
            ],
            "generationConfig": {
                "temperature": 0.2 if json_mode else 0.7,
            },
        }
        if system_prompt:
            payload["systemInstruction"] = {
                "parts": [{"text": system_prompt}],
            }
        if json_mode:
            payload["generationConfig"]["responseMimeType"] = "application/json"
    else:
        url = _openai_endpoint(base_url)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "GideonsStammbaum/1.0",
        }
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.2 if json_mode else 0.7,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw_body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        detail = _extract_error_detail(err_body)
        if exc.code in (401, 403):
            hint = "Ungültiger oder nicht berechtigter API-Schlüssel."
        elif exc.code == 404:
            hint = f"Endpunkt oder Modell „{model}“ nicht gefunden."
        elif exc.code == 429:
            hint = "Anfragelimit (Rate Limit) oder Kontingent überschritten."
        else:
            hint = f"Serverfehler von {meta['label']}."
        msg = f"HTTP-Fehler {exc.code}: {hint}"
        if detail:
            msg += f" ({detail})"
        raise RuntimeError(msg) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Netzwerkfehler bei Verbindung zu {meta['label']}: {exc.reason}"
        ) from exc
    except TimeoutError as exc:
        raise RuntimeError(
            f"Zeitüberschreitung nach {timeout} Sekunden bei Anfrage an {meta['label']}."
        ) from exc
    except OSError as exc:
        raise RuntimeError(
            f"Verbindungsfehler bei Anfrage an {meta['label']}: {exc}"
        ) from exc

    try:
        data = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Ungültige JSON-Antwort von {meta['label']} erhalten."
        ) from exc

    if provider == "gemini":
        candidates = data.get("candidates") if isinstance(data, dict) else None
        if not candidates:
            feedback = data.get("promptFeedback", {}) if isinstance(data, dict) else {}
            reason = feedback.get("blockReason", "")
            if reason:
                raise RuntimeError(f"Antwort von Google Gemini wurde blockiert ({reason}).")
            raise RuntimeError("Google Gemini hat eine leere Antwort zurückgegeben.")
        parts = candidates[0].get("content", {}).get("parts", [])
        text_parts = [str(p.get("text", "")) for p in parts if isinstance(p, dict) and p.get("text")]
        reply = "\n".join(text_parts).strip()
        if not reply:
            raise RuntimeError("Google Gemini hat keinen Text zurückgegeben.")
        return reply

    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        raise RuntimeError(f"{meta['label']} hat keine Antwort-Auswahl zurückgegeben.")
    message = choices[0].get("message", {})
    content = message.get("content", "")
    if isinstance(content, list):
        text_chunks = [
            str(item.get("text", ""))
            for item in content
            if isinstance(item, dict) and item.get("text")
        ]
        reply = "\n".join(text_chunks).strip()
    else:
        reply = str(content).strip()
    if not reply:
        raise RuntimeError(f"{meta['label']} hat eine leere Antwort zurückgegeben.")
    return reply


def test_connection(config: AIConfig) -> str:
    """Sendet eine kurze Testanfrage an den konfigurierten KI-Anbieter."""
    return call_llm(
        config=config,
        system_prompt="Du bist ein hilfreicher Assistent. Antworte sehr kurz auf Deutsch.",
        user_prompt="Antworte kurz mit: Verbindung erfolgreich.",
        json_mode=False,
        timeout=20,
    )


# ---------------------------------------------------------------------------
# Feature A: KI-Schnellerfassung (Freitext -> Stammbaum-Daten)
# ---------------------------------------------------------------------------

def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return text


def extract_tree_from_text(text: str, config: AIConfig) -> dict[str, Any]:
    """Extrahiert Personen und Familienbeziehungen aus deutschem Freitext als JSON."""
    if not text or not text.strip():
        raise ValueError("Bitte zuerst einen Text zur Analyse eingeben.")

    allowed_events = ", ".join(EVENT_KINDS)
    system_prompt = (
        "Du bist ein präziser Genealogie-Assistent. Extrahiere alle Personen und "
        "Familienbeziehungen aus dem gegebenen Text und antworte AUSSCHLIESSLICH mit "
        "einem gültigen JSON-Objekt ohne zusätzlichen Text.\n\n"
        "Erforderliches JSON-Schema:\n"
        "{\n"
        '  "persons": [\n'
        "    {\n"
        '      "given_names": "Rufname / erster Vorname",\n'
        '      "middle_names": "weitere Vornamen (optional, z. B. Maria Elisabeth)",\n'
        '      "birth_given_names": "Geburtsvorname / früherer Vorname (nur falls geändert)",\n'
        '      "birth_name": "Geburtsname (Standard-Nachname)",\n'
        '      "surname": "aktueller Familienname (falls abweichend vom Geburtsnamen)",\n'
        '      "gender": "m" | "f" | "d",\n'
        '      "title": "z. B. Dr., Prof.",\n'
        '      "nickname": "Spitzname",\n'
        '      "birth_date": "z. B. 12.03.1950 oder 1950",\n'
        '      "birth_place": "Geburtsort",\n'
        '      "death_date": "Todesdatum falls verstorben",\n'
        '      "death_place": "Sterbeort",\n'
        '      "notes": "sonstige biografische Hinweise",\n'
        '      "events": [\n'
        f'        {{"kind": "einer von: {allowed_events}", "date": "", "place": "", "note": ""}}\n'
        "      ]\n"
        "    }\n"
        "  ],\n"
        '  "families": [\n'
        "    {\n"
        '      "partner_names": ["Vorname Nachname", "Vorname Nachname"],\n'
        '      "child_names": ["Vorname Nachname"],\n'
        '      "twin_groups": [["Vorname Nachname", "Vorname Nachname"]],\n'
        '      "relation_type": "married" | "unmarried" | "partnership" | "divorced" | "separated" | "widowed",\n'
        '      "marriage_date": "",\n'
        '      "marriage_place": "",\n'
        '      "divorce_date": ""\n'
        "    }\n"
        "  ]\n"
        "}\n\n"
        "Regeln:\n"
        "- Verwende in partner_names, child_names und twin_groups exakt dieselbe Schreibweise (Vorname Nachname) "
        "wie bei den Personen in persons.\n"
        "- Gib twin_groups als leere Liste [] an, wenn es in der Familie keine Zwillinge/Mehrlinge gibt.\n"
        "- Lass unbekannte Felder als leeren String \"\" (nicht null).\n"
        "- Erfinde keine Personen, Daten oder Orte, die nicht im Text stehen.\n"
        "- Verwende für gender nur \"m\", \"f\" oder \"d\"."
    )

    raw_reply = call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=f"Analysiere folgenden Text und extrahiere den Stammbaum:\n\n{text.strip()}",
        json_mode=True,
        timeout=60,
    )

    cleaned = _strip_json_fences(raw_reply)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "Die KI-Antwort konnte nicht als gültiges JSON gelesen werden. "
            "Bitte erneut versuchen oder ein anderes Modell wählen."
        ) from exc

    if not isinstance(parsed, dict):
        raise RuntimeError("Die KI-Antwort hat kein erwartetes JSON-Objekt geliefert.")

    persons_raw = parsed.get("persons", [])
    families_raw = parsed.get("families", [])
    if not isinstance(persons_raw, list):
        persons_raw = []
    if not isinstance(families_raw, list):
        families_raw = []

    return {
        "persons": [p for p in persons_raw if isinstance(p, dict)],
        "families": [f for f in families_raw if isinstance(f, dict)],
    }


def _norm_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _normalize_name(name: str) -> str:
    text = name.lower().strip()
    text = re.sub(r'[„""\'()]', " ", text)
    text = re.sub(r"\b(dr|prof|dipl|ing|med|rer|nat|phil|mag)\.?(\s+|$)", " ", text)
    text = re.sub(r"\bgeb\.?\s+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _person_name_keys(person: Person) -> list[str]:
    keys: list[str] = []
    eff_surn = person.effective_surname()
    all_given = person.all_given_names()
    candidates = [
        f"{person.given_names} {eff_surn}".strip(),
        f"{all_given} {eff_surn}".strip() if person.middle_names else "",
        f"{person.given_names} {person.birth_name}".strip() if person.birth_name else "",
        f"{all_given} {person.birth_name}".strip() if (person.middle_names and person.birth_name) else "",
        f"{person.birth_given_names} {eff_surn}".strip() if person.birth_given_names else "",
        f"{person.birth_given_names} {person.birth_name}".strip() if (person.birth_given_names and person.birth_name) else "",
        f"{person.title} {person.given_names} {eff_surn}".strip() if person.title else "",
        person.full_name(),
    ]
    for cand in candidates:
        norm = _normalize_name(cand)
        if norm and norm != "(unbenannt)" and norm not in keys:
            keys.append(norm)
    return keys


def _dict_name_keys(pdata: dict[str, Any]) -> list[str]:
    given = _norm_str(pdata.get("given_names"))
    middle = _norm_str(pdata.get("middle_names"))
    birth_given = _norm_str(pdata.get("birth_given_names"))
    surname = _norm_str(pdata.get("surname"))
    birth_name = _norm_str(pdata.get("birth_name"))
    eff_surn = surname or birth_name
    all_given = " ".join(p for p in (given, middle) if p)
    title = _norm_str(pdata.get("title"))
    full = _norm_str(pdata.get("name")) or _norm_str(pdata.get("full_name"))
    candidates = [
        f"{given} {eff_surn}".strip(),
        f"{all_given} {eff_surn}".strip() if middle else "",
        f"{given} {birth_name}".strip() if birth_name else "",
        f"{all_given} {birth_name}".strip() if (middle and birth_name) else "",
        f"{birth_given} {eff_surn}".strip() if birth_given else "",
        f"{title} {given} {eff_surn}".strip() if title else "",
        full,
    ]
    keys: list[str] = []
    for cand in candidates:
        norm = _normalize_name(cand)
        if norm and norm not in keys:
            keys.append(norm)
    return keys


def _split_free_name(full_name: str) -> tuple[str, str]:
    cleaned = full_name.strip()
    if not cleaned:
        return "", ""
    parts = cleaned.split()
    if len(parts) == 1:
        return parts[0], ""
    return " ".join(parts[:-1]), parts[-1]


def _normalize_gender(val: Any) -> str:
    g = _norm_str(val).lower()
    if g in ("m", "männlich", "male", "mann"):
        return "m"
    if g in ("f", "w", "weiblich", "female", "frau"):
        return "f"
    return "d"


def _normalize_relation_type(val: Any) -> str:
    r = _norm_str(val).lower()
    if r in VALID_RELATION_TYPES:
        return r
    mapping = {
        "verheiratet": "married",
        "ehe": "married",
        "unverheiratet": "unmarried",
        "partnerschaft": "partnership",
        "lebenspartnerschaft": "partnership",
        "geschieden": "divorced",
        "getrennt": "separated",
        "verwitwet": "widowed",
    }
    return mapping.get(r, "married")


def _parse_events(raw_events: Any) -> list[Event]:
    if not isinstance(raw_events, list):
        return []
    result: list[Event] = []
    for item in raw_events:
        if not isinstance(item, dict):
            continue
        kind = _norm_str(item.get("kind")) or "Sonstiges"
        if kind not in EVENT_KINDS:
            kind = "Sonstiges"
        ev = Event(
            kind=kind,
            date=_norm_str(item.get("date")),
            place=_norm_str(item.get("place")),
            note=_norm_str(item.get("note")),
        )
        if ev.date or ev.place or ev.note:
            result.append(ev)
    return result


def merge_extracted_into_tree(
    tree: FamilyTree,
    extracted: dict[str, Any],
) -> tuple[int, int]:
    """Führt extrahierte Personen und Familien duplikatarm in einen FamilyTree ein.

    Gibt ``(persons_added, families_added)`` zurück.
    """
    name_to_pid: dict[str, str] = {}
    for pid, existing in tree.persons.items():
        for key in _person_name_keys(existing):
            name_to_pid.setdefault(key, pid)

    persons_added = 0
    families_added = 0

    for pdata in extracted.get("persons", []):
        if not isinstance(pdata, dict):
            continue
        keys = _dict_name_keys(pdata)
        if not keys:
            continue

        matched_pid = next((name_to_pid[k] for k in keys if k in name_to_pid), None)
        new_events = _parse_events(pdata.get("events"))

        if matched_pid and matched_pid in tree.persons:
            person = tree.persons[matched_pid]
            for attr in (
                "given_names",
                "middle_names",
                "birth_given_names",
                "birth_name",
                "surname",
                "title",
                "nickname",
                "birth_date",
                "birth_place",
                "death_date",
                "death_place",
            ):
                val = _norm_str(pdata.get(attr))
                if val and not getattr(person, attr, ""):
                    setattr(person, attr, val)
            if person.gender == "d":
                new_gender = _normalize_gender(pdata.get("gender"))
                if new_gender != "d":
                    person.gender = new_gender
            new_note = _norm_str(pdata.get("notes"))
            if new_note:
                if not person.notes:
                    person.notes = new_note
                elif new_note not in person.notes:
                    person.notes = f"{person.notes}\n{new_note}"
            existing_ev_sigs = {
                (e.kind, e.date, e.place, e.note) for e in person.events
            }
            for ev in new_events:
                sig = (ev.kind, ev.date, ev.place, ev.note)
                if sig not in existing_ev_sigs:
                    person.events.append(ev)
                    existing_ev_sigs.add(sig)
            for key in _person_name_keys(person) + keys:
                name_to_pid.setdefault(key, person.id)
        else:
            given = _norm_str(pdata.get("given_names"))
            middle = _norm_str(pdata.get("middle_names"))
            birth_given = _norm_str(pdata.get("birth_given_names"))
            surname = _norm_str(pdata.get("surname"))
            birth_name = _norm_str(pdata.get("birth_name"))
            if not given and not surname and not birth_name and _norm_str(pdata.get("name")):
                given, surname = _split_free_name(_norm_str(pdata.get("name")))
            person = Person(
                given_names=given,
                middle_names=middle,
                birth_given_names=birth_given,
                birth_name=birth_name,
                surname=surname,
                gender=_normalize_gender(pdata.get("gender")),
                title=_norm_str(pdata.get("title")),
                nickname=_norm_str(pdata.get("nickname")),
                birth_date=_norm_str(pdata.get("birth_date")),
                birth_place=_norm_str(pdata.get("birth_place")),
                death_date=_norm_str(pdata.get("death_date")),
                death_place=_norm_str(pdata.get("death_place")),
                notes=_norm_str(pdata.get("notes")),
                events=new_events,
            )
            tree.add_person(person)
            persons_added += 1
            for key in _person_name_keys(person) + keys:
                name_to_pid[key] = person.id

    def _resolve_or_create_person(raw_name: Any) -> str | None:
        nonlocal persons_added
        name_str = _norm_str(raw_name)
        if not name_str:
            return None
        norm = _normalize_name(name_str)
        if not norm:
            return None
        if norm in name_to_pid and name_to_pid[norm] in tree.persons:
            return name_to_pid[norm]
        given, surname = _split_free_name(name_str)
        person = Person(given_names=given, surname=surname)
        tree.add_person(person)
        persons_added += 1
        for key in _person_name_keys(person) + [norm]:
            name_to_pid[key] = person.id
        return person.id

    for fdata in extracted.get("families", []):
        if not isinstance(fdata, dict):
            continue
        partner_names = fdata.get("partner_names", [])
        child_names = fdata.get("child_names", [])
        raw_twin_groups = fdata.get("twin_groups", [])
        if not isinstance(partner_names, list):
            partner_names = []
        if not isinstance(child_names, list):
            child_names = []
        if not isinstance(raw_twin_groups, list):
            raw_twin_groups = []

        partner_ids: list[str] = []
        for pname in partner_names:
            pid = _resolve_or_create_person(pname)
            if pid and pid not in partner_ids:
                partner_ids.append(pid)

        child_ids: list[str] = []
        for cname in child_names:
            cid = _resolve_or_create_person(cname)
            if cid and cid not in child_ids and cid not in partner_ids:
                child_ids.append(cid)

        resolved_twin_groups: list[list[str]] = []
        for raw_grp in raw_twin_groups:
            if not isinstance(raw_grp, list):
                continue
            grp_ids: list[str] = []
            for tname in raw_grp:
                tid = _resolve_or_create_person(tname)
                if tid and tid not in partner_ids:
                    if tid not in child_ids:
                        child_ids.append(tid)
                    if tid not in grp_ids:
                        grp_ids.append(tid)
            if len(grp_ids) >= 2:
                resolved_twin_groups.append(grp_ids)

        if not partner_ids and not child_ids:
            continue

        rel_type = _normalize_relation_type(fdata.get("relation_type"))
        marriage_date = _norm_str(fdata.get("marriage_date"))
        marriage_place = _norm_str(fdata.get("marriage_place"))
        divorce_date = _norm_str(fdata.get("divorce_date"))
        if divorce_date and rel_type == "married":
            rel_type = "divorced"

        # Bestehende passende Familie suchen
        matched_fam: Family | None = None
        partner_set = set(partner_ids)
        child_set = set(child_ids)
        for existing_fam in tree.families.values():
            ex_partners = set(existing_fam.partner_ids)
            if partner_set and ex_partners == partner_set:
                matched_fam = existing_fam
                break
            if (
                len(partner_set) == 1
                and partner_set.issubset(ex_partners)
                and child_set
                and child_set.intersection(existing_fam.child_ids)
            ):
                matched_fam = existing_fam
                break

        if matched_fam is not None:
            for pid in partner_ids:
                if pid not in matched_fam.partner_ids:
                    matched_fam.partner_ids.append(pid)
            for cid in child_ids:
                if cid not in matched_fam.child_ids:
                    matched_fam.child_ids.append(cid)
            if marriage_date and not matched_fam.marriage_date:
                matched_fam.marriage_date = marriage_date
            if marriage_place and not matched_fam.marriage_place:
                matched_fam.marriage_place = marriage_place
            if divorce_date and not matched_fam.divorce_date:
                matched_fam.divorce_date = divorce_date
            cur_rel = getattr(matched_fam, "relation_type", "")
            if rel_type and (not cur_rel or (cur_rel == "married" and rel_type != "married")):
                setattr(matched_fam, "relation_type", rel_type)
            target_fam = matched_fam
        else:
            fam = Family(
                partner_ids=partner_ids,
                child_ids=child_ids,
                marriage_date=marriage_date,
                marriage_place=marriage_place,
                divorce_date=divorce_date,
            )
            setattr(fam, "relation_type", rel_type)
            tree.add_family(fam)
            families_added += 1
            target_fam = fam

        for grp_ids in resolved_twin_groups:
            tree.set_twin_group(target_fam.id, grp_ids)

    if not tree.root_ids and tree.persons:
        tree.root_ids = tree.top_roots()

    return persons_added, families_added


# ---------------------------------------------------------------------------
# Feature C: KI-Personen-Notiz / Biografie-Entwurf
# ---------------------------------------------------------------------------

def _relation_label(fam: Family) -> str:
    rel = str(getattr(fam, "relation_type", "married") or "married").lower()
    if rel not in RELATION_TYPE_LABELS and fam.divorce_date:
        rel = "divorced"
    return RELATION_TYPE_LABELS.get(rel, "Verheiratet")


def _person_context_text(tree: FamilyTree, person_id: str) -> str:
    p = tree.get_person(person_id)
    if p is None:
        return ""
    lines: list[str] = [f"Name: {p.full_name()}"]
    if p.has_changed_surname():
        lines.append(f"Geburtsname: {p.birth_name}")
    if p.has_changed_given_name():
        lines.append(f"Früherer Vorname: {p.birth_given_names}")
    lines.append(f"Geschlecht: {GENDER_LABELS.get(p.gender, p.gender)}")
    if p.birth_date or p.birth_place:
        lines.append(f"Geburt: {p.birth_date or '?'} in {p.birth_place or 'unbekanntem Ort'}")
    if p.death_date or p.death_place:
        lines.append(f"Tod: {p.death_date or '?'} in {p.death_place or 'unbekanntem Ort'}")

    parents = tree.parents(person_id)
    if parents:
        lines.append("Eltern: " + ", ".join(par.full_name() for par in parents))

    twins = tree.twins_of(person_id)
    if twins:
        lines.append("Zwillinge/Mehrlinge: " + ", ".join(t.full_name() for t in twins))

    siblings: list[Person] = []
    seen_sib: set[str] = {person_id}
    for pfam in tree.parent_families(person_id):
        for cid in pfam.child_ids:
            if cid not in seen_sib and cid in tree.persons:
                seen_sib.add(cid)
                siblings.append(tree.persons[cid])
    if siblings:
        lines.append("Geschwister: " + ", ".join(s.full_name() for s in siblings))

    partner_descs: list[str] = []
    for fam in tree.partner_families(person_id):
        others = [tree.persons[oid].full_name() for oid in fam.partner_ids if oid != person_id and oid in tree.persons]
        rel = _relation_label(fam)
        details: list[str] = [rel]
        if fam.marriage_date:
            details.append(f"Heirat {fam.marriage_date}" + (f" in {fam.marriage_place}" if fam.marriage_place else ""))
        if fam.divorce_date:
            details.append(f"Scheidung {fam.divorce_date}")
        label = ", ".join(others) if others else "unbekannter Partner"
        partner_descs.append(f"{label} ({'; '.join(details)})")
    if partner_descs:
        lines.append("Partnerschaften: " + "; ".join(partner_descs))

    children = tree.children(person_id)
    if children:
        lines.append("Kinder: " + ", ".join(c.full_name() for c in children))

    if p.events:
        ev_parts = []
        for ev in p.events:
            seg = ev.kind
            if ev.date:
                seg += f" ({ev.date})"
            if ev.place:
                seg += f" in {ev.place}"
            if ev.note:
                seg += f": {ev.note}"
            ev_parts.append(seg)
        lines.append("Ereignisse: " + "; ".join(ev_parts))

    if p.notes:
        lines.append(f"Bisherige Notizen: {p.notes}")

    return "\n".join(lines)


def suggest_person_bio(tree: FamilyTree, person_id: str, config: AIConfig) -> str:
    """Erstellt einen warmherzigen, faktentreuen deutschen Biografie-Entwurf für eine Person."""
    person = tree.get_person(person_id)
    if person is None:
        raise ValueError(f"Person mit ID '{person_id}' wurde im Stammbaum nicht gefunden.")

    context = _person_context_text(tree, person_id)
    system_prompt = (
        "Du bist ein einfühlsamer Familienchronist. Schreibe eine prägnante, warmherzige "
        "und gut lesbare Kurzbiografie auf Deutsch (1 bis 2 kurze Absätze) für das "
        "Familienbuch.\n"
        "Wichtige Regeln:\n"
        "- Verwende ausschließlich die gegebenen Fakten; erfinde keine Berufe, Orte, "
        "Daten oder Charakterzüge hinzu.\n"
        "- Keine Überschrift, kein Markdown, nur flüssiger Fließtext.\n"
        "- Wenn nur wenige Angaben vorliegen, fasse dich entsprechend kurz und würdevoll."
    )
    user_prompt = (
        "Erstelle bitte einen Biografie-Entwurf auf Basis folgender Stammbaumdaten:\n\n"
        f"{context}"
    )
    return call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=False,
        timeout=45,
    ).strip()


# ---------------------------------------------------------------------------
# Feature B: Schöner Export / KI-Familienchronik (Druckbares HTML-Buch)
# ---------------------------------------------------------------------------

def _image_to_data_uri(photo_path: str) -> str | None:
    if not photo_path:
        return None
    p = Path(photo_path)
    if not p.is_file():
        return None
    try:
        raw = p.read_bytes()
    except OSError:
        return None
    if not raw or len(raw) > 8 * 1024 * 1024:
        return None
    mime, _ = mimetypes.guess_type(str(p))
    if not mime or not mime.startswith("image/"):
        ext = p.suffix.lower()
        mime = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
            ".bmp": "image/bmp",
        }.get(ext, "image/jpeg")
    encoded = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _person_initials(person: Person) -> str:
    parts = [s[0].upper() for s in (person.given_names.split()[:1] + person.effective_surname().split()[:1]) if s]
    return "".join(parts) or "?"


def _sorted_persons(tree: FamilyTree) -> list[Person]:
    def _sort_key(p: Person) -> tuple[int, str, str, str]:
        dk = date_sort_key(p.birth_date)
        return (0 if dk else 1, dk or "9999-99-99", p.effective_surname().lower(), p.all_given_names().lower())

    return sorted(tree.persons.values(), key=_sort_key)


def _collect_timeline(tree: FamilyTree) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    for p in tree.persons.values():
        if p.birth_date:
            entries.append({
                "sort_key": date_sort_key(p.birth_date),
                "date": p.birth_date,
                "kind": "Geburt",
                "title": p.full_name(),
                "place": p.birth_place,
                "note": p.display_name_changes(),
                "anchor": f"#person-{p.id}",
            })
        if p.death_date:
            entries.append({
                "sort_key": date_sort_key(p.death_date),
                "date": p.death_date,
                "kind": "Tod",
                "title": p.full_name(),
                "place": p.death_place,
                "note": "",
                "anchor": f"#person-{p.id}",
            })
        for ev in p.events:
            if ev.date or ev.place or ev.note:
                entries.append({
                    "sort_key": date_sort_key(ev.date),
                    "date": ev.date or "o. Datum",
                    "kind": ev.kind,
                    "title": p.full_name(),
                    "place": ev.place,
                    "note": ev.note,
                    "anchor": f"#person-{p.id}",
                })

    for fam in tree.families.values():
        pnames = [tree.persons[pid].full_name() for pid in fam.partner_ids if pid in tree.persons]
        couple_label = " & ".join(pnames) if pnames else "Familie"
        if fam.marriage_date:
            entries.append({
                "sort_key": date_sort_key(fam.marriage_date),
                "date": fam.marriage_date,
                "kind": "Hochzeit",
                "title": couple_label,
                "place": fam.marriage_place,
                "note": "",
                "anchor": f"#family-{fam.id}",
            })
        if fam.divorce_date:
            entries.append({
                "sort_key": date_sort_key(fam.divorce_date),
                "date": fam.divorce_date,
                "kind": "Scheidung",
                "title": couple_label,
                "place": fam.divorce_place,
                "note": "",
                "anchor": f"#family-{fam.id}",
            })
        for ev in fam.events:
            if ev.date or ev.place or ev.note:
                entries.append({
                    "sort_key": date_sort_key(ev.date),
                    "date": ev.date or "o. Datum",
                    "kind": ev.kind,
                    "title": couple_label,
                    "place": ev.place,
                    "note": ev.note,
                    "anchor": f"#family-{fam.id}",
                })

    entries.sort(key=lambda e: (0 if e["sort_key"] else 1, e["sort_key"] or "9999-99-99", e["kind"], e["title"]))
    return entries


def _estimate_generations(tree: FamilyTree) -> int:
    if not tree.persons:
        return 0
    memo: dict[str, int] = {}

    def depth(pid: str, visiting: set[str]) -> int:
        if pid in memo:
            return memo[pid]
        if pid in visiting:
            return 1
        visiting.add(pid)
        kids = tree.children(pid)
        d = 1 + max((depth(c.id, visiting) for c in kids), default=0)
        visiting.remove(pid)
        memo[pid] = d
        return d

    return max((depth(pid, set()) for pid in tree.persons), default=1)


def _ordered_families_for_chronicle(
    tree: FamilyTree,
    founding_fam: Family | None,
    lineage_gens: list[list[Person]],
) -> list[Family]:
    """Ordnet Familien ab Gründungsfamilie entlang der direkten Hauptlinie."""
    ordered: list[Family] = []
    seen: set[str] = set()
    if founding_fam is not None and founding_fam.id in tree.families:
        ordered.append(founding_fam)
        seen.add(founding_fam.id)
    for gen in lineage_gens:
        for person in gen:
            for fam in tree.partner_families(person.id):
                if fam.id not in seen:
                    seen.add(fam.id)
                    ordered.append(fam)
    for fam in tree.families.values():
        if fam.id not in seen:
            seen.add(fam.id)
            ordered.append(fam)
    return ordered


def _ordered_persons_for_chronicle(
    tree: FamilyTree,
    lineage_gens: list[list[Person]],
) -> list[Person]:
    """Ordnet Personen ab Stammeltern / Hauptlinie (Kinder älteste -> jüngste), danach übrige."""
    ordered: list[Person] = []
    seen: set[str] = set()
    for gen in lineage_gens:
        for person in gen:
            if person.id not in seen and person.id in tree.persons:
                seen.add(person.id)
                ordered.append(person)
        # Partner dieser Generation direkt im Anschluss aufführen
        for person in gen:
            for sp in tree.spouses(person.id):
                if sp.id not in seen and sp.id in tree.persons:
                    seen.add(sp.id)
                    ordered.append(sp)
    for person in _sorted_persons(tree):
        if person.id not in seen:
            seen.add(person.id)
            ordered.append(person)
    return ordered


def _sorted_children_of_person(tree: FamilyTree, pid: str) -> list[Person]:
    """Liefert alle Kinder einer Person in Reihenfolge älteste -> jüngste."""
    result: list[Person] = []
    seen: set[str] = set()
    for fam in tree.families_with_children(pid):
        for cid in tree.sorted_child_ids(fam):
            if cid in tree.persons and cid not in seen:
                seen.add(cid)
                result.append(tree.persons[cid])
    return result


def _tree_summary_for_ai(
    tree: FamilyTree,
    title: str,
    focus_id: str | None = None,
    view: str = "all",
) -> str:
    patriarch, matriarch, founding_fam = tree.patriarch_matriarch(focus_id, view)
    lineage_gens = tree.main_lineage_generations(focus_id, view)
    is_branch_view = bool(focus_id and view != "all" and focus_id in tree.persons)

    lines: list[str] = [
        f"Titel: {title}",
        f"Ansicht: {_VIEW_LABELS.get(view, view)}",
        f"Personen: {len(tree.persons)}, Familien: {len(tree.families)}",
    ]

    if patriarch is not None or matriarch is not None:
        heading = (
            "\nAusgangspunkt des gewählten Familienzweigs:"
            if is_branch_view
            else "\nStammeltern (Patriarch & Matriarchin der Hauptfamilie):"
        )
        lines.append(heading)
        if patriarch is not None:
            role = "Fokus / Patriarch" if is_branch_view else "Patriarch / Stammvater"
            lines.append(f"- {role}: {patriarch.full_name()} ({patriarch.life_span()})")
        if matriarch is not None:
            role = "Partnerin / Partner" if is_branch_view else "Matriarchin / Stammmutter"
            lines.append(f"- {role}: {matriarch.full_name()} ({matriarch.life_span()})")
        if founding_fam is not None and (founding_fam.marriage_date or founding_fam.marriage_place):
            m_info = founding_fam.marriage_date or "?"
            if founding_fam.marriage_place:
                m_info += f" in {founding_fam.marriage_place}"
            lines.append(f"- Verbindung: {_relation_label(founding_fam)}, Heirat {m_info}")

    if lineage_gens:
        lines.append("\nDirekte Hauptlinie nach Generationen (Kinder jeweils Älteste -> Jüngste):")
        for gen_idx, gen_persons in enumerate(lineage_gens, start=1):
            gen_entries: list[str] = []
            for p in gen_persons:
                seg = f"{p.full_name()} ({p.life_span()})"
                if gen_idx > 1:
                    spouses = tree.spouses(p.id)
                    if spouses:
                        seg += " [Partner: " + ", ".join(sp.full_name() for sp in spouses) + "]"
                gen_entries.append(seg)
            lines.append(f"- Generation {gen_idx}: " + "; ".join(gen_entries))

    persons_ordered = _ordered_persons_for_chronicle(tree, lineage_gens)
    lines.append("\nPersonen:")
    for p in persons_ordered[:80]:
        parts = [p.full_name()]
        changes = p.display_name_changes()
        if changes:
            parts.append(changes)
        if p.birth_date or p.birth_place:
            parts.append(f"* {p.birth_date or '?'} {p.birth_place}".strip())
        if p.death_date or p.death_place:
            parts.append(f"† {p.death_date or '?'} {p.death_place}".strip())
        if p.notes:
            parts.append(f"Notiz: {p.notes[:160]}")
        lines.append("- " + " | ".join(parts))

    if tree.families:
        lines.append("\nFamilien (Kinder jeweils Älteste -> Jüngste):")
        ordered_fams = _ordered_families_for_chronicle(tree, founding_fam, lineage_gens)
        for fam in ordered_fams[:50]:
            partners = [tree.persons[pid].full_name() for pid in fam.partner_ids if pid in tree.persons]
            children = [tree.persons[cid].full_name() for cid in tree.sorted_child_ids(fam) if cid in tree.persons]
            rel = _relation_label(fam)
            seg = f"{' & '.join(partners) or 'Unbekannt'} ({rel}"
            if fam.marriage_date:
                seg += f", Heirat {fam.marriage_date}"
                if fam.marriage_place:
                    seg += f" in {fam.marriage_place}"
            seg += ")"
            if children:
                seg += f" -> Kinder (älteste -> jüngste): {', '.join(children)}"
            if fam.twin_groups:
                twin_strs = [
                    " & ".join(tree.persons[cid].full_name() for cid in grp if cid in tree.persons)
                    for grp in fam.twin_groups
                ]
                twin_strs = [s for s in twin_strs if s]
                if twin_strs:
                    seg += f" [Zwillinge/Mehrlinge: {'; '.join(twin_strs)}]"
            lines.append("- " + seg)
    return "\n".join(lines)


_summarize_tree_for_ai = _tree_summary_for_ai


def _generate_ai_narrative(
    tree: FamilyTree,
    title: str,
    config: AIConfig,
    focus_id: str | None = None,
    view: str = "all",
) -> str:
    summary = _tree_summary_for_ai(tree, title, focus_id=focus_id, view=view)
    is_branch_view = bool(focus_id and view != "all" and focus_id in tree.persons)
    if is_branch_view:
        structure_rule = (
            "- Beginne die Chronik mit der gewählten Fokusperson bzw. dem gewählten Paar als Ausgangspunkt "
            "und erzähle ausschließlich diesen ausgewählten Familienzweig Generation für Generation.\n"
        )
    else:
        structure_rule = (
            "- Beginne die Familienchronik IMMER mit den Stammeltern (Patriarch und Matriarchin) "
            "als Gründungspaar der Hauptfamilie.\n"
            "- Erzähle anschließend die direkte Blutlinie / Hauptfamilie Generation für Generation "
            "von oben nach unten.\n"
        )
    system_prompt = (
        "Du bist ein erfahrener deutscher Familienchronist. Verfasse für ein gedrucktes "
        "Familienbuch eine warmherzige, literarisch ansprechende Einleitung und kurze "
        "Kapitelzusammenfassungen (ca. 3 bis 5 Absätze auf Deutsch).\n"
        "Regeln:\n"
        "- Nutze ausschließlich die übergebenen Stammbaumdaten und erfinde keine neuen Fakten.\n"
        f"{structure_rule}"
        "- Nenne alle Kinder innerhalb jeder Familie konsequent chronologisch vom ältesten zum jüngsten Kind.\n"
        "- Strukturiere den Text mit 2 bis 3 klaren Zwischenüberschriften (beginne jede "
        "Zwischenüberschrift mit '## ').\n"
        "- Verwende keinen sonstigen Markdown-Code, keine Tabellen und keine Aufzählungslisten."
    )
    user_prompt = (
        "Bitte schreibe das Vorwort und die erzählerische Familienchronik für diesen Stammbaum:\n\n"
        f"{summary}"
    )
    return call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=False,
        timeout=60,
    ).strip()


def _narrative_to_html(narrative_text: str) -> str:
    blocks: list[str] = []
    for raw_block in re.split(r"\n\s*\n", narrative_text.strip()):
        block = raw_block.strip()
        if not block:
            continue
        lines = block.splitlines()
        if len(lines) == 1 and lines[0].lstrip().startswith("#"):
            heading = lines[0].lstrip("#").strip()
            blocks.append(f'<h3 class="narrative-sub">{html.escape(heading)}</h3>')
        elif lines[0].lstrip().startswith("#"):
            heading = lines[0].lstrip("#").strip()
            rest = " ".join(l.strip() for l in lines[1:] if l.strip())
            blocks.append(f'<h3 class="narrative-sub">{html.escape(heading)}</h3>')
            if rest:
                blocks.append(f"<p>{html.escape(rest)}</p>")
        else:
            joined = "<br>".join(html.escape(l.strip()) for l in lines if l.strip())
            blocks.append(f"<p>{joined}</p>")
    return "\n".join(blocks)


def _offline_overview_html(
    tree: FamilyTree,
    years: list[int],
    places: list[str],
    surnames: list[str],
    focus_id: str | None = None,
    view: str = "all",
) -> str:
    p_count = len(tree.persons)
    f_count = len(tree.families)
    gens = _estimate_generations(tree)

    patriarch, matriarch, founding_fam = tree.patriarch_matriarch(focus_id, view)
    lineage_gens = tree.main_lineage_generations(focus_id, view)
    is_branch_view = bool(focus_id and view != "all" and focus_id in tree.persons)

    blocks: list[str] = []

    if patriarch is not None or matriarch is not None:
        def _person_link(person: Person) -> str:
            span = f" ({html.escape(person.life_span())})" if (person.birth_date or person.death_date) else ""
            return f'<a href="#person-{html.escape(person.id)}"><strong>{html.escape(person.full_name())}</strong></a>{span}'

        if is_branch_view:
            blocks.append('<h3 class="narrative-sub">Ausgangspunkt des gew&auml;hlten Familienzweigs</h3>')
            if patriarch is not None and matriarch is not None:
                intro = (
                    f"Diese Chronik widmet sich dem gew&auml;hlten Familienzweig rund um "
                    f"{_person_link(patriarch)} und {_person_link(matriarch)}."
                )
            else:
                starter = patriarch or matriarch
                assert starter is not None
                intro = f"Diese Chronik widmet sich dem gew&auml;hlten Familienzweig rund um {_person_link(starter)}."
        else:
            blocks.append('<h3 class="narrative-sub">Stammeltern &amp; Ursprung der Hauptfamilie</h3>')
            if patriarch is not None and matriarch is not None:
                intro = (
                    f"Am Anfang dieser Familienchronik stehen die Stammeltern "
                    f"{_person_link(patriarch)} und {_person_link(matriarch)} "
                    f"als Gr&uuml;ndungspaar der Hauptfamilie."
                )
            else:
                starter = patriarch or matriarch
                assert starter is not None
                intro = (
                    f"Am Anfang dieser Familienchronik steht {_person_link(starter)} "
                    f"als Ursprung der dokumentierten Hauptfamilie."
                )

        if founding_fam is not None and (founding_fam.marriage_date or founding_fam.marriage_place):
            m_bits = [x for x in (founding_fam.marriage_date, founding_fam.marriage_place) if x]
            intro += f" Ihre Verbindung ist mit dem Datum bzw. Ort <em>{html.escape(' · '.join(m_bits))}</em> &uuml;berliefert."
        blocks.append(f"<p>{intro}</p>")

    if len(lineage_gens) > 1:
        blocks.append('<h3 class="narrative-sub">Direkte Hauptlinie nach Generationen</h3>')
        gen_sentences: list[str] = []
        for idx, gen_persons in enumerate(lineage_gens[1:], start=2):
            names_html = ", ".join(
                f'<a href="#person-{html.escape(p.id)}">{html.escape(p.full_name())}</a>'
                + (f" <span class=\"muted\">(* {html.escape(p.birth_date)})</span>" if p.birth_date else "")
                for p in gen_persons
            )
            gen_sentences.append(f"<strong>{idx}. Generation:</strong> {names_html}.")
        blocks.append(
            "<p>In der direkten Linie folgen die Nachkommen Generation f&uuml;r Generation "
            "(Kinder jeweils vom &auml;ltesten zum j&uuml;ngsten Kind geordnet): "
            + " ".join(gen_sentences)
            + "</p>"
        )

    parts: list[str] = [
        f"Diese Familienchronik dokumentiert <strong>{p_count}</strong> "
        f"{'Person' if p_count == 1 else 'Personen'} in <strong>{f_count}</strong> "
        f"{'Familienverbindung' if f_count == 1 else 'Familienverbindungen'} "
        f"&uuml;ber <strong>{gens}</strong> {'Generation' if gens == 1 else 'Generationen'}."
    ]
    if years:
        if min(years) == max(years):
            parts.append(f"Die erfassten Lebensdaten konzentrieren sich auf das Jahr <strong>{min(years)}</strong>.")
        else:
            parts.append(
                f"Die &uuml;berlieferten Zeitzeugnisse erstrecken sich von <strong>{min(years)}</strong> "
                f"bis <strong>{max(years)}</strong>."
            )
    if surnames:
        top_names = ", ".join(html.escape(s) for s in surnames[:6])
        parts.append(f"Pr&auml;gende Familiennamen dieser Chronik sind insbesondere <em>{top_names}</em>.")
    if places:
        top_places = ", ".join(html.escape(pl) for pl in places[:6])
        parts.append(f"Wichtige Lebens- und Wirkungsstationen f&uuml;hren unter anderem nach {top_places}.")

    blocks.append("<p>" + " ".join(parts) + "</p>")
    return "\n".join(blocks)


def generate_chronicle_html(
    tree: FamilyTree,
    path: str | Path,
    focus_id: str | None = None,
    view: str = "all",
    theme_name: str = DEFAULT_THEME,
    config: AIConfig | None = None,
    use_ai: bool = False,
) -> Path:
    """Erzeugt eine druckfertige, eigenständige HTML-Familienchronik im gewählten Theme."""
    sub = tree.subtree(focus_id, view) if (focus_id and view != "all") else tree
    theme = get_theme(theme_name)
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    patriarch, matriarch, founding_fam = sub.patriarch_matriarch(focus_id, view)
    lineage_gens = sub.main_lineage_generations(focus_id, view)
    persons_sorted = _ordered_persons_for_chronicle(sub, lineage_gens)
    families_ordered = _ordered_families_for_chronicle(sub, founding_fam, lineage_gens)
    timeline = _collect_timeline(sub)
    gens = _estimate_generations(sub)

    # Jahreszahlen, Familiennamen und Orte für Deckblatt & Überblick sammeln
    years: list[int] = []
    for entry in timeline:
        sk = entry["sort_key"]
        if len(sk) >= 4 and sk[:4].isdigit():
            years.append(int(sk[:4]))

    surname_counts: dict[str, int] = {}
    place_counts: dict[str, int] = {}
    for p in persons_sorted:
        for sn in (p.surname.strip(), p.birth_name.strip()):
            if sn:
                surname_counts[sn] = surname_counts.get(sn, 0) + 1
        for pl in (p.birth_place.strip(), p.death_place.strip()):
            if pl:
                place_counts[pl] = place_counts.get(pl, 0) + 1
    top_surnames = [k for k, _ in sorted(surname_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]
    top_places = [k for k, _ in sorted(place_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]

    focus_person = sub.get_person(focus_id) if (focus_id and view != "all") else None
    if focus_person:
        book_title = f"Familienchronik – {focus_person.full_name()}"
        book_subtitle = _VIEW_LABELS.get(view, "Familienbuch")
    elif top_surnames:
        book_title = f"Familienchronik {top_surnames[0]}"
        book_subtitle = _VIEW_LABELS.get(view, "Gesamter Stammbaum")
    else:
        book_title = "Familienchronik"
        book_subtitle = _VIEW_LABELS.get(view, "Gesamter Stammbaum")

    today_str = date.today().strftime("%d.%m.%Y")
    year_span = f"{min(years)} – {max(years)}" if years and min(years) != max(years) else (str(years[0]) if years else "–")

    # Vorwort / KI-Chronik
    ai_used = False
    narrative_html = ""
    if use_ai and config is not None and config.has_api_key() and sub.persons:
        narrative_text = _generate_ai_narrative(sub, book_title, config, focus_id=focus_id, view=view)
        narrative_html = _narrative_to_html(narrative_text)
        ai_used = True
    else:
        narrative_html = _offline_overview_html(sub, years, top_places, top_surnames, focus_id=focus_id, view=view)

    # Familienübersicht bauen (Gründungsfamilie & Hauptlinie zuerst, Kinder älteste -> jüngste)
    family_cards_html: list[str] = []
    for idx, fam in enumerate(families_ordered, start=1):
        partners = [sub.persons[pid] for pid in fam.partner_ids if pid in sub.persons]
        children = [sub.persons[cid] for cid in sub.sorted_child_ids(fam) if cid in sub.persons]
        rel_label = _relation_label(fam)

        partner_links = " &amp; ".join(
            f'<a href="#person-{html.escape(p.id)}">{html.escape(p.full_name())}</a>'
            for p in partners
        ) or "<em>Unbekannte Eltern</em>"

        meta_bits: list[str] = [f'<span class="badge">{html.escape(rel_label)}</span>']
        if fam.marriage_date or fam.marriage_place:
            m_txt = f"⚭ {fam.marriage_date or '?'}"
            if fam.marriage_place:
                m_txt += f" · {fam.marriage_place}"
            meta_bits.append(f'<span class="meta-item">{html.escape(m_txt)}</span>')
        if fam.divorce_date or fam.divorce_place:
            d_txt = f"⚮ {fam.divorce_date or '?'}"
            if fam.divorce_place:
                d_txt += f" · {fam.divorce_place}"
            meta_bits.append(f'<span class="meta-item">{html.escape(d_txt)}</span>')

        twin_label_by_cid: dict[str, str] = {}
        for grp in fam.twin_groups:
            lbl = "Zwilling" if len(grp) == 2 else ("Drilling" if len(grp) == 3 else "Mehrling")
            for cid in grp:
                twin_label_by_cid[cid] = lbl

        children_html = ""
        if children:
            child_items_list: list[str] = []
            for c in children:
                twin_badge = (
                    f' <span class="twin-badge">{html.escape(twin_label_by_cid[c.id])}</span>'
                    if c.id in twin_label_by_cid
                    else ""
                )
                child_items_list.append(
                    f'<li><a href="#person-{html.escape(c.id)}">{html.escape(c.full_name())}</a>'
                    f'{twin_badge}'
                    f' <span class="muted">({html.escape(c.life_span())})</span></li>'
                )
            children_html = f'<div class="fam-children"><strong>Kinder:</strong><ul>{"".join(child_items_list)}</ul></div>'

        fam_note_html = (
            f'<p class="fam-note">{html.escape(fam.note)}</p>'
            if fam.note.strip()
            else ""
        )

        marriage_verse = getattr(fam, "marriage_verse", "").strip()
        fam_verse_html = (
            f'<blockquote class="fam-verse">❝ {html.escape(marriage_verse)}</blockquote>'
            if marriage_verse
            else ""
        )

        family_cards_html.append(
            f'<article class="family-card" id="family-{html.escape(fam.id)}">'
            f'<div class="family-header">'
            f'<span class="family-num">Familie {idx}</span>'
            f'<h3>{partner_links}</h3>'
            f'</div>'
            f'<div class="family-meta">{"".join(meta_bits)}</div>'
            f'{fam_verse_html}'
            f'{children_html}'
            f'{fam_note_html}'
            f'</article>'
        )

    # Personenkarten bauen (Patriarch & Matriarchin / direkte Hauptlinie zuerst)
    person_cards_html: list[str] = []
    for p in persons_sorted:
        if p.gender == "m":
            bar_color = theme["male_bar"]
            tint_color = theme["male"]
        elif p.gender == "f":
            bar_color = theme["female_bar"]
            tint_color = theme["female"]
        else:
            bar_color = theme["diverse_bar"]
            tint_color = theme["diverse"]

        photo_uri = _image_to_data_uri(p.photo)
        if photo_uri:
            avatar_html = (
                f'<img class="avatar-img" src="{photo_uri}" '
                f'alt="{html.escape(p.full_name())}">'
            )
        else:
            avatar_html = (
                f'<div class="avatar-monogram" style="background:{tint_color};'
                f'border-color:{bar_color};color:{bar_color};">'
                f'{html.escape(_person_initials(p))}</div>'
            )

        name_changes = p.display_name_changes()
        birth_name_line = (
            f'<div class="birth-name">{html.escape(name_changes)}</div>'
            if name_changes
            else ""
        )

        twins = sub.twins_of(p.id)
        twin_head_badge = ""
        if twins:
            twin_lbl = "Zwilling" if len(twins) == 1 else ("Drilling" if len(twins) == 2 else "Mehrling")
            twin_head_badge = f' <span class="twin-badge">{twin_lbl}</span>'

        facts: list[str] = []
        if p.birth_date or p.birth_place:
            b_val = " · ".join(x for x in (p.birth_date, p.birth_place) if x)
            facts.append(f'<div><span class="fact-label">Geboren:</span> {html.escape(b_val)}</div>')
        if p.death_date or p.death_place:
            d_val = " · ".join(x for x in (p.death_date, p.death_place) if x)
            facts.append(f'<div><span class="fact-label">Gestorben:</span> {html.escape(d_val)}</div>')
        facts.append(
            f'<div><span class="fact-label">Geschlecht:</span> '
            f'{html.escape(GENDER_LABELS.get(p.gender, p.gender))}</div>'
        )

        # Verwandtschaftsübersicht pro Person
        rel_rows: list[str] = []
        parents = sub.parents(p.id)
        if parents:
            links = ", ".join(
                f'<a href="#person-{html.escape(x.id)}">{html.escape(x.full_name())}</a>'
                for x in parents
            )
            rel_rows.append(f'<div><span class="fact-label">Eltern:</span> {links}</div>')

        if twins:
            links = ", ".join(
                f'<a href="#person-{html.escape(x.id)}">{html.escape(x.full_name())}</a>'
                for x in twins
            )
            rel_lbl = "Zwilling:" if len(twins) == 1 else "Mehrlinge:"
            rel_rows.append(f'<div><span class="fact-label">{rel_lbl}</span> {links}</div>')

        spouses = sub.spouses(p.id)
        if spouses:
            links = ", ".join(
                f'<a href="#person-{html.escape(x.id)}">{html.escape(x.full_name())}</a>'
                for x in spouses
            )
            rel_rows.append(f'<div><span class="fact-label">Partner:</span> {links}</div>')

        children = _sorted_children_of_person(sub, p.id)
        if children:
            links = ", ".join(
                f'<a href="#person-{html.escape(x.id)}">{html.escape(x.full_name())}</a>'
                for x in children
            )
            rel_rows.append(f'<div><span class="fact-label">Kinder:</span> {links}</div>')

        events_html = ""
        if p.events:
            ev_items = []
            for ev in p.events:
                bits = [f"<strong>{html.escape(ev.kind)}</strong>"]
                if ev.date:
                    bits.append(html.escape(ev.date))
                if ev.place:
                    bits.append(html.escape(ev.place))
                line = " · ".join(bits)
                if ev.note:
                    line += f" — {html.escape(ev.note)}"
                ev_html = f"<li>{line}"
                verse = getattr(ev, "verse", "").strip()
                if verse:
                    ev_html += f'<blockquote class="ev-verse">❝ {html.escape(verse)}</blockquote>'
                imgs = [str(x) for x in getattr(ev, "images", []) if str(x).strip()]
                if imgs:
                    thumbs = []
                    for img_path in imgs:
                        uri = _image_to_data_uri(img_path)
                        if uri:
                            thumbs.append(f'<img class="ev-img" src="{uri}" alt="{html.escape(os.path.basename(img_path))}" loading="lazy">')
                    if thumbs:
                        ev_html += f'<div class="ev-images">{"".join(thumbs)}</div>'
                ev_html += "</li>"
                ev_items.append(ev_html)
            events_html = f'<div class="person-events"><h4>Ereignisse</h4><ul>{"".join(ev_items)}</ul></div>'

        notes_html = ""
        if p.notes.strip():
            formatted_notes = "<br>".join(html.escape(l) for l in p.notes.strip().splitlines())
            notes_html = f'<div class="person-notes"><h4>Biografie &amp; Notizen</h4><p>{formatted_notes}</p></div>'

        person_cards_html.append(
            f'<article class="person-card" id="person-{html.escape(p.id)}" '
            f'style="border-top: 4px solid {bar_color};">'
            f'<div class="person-top">'
            f'{avatar_html}'
            f'<div class="person-head">'
            f'<h3>{html.escape(p.full_name())}{twin_head_badge}</h3>'
            f'{birth_name_line}'
            f'<div class="lifespan">{html.escape(p.life_span())}</div>'
            f'</div>'
            f'</div>'
            f'<div class="person-facts">{"".join(facts)}</div>'
            f'<div class="person-rels">{"".join(rel_rows)}</div>'
            f'{notes_html}'
            f'{events_html}'
            f'</article>'
        )

    # Zeitleiste bauen
    timeline_rows_html: list[str] = []
    for entry in timeline:
        place_bit = f' <span class="tl-place">· {html.escape(entry["place"])}</span>' if entry["place"] else ""
        note_bit = f'<div class="tl-note">{html.escape(entry["note"])}</div>' if entry["note"] else ""
        timeline_rows_html.append(
            f'<div class="tl-item">'
            f'<div class="tl-date">{html.escape(entry["date"])}</div>'
            f'<div class="tl-dot"></div>'
            f'<div class="tl-body">'
            f'<span class="tl-kind">{html.escape(entry["kind"])}</span> '
            f'<a href="{html.escape(entry["anchor"])}"><strong>{html.escape(entry["title"])}</strong></a>'
            f'{place_bit}'
            f'{note_bit}'
            f'</div>'
            f'</div>'
        )

    ai_badge_html = (
        '<span class="ai-badge">Mit KI-Erzähltext erstellt</span>'
        if ai_used
        else ""
    )

    doc_html = f"""<!DOCTYPE html>
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{html.escape(book_title)}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Bodoni+Moda:opsz,wght@6..96,400;6..96,500;6..96,600&family=Crimson+Pro:wght@400;600;700&family=Spline+Sans+Mono:wght@400;500&display=swap" rel="stylesheet">
  <style>
    :root {{
      --bg: {theme["bg"]};
      --box-fill: {theme["box_fill"]};
      --box-outline: {theme["box_outline"]};
      --box-shadow: {theme["box_shadow"]};
      --text: {theme["text"]};
      --subtext: {theme["subtext"]};
      --line: {theme["line"]};
      --accent: {theme["accent"]};
      --male: {theme["male"]};
      --female: {theme["female"]};
      --diverse: {theme["diverse"]};
      --card-radius: {float(theme.get("card_radius", 8.0)):.1f}px;
    }}

    * {{
      box-sizing: border-box;
    }}

    html {{
      scroll-behavior: smooth;
    }}

    body {{
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--text);
      font-family: "Crimson Pro", Georgia, "Palatino Linotype", "Book Antiqua", "Times New Roman", serif;
      line-height: 1.65;
      font-size: 16px;
    }}

    h1, h2, h3, .cover h1 {{
      font-family: "Bodoni Moda", "Crimson Pro", Georgia, serif;
    }}

    .lifespan, .badge, .meta-item, .cover-meta, .tl-date, .fam-num, .cover-kicker, .label-mono {{
      font-family: "Spline Sans Mono", ui-monospace, "Cascadia Mono", Menlo, Consolas, monospace;
      font-variant-numeric: tabular-nums;
    }}

    a {{
      color: var(--accent);
      text-decoration: none;
    }}
    a:hover {{
      text-decoration: underline;
    }}

    .book {{
      max-width: 960px;
      margin: 0 auto;
      padding: 32px 24px 64px;
    }}

    /* Titelseite */
    .cover {{
      background: var(--box-fill);
      border: 2px solid var(--box-outline);
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.08);
      border-radius: 10px;
      padding: 64px 48px;
      text-align: center;
      position: relative;
      margin-bottom: 40px;
    }}
    .cover::before {{
      content: "";
      position: absolute;
      inset: 12px;
      border: 1px solid var(--line);
      border-radius: 6px;
      pointer-events: none;
      opacity: 0.65;
    }}
    .cover-kicker {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      text-transform: uppercase;
      letter-spacing: 0.22em;
      font-size: 0.78rem;
      color: var(--accent);
      margin-bottom: 14px;
    }}
    .cover h1 {{
      margin: 0 0 12px;
      font-size: 2.6rem;
      line-height: 1.2;
      font-weight: 700;
      color: var(--text);
    }}
    .cover-sub {{
      font-size: 1.15rem;
      color: var(--subtext);
      font-style: italic;
      margin-bottom: 32px;
    }}
    .cover-rule {{
      width: 96px;
      height: 2px;
      background: var(--accent);
      margin: 0 auto 32px;
    }}
    .stats-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(110px, 1fr));
      gap: 14px;
      max-width: 640px;
      margin: 0 auto 28px;
    }}
    .stat-box {{
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      border-radius: 8px;
      padding: 12px 10px;
    }}
    .stat-num {{
      font-size: 1.45rem;
      font-weight: 700;
      color: var(--accent);
      line-height: 1.2;
    }}
    .stat-lbl {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.75rem;
      color: var(--subtext);
      text-transform: uppercase;
      letter-spacing: 0.08em;
      margin-top: 4px;
    }}
    .cover-meta {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.85rem;
      color: var(--subtext);
    }}
    .ai-badge {{
      display: inline-block;
      margin-top: 12px;
      padding: 4px 12px;
      border-radius: 999px;
      background: var(--bg);
      border: 1px solid var(--accent);
      color: var(--accent);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
    }}

    /* Sektionen */
    section.chapter {{
      background: var(--box-fill);
      border: 1px solid var(--box-shadow);
      border-radius: 10px;
      padding: 32px 36px;
      margin-bottom: 32px;
      box-shadow: 0 4px 16px rgba(0, 0, 0, 0.04);
    }}
    .chapter-title {{
      margin: 0 0 20px;
      padding-bottom: 10px;
      border-bottom: 2px solid var(--accent);
      font-size: 1.55rem;
      color: var(--text);
    }}
    .narrative-sub {{
      margin: 22px 0 8px;
      font-size: 1.15rem;
      color: var(--accent);
    }}

    /* Inhaltsverzeichnis */
    .toc-list {{
      list-style: none;
      padding: 0;
      margin: 0;
      display: grid;
      grid-template-columns: repeat(2, minmax(220px, 1fr));
      gap: 10px 24px;
    }}
    .toc-list li {{
      padding: 8px 12px;
      background: var(--bg);
      border-left: 3px solid var(--accent);
      border-radius: 4px;
    }}

    /* Familienübersicht */
    .family-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 16px;
    }}
    .family-card {{
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      border-left: 4px solid var(--accent);
      border-radius: var(--card-radius);
      padding: 16px 20px;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .family-header {{
      display: flex;
      align-items: baseline;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .family-num {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.1em;
      color: var(--subtext);
    }}
    .family-card h3 {{
      margin: 0;
      font-size: 1.15rem;
    }}
    .family-meta {{
      margin-top: 8px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px 14px;
      align-items: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.85rem;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: 999px;
      background: var(--box-fill);
      border: 1px solid var(--line);
      color: var(--text);
      font-size: 0.78rem;
    }}
    .twin-badge {{
      display: inline-block;
      padding: 1px 8px;
      margin-left: 4px;
      border-radius: 999px;
      background: var(--box-fill);
      border: 1px solid var(--accent);
      color: var(--accent);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.72rem;
      font-weight: 600;
      vertical-align: middle;
    }}
    .meta-item {{
      color: var(--subtext);
    }}
    .fam-children {{
      margin-top: 10px;
      font-size: 0.95rem;
    }}
    .fam-children ul {{
      margin: 4px 0 0 18px;
      padding: 0;
    }}
    .fam-note {{
      margin: 10px 0 0;
      font-style: italic;
      color: var(--subtext);
    }}
    .fam-verse, .ev-verse {{
      margin: 8px 0 0;
      padding: 6px 12px;
      border-left: 3px solid var(--accent);
      font-style: italic;
      color: var(--subtext);
      background: var(--box-fill);
      border-radius: 0 8px 8px 0;
    }}
    .ev-images {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 6px;
    }}
    .ev-img {{
      width: 96px;
      height: 72px;
      object-fit: cover;
      border-radius: 8px;
      border: 1px solid var(--box-shadow);
    }}
    .muted {{
      color: var(--subtext);
      font-size: 0.88em;
    }}

    /* Personenkarten */
    .person-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 18px;
    }}
    .person-card {{
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      border-radius: var(--card-radius);
      padding: 18px;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .person-top {{
      display: flex;
      gap: 14px;
      align-items: center;
      margin-bottom: 12px;
    }}
    .avatar-img {{
      width: 64px;
      height: 64px;
      border-radius: 50%;
      object-fit: cover;
      border: 2px solid var(--box-outline);
      flex-shrink: 0;
    }}
    .avatar-monogram {{
      width: 64px;
      height: 64px;
      border-radius: 50%;
      border: 2px solid;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-weight: 700;
      font-size: 1.2rem;
      flex-shrink: 0;
    }}
    .person-head h3 {{
      margin: 0;
      font-size: 1.12rem;
      line-height: 1.3;
    }}
    .birth-name {{
      font-size: 0.88rem;
      color: var(--subtext);
      font-style: italic;
    }}
    .lifespan {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.85rem;
      color: var(--accent);
      margin-top: 2px;
    }}
    .person-facts, .person-rels {{
      font-size: 0.92rem;
      margin-top: 8px;
    }}
    .person-rels {{
      padding-top: 8px;
      border-top: 1px dashed var(--box-shadow);
    }}
    .fact-label {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--subtext);
      margin-right: 4px;
    }}
    .person-notes, .person-events {{
      margin-top: 10px;
      padding-top: 8px;
      border-top: 1px dashed var(--box-shadow);
      font-size: 0.9rem;
    }}
    .person-notes h4, .person-events h4 {{
      margin: 0 0 4px;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--subtext);
    }}
    .person-notes p {{
      margin: 0;
    }}
    .person-events ul {{
      margin: 4px 0 0 18px;
      padding: 0;
    }}

    /* Zeitleiste */
    .timeline {{
      position: relative;
      padding-left: 16px;
    }}
    .tl-item {{
      display: grid;
      grid-template-columns: 120px 18px 1fr;
      gap: 12px;
      align-items: start;
      padding: 8px 0;
      border-bottom: 1px dotted var(--box-shadow);
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .tl-date {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.85rem;
      font-weight: 600;
      color: var(--accent);
      text-align: right;
    }}
    .tl-dot {{
      width: 10px;
      height: 10px;
      border-radius: 50%;
      background: var(--accent);
      margin: 6px auto 0;
    }}
    .tl-kind {{
      display: inline-block;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--subtext);
      margin-right: 6px;
    }}
    .tl-place {{
      color: var(--subtext);
      font-size: 0.92rem;
    }}
    .tl-note {{
      color: var(--subtext);
      font-size: 0.88rem;
      font-style: italic;
    }}

    /* Fußzeile */
    footer.colophon {{
      text-align: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.82rem;
      color: var(--subtext);
      padding-top: 12px;
    }}

    @media (max-width: 720px) {{
      .stats-grid {{
        grid-template-columns: repeat(2, 1fr);
      }}
      .person-grid, .toc-list {{
        grid-template-columns: 1fr;
      }}
      .tl-item {{
        grid-template-columns: 88px 14px 1fr;
      }}
      .cover {{
        padding: 36px 20px;
      }}
      section.chapter {{
        padding: 22px 18px;
      }}
    }}

    @media print {{
      body {{
        background: #ffffff;
        color: #1f1f1f;
        font-size: 11pt;
        -webkit-print-color-adjust: exact;
        print-color-adjust: exact;
      }}
      .book {{
        max-width: none;
        padding: 0;
      }}
      .cover {{
        page-break-after: always;
        break-after: page;
        box-shadow: none;
        margin-bottom: 0;
      }}
      section.chapter {{
        box-shadow: none;
        page-break-before: auto;
        break-inside: auto;
      }}
      #sec-families, #sec-persons, #sec-timeline {{
        page-break-before: always;
        break-before: page;
      }}
      .person-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }}
      a {{
        color: inherit;
        text-decoration: none;
      }}
    }}
  </style>
</head>
<body>
  <main class="book">
    <header class="cover">
      <div class="cover-kicker">Familienbuch</div>
      <h1>{html.escape(book_title)}</h1>
      <div class="cover-sub">{html.escape(book_subtitle)}</div>
      <div class="cover-rule"></div>
      <div class="stats-grid">
        <div class="stat-box">
          <div class="stat-num">{len(sub.persons)}</div>
          <div class="stat-lbl">Personen</div>
        </div>
        <div class="stat-box">
          <div class="stat-num">{len(sub.families)}</div>
          <div class="stat-lbl">Familien</div>
        </div>
        <div class="stat-box">
          <div class="stat-num">{gens}</div>
          <div class="stat-lbl">Generationen</div>
        </div>
        <div class="stat-box">
          <div class="stat-num">{html.escape(year_span)}</div>
          <div class="stat-lbl">Zeitraum</div>
        </div>
      </div>
      <div class="cover-meta">Erstellt am {today_str} &middot; Theme: {html.escape(theme_name)}</div>
      {ai_badge_html}
    </header>

    <section class="chapter" id="sec-toc">
      <h2 class="chapter-title">Inhaltsverzeichnis</h2>
      <ul class="toc-list">
        <li><a href="#sec-narrative">1. Vorwort &amp; Familiengeschichte</a></li>
        <li><a href="#sec-families">2. Familien&uuml;bersicht ({len(sub.families)})</a></li>
        <li><a href="#sec-persons">3. Personenregister &amp; Portr&auml;ts ({len(sub.persons)})</a></li>
        <li><a href="#sec-timeline">4. Chronologische Zeitleiste ({len(timeline)})</a></li>
      </ul>
    </section>

    <section class="chapter" id="sec-narrative">
      <h2 class="chapter-title">1. Vorwort &amp; Familiengeschichte</h2>
      {narrative_html}
    </section>

    <section class="chapter" id="sec-families">
      <h2 class="chapter-title">2. Familien&uuml;bersicht</h2>
      <div class="family-grid">
        {"".join(family_cards_html) if family_cards_html else '<p class="muted">Keine Familienverbindungen erfasst.</p>'}
      </div>
    </section>

    <section class="chapter" id="sec-persons">
      <h2 class="chapter-title">3. Personenregister &amp; Portr&auml;ts</h2>
      <div class="person-grid">
        {"".join(person_cards_html) if person_cards_html else '<p class="muted">Keine Personen im Stammbaum erfasst.</p>'}
      </div>
    </section>

    <section class="chapter" id="sec-timeline">
      <h2 class="chapter-title">4. Chronologische Zeitleiste</h2>
      <div class="timeline">
        {"".join(timeline_rows_html) if timeline_rows_html else '<p class="muted">Keine datierten Ereignisse vorhanden.</p>'}
      </div>
    </section>

    <footer class="colophon">
      Gedruckt &amp; zusammengestellt am {today_str}.
    </footer>
  </main>
</body>
</html>
"""

    out_path.write_text(doc_html, encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# Feature D: KI-Design-Studio (personalisierte Stammbaum-Gestaltung)
# ---------------------------------------------------------------------------

_DESIGN_VALID_CARD_STYLES = {"classic", "modern", "double_border", "banner", "ornate"}
_DESIGN_VALID_CONNECTOR_STYLES = {"curved", "orthogonal"}
_DESIGN_VALID_LAYOUT_STYLES = set(LAYOUT_STYLES.keys())
_DESIGN_COLOR_KEYS = {
    "bg",
    "box_fill",
    "box_outline",
    "box_shadow",
    "text",
    "subtext",
    "line",
    "accent",
    "male",
    "female",
    "diverse",
    "male_bar",
    "female_bar",
    "diverse_bar",
    "couple_married",
    "couple_unmarried",
    "couple_divorced",
    "header_bg",
    "ornament_color",
    "ui_bg",
    "ui_surface",
    "ui_surface_alt",
    "ui_border",
    "ui_text",
    "ui_muted",
    "ui_accent",
    "ui_accent_fg",
}


def _normalize_hex_color(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 3 and re.fullmatch(r"[0-9a-fA-F]{3}", raw):
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return f"#{raw.lower()}"
    return None


def _clean_monogram(value: Any, fallback: str = "FS") -> str:
    if isinstance(value, str):
        letters = "".join(ch for ch in value.strip().upper() if ch.isalpha())
        if letters:
            return letters[:2]
    return fallback


def _inspect_tree_for_design(tree: FamilyTree) -> dict[str, Any]:
    surname_counts: Counter[str] = Counter()
    given_names: list[str] = []
    place_counts: Counter[str] = Counter()
    years: list[int] = []

    for p in tree.persons.values():
        eff = p.effective_surname().strip()
        if eff:
            surname_counts[eff] += 1
        elif p.birth_name.strip():
            surname_counts[p.birth_name.strip()] += 1
        if p.given_names.strip() and p.given_names.strip() not in given_names:
            given_names.append(p.given_names.strip())
        for place in (p.birth_place, p.death_place):
            pl = place.strip()
            if pl:
                place_counts[pl] += 1
        for dstr in (p.birth_date, p.death_date):
            for match in re.findall(r"\b(1[0-9]{3}|20[0-9]{2})\b", dstr or ""):
                years.append(int(match))

    top_surnames = [name for name, _ in surname_counts.most_common(3)]
    primary_surname = top_surnames[0] if top_surnames else ""
    top_places = [pl for pl, _ in place_counts.most_common(4)]
    generations = _estimate_generations(tree) if tree.persons else 1

    root_person: Person | None = None
    for rid in tree.root_ids:
        if rid in tree.persons:
            root_person = tree.persons[rid]
            break
    if root_person is None and tree.persons:
        root_person = next(iter(tree.persons.values()))

    primary_given = root_person.given_names.strip() if root_person else (given_names[0] if given_names else "")
    monogram = "FS"
    if primary_given and primary_surname:
        monogram = _clean_monogram(primary_given[0] + primary_surname[0], "FS")
    elif primary_surname:
        monogram = _clean_monogram(primary_surname[:1], "F")
    elif primary_given:
        monogram = _clean_monogram(primary_given[:2], "FS")

    year_span = ""
    if years:
        lo, hi = min(years), max(years)
        year_span = f"{lo}–{hi}" if lo != hi else str(lo)

    return {
        "title": (getattr(tree, "title", "") or "").strip(),
        "person_count": len(tree.persons),
        "family_count": len(tree.families),
        "generations": generations,
        "top_surnames": top_surnames,
        "primary_surname": primary_surname,
        "sample_given_names": given_names[:6],
        "primary_given": primary_given,
        "top_places": top_places,
        "year_span": year_span,
        "monogram": monogram,
    }


_OFFLINE_MOTIF_RULES: list[dict[str, Any]] = [
    {
        "id": "botanical",
        "keywords": (
            "wald", "baum", "grün", "gruen", "berg", "holz", "eich", "tann", "ficht",
            "buche", "birke", "moos", "feld", "wiese", "garten", "kraut", "botan",
            "natur", "forst", "hain", "tal", "acker", "weide", "salbei", "blatt", "lebensbaum",
        ),
        "style_label": "Botanik",
        "base_theme": "Lebensbaum",
        "artwork": "botanical",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "banner",
        "card_radius": 12.0,
        "motto_tpl": "Wurzeln & Flügel – {family}",
        "palette_overrides": {},
        "reason_motif": "die naturverbundene Klangfarbe ({trigger}) inspiriert einen warmen Lebensbaum in Creme- und Salbeitönen mit organisch geschwungenen Ästen",
    },
    {
        "id": "floral",
        "keywords": (
            "rose", "blume", "blüt", "bluet", "linde", "lilie", "veilchen", "kirsch",
            "flieder", "tulpe", "nelke", "mohn", "kranz", "frühling", "fruehling",
            "floral", "romant", "rosa", "blossom", "gartenblüt",
        ),
        "style_label": "Blütenzauber",
        "base_theme": "Kirschblüte",
        "artwork": "floral",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "banner",
        "card_radius": 12.0,
        "motto_tpl": "In voller Blüte durch die Generationen – {family}",
        "palette_overrides": {},
        "reason_motif": "die florale Anmutung ({trigger}) lädt zu zarten Blütenakzenten, sanften Rosétönen und weich gerundeten Karten ein",
    },
    {
        "id": "ocean_watercolor",
        "keywords": (
            "meer", "see", "bach", "fluss", "strom", "welle", "küste", "kueste",
            "hafen", "fischer", "wasser", "rhein", "elbe", "donau", "bodensee",
            "nordsee", "ostsee", "ozean", "blau", "aquarell", "maritim", "frisch",
        ),
        "style_label": "Aquarell & Wasser",
        "base_theme": "Ozean",
        "artwork": "watercolor",
        "connector_style": "curved",
        "layout_style": "classic",
        "card_style": "modern",
        "card_radius": 12.0,
        "motto_tpl": "Wie ein Fluss durch die Zeiten – {family}",
        "palette_overrides": {
            "ornament_color": "#cde4f0",
        },
        "reason_motif": "der Bezug zu Wasser und Weite ({trigger}) passt ideal zu luftigen Aquarell-Lasuren in Meerblau und Türkis",
    },
    {
        "id": "royal_vintage",
        "keywords": (
            "könig", "koenig", "kaiser", "ritter", "gold", "krone", "burg", "schloss",
            "graf", "fürst", "fuerst", "herzog", "adel", "vogt", "schmied", "müller",
            "mueller", "meister", "chronik", "antik", "vintage", "klassisch", "edel",
            "pergament", "wappen", "tradition",
        ),
        "style_label": "Chronik & Gold",
        "base_theme": "Königlich",
        "artwork": "vintage",
        "connector_style": "curved",
        "layout_style": "classic",
        "card_style": "ornate",
        "card_radius": 8.0,
        "motto_tpl": "Tradition, Würde & Beständigkeit – {family}",
        "palette_overrides": {},
        "reason_motif": "der traditionsreiche Klang ({trigger}) verlangt nach edlem Pergament-Ton, Goldakzenten und einer klassischen Chronik-Rahmung",
    },
    {
        "id": "celestial",
        "keywords": (
            "stern", "nacht", "licht", "mond", "sonne", "himmel", "strahl", "glanz",
            "funk", "leucht", "dunkel", "kosmos", "galax", "celestial", "magisch",
        ),
        "style_label": "Sternenhimmel",
        "base_theme": "Nachthimmel",
        "artwork": "celestial",
        "connector_style": "curved",
        "layout_style": "radial",
        "card_style": "double_border",
        "card_radius": 10.0,
        "motto_tpl": "Unter einem Stern vereint – {family}",
        "palette_overrides": {},
        "reason_motif": "das himmlische Motiv ({trigger}) wird als tiefblauer Sternenhimmel mit feinen Goldlinien und Fächer-Komposition umgesetzt",
    },
    {
        "id": "minimal",
        "keywords": (
            "modern", "minimal", "bauhaus", "klar", "schlicht", "nordisch", "scandi",
            "architekt", "geometr", "clean", "purist",
        ),
        "style_label": "Editorial Minimal",
        "base_theme": "Bauhaus",
        "artwork": "minimal",
        "connector_style": "orthogonal",
        "layout_style": "horizontal",
        "card_style": "modern",
        "card_radius": 4.0,
        "motto_tpl": "Klarheit über Generationen – {family}",
        "palette_overrides": {},
        "reason_motif": "der Wunsch nach Klarheit ({trigger}) spricht für ein modernes Editorial-Layout mit präzisen Linien und kompakter Quer-Anordnung",
    },
    {
        "id": "festive_watercolor",
        "keywords": (
            "fest", "freude", "bunt", "sonnig", "fröhlich", "froehlich", "verspielt",
            "kind", "herz", "liebe", "warm", "pastell", "etsy", "canva", "sommer",
        ),
        "style_label": "Sonnen-Aquarell",
        "base_theme": "Familienfest",
        "artwork": "watercolor",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "modern",
        "card_radius": 13.0,
        "motto_tpl": "Gemeinsam wachsen & feiern – {family}",
        "palette_overrides": {},
        "reason_motif": "die herzliche, lebendige Stimmung ({trigger}) strahlt in warmem Elfenbein mit Koralle, Petrol und Butterblume",
    },
]

_CURATED_HASH_PALETTES: list[dict[str, Any]] = [
    {
        "style_label": "Botanik-Salbei",
        "base_theme": "Lebensbaum",
        "artwork": "botanical",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "banner",
        "card_radius": 12.0,
        "motto_tpl": "Starke Wurzeln, lebendige Zweige – {family}",
        "palette_overrides": {
            "accent": "#c28642",
            "ornament_color": "#c8dac0",
        },
        "reason_motif": "eine handverlesene botanische Komposition in warmem Creme, Salbeigrün und Honiggold hebt die Verbundenheit der Generationen hervor",
    },
    {
        "style_label": "Familien-Aquarell",
        "base_theme": "Familienfest",
        "artwork": "watercolor",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "modern",
        "card_radius": 13.0,
        "motto_tpl": "Verbunden durch Liebe & Erinnerung – {family}",
        "palette_overrides": {
            "accent": "#e0765a",
            "ornament_color": "#f6d7c6",
        },
        "reason_motif": "sanfte Aquarell-Lasuren in warmem Elfenbein, Koralle und Petrol sorgen für eine einladende, verspielte Poster-Ästhetik",
    },
    {
        "style_label": "Lavendel-Aquarell",
        "base_theme": "Aquarell",
        "artwork": "watercolor",
        "connector_style": "curved",
        "layout_style": "classic",
        "card_style": "modern",
        "card_radius": 12.0,
        "motto_tpl": "Jede Geschichte ein eigener Farbton – {family}",
        "palette_overrides": {
            "accent": "#d98470",
            "ornament_color": "#e4d6f2",
        },
        "reason_motif": "zarte Lavendel- und Pfirsich-Pastelle verleihen dem Stammbaum eine leichte, künstlerische Handschrift",
    },
    {
        "style_label": "Blüten-Atelier",
        "base_theme": "Kirschblüte",
        "artwork": "floral",
        "connector_style": "curved",
        "layout_style": "tree_up",
        "card_style": "banner",
        "card_radius": 12.0,
        "motto_tpl": "Aus feinen Wurzeln erwächst Schönheit – {family}",
        "palette_overrides": {
            "ornament_color": "#f4cad6",
        },
        "reason_motif": "feine Blütenornamente und harmonische Rosé- und Schieferakzente schaffen ein liebevolles Erinnerungsstück",
    },
    {
        "style_label": "Goldene Chronik",
        "base_theme": "Elegant",
        "artwork": "vintage",
        "connector_style": "curved",
        "layout_style": "classic",
        "card_style": "double_border",
        "card_radius": 8.0,
        "motto_tpl": "Bewahrt für kommende Generationen – {family}",
        "palette_overrides": {
            "accent": "#a67542",
            "ornament_color": "#e6dac7",
        },
        "reason_motif": "warme Naturpapiertöne, doppelte Rahmenlinien und sanfte Goldakzente verleihen der Familiengeschichte zeitlose Eleganz",
    },
]


def _closest_base_theme(artwork: str, is_dark: bool | None = None, base_hint: str = "") -> dict[str, Any]:
    if base_hint and base_hint in THEMES:
        return dict(THEMES[base_hint])
    if is_dark is True:
        return dict(THEMES["Modern"] if artwork == "minimal" else THEMES["Nachthimmel"])
    mapping = {
        "botanical": "Lebensbaum",
        "watercolor": "Familienfest",
        "floral": "Kirschblüte",
        "vintage": "Klassisch",
        "celestial": "Nachthimmel",
        "minimal": "Bauhaus",
    }
    return dict(THEMES[mapping.get(artwork, DEFAULT_THEME)])


def _finalize_design_proposal(
    raw: dict[str, Any],
    fallback: dict[str, Any],
) -> dict[str, Any]:
    artwork = str(raw.get("artwork") or "").strip().lower()
    if artwork not in ARTWORK_STYLES:
        artwork = fallback["artwork"]

    connector_style = str(raw.get("connector_style") or "").strip().lower()
    if connector_style not in _DESIGN_VALID_CONNECTOR_STYLES:
        connector_style = fallback["connector_style"]

    layout_style = str(raw.get("layout_style") or "").strip().lower()
    if layout_style not in _DESIGN_VALID_LAYOUT_STYLES:
        layout_style = fallback["layout_style"]

    card_style = str(raw.get("card_style") or "").strip().lower()
    if card_style not in _DESIGN_VALID_CARD_STYLES:
        card_style = fallback["card_style"]

    try:
        card_radius = float(raw.get("card_radius", fallback["card_radius"]))
        card_radius = max(0.0, min(24.0, card_radius))
    except (TypeError, ValueError):
        card_radius = float(fallback["card_radius"])

    name = _norm_str(raw.get("name")) or fallback["name"]
    rationale = _norm_str(raw.get("rationale")) or fallback["rationale"]
    motto = _norm_str(raw.get("motto")) or fallback["motto"]
    monogram = _clean_monogram(raw.get("monogram"), fallback["monogram"])

    raw_theme = raw.get("theme")
    if not isinstance(raw_theme, dict):
        raw_theme = raw.get("palette") if isinstance(raw.get("palette"), dict) else {}

    is_dark_val = raw_theme.get("is_dark")
    if not isinstance(is_dark_val, bool):
        is_dark_val = raw.get("is_dark") if isinstance(raw.get("is_dark"), bool) else None

    base_hint = _norm_str(raw.get("base_theme") or raw_theme.get("base_theme"))
    theme = _closest_base_theme(artwork, is_dark=is_dark_val, base_hint=base_hint)

    for key in _DESIGN_COLOR_KEYS:
        norm_hex = _normalize_hex_color(raw_theme.get(key))
        if norm_hex is None:
            norm_hex = _normalize_hex_color(raw.get(key))
        if norm_hex is not None:
            theme[key] = norm_hex

    if isinstance(is_dark_val, bool):
        theme["is_dark"] = is_dark_val

    theme["artwork"] = artwork
    theme["connector_style"] = connector_style
    theme["card_style"] = card_style
    theme["card_radius"] = card_radius
    theme["motto"] = motto
    theme["monogram"] = monogram

    return {
        "name": name,
        "rationale": rationale,
        "motto": motto,
        "monogram": monogram,
        "artwork": artwork,
        "connector_style": connector_style,
        "layout_style": layout_style,
        "card_style": card_style,
        "card_radius": card_radius,
        "theme": theme,
    }


def _generate_offline_design(profile: dict[str, Any], mood_prompt: str = "") -> dict[str, Any]:
    mood_clean = (mood_prompt or "").strip()
    mood_lower = mood_clean.lower()

    primary_surname = profile["primary_surname"]
    family_label = f"Familie {primary_surname}" if primary_surname else (profile["title"] or "Unsere Familie")

    # 1. Check explicit mood prompt first, then surnames/places/given names
    matched_rule: dict[str, Any] | None = None
    matched_trigger = ""

    if mood_lower:
        for rule in _OFFLINE_MOTIF_RULES:
            for kw in rule["keywords"]:
                if kw in mood_lower:
                    matched_rule = rule
                    matched_trigger = mood_clean
                    break
            if matched_rule is not None:
                break

    if matched_rule is None:
        search_tokens = (
            [(s, s.lower()) for s in profile["top_surnames"]]
            + [(pl, pl.lower()) for pl in profile["top_places"]]
            + [(gn, gn.lower()) for gn in profile["sample_given_names"]]
        )
        for rule in _OFFLINE_MOTIF_RULES:
            for orig, low in search_tokens:
                if any(kw in low for kw in rule["keywords"]):
                    matched_rule = rule
                    matched_trigger = orig
                    break
            if matched_rule is not None:
                break

    if matched_rule is None:
        seed_text = "|".join(
            [primary_surname] + profile["top_surnames"] + profile["sample_given_names"][:2] + [profile["title"]]
        ).strip("|") or "GideonsStammbaum"
        digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
        matched_rule = _CURATED_HASH_PALETTES[digest[0] % len(_CURATED_HASH_PALETTES)]
        matched_trigger = primary_surname or family_label

    layout_style = matched_rule["layout_style"]
    if mood_lower:
        if any(k in mood_lower for k in ("quer", "horizontal", "hochformat", "kompakt")):
            layout_style = "horizontal"
        elif any(k in mood_lower for k in ("fächer", "faecher", "kreis", "radial")):
            layout_style = "radial"
        elif any(k in mood_lower for k in ("lebensbaum", "krone", "wurzeln")):
            layout_style = "tree_up"
        elif any(k in mood_lower for k in ("klassisch", "oben nach unten")):
            layout_style = "classic"

    name = f"{family_label} – {matched_rule['style_label']}"
    motto = matched_rule["motto_tpl"].format(family=family_label)
    monogram = profile["monogram"]

    theme = dict(THEMES[matched_rule["base_theme"]])
    theme.update(matched_rule.get("palette_overrides", {}))
    theme["artwork"] = matched_rule["artwork"]
    theme["connector_style"] = matched_rule["connector_style"]
    theme["card_style"] = matched_rule["card_style"]
    theme["card_radius"] = float(matched_rule["card_radius"])
    theme["motto"] = motto
    theme["monogram"] = monogram

    # Build a rich German rationale mentioning real family details
    rationale_parts: list[str] = []
    motif_text = matched_rule["reason_motif"].format(trigger=matched_trigger)
    rationale_parts.append(f"Für {family_label} wurde der Stil „{matched_rule['style_label']}“ entworfen: {motif_text}.")
    details: list[str] = []
    if profile["top_places"]:
        details.append(f"Orte wie {', '.join(profile['top_places'][:2])}")
    if profile["generations"] > 1:
        details.append(f"{profile['generations']} Generationen")
    if profile["year_span"]:
        details.append(f"Zeitraum {profile['year_span']}")
    if details:
        rationale_parts.append(
            f"Berücksichtigt wurden {' · '.join(details)} sowie das Familien-Monogramm „{monogram}“."
        )
    if mood_clean:
        rationale_parts.append(f"Deine Stimmungsvorgabe („{mood_clean}“) ist direkt in Farb- und Layoutwahl eingeflossen.")

    return {
        "name": name,
        "rationale": " ".join(rationale_parts),
        "motto": motto,
        "monogram": monogram,
        "artwork": matched_rule["artwork"],
        "connector_style": matched_rule["connector_style"],
        "layout_style": layout_style,
        "card_style": matched_rule["card_style"],
        "card_radius": float(matched_rule["card_radius"]),
        "theme": theme,
    }


def suggest_ai_design(
    tree: FamilyTree,
    config: AIConfig | None = None,
    mood_prompt: str = "",
    use_ai: bool = True,
) -> dict[str, Any]:
    """Erstellt einen personalisierten Stammbaum-Designvorschlag (KI oder Offline-Kreativgenerator).

    Analysiert häufige Nachnamen, Vornamen, Geburtsorte und Generationenspanne des
    Stammbaums und liefert ein vollständiges Design-Paket inkl. validierter Theme-Palette
    (alle Karten- und UI-Chrome-Schlüssel).
    """
    profile = _inspect_tree_for_design(tree)
    offline_proposal = _generate_offline_design(profile, mood_prompt=mood_prompt)

    if not use_ai or config is None or not config.has_api_key():
        return offline_proposal

    surnames_txt = ", ".join(profile["top_surnames"]) or "unbekannt"
    givens_txt = ", ".join(profile["sample_given_names"]) or "keine"
    places_txt = ", ".join(profile["top_places"]) or "keine"
    mood_txt = (mood_prompt or "").strip() or "Keine spezielle Vorgabe – frei, herzlich und hochwertig gestalten."

    system_prompt = (
        "Du bist ein preisgekrönter Art Director für hochwertige, verspielte und stilvolle "
        "Familienstammbaum-Poster (Etsy/Canva-Bestseller-Qualität). "
        "Antworte AUSSCHLIESSLICH mit einem gültigen JSON-Objekt ohne zusätzlichen Text.\n\n"
        "Wähle harmonische, gut lesbare Farben im #rrggbb-Format (hoher Kontrast zwischen "
        "text/subtext und box_fill sowie zwischen ui_text und ui_bg/ui_surface).\n"
        f"Erlaubte Werte:\n"
        f"- artwork: {', '.join(ARTWORK_STYLES)}\n"
        f"- connector_style: curved | orthogonal\n"
        f"- layout_style: {', '.join(LAYOUT_STYLES.keys())}\n"
        f"- card_style: classic | modern | double_border | banner | ornate\n"
        f"- card_radius: Zahl zwischen 2.0 und 16.0\n\n"
        "Erforderliches JSON-Schema:\n"
        "{\n"
        '  "name": "z. B. Familie Schmalzhaf – Botanik",\n'
        '  "rationale": "2-3 Sätze auf Deutsch, wie Nachname, Vornamen, Orte und Stimmung das Design inspiriert haben",\n'
        '  "motto": "Kurzes poetisches Familienmotto auf Deutsch",\n'
        '  "monogram": "1-2 Großbuchstaben",\n'
        '  "artwork": "botanical",\n'
        '  "connector_style": "curved",\n'
        '  "layout_style": "tree_up",\n'
        '  "card_style": "banner",\n'
        '  "card_radius": 12.0,\n'
        '  "theme": {\n'
        '    "bg": "#f8f4ea", "box_fill": "#fffdf8", "box_outline": "#5c7a56", "box_shadow": "#dde2d2",\n'
        '    "text": "#263322", "subtext": "#5d6e58", "line": "#728f67", "accent": "#c48b47",\n'
        '    "male": "#dfebd8", "female": "#f7e6d6", "diverse": "#eae5f2",\n'
        '    "male_bar": "#587d52", "female_bar": "#c47d52", "diverse_bar": "#7f6c96",\n'
        '    "couple_married": "#c48b47", "couple_unmarried": "#587d52", "couple_divorced": "#b0584d",\n'
        '    "header_bg": "#ece6d6", "ornament_color": "#c5d7bd", "is_dark": false,\n'
        '    "ui_bg": "#f0ebde", "ui_surface": "#fcfaf3", "ui_surface_alt": "#e4decb",\n'
        '    "ui_border": "#c9c4b0", "ui_text": "#243020", "ui_muted": "#5a6b55",\n'
        '    "ui_accent": "#587d52", "ui_accent_fg": "#ffffff"\n'
        "  }\n"
        "}"
    )

    user_prompt = (
        f"Entwirf ein individuelles Stammbaum-Design für diese Familie:\n"
        f"- Titel: {profile['title'] or 'Familienstammbaum'}\n"
        f"- Häufigste Nachnamen: {surnames_txt}\n"
        f"- Vornamen im Baum: {givens_txt}\n"
        f"- Geburts-/Lebensorte: {places_txt}\n"
        f"- Personen: {profile['person_count']}, Familien: {profile['family_count']}, "
        f"Generationen: {profile['generations']}, Zeitraum: {profile['year_span'] or 'unbekannt'}\n"
        f"- Gewünschte Stimmung / Stilrichtung: {mood_txt}\n"
    )

    raw_reply = call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=True,
        timeout=45,
    )

    cleaned = _strip_json_fences(raw_reply)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return offline_proposal

    if not isinstance(parsed, dict):
        return offline_proposal

    return _finalize_design_proposal(parsed, offline_proposal)



def parse_design_proposal_text(raw_text: str, tree: FamilyTree) -> dict[str, Any]:
    """Parst einen per Copy & Paste \u00fcbernommenen KI-Designvorschlag (JSON, auch mit ```-Fences).

    Wird z. B. verwendet, wenn der Designvorschlag au\u00dferhalb der App erstellt und als Text
    eingef\u00fcgt wird. Ung\u00fcltiges JSON wirft ValueError.
    """
    profile = _inspect_tree_for_design(tree)
    fallback = _generate_offline_design(profile)
    cleaned = _strip_json_fences((raw_text or "").strip())
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Kein g\u00fcltiges JSON im Designvorschlag: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("Der Designvorschlag muss ein JSON-Objekt sein.")
    return _finalize_design_proposal(parsed, fallback)
