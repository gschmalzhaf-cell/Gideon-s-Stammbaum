"""KI-Assistent und Familienchronik-Export für Gideon's Stammbaum.

Verwendet ausschließlich die Python-Standardbibliothek (keine externen Pakete).
Unterstützt Mistral AI, Google Gemini sowie Antigravity / OpenAI-kompatible Endpunkte.
"""

from __future__ import annotations

import base64
import hashlib
import html
import http.client
import json
import mimetypes
import os
import re
import socket
import sys
import time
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


_RETRYABLE_HTTP_CODES = {408, 429, 500, 502, 503, 504}
DEFAULT_LLM_TIMEOUT = 60
DESIGN_LLM_TIMEOUT = 90
_MAX_TIMEOUT_RETRIES = 1
_MAX_RETRY_AFTER_SECONDS = 10.0


def _is_timeout_exception(exc: BaseException) -> bool:
    """Erkennt direkte und in URLError gekapselte Socket-/HTTP-Timeouts."""
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return True
        if reason is not None:
            reason_txt = str(reason).lower()
            if "timed out" in reason_txt or "timeout" in reason_txt:
                return True
    return False


def _is_transient_network_exception(exc: BaseException) -> bool:
    """Erkennt kurzzeitige Verbindungsabbrüche, bei denen ein erneuter Versuch sinnvoll ist."""
    transient_types = (
        http.client.RemoteDisconnected,
        http.client.IncompleteRead,
        ConnectionResetError,
        ConnectionAbortedError,
        BrokenPipeError,
    )
    if isinstance(exc, transient_types):
        return True
    if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, transient_types):
        return True
    return False


def _parse_retry_after(headers: Any, default_delay: float) -> float:
    """Liest einen optionalen Retry-After-Header (in Sekunden) sicher begrenzt aus."""
    if headers is None:
        return default_delay
    raw = headers.get("Retry-After") if hasattr(headers, "get") else None
    if not raw:
        return default_delay
    try:
        secs = float(str(raw).strip())
        if secs > 0:
            return min(secs, _MAX_RETRY_AFTER_SECONDS)
    except (TypeError, ValueError):
        pass
    return default_delay


def _openai_endpoint(base_url: str) -> str:
    url = base_url.strip().rstrip("/")
    if not url:
        return PROVIDERS["mistral"]["base_url"]
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return url + "/chat/completions"
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme in ("http", "https") and parsed.netloc and parsed.path in ("", "/"):
        return url + "/v1/chat/completions"
    return url


def call_llm(
    config: AIConfig,
    system_prompt: str,
    user_prompt: str,
    json_mode: bool = False,
    timeout: int = DEFAULT_LLM_TIMEOUT,
    max_tokens: int | None = None,
    max_retries: int = 2,
    retry_backoff: float = 1.5,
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
            "Accept": "application/json",
            "User-Agent": "GideonsStammbaum/1.0",
        }
        gen_cfg: dict[str, Any] = {
            "temperature": 0.2 if json_mode else 0.7,
        }
        if max_tokens is not None and max_tokens > 0:
            gen_cfg["maxOutputTokens"] = int(max_tokens)
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        payload: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": user_prompt}],
                }
            ],
            "generationConfig": gen_cfg,
        }
        if system_prompt:
            payload["systemInstruction"] = {
                "parts": [{"text": system_prompt}],
            }
    else:
        url = _openai_endpoint(base_url)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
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
        if max_tokens is not None and max_tokens > 0:
            payload["max_tokens"] = int(max_tokens)
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

    attempts = max(1, int(max_retries) + 1)
    timeout_retries_used = 0
    response_format_retried = False
    raw_body = ""

    attempt = 0
    while attempt < attempts:
        attempt += 1
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
            break
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            detail = _extract_error_detail(err_body)

            # Manche OpenAI-kompatiblen oder älteren Modelle lehnen response_format ab -> einmalig ohne versuchen
            if (
                exc.code == 400
                and provider != "gemini"
                and "response_format" in payload
                and not response_format_retried
                and ("response_format" in detail.lower() or "json_object" in detail.lower())
            ):
                payload.pop("response_format", None)
                response_format_retried = True
                attempt -= 1
                continue

            if exc.code in _RETRYABLE_HTTP_CODES and attempt < attempts:
                delay = _parse_retry_after(
                    getattr(exc, "headers", None),
                    retry_backoff * (2 ** (attempt - 1)),
                )
                if delay > 0:
                    time.sleep(delay)
                continue

            if exc.code in (401, 403):
                hint = "Ungültiger oder nicht berechtigter API-Schlüssel."
            elif exc.code == 404:
                hint = f"Endpunkt oder Modell „{model}“ nicht gefunden."
            elif exc.code == 408:
                hint = f"Zeitüberschreitung auf Serverseite bei {meta['label']}."
            elif exc.code == 429:
                hint = "Anfragelimit (Rate Limit) oder Kontingent überschritten."
            else:
                hint = f"Serverfehler von {meta['label']}."
            msg = f"HTTP-Fehler {exc.code}: {hint}"
            if detail:
                msg += f" ({detail})"
            raise RuntimeError(msg) from exc
        except (TimeoutError, socket.timeout, urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            if _is_timeout_exception(exc):
                if attempt < attempts and timeout_retries_used < _MAX_TIMEOUT_RETRIES:
                    timeout_retries_used += 1
                    delay = retry_backoff * (2 ** (attempt - 1))
                    if delay > 0:
                        time.sleep(delay)
                    continue
                attempts_info = f"{attempt} Versuche" if attempt > 1 else "1 Versuch"
                raise RuntimeError(
                    f"Zeitüberschreitung nach {timeout} Sekunden bei Anfrage an {meta['label']} "
                    f"(Modell „{model}“, {attempts_info}). "
                    f"Der Dienst antwortet aktuell zu langsam oder ist überlastet. "
                    f"Bitte erneut versuchen oder ein schnelleres Modell (z. B. „{meta['model']}“) wählen."
                ) from exc

            if _is_transient_network_exception(exc) and attempt < attempts:
                delay = retry_backoff * (2 ** (attempt - 1))
                if delay > 0:
                    time.sleep(delay)
                continue

            if isinstance(exc, urllib.error.URLError):
                raise RuntimeError(
                    f"Netzwerkfehler bei Verbindung zu {meta['label']}: {exc.reason}"
                ) from exc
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
        timeout=25,
        max_tokens=64,
        max_retries=1,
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


_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif"}

_VERSE_KIND_LABELS: dict[str, str] = {
    "Taufe": "Taufspruch",
    "Konfirmation": "Konfirmationsspruch",
    "Hochzeit": "Trauspruch",
    "Verlobung": "Verlobungsspruch",
    "Geburt": "Geburtswunsch",
    "Tod": "Gedenkvers",
    "Lebensweisheit": "Lebensweisheit",
    "Adoption": "Segenswort",
    "Beruf": "Leitspruch",
}


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (128, 128, 128)) -> tuple[int, int, int]:
    raw = (hex_color or "").strip().lstrip("#")
    if len(raw) == 3 and re.fullmatch(r"[0-9a-fA-F]{3}", raw):
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", raw):
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    return fallback


def _blend_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = round(r1 + (r2 - r1) * t)
    g = round(g1 + (g2 - g1) * t)
    b = round(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def _rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _hex_to_rgb(hex_color)
    a = max(0.0, min(1.0, float(alpha)))
    return f"rgba({r}, {g}, {b}, {a:.2f})"


def _artwork_corner_svg(artwork: str, accent: str, ornament: str) -> str:
    """Erzeugt ein leichtgewichtiges Inline-SVG-Eckornament passend zum Theme-Artwork."""
    art = (artwork or "vintage").strip().lower()
    acc = html.escape(accent or "#b08d57", quote=True)
    orn = html.escape(ornament or "#dfd4bc", quote=True)

    if art == "botanical":
        body = (
            f'<path d="M8,68 C16,44 36,22 66,10" fill="none" stroke="{acc}" stroke-width="1.6" stroke-linecap="round" opacity="0.72"/>'
            f'<ellipse cx="22" cy="48" rx="9" ry="4.2" transform="rotate(-38 22 48)" fill="{orn}" stroke="{acc}" stroke-width="0.9"/>'
            f'<ellipse cx="32" cy="30" rx="8.5" ry="4" transform="rotate(-12 32 30)" fill="{orn}" stroke="{acc}" stroke-width="0.9"/>'
            f'<ellipse cx="44" cy="36" rx="8" ry="3.8" transform="rotate(34 44 36)" fill="{orn}" stroke="{acc}" stroke-width="0.9"/>'
            f'<ellipse cx="52" cy="18" rx="7" ry="3.4" transform="rotate(-24 52 18)" fill="{orn}" stroke="{acc}" stroke-width="0.9"/>'
            f'<circle cx="14" cy="58" r="2.2" fill="{acc}" opacity="0.8"/>'
            f'<circle cx="64" cy="11" r="2.5" fill="{acc}" opacity="0.85"/>'
            f'<circle cx="57" cy="26" r="1.8" fill="{acc}" opacity="0.65"/>'
        )
    elif art == "floral":
        body = (
            f'<path d="M10,66 Q22,38 56,14" fill="none" stroke="{acc}" stroke-width="1.4" stroke-linecap="round" opacity="0.55"/>'
            f'<ellipse cx="18" cy="52" rx="7.5" ry="3.4" transform="rotate(-48 18 52)" fill="{orn}" opacity="0.85"/>'
            f'<ellipse cx="46" cy="20" rx="6.5" ry="3" transform="rotate(-18 46 20)" fill="{orn}" opacity="0.85"/>'
            f'<g transform="translate(24,24)">'
            f'<ellipse cx="0" cy="-9" rx="4.5" ry="7.2" fill="{orn}" stroke="{acc}" stroke-width="0.8" opacity="0.92"/>'
            f'<ellipse cx="8.6" cy="-2.8" rx="4.5" ry="7.2" transform="rotate(72 8.6 -2.8)" fill="{orn}" stroke="{acc}" stroke-width="0.8" opacity="0.92"/>'
            f'<ellipse cx="5.3" cy="7.3" rx="4.5" ry="7.2" transform="rotate(144 5.3 7.3)" fill="{orn}" stroke="{acc}" stroke-width="0.8" opacity="0.92"/>'
            f'<ellipse cx="-5.3" cy="7.3" rx="4.5" ry="7.2" transform="rotate(216 -5.3 7.3)" fill="{orn}" stroke="{acc}" stroke-width="0.8" opacity="0.92"/>'
            f'<ellipse cx="-8.6" cy="-2.8" rx="4.5" ry="7.2" transform="rotate(288 -8.6 -2.8)" fill="{orn}" stroke="{acc}" stroke-width="0.8" opacity="0.92"/>'
            f'<circle cx="0" cy="0" r="3.6" fill="{acc}"/>'
            f'</g>'
            f'<circle cx="56" cy="14" r="3" fill="{orn}" stroke="{acc}" stroke-width="0.9"/>'
            f'<circle cx="11" cy="64" r="2" fill="{acc}" opacity="0.7"/>'
        )
    elif art == "festlich":
        body = (
            f'<path d="M4,54 Q28,30 62,6" fill="none" stroke="{acc}" stroke-width="1.3" opacity="0.75"/>'
            f'<polygon points="10,47 19,38 19,49" fill="{orn}" stroke="{acc}" stroke-width="0.8"/>'
            f'<polygon points="23,35 33,26 32,38" fill="{acc}" opacity="0.82"/>'
            f'<polygon points="37,23 48,15 45,27" fill="{orn}" stroke="{acc}" stroke-width="0.8"/>'
            f'<path d="M18,16 L20,10 L22,16 L28,18 L22,20 L20,26 L18,20 L12,18 Z" fill="{acc}" opacity="0.82"/>'
            f'<circle cx="56" cy="24" r="2.3" fill="{orn}"/>'
            f'<circle cx="12" cy="64" r="2.2" fill="{acc}" opacity="0.7"/>'
            f'<circle cx="42" cy="9" r="1.8" fill="{acc}" opacity="0.75"/>'
        )
    elif art == "watercolor":
        body = (
            f'<ellipse cx="26" cy="24" rx="22" ry="17" transform="rotate(-18 26 24)" fill="{orn}" opacity="0.48"/>'
            f'<ellipse cx="44" cy="18" rx="15" ry="11" transform="rotate(14 44 18)" fill="{acc}" opacity="0.18"/>'
            f'<ellipse cx="18" cy="44" rx="13" ry="16" transform="rotate(22 18 44)" fill="{acc}" opacity="0.15"/>'
            f'<circle cx="28" cy="26" r="18" fill="none" stroke="{acc}" stroke-width="1.1" stroke-dasharray="2.5 3.5" opacity="0.55"/>'
            f'<circle cx="54" cy="16" r="2.4" fill="{acc}" opacity="0.45"/>'
            f'<circle cx="15" cy="58" r="2" fill="{orn}" opacity="0.75"/>'
        )
    elif art == "celestial":
        body = (
            f'<path d="M30,14 A12,12 0 1,0 38,34 A9.5,9.5 0 1,1 30,14 Z" fill="{acc}" opacity="0.88"/>'
            f'<path d="M52,14 L53.6,18.4 L58,20 L53.6,21.6 L52,26 L50.4,21.6 L46,20 L50.4,18.4 Z" fill="{orn}"/>'
            f'<path d="M15,46 L16.2,49.8 L20,51 L16.2,52.2 L15,56 L13.8,52.2 L10,51 L13.8,49.8 Z" fill="{acc}" opacity="0.82"/>'
            f'<path d="M10,62 Q28,44 62,10" fill="none" stroke="{orn}" stroke-width="0.9" stroke-dasharray="2 3.5" opacity="0.65"/>'
            f'<circle cx="42" cy="36" r="1.7" fill="{acc}" opacity="0.7"/>'
            f'<circle cx="62" cy="26" r="1.4" fill="{orn}" opacity="0.85"/>'
        )
    elif art == "minimal":
        body = (
            f'<path d="M10,56 L10,10 L56,10" fill="none" stroke="{acc}" stroke-width="2" stroke-linecap="square"/>'
            f'<path d="M18,46 L18,18 L46,18" fill="none" stroke="{orn}" stroke-width="1.2" stroke-linecap="square"/>'
            f'<rect x="24" y="24" width="6" height="6" fill="{acc}" opacity="0.75"/>'
        )
    else:
        # vintage
        body = (
            f'<path d="M8,64 L8,14 Q8,8 14,8 L64,8" fill="none" stroke="{acc}" stroke-width="1.5" opacity="0.85"/>'
            f'<path d="M14,56 L14,18 Q14,14 18,14 L56,14" fill="none" stroke="{orn}" stroke-width="1.1"/>'
            f'<path d="M14,34 C22,34 22,22 34,14" fill="none" stroke="{acc}" stroke-width="1.1" opacity="0.75"/>'
            f'<circle cx="18" cy="18" r="5.5" fill="{orn}" stroke="{acc}" stroke-width="1.1"/>'
            f'<circle cx="18" cy="18" r="2" fill="{acc}"/>'
            f'<circle cx="58" cy="14" r="1.8" fill="{acc}" opacity="0.7"/>'
            f'<circle cx="14" cy="58" r="1.8" fill="{acc}" opacity="0.7"/>'
        )

    return (
        '<svg class="corner-svg" viewBox="0 0 76 76" width="76" height="76" '
        'aria-hidden="true" focusable="false">'
        f"{body}</svg>"
    )


def _person_initials(person: Person) -> str:
    parts = [s[0].upper() for s in (person.given_names.split()[:1] + person.effective_surname().split()[:1]) if s]
    return "".join(parts) or "?"


def _person_short_name(person: Person) -> str:
    return person.given_names.strip() or person.full_name()


def _gender_palette(person: Person, theme: dict[str, Any]) -> tuple[str, str]:
    if person.gender == "m":
        return str(theme["male_bar"]), str(theme["male"])
    if person.gender == "f":
        return str(theme["female_bar"]), str(theme["female"])
    return str(theme["diverse_bar"]), str(theme["diverse"])


def _verse_kind_label(kind: str) -> str:
    cleaned = (kind or "").strip()
    if cleaned in _VERSE_KIND_LABELS:
        return _VERSE_KIND_LABELS[cleaned]
    return cleaned or "Spruch"


def _collect_family_verses(
    fam: Family,
    partners: list[Person],
    children: list[Person],
    marriage_verse: str,
) -> list[dict[str, str]]:
    """Sammelt Sprüche/Verse aus Familien-, Partner- und Kinder-Ereignissen (dedupliziert)."""
    items: list[dict[str, str]] = []
    seen_verses: set[str] = set()
    if marriage_verse.strip():
        seen_verses.add(marriage_verse.strip())

    def _add_ev_verses(events: list[Event], owner_label: str) -> None:
        for ev in events:
            v_txt = str(getattr(ev, "verse", "") or "").strip()
            if not v_txt or v_txt in seen_verses:
                continue
            seen_verses.add(v_txt)
            kind_lbl = _verse_kind_label(ev.kind)
            parts = [kind_lbl]
            if owner_label:
                parts.append(owner_label)
            label = " · ".join(parts)
            if ev.date:
                label += f" ({ev.date})"
            items.append({"label": label, "verse": v_txt})

    _add_ev_verses(getattr(fam, "events", []), "")
    for p in partners:
        _add_ev_verses(getattr(p, "events", []), _person_short_name(p))
    for c in children:
        _add_ev_verses(getattr(c, "events", []), _person_short_name(c))
    return items


def _collect_family_photos(
    fam: Family,
    partners: list[Person],
    children: list[Person],
) -> list[dict[str, str]]:
    """Sammelt lesbare Ereignis- und Dokumentbilder für eine Familienseite (dedupliziert)."""
    photos: list[dict[str, str]] = []
    seen_paths: set[str] = set()
    seen_uris: set[str] = set()

    def _add_photo(raw_path: str, caption: str) -> None:
        raw_clean = str(raw_path or "").strip()
        if not raw_clean:
            return
        p_obj = Path(raw_clean)
        try:
            norm_key = str(p_obj.resolve()) if p_obj.exists() else raw_clean
        except OSError:
            norm_key = raw_clean
        if norm_key in seen_paths:
            return
        uri = _image_to_data_uri(raw_clean)
        if not uri or uri in seen_uris:
            return
        seen_paths.add(norm_key)
        seen_uris.add(uri)
        photos.append({
            "uri": uri,
            "caption": caption or p_obj.stem,
            "alt": caption or p_obj.name,
        })

    for ev in getattr(fam, "events", []):
        cap = ev.kind + (f" ({ev.date})" if ev.date else "")
        for img_path in getattr(ev, "images", []):
            _add_photo(str(img_path), cap)

    for person in partners + children:
        who = _person_short_name(person)
        for ev in getattr(person, "events", []):
            cap = f"{who} · {ev.kind}" + (f" ({ev.date})" if ev.date else "")
            for img_path in getattr(ev, "images", []):
                _add_photo(str(img_path), cap)
        for doc_path in getattr(person, "documents", []):
            doc_str = str(doc_path or "").strip()
            if not doc_str:
                continue
            if Path(doc_str).suffix.lower() not in _IMAGE_EXTS:
                continue
            stem = Path(doc_str).stem.replace("_", " ").replace("-", " ").strip()
            cap = f"{who} · {stem}" if stem else who
            _add_photo(doc_str, cap)

    return photos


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
                "verse": "",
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
                "verse": "",
                "anchor": f"#person-{p.id}",
            })
        for ev in p.events:
            ev_verse = str(getattr(ev, "verse", "") or "").strip()
            if ev.date or ev.place or ev.note or ev_verse:
                entries.append({
                    "sort_key": date_sort_key(ev.date),
                    "date": ev.date or "o. Datum",
                    "kind": ev.kind,
                    "title": p.full_name(),
                    "place": ev.place,
                    "note": ev.note,
                    "verse": ev_verse,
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
                "verse": str(getattr(fam, "marriage_verse", "") or "").strip(),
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
                "verse": "",
                "anchor": f"#family-{fam.id}",
            })
        for ev in fam.events:
            ev_verse = str(getattr(ev, "verse", "") or "").strip()
            if ev.date or ev.place or ev.note or ev_verse:
                entries.append({
                    "sort_key": date_sort_key(ev.date),
                    "date": ev.date or "o. Datum",
                    "kind": ev.kind,
                    "title": couple_label,
                    "place": ev.place,
                    "note": ev.note,
                    "verse": ev_verse,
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


def _timeline_kind_class(kind: str) -> str:
    low = (kind or "").strip().lower()
    if low == "geburt":
        return "tl-kind-birth"
    if low == "tod":
        return "tl-kind-death"
    if low in ("hochzeit", "verlobung"):
        return "tl-kind-wedding"
    if low in ("taufe", "konfirmation", "adoption"):
        return "tl-kind-sacrament"
    if low == "scheidung":
        return "tl-kind-divorce"
    return "tl-kind-life"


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
    if sub is not tree:
        for fid, sub_fam in sub.families.items():
            orig_fam = tree.families.get(fid)
            if orig_fam is not None and not getattr(sub_fam, "marriage_verse", "") and getattr(orig_fam, "marriage_verse", ""):
                sub_fam.marriage_verse = orig_fam.marriage_verse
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

    # Theme-Details, Ecken-Artwork, Monogramm-Siegel & Motto
    card_radius = float(theme.get("card_radius", 8.0))
    is_sharp = card_radius <= 0.0
    is_dark = bool(theme.get("is_dark", False))
    artwork = str(theme.get("artwork", "vintage") or "vintage").strip().lower()
    accent = str(theme.get("accent", "#b08d57"))
    ornament = str(theme.get("ornament_color", accent))
    corner_svg = _artwork_corner_svg(artwork, accent, ornament)

    seal_text = str(theme.get("monogram") or "").strip()
    if not seal_text:
        if patriarch is not None and matriarch is not None:
            p_init = (_person_short_name(patriarch)[:1] or "F").upper()
            m_init = (_person_short_name(matriarch)[:1] or "C").upper()
            seal_text = f"{p_init}&{m_init}"
        elif patriarch is not None and top_surnames:
            seal_text = f"{_person_short_name(patriarch)[:1]}{top_surnames[0][:1]}".upper()
        elif top_surnames:
            seal_text = top_surnames[0][:2].upper()
        else:
            seal_text = "FC"
    motto_text = str(theme.get("motto") or "").strip()
    motto_html = (
        f'<div class="cover-motto">&#x275D; {html.escape(motto_text)} &#x275E;</div>'
        if motto_text
        else ""
    )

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
        rel_type = str(getattr(fam, "relation_type", "married") or "married").lower()

        if rel_type in ("divorced", "separated") or fam.divorce_date:
            crest_sym = "⚮"
        elif rel_type in ("unmarried", "partnership"):
            crest_sym = "♥"
        else:
            crest_sym = "⚭"

        partner_crest_parts: list[str] = []
        for p_idx, partner in enumerate(partners):
            if p_idx > 0:
                partner_crest_parts.append(
                    f'<span class="couple-crest" title="{html.escape(rel_label)}" aria-hidden="true">{crest_sym}</span>'
                )
            p_bar, p_tint = _gender_palette(partner, theme)
            p_uri = _image_to_data_uri(partner.photo)
            if p_uri:
                partner_crest_parts.append(
                    f'<a class="fam-avatar-ring" href="#person-{html.escape(partner.id)}" '
                    f'style="--ring-color:{p_bar};--tint-color:{p_tint};" title="{html.escape(partner.full_name())}">'
                    f'<img class="fam-avatar-img" src="{p_uri}" alt="{html.escape(partner.full_name())}">'
                    f'</a>'
                )
            else:
                partner_crest_parts.append(
                    f'<a class="fam-avatar-ring" href="#person-{html.escape(partner.id)}" '
                    f'style="--ring-color:{p_bar};--tint-color:{p_tint};" title="{html.escape(partner.full_name())}">'
                    f'<span class="fam-avatar-monogram" style="background:{p_tint};color:{p_bar};">'
                    f'{html.escape(_person_initials(partner))}</span>'
                    f'</a>'
                )

        if len(partners) == 1:
            partner_crest_parts.append(
                f'<span class="couple-crest couple-crest-solo" title="{html.escape(rel_label)}" aria-hidden="true">{crest_sym}</span>'
            )

        crest_group_html = (
            f'<div class="family-crest-group">{"".join(partner_crest_parts)}</div>'
            if partner_crest_parts
            else ""
        )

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
                c_bar, c_tint = _gender_palette(c, theme)
                twin_badge = (
                    f' <span class="twin-badge">{html.escape(twin_label_by_cid[c.id])}</span>'
                    if c.id in twin_label_by_cid
                    else ""
                )
                child_items_list.append(
                    f'<li>'
                    f'<span class="child-dot" style="background:{c_tint};border-color:{c_bar};" aria-hidden="true"></span>'
                    f'<a href="#person-{html.escape(c.id)}">{html.escape(c.full_name())}</a>'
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
            f'<blockquote class="fam-verse">'
            f'<span class="verse-kicker">Trauvers</span>'
            f'<div class="verse-scroll-body"><span class="verse-flourish" aria-hidden="true">❝</span>'
            f'<span>{html.escape(marriage_verse)}</span></div>'
            f'</blockquote>'
            if marriage_verse
            else ""
        )

        fam_verses = _collect_family_verses(fam, partners, children, marriage_verse)
        fam_verses_html = ""
        if fam_verses:
            keepsake_cards = "".join(
                f'<div class="verse-keepsake">'
                f'<div class="verse-keepsake-label">{html.escape(item["label"])}</div>'
                f'<blockquote class="verse-keepsake-quote">❝ {html.escape(item["verse"])}</blockquote>'
                f'</div>'
                for item in fam_verses
            )
            fam_verses_html = (
                f'<div class="family-verses-gallery">'
                f'<div class="gallery-heading">Sprüche &amp; Lebensworte</div>'
                f'<div class="verse-keepsake-grid">{keepsake_cards}</div>'
                f'</div>'
            )

        fam_photos = _collect_family_photos(fam, partners, children)
        fam_photos_html = ""
        if fam_photos:
            polaroids = "".join(
                f'<figure class="polaroid">'
                f'<img class="polaroid-img" src="{ph["uri"]}" alt="{html.escape(ph["alt"])}" loading="lazy">'
                f'<figcaption class="polaroid-cap">{html.escape(ph["caption"])}</figcaption>'
                f'</figure>'
                for ph in fam_photos
            )
            fam_photos_html = (
                f'<div class="family-photo-gallery">'
                f'<div class="gallery-heading">Erinnerungsfotos &amp; Dokumente</div>'
                f'<div class="polaroid-strip">{polaroids}</div>'
                f'</div>'
            )

        family_cards_html.append(
            f'<article class="family-card" id="family-{html.escape(fam.id)}">'
            f'<div class="family-header">'
            f'{crest_group_html}'
            f'<div class="family-heading">'
            f'<span class="family-num">Familie {idx}</span>'
            f'<h3>{partner_links}</h3>'
            f'<div class="family-meta">{"".join(meta_bits)}</div>'
            f'</div>'
            f'</div>'
            f'{fam_verse_html}'
            f'{children_html}'
            f'{fam_note_html}'
            f'{fam_verses_html}'
            f'{fam_photos_html}'
            f'</article>'
        )

    # Personenkarten bauen (Patriarch & Matriarchin / direkte Hauptlinie zuerst)
    person_cards_html: list[str] = []
    for p in persons_sorted:
        bar_color, tint_color = _gender_palette(p, theme)

        photo_uri = _image_to_data_uri(p.photo)
        if photo_uri:
            avatar_inner = (
                f'<img class="avatar-img" src="{photo_uri}" '
                f'alt="{html.escape(p.full_name())}">'
            )
        else:
            avatar_inner = (
                f'<div class="avatar-monogram" style="background:{tint_color};'
                f'color:{bar_color};">'
                f'{html.escape(_person_initials(p))}</div>'
            )
        avatar_html = (
            f'<div class="avatar-ring" style="--ring-color:{bar_color};--tint-color:{tint_color};">'
            f'{avatar_inner}</div>'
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

        # Verwandtschaftsübersicht pro Person als pastellfarbene Chips
        def _rel_chips(people_list: list[Person]) -> str:
            chips: list[str] = []
            for rel_p in people_list:
                r_cls = "rel-chip-m" if rel_p.gender == "m" else ("rel-chip-f" if rel_p.gender == "f" else "rel-chip-d")
                chips.append(
                    f'<a class="rel-chip {r_cls}" href="#person-{html.escape(rel_p.id)}">'
                    f'{html.escape(rel_p.full_name())}</a>'
                )
            return "".join(chips)

        rel_rows: list[str] = []
        parents = sub.parents(p.id)
        if parents:
            rel_rows.append(f'<div class="rel-row"><span class="fact-label">Eltern:</span><span class="rel-chips">{_rel_chips(parents)}</span></div>')

        if twins:
            rel_lbl = "Zwilling:" if len(twins) == 1 else "Mehrlinge:"
            rel_rows.append(f'<div class="rel-row"><span class="fact-label">{rel_lbl}</span><span class="rel-chips">{_rel_chips(twins)}</span></div>')

        spouses = sub.spouses(p.id)
        if spouses:
            rel_rows.append(f'<div class="rel-row"><span class="fact-label">Partner:</span><span class="rel-chips">{_rel_chips(spouses)}</span></div>')

        children = _sorted_children_of_person(sub, p.id)
        if children:
            rel_rows.append(f'<div class="rel-row"><span class="fact-label">Kinder:</span><span class="rel-chips">{_rel_chips(children)}</span></div>')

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
                    ev_html += (
                        f'<blockquote class="ev-verse">'
                        f'<span class="verse-flourish" aria-hidden="true">❝</span>'
                        f'<span>{html.escape(verse)}</span></blockquote>'
                    )
                imgs = [str(x) for x in getattr(ev, "images", []) if str(x).strip()]
                if imgs:
                    thumbs = []
                    ev_cap = ev.kind + (f" ({ev.date})" if ev.date else "")
                    for img_idx, img_path in enumerate(imgs, start=1):
                        uri = _image_to_data_uri(img_path)
                        if uri:
                            cap_txt = ev_cap if len(imgs) == 1 else f"{ev_cap} #{img_idx}"
                            thumbs.append(
                                f'<figure class="polaroid polaroid-mini">'
                                f'<img class="ev-img" src="{uri}" alt="{html.escape(os.path.basename(img_path))}" loading="lazy">'
                                f'<figcaption class="polaroid-cap">{html.escape(cap_txt)}</figcaption>'
                                f'</figure>'
                            )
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
        verse_val = entry.get("verse", "").strip()
        verse_bit = f'<blockquote class="tl-verse">❝ {html.escape(verse_val)}</blockquote>' if verse_val else ""
        kind_cls = _timeline_kind_class(entry["kind"])
        timeline_rows_html.append(
            f'<div class="tl-item">'
            f'<div class="tl-date">{html.escape(entry["date"])}</div>'
            f'<div class="tl-track" aria-hidden="true"><span class="tl-dot"></span></div>'
            f'<div class="tl-body">'
            f'<span class="tl-kind {kind_cls}">{html.escape(entry["kind"])}</span> '
            f'<a href="{html.escape(entry["anchor"])}"><strong>{html.escape(entry["title"])}</strong></a>'
            f'{place_bit}'
            f'{note_bit}'
            f'{verse_bit}'
            f'</div>'
            f'</div>'
        )

    ai_badge_html = (
        '<span class="ai-badge">Mit KI-Erzähltext erstellt</span>'
        if ai_used
        else ""
    )

    # Harmonische Pastell-/Aquarell-Verläufe abgestimmt auf Light/Dark & Eckenradius
    frame_radius = "0px" if is_sharp else f"{max(card_radius + 4.0, 14.0):.1f}px"
    inner_radius = "0px" if is_sharp else f"{max(card_radius, 9.0):.1f}px"
    chip_radius = "0px" if is_sharp else "999px"
    polaroid_radius = "0px" if is_sharp else "5px"
    quote_radius = "0px" if is_sharp else "0 10px 10px 0"
    stitch_style = "solid" if is_sharp else "dashed"
    stitch_width = "1px" if is_sharp else "1.5px"

    if is_dark:
        wash_1 = _rgba(theme["male_bar"], 0.14)
        wash_2 = _rgba(theme["female_bar"], 0.12)
        wash_3 = _rgba(accent, 0.10)
        wash_4 = _rgba(ornament, 0.14)
        paper_dot = "rgba(255, 255, 255, 0.035)"
        toolbar_bg = _rgba(theme["box_fill"], 0.90)
        cover_wash = _rgba(accent, 0.08)
        verse_scroll_bg = _blend_hex(theme["box_fill"], accent, 0.10)
        keepsake_bg = _blend_hex(theme["box_fill"], theme["diverse"], 0.45)
        polaroid_bg = "#f7f3ea"
        polaroid_border = "#dfd6c5"
        polaroid_ink = "#4a4035"
        stat_1_bg = _blend_hex(theme["box_fill"], theme["male"], 0.55)
        stat_2_bg = _blend_hex(theme["box_fill"], theme["female"], 0.55)
        stat_3_bg = _blend_hex(theme["box_fill"], theme["diverse"], 0.55)
        stat_4_bg = _blend_hex(theme["box_fill"], theme.get("header_bg", ornament), 0.65)
        tl_birth_bg = _blend_hex(theme["box_fill"], theme["male"], 0.65)
        tl_wedding_bg = _blend_hex(theme["box_fill"], theme["female"], 0.65)
        tl_sacrament_bg = _blend_hex(theme["box_fill"], theme["diverse"], 0.65)
        tl_death_bg = _blend_hex(theme["box_fill"], theme["box_shadow"], 0.60)
        tl_divorce_bg = _blend_hex(theme["box_fill"], theme.get("couple_divorced", accent), 0.25)
    else:
        wash_1 = _rgba(theme["female"], 0.44)
        wash_2 = _rgba(theme["male"], 0.40)
        wash_3 = _rgba(ornament, 0.34)
        wash_4 = _rgba(accent, 0.10)
        paper_dot = _rgba(theme["line"], 0.06)
        toolbar_bg = _rgba(theme["box_fill"], 0.92)
        cover_wash = _rgba(theme.get("header_bg", ornament), 0.42)
        verse_scroll_bg = _blend_hex(theme["box_fill"], theme.get("header_bg", theme["bg"]), 0.72)
        keepsake_bg = _blend_hex(theme["box_fill"], theme["diverse"], 0.48)
        polaroid_bg = "#fffdf9"
        polaroid_border = _blend_hex(polaroid_bg, theme["box_outline"], 0.20)
        polaroid_ink = theme["subtext"]
        stat_1_bg = _blend_hex(theme["box_fill"], theme["male"], 0.58)
        stat_2_bg = _blend_hex(theme["box_fill"], theme["female"], 0.58)
        stat_3_bg = _blend_hex(theme["box_fill"], theme["diverse"], 0.58)
        stat_4_bg = _blend_hex(theme["box_fill"], theme.get("header_bg", ornament), 0.72)
        tl_birth_bg = theme["male"]
        tl_wedding_bg = theme["female"]
        tl_sacrament_bg = theme["diverse"]
        tl_death_bg = theme.get("header_bg", theme["bg"])
        tl_divorce_bg = _blend_hex(theme["box_fill"], theme.get("couple_divorced", accent), 0.16)

    stem_line = _rgba(accent, 0.45)

    dark_print_override = (
        """
      :root {
        --bg: #ffffff;
        --box-fill: #faf9f6;
        --box-outline: #4a5568;
        --box-shadow: #d8dee6;
        --text: #1c222b;
        --subtext: #4c5666;
        --line: #7f8b9c;
        --accent: #2b5b84;
        --male: #e8f1fa;
        --female: #faebf0;
        --diverse: #efebf8;
      }"""
        if is_dark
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
      --accent: {accent};
      --male: {theme["male"]};
      --female: {theme["female"]};
      --diverse: {theme["diverse"]};
      --card-radius: {card_radius:.1f}px;
      --frame-radius: {frame_radius};
      --inner-radius: {inner_radius};
      --chip-radius: {chip_radius};
      --polaroid-radius: {polaroid_radius};
      --quote-radius: {quote_radius};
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
      background-color: var(--bg);
      background-image:
        radial-gradient(ellipse 68% 46% at 10% 8%, {wash_1}, transparent 68%),
        radial-gradient(ellipse 62% 48% at 92% 14%, {wash_2}, transparent 68%),
        radial-gradient(ellipse 70% 52% at 18% 88%, {wash_3}, transparent 72%),
        radial-gradient(ellipse 58% 45% at 86% 86%, {wash_4}, transparent 70%),
        radial-gradient(circle at 1px 1px, {paper_dot} 1px, transparent 0);
      background-size: 100% 100%, 100% 100%, 100% 100%, 100% 100%, 24px 24px;
      background-attachment: fixed;
      color: var(--text);
      font-family: "Crimson Pro", Georgia, "Palatino Linotype", "Book Antiqua", "Times New Roman", serif;
      line-height: 1.65;
      font-size: 16px;
    }}

    h1, h2, h3, .cover h1 {{
      font-family: "Bodoni Moda", "Crimson Pro", Georgia, serif;
    }}

    .lifespan, .badge, .meta-item, .cover-meta, .tl-date, .fam-num, .cover-kicker,
    .label-mono, .verse-kicker, .verse-keepsake-label, .gallery-heading {{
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
      max-width: 980px;
      margin: 0 auto;
      padding: 24px 24px 64px;
    }}

    /* Schwebende Lese- und Druckleiste */
    .book-toolbar {{
      position: sticky;
      top: 12px;
      z-index: 30;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      padding: 10px 16px;
      margin-bottom: 24px;
      background: {toolbar_bg};
      backdrop-filter: blur(10px);
      -webkit-backdrop-filter: blur(10px);
      border: 1px solid var(--box-shadow);
      border-radius: var(--chip-radius);
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.08);
    }}
    .toolbar-links {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      align-items: center;
    }}
    .toolbar-pill {{
      display: inline-block;
      padding: 5px 13px;
      border-radius: var(--chip-radius);
      font-family: "Spline Sans Mono", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 0.78rem;
      font-weight: 500;
      color: var(--text);
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      transition: transform 0.15s ease, border-color 0.15s ease;
    }}
    .toolbar-pill:hover {{
      text-decoration: none;
      border-color: var(--accent);
      color: var(--accent);
      transform: translateY(-1px);
    }}
    .toolbar-print {{
      cursor: pointer;
      border: 1px solid var(--accent);
      background: var(--accent);
      color: {theme.get("ui_accent_fg", "#ffffff")};
      padding: 6px 15px;
      border-radius: var(--chip-radius);
      font-family: "Spline Sans Mono", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      font-size: 0.78rem;
      font-weight: 600;
      letter-spacing: 0.02em;
      transition: transform 0.15s ease, opacity 0.15s ease;
    }}
    .toolbar-print:hover {{
      opacity: 0.92;
      transform: translateY(-1px);
    }}

    /* Titelseite (Erbstück-Einband) */
    .cover {{
      background:
        radial-gradient(ellipse 80% 60% at 50% 0%, {cover_wash}, transparent 75%),
        var(--box-fill);
      border: 2px solid var(--box-outline);
      box-shadow: 0 14px 36px rgba(0, 0, 0, 0.09);
      border-radius: var(--frame-radius);
      padding: 64px 52px 56px;
      text-align: center;
      position: relative;
      margin-bottom: 40px;
      overflow: hidden;
    }}
    .cover::before {{
      content: "";
      position: absolute;
      inset: 14px;
      border: {stitch_width} {stitch_style} var(--line);
      border-radius: var(--inner-radius);
      pointer-events: none;
      opacity: 0.72;
    }}
    .cover-corner {{
      position: absolute;
      width: 76px;
      height: 76px;
      pointer-events: none;
      opacity: 0.9;
    }}
    .cover-corner.tl {{ top: 10px; left: 10px; }}
    .cover-corner.tr {{ top: 10px; right: 10px; transform: scaleX(-1); }}
    .cover-corner.bl {{ bottom: 10px; left: 10px; transform: scaleY(-1); }}
    .cover-corner.br {{ bottom: 10px; right: 10px; transform: scale(-1, -1); }}
    .corner-svg {{
      display: block;
      width: 100%;
      height: 100%;
    }}
    .cover-seal {{
      width: 68px;
      height: 68px;
      margin: 0 auto 18px;
      border-radius: 50%;
      background: {stat_4_bg};
      border: 2px solid var(--accent);
      box-shadow: 0 0 0 4px var(--box-fill), 0 0 0 5.5px var(--line);
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: "Bodoni Moda", Georgia, serif;
      font-size: 1.25rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: var(--accent);
      position: relative;
      z-index: 2;
    }}
    .cover-kicker {{
      text-transform: uppercase;
      letter-spacing: 0.24em;
      font-size: 0.76rem;
      color: var(--accent);
      margin-bottom: 12px;
      position: relative;
      z-index: 2;
    }}
    .cover h1 {{
      margin: 0 0 10px;
      font-size: 2.65rem;
      line-height: 1.18;
      font-weight: 700;
      color: var(--text);
      position: relative;
      z-index: 2;
    }}
    .cover-sub {{
      font-size: 1.16rem;
      color: var(--subtext);
      font-style: italic;
      margin-bottom: 18px;
      position: relative;
      z-index: 2;
    }}
    .cover-motto {{
      max-width: 560px;
      margin: 0 auto 24px;
      font-size: 1.08rem;
      font-style: italic;
      color: var(--accent);
      position: relative;
      z-index: 2;
    }}
    .cover-rule {{
      width: 112px;
      height: 2px;
      background: linear-gradient(90deg, transparent, var(--accent), transparent);
      margin: 0 auto 28px;
      position: relative;
      z-index: 2;
    }}
    .stats-grid {{
      display: grid;
      grid-template-columns: repeat(4, minmax(110px, 1fr));
      gap: 14px;
      max-width: 660px;
      margin: 0 auto 28px;
      position: relative;
      z-index: 2;
    }}
    .stat-box {{
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      border-radius: var(--card-radius);
      padding: 14px 10px;
      box-shadow: 0 2px 8px rgba(0, 0, 0, 0.03);
    }}
    .stat-box:nth-child(1) {{ background: {stat_1_bg}; }}
    .stat-box:nth-child(2) {{ background: {stat_2_bg}; }}
    .stat-box:nth-child(3) {{ background: {stat_3_bg}; }}
    .stat-box:nth-child(4) {{ background: {stat_4_bg}; }}
    .stat-num {{
      font-size: 1.48rem;
      font-weight: 700;
      color: var(--accent);
      line-height: 1.2;
    }}
    .stat-lbl {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.72rem;
      color: var(--subtext);
      text-transform: uppercase;
      letter-spacing: 0.09em;
      margin-top: 4px;
    }}
    .cover-meta {{
      font-size: 0.82rem;
      color: var(--subtext);
      position: relative;
      z-index: 2;
    }}
    .ai-badge {{
      display: inline-block;
      margin-top: 12px;
      padding: 4px 12px;
      border-radius: var(--chip-radius);
      background: var(--bg);
      border: 1px solid var(--accent);
      color: var(--accent);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
      position: relative;
      z-index: 2;
    }}

    /* Kapitel */
    section.chapter {{
      position: relative;
      background: var(--box-fill);
      border: 1px solid var(--box-shadow);
      border-radius: var(--frame-radius);
      padding: 36px 40px;
      margin-bottom: 32px;
      box-shadow: 0 6px 20px rgba(0, 0, 0, 0.045);
      overflow: hidden;
    }}
    .chapter-corner {{
      position: absolute;
      width: 48px;
      height: 48px;
      pointer-events: none;
      opacity: 0.52;
    }}
    .chapter-corner.tl {{ top: 8px; left: 8px; }}
    .chapter-corner.tr {{ top: 8px; right: 8px; transform: scaleX(-1); }}
    .chapter-title {{
      margin: 0 0 22px;
      padding: 0 36px 12px;
      border-bottom: 2px solid var(--accent);
      font-size: 1.55rem;
      color: var(--text);
      text-align: center;
      position: relative;
      z-index: 2;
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
      gap: 10px 20px;
    }}
    .toc-list li {{
      padding: 10px 14px;
      background: var(--bg);
      border-left: 3px solid var(--accent);
      border-radius: var(--card-radius);
    }}

    /* Familienseiten */
    .family-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 22px;
    }}
    .family-card {{
      background: var(--bg);
      border: 1px solid var(--box-shadow);
      border-left: 4px solid var(--accent);
      border-radius: var(--card-radius);
      padding: 20px 24px;
      box-shadow: 0 3px 12px rgba(0, 0, 0, 0.03);
    }}
    .family-header {{
      display: flex;
      align-items: center;
      gap: 16px;
      flex-wrap: wrap;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .family-crest-group {{
      display: inline-flex;
      align-items: center;
      flex-shrink: 0;
    }}
    .fam-avatar-ring {{
      width: 50px;
      height: 50px;
      border-radius: 50%;
      padding: 2px;
      background: var(--box-fill);
      border: 2px solid var(--ring-color);
      box-shadow: 0 0 0 2px var(--tint-color);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      text-decoration: none;
      transition: transform 0.15s ease;
    }}
    .fam-avatar-ring:hover {{
      transform: scale(1.06);
      text-decoration: none;
    }}
    .fam-avatar-img {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      object-fit: cover;
      display: block;
    }}
    .fam-avatar-monogram {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-weight: 700;
      font-size: 0.92rem;
    }}
    .couple-crest {{
      width: 28px;
      height: 28px;
      margin: 0 -6px;
      border-radius: 50%;
      background: var(--box-fill);
      border: 1.5px solid var(--accent);
      color: var(--accent);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 0.85rem;
      line-height: 1;
      z-index: 2;
      box-shadow: 0 2px 6px rgba(0, 0, 0, 0.08);
    }}
    .couple-crest-solo {{
      margin-left: -6px;
    }}
    .family-heading {{
      flex: 1;
      min-width: 200px;
    }}
    .family-num {{
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.12em;
      color: var(--subtext);
      display: block;
      margin-bottom: 2px;
    }}
    .family-card h3 {{
      margin: 0;
      font-size: 1.2rem;
      line-height: 1.3;
    }}
    .family-meta {{
      margin-top: 6px;
      display: flex;
      flex-wrap: wrap;
      gap: 6px 12px;
      align-items: center;
      font-size: 0.82rem;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 10px;
      border-radius: var(--chip-radius);
      background: var(--box-fill);
      border: 1px solid var(--line);
      color: var(--text);
      font-size: 0.75rem;
    }}
    .twin-badge {{
      display: inline-block;
      padding: 1px 8px;
      margin-left: 4px;
      border-radius: var(--chip-radius);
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
      margin-top: 12px;
      font-size: 0.96rem;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .fam-children ul {{
      margin: 6px 0 0;
      padding: 0;
      list-style: none;
    }}
    .fam-children li {{
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 3px 0;
      flex-wrap: wrap;
    }}
    .child-dot {{
      width: 9px;
      height: 9px;
      border-radius: 50%;
      border: 1.5px solid;
      flex-shrink: 0;
    }}
    .fam-note {{
      margin: 12px 0 0;
      font-style: italic;
      color: var(--subtext);
    }}

    /* Illuminierter Trauvers-Spruch & Ereignissprüche */
    .fam-verse {{
      margin: 14px 0 0;
      padding: 12px 16px;
      background: {verse_scroll_bg};
      border: 1px solid var(--box-shadow);
      border-left: 4px solid var(--accent);
      border-radius: var(--quote-radius);
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .verse-kicker {{
      display: block;
      font-size: 0.68rem;
      text-transform: uppercase;
      letter-spacing: 0.14em;
      color: var(--accent);
      margin-bottom: 4px;
      font-weight: 500;
    }}
    .verse-scroll-body {{
      display: flex;
      gap: 8px;
      align-items: flex-start;
      font-style: italic;
      color: var(--text);
    }}
    .verse-flourish {{
      font-style: normal;
      color: var(--accent);
      font-size: 1.15em;
      line-height: 1.1;
      flex-shrink: 0;
    }}
    .ev-verse {{
      margin: 6px 0 0;
      padding: 6px 12px;
      border-left: 3px solid var(--accent);
      font-style: italic;
      color: var(--subtext);
      background: {verse_scroll_bg};
      border-radius: var(--quote-radius);
      display: flex;
      gap: 6px;
      align-items: flex-start;
    }}
    .family-verses-gallery, .family-photo-gallery {{
      margin-top: 16px;
      padding-top: 12px;
      border-top: 1px dashed var(--box-shadow);
    }}
    .gallery-heading {{
      font-size: 0.72rem;
      text-transform: uppercase;
      letter-spacing: 0.12em;
      color: var(--subtext);
      margin-bottom: 10px;
    }}
    .verse-keepsake-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 10px;
    }}
    .verse-keepsake {{
      background: {keepsake_bg};
      border: 1px solid var(--box-shadow);
      border-radius: var(--card-radius);
      padding: 10px 13px;
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .verse-keepsake-label {{
      font-size: 0.68rem;
      text-transform: uppercase;
      letter-spacing: 0.08em;
      color: var(--accent);
      margin-bottom: 4px;
    }}
    .verse-keepsake-quote {{
      margin: 0;
      font-style: italic;
      font-size: 0.92rem;
      color: var(--text);
    }}

    /* Polaroid-Erinnerungsfotos */
    .polaroid-strip {{
      display: flex;
      flex-wrap: wrap;
      gap: 16px;
      align-items: flex-start;
    }}
    .ev-images {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px;
      margin-top: 8px;
    }}
    .polaroid {{
      margin: 0;
      background: {polaroid_bg};
      border: 1px solid {polaroid_border};
      border-radius: var(--polaroid-radius);
      padding: 8px 8px 12px;
      width: 148px;
      box-shadow: 0 5px 14px rgba(32, 22, 12, 0.13);
      transition: transform 0.2s ease, box-shadow 0.2s ease;
      break-inside: avoid;
      page-break-inside: avoid;
      position: relative;
    }}
    .polaroid-mini {{
      width: 122px;
      padding: 6px 6px 9px;
    }}
    .polaroid:nth-child(odd) {{
      transform: rotate(-1.5deg);
    }}
    .polaroid:nth-child(even) {{
      transform: rotate(1.5deg);
    }}
    .polaroid:hover {{
      transform: rotate(0deg) translateY(-3px) scale(1.02);
      box-shadow: 0 10px 24px rgba(32, 22, 12, 0.2);
      z-index: 4;
    }}
    .polaroid-img {{
      width: 100%;
      height: 108px;
      object-fit: cover;
      display: block;
      border-radius: var(--polaroid-radius);
      border: 1px solid rgba(0, 0, 0, 0.06);
    }}
    .ev-img {{
      width: 100%;
      height: 82px;
      object-fit: cover;
      display: block;
      border-radius: var(--polaroid-radius);
      border: 1px solid rgba(0, 0, 0, 0.06);
    }}
    .polaroid-cap {{
      margin-top: 6px;
      font-family: "Crimson Pro", Georgia, serif;
      font-style: italic;
      font-size: 0.78rem;
      line-height: 1.25;
      text-align: center;
      color: {polaroid_ink};
      word-break: break-word;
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
      box-shadow: 0 3px 12px rgba(0, 0, 0, 0.03);
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .person-top {{
      display: flex;
      gap: 14px;
      align-items: center;
      margin-bottom: 12px;
    }}
    .avatar-ring {{
      width: 70px;
      height: 70px;
      border-radius: 50%;
      padding: 3px;
      background: var(--box-fill);
      border: 2px solid var(--ring-color);
      box-shadow: 0 0 0 3px var(--tint-color);
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }}
    .avatar-img {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      object-fit: cover;
      display: block;
    }}
    .avatar-monogram {{
      width: 100%;
      height: 100%;
      border-radius: 50%;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-weight: 700;
      font-size: 1.18rem;
    }}
    .person-head h3 {{
      margin: 0;
      font-size: 1.14rem;
      line-height: 1.3;
    }}
    .birth-name {{
      font-size: 0.88rem;
      color: var(--subtext);
      font-style: italic;
    }}
    .lifespan {{
      font-size: 0.82rem;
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
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .rel-row {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px 6px;
    }}
    .rel-chips {{
      display: inline-flex;
      flex-wrap: wrap;
      gap: 4px;
    }}
    .rel-chip {{
      display: inline-block;
      padding: 1px 9px;
      border-radius: var(--chip-radius);
      font-size: 0.82rem;
      border: 1px solid var(--box-shadow);
      color: var(--text);
      transition: transform 0.12s ease;
    }}
    .rel-chip:hover {{
      text-decoration: none;
      border-color: var(--accent);
      transform: translateY(-1px);
    }}
    .rel-chip-m {{ background: var(--male); }}
    .rel-chip-f {{ background: var(--female); }}
    .rel-chip-d {{ background: var(--diverse); }}
    .fact-label {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.78rem;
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
      font-size: 0.76rem;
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

    /* Illustrierte Zeitleiste mit organischem Stamm */
    .timeline {{
      position: relative;
      padding-left: 8px;
    }}
    .tl-item {{
      display: grid;
      grid-template-columns: 124px 24px 1fr;
      gap: 12px;
      align-items: start;
      padding: 10px 0;
      border-bottom: 1px dotted var(--box-shadow);
      break-inside: avoid;
      page-break-inside: avoid;
    }}
    .tl-item:last-child {{
      border-bottom: none;
    }}
    .tl-date {{
      font-size: 0.82rem;
      font-weight: 500;
      color: var(--accent);
      text-align: right;
      padding-top: 3px;
    }}
    .tl-track {{
      position: relative;
      align-self: stretch;
      display: flex;
      justify-content: center;
    }}
    .tl-track::before {{
      content: "";
      position: absolute;
      top: -10px;
      bottom: -10px;
      left: 50%;
      width: 2px;
      transform: translateX(-50%);
      background: {stem_line};
    }}
    .tl-item:first-child .tl-track::before {{
      top: 12px;
    }}
    .tl-item:last-child .tl-track::before {{
      bottom: auto;
      height: 14px;
    }}
    .tl-item:only-child .tl-track::before {{
      display: none;
    }}
    .tl-dot {{
      position: relative;
      z-index: 2;
      width: 11px;
      height: 11px;
      border-radius: 50%;
      background: var(--accent);
      border: 2px solid var(--box-fill);
      box-shadow: 0 0 0 2px var(--accent);
      margin-top: 7px;
      flex-shrink: 0;
    }}
    .tl-kind {{
      display: inline-block;
      padding: 1px 9px;
      border-radius: var(--chip-radius);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      font-size: 0.72rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--text);
      border: 1px solid var(--box-shadow);
      margin-right: 6px;
    }}
    .tl-kind-birth {{ background: {tl_birth_bg}; }}
    .tl-kind-wedding {{ background: {tl_wedding_bg}; }}
    .tl-kind-sacrament {{ background: {tl_sacrament_bg}; }}
    .tl-kind-death {{ background: {tl_death_bg}; }}
    .tl-kind-divorce {{ background: {tl_divorce_bg}; }}
    .tl-kind-life {{ background: var(--bg); }}
    .tl-place {{
      color: var(--subtext);
      font-size: 0.92rem;
    }}
    .tl-note {{
      color: var(--subtext);
      font-size: 0.88rem;
      font-style: italic;
      margin-top: 2px;
    }}
    .tl-verse {{
      margin: 5px 0 0;
      padding: 4px 10px;
      border-left: 2px solid var(--accent);
      font-style: italic;
      font-size: 0.88rem;
      color: var(--subtext);
      background: {verse_scroll_bg};
      border-radius: var(--quote-radius);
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
      .book {{
        padding: 14px 12px 48px;
      }}
      .book-toolbar {{
        position: static;
      }}
      .stats-grid {{
        grid-template-columns: repeat(2, 1fr);
      }}
      .person-grid, .toc-list {{
        grid-template-columns: 1fr;
      }}
      .tl-item {{
        grid-template-columns: 88px 18px 1fr;
      }}
      .cover {{
        padding: 42px 20px;
      }}
      .cover-corner {{
        width: 52px;
        height: 52px;
      }}
      section.chapter {{
        padding: 24px 18px;
      }}
      .chapter-corner {{
        width: 34px;
        height: 34px;
      }}
    }}

    @media print {{{dark_print_override}
      .no-print {{
        display: none !important;
      }}
      body {{
        background: #ffffff;
        background-image: none;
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
      .polaroid-strip {{
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(128px, 1fr));
        gap: 10px;
      }}
      .polaroid, .polaroid:nth-child(odd), .polaroid:nth-child(even) {{
        transform: none !important;
        box-shadow: none;
        width: auto;
      }}
      .polaroid-mini {{
        width: 116px;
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
    <nav class="no-print book-toolbar" aria-label="Kapitelnavigation">
      <div class="toolbar-links">
        <a class="toolbar-pill" href="#sec-narrative">Vorwort</a>
        <a class="toolbar-pill" href="#sec-families">Familienseiten</a>
        <a class="toolbar-pill" href="#sec-persons">Personen</a>
        <a class="toolbar-pill" href="#sec-timeline">Zeitleiste</a>
      </div>
      <button type="button" class="toolbar-print" onclick="window.print()">&#x1F5A8; Als Buch drucken</button>
    </nav>

    <header class="cover">
      <div class="cover-corner tl">{corner_svg}</div>
      <div class="cover-corner tr">{corner_svg}</div>
      <div class="cover-corner bl">{corner_svg}</div>
      <div class="cover-corner br">{corner_svg}</div>
      <div class="cover-seal" aria-hidden="true"><span>{html.escape(seal_text)}</span></div>
      <div class="cover-kicker">Familienbuch</div>
      <h1>{html.escape(book_title)}</h1>
      <div class="cover-sub">{html.escape(book_subtitle)}</div>
      {motto_html}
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
      <div class="chapter-corner tl">{corner_svg}</div>
      <div class="chapter-corner tr">{corner_svg}</div>
      <h2 class="chapter-title">Inhaltsverzeichnis</h2>
      <ul class="toc-list">
        <li><a href="#sec-narrative">1. Vorwort &amp; Familiengeschichte</a></li>
        <li><a href="#sec-families">2. Familien&uuml;bersicht ({len(sub.families)})</a></li>
        <li><a href="#sec-persons">3. Personenregister &amp; Portr&auml;ts ({len(sub.persons)})</a></li>
        <li><a href="#sec-timeline">4. Chronologische Zeitleiste ({len(timeline)})</a></li>
      </ul>
    </section>

    <section class="chapter" id="sec-narrative">
      <div class="chapter-corner tl">{corner_svg}</div>
      <div class="chapter-corner tr">{corner_svg}</div>
      <h2 class="chapter-title">1. Vorwort &amp; Familiengeschichte</h2>
      {narrative_html}
    </section>

    <section class="chapter" id="sec-families">
      <div class="chapter-corner tl">{corner_svg}</div>
      <div class="chapter-corner tr">{corner_svg}</div>
      <h2 class="chapter-title">2. Familien&uuml;bersicht</h2>
      <div class="family-grid">
        {"".join(family_cards_html) if family_cards_html else '<p class="muted">Keine Familienverbindungen erfasst.</p>'}
      </div>
    </section>

    <section class="chapter" id="sec-persons">
      <div class="chapter-corner tl">{corner_svg}</div>
      <div class="chapter-corner tr">{corner_svg}</div>
      <h2 class="chapter-title">3. Personenregister &amp; Portr&auml;ts</h2>
      <div class="person-grid">
        {"".join(person_cards_html) if person_cards_html else '<p class="muted">Keine Personen im Stammbaum erfasst.</p>'}
      </div>
    </section>

    <section class="chapter" id="sec-timeline">
      <div class="chapter-corner tl">{corner_svg}</div>
      <div class="chapter-corner tr">{corner_svg}</div>
      <h2 class="chapter-title">4. Chronologische Zeitleiste</h2>
      <div class="timeline">
        {"".join(timeline_rows_html) if timeline_rows_html else '<p class="muted">Keine datierten Ereignisse vorhanden.</p>'}
      </div>
    </section>

    <footer class="colophon">
      Gedruckt &amp; bewahrt am {today_str}.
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
    timeout: int = DESIGN_LLM_TIMEOUT,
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
    mood_txt = (mood_prompt or "").strip() or "Frei, herzlich und hochwertig gestalten."

    system_prompt = (
        "Du bist Art Director für hochwertige Familienstammbaum-Poster. "
        "Antworte AUSSCHLIESSLICH mit einem kompakten, gültigen JSON-Objekt ohne zusätzlichen Text.\n"
        "Farben im #rrggbb-Format mit gutem Kontrast (text vs. box_fill).\n"
        f"Erlaubte Werte: artwork=({', '.join(ARTWORK_STYLES)}), "
        "connector_style=(curved|orthogonal), "
        f"layout_style=({', '.join(LAYOUT_STYLES.keys())}), "
        "card_style=(classic|modern|double_border|banner|ornate), card_radius=(2.0..16.0).\n"
        "JSON-Schema:\n"
        "{\n"
        '  "name": "Familien-Designname",\n'
        '  "rationale": "2 kurze Sätze auf Deutsch zur Inspiration",\n'
        '  "motto": "Kurzes Familienmotto auf Deutsch",\n'
        '  "monogram": "1-2 Großbuchstaben",\n'
        '  "artwork": "botanical",\n'
        '  "connector_style": "curved",\n'
        '  "layout_style": "tree_up",\n'
        '  "card_style": "banner",\n'
        '  "card_radius": 12.0,\n'
        '  "theme": {\n'
        '    "is_dark": false, "bg": "#f8f4ea", "box_fill": "#fffdf8", "box_outline": "#5c7a56",\n'
        '    "text": "#263322", "subtext": "#5d6e58", "line": "#728f67", "accent": "#c48b47",\n'
        '    "male_bar": "#587d52", "female_bar": "#c47d52", "header_bg": "#ece6d6",\n'
        '    "ornament_color": "#c5d7bd", "ui_bg": "#f0ebde", "ui_accent": "#587d52"\n'
        "  }\n"
        "}"
    )

    user_prompt = (
        f"Familie: {profile['title'] or 'Familienstammbaum'}\n"
        f"Nachnamen: {surnames_txt} | Vornamen: {givens_txt} | Orte: {places_txt}\n"
        f"Umfang: {profile['person_count']} Personen, {profile['family_count']} Familien, "
        f"{profile['generations']} Generationen, Zeitraum: {profile['year_span'] or 'unbekannt'}\n"
        f"Stimmung/Stil: {mood_txt}"
    )

    raw_reply = call_llm(
        config=config,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        json_mode=True,
        timeout=timeout,
        max_tokens=900,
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
