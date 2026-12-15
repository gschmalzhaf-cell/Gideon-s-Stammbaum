"""Unit-Tests für Mistral-Timeout-Handling, Retries, Payload-Aufbau und Design-Vorschläge."""

from __future__ import annotations

import http.client
import io
import json
import socket
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

_REPO_ROOT = str(Path(__file__).resolve().parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from stammbaum.ai_assistant import (
    DESIGN_LLM_TIMEOUT,
    PROVIDERS,
    AIConfig,
    _is_timeout_exception,
    _openai_endpoint,
    _parse_retry_after,
    call_llm,
    parse_design_proposal_text,
    suggest_ai_design,
)
from stammbaum.model import FamilyTree, Person
from stammbaum.themes import ARTWORK_STYLES, LAYOUT_STYLES


def _mock_response(payload: dict) -> mock.MagicMock:
    raw = json.dumps(payload).encode("utf-8")
    cm = mock.MagicMock()
    cm.__enter__.return_value = io.BytesIO(raw)
    cm.__exit__.return_value = False
    return cm


def _http_error(code: int, body: dict | str, headers: dict[str, str] | None = None) -> urllib.error.HTTPError:
    raw = json.dumps(body).encode("utf-8") if isinstance(body, dict) else body.encode("utf-8")
    return urllib.error.HTTPError(
        url="https://api.mistral.ai/v1/chat/completions",
        code=code,
        msg=f"HTTP {code}",
        hdrs=headers or {},
        fp=io.BytesIO(raw),
    )


def _sample_tree() -> FamilyTree:
    tree = FamilyTree()
    tree.title = "Familie Schmalzhaf"
    p1 = tree.add_person(
        Person(given_names="Anna", surname="Schmalzhaf", gender="f", birth_date="1958", birth_place="Stuttgart")
    )
    p2 = tree.add_person(
        Person(given_names="Karl", surname="Schmalzhaf", gender="m", birth_date="1955", birth_place="Ulm")
    )
    c1 = tree.add_person(
        Person(given_names="Gideon", surname="Schmalzhaf", gender="m", birth_date="1985", birth_place="Stuttgart")
    )
    tree.link_partners(p1.id, p2.id, relation_type="married")
    fam = next(iter(tree.families.values()))
    fam.child_ids.append(c1.id)
    tree.root_ids = [p1.id]
    return tree


class TestMistralEndpointAndHelpers(unittest.TestCase):
    def test_openai_endpoint_normalization(self):
        self.assertEqual(_openai_endpoint(""), PROVIDERS["mistral"]["base_url"])
        self.assertEqual(
            _openai_endpoint("https://api.mistral.ai"),
            "https://api.mistral.ai/v1/chat/completions",
        )
        self.assertEqual(
            _openai_endpoint("https://api.mistral.ai/"),
            "https://api.mistral.ai/v1/chat/completions",
        )
        self.assertEqual(
            _openai_endpoint("https://api.mistral.ai/v1"),
            "https://api.mistral.ai/v1/chat/completions",
        )
        self.assertEqual(
            _openai_endpoint("https://api.mistral.ai/v1/chat/completions"),
            "https://api.mistral.ai/v1/chat/completions",
        )
        self.assertEqual(
            _openai_endpoint("http://localhost:8080/custom/chat"),
            "http://localhost:8080/custom/chat",
        )

    def test_is_timeout_exception_variants(self):
        self.assertTrue(_is_timeout_exception(TimeoutError("timed out")))
        self.assertTrue(_is_timeout_exception(socket.timeout("timed out")))
        self.assertTrue(_is_timeout_exception(urllib.error.URLError(TimeoutError("read timed out"))))
        self.assertTrue(_is_timeout_exception(urllib.error.URLError("The read operation timed out")))
        self.assertFalse(_is_timeout_exception(urllib.error.URLError("DNS lookup failed")))

    def test_parse_retry_after_clamped(self):
        self.assertEqual(_parse_retry_after({"Retry-After": "3"}, 1.5), 3.0)
        self.assertEqual(_parse_retry_after({"Retry-After": "120"}, 1.5), 10.0)
        self.assertEqual(_parse_retry_after({"Retry-After": "invalid"}, 1.5), 1.5)
        self.assertEqual(_parse_retry_after(None, 2.0), 2.0)


class TestMistralTimeoutAndRetries(unittest.TestCase):
    def setUp(self):
        self.cfg = AIConfig(provider="mistral", api_key="test-mistral-key")

    def test_retry_on_direct_timeout_then_success(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise TimeoutError("The read operation timed out")
            return _mock_response({"choices": [{"message": {"content": '{"ok": true}'}}]})

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            reply = call_llm(self.cfg, "Sys", "Usr", json_mode=True, timeout=75, max_retries=2, retry_backoff=0.5)

        self.assertEqual(reply, '{"ok": true}')
        self.assertEqual(calls, 2)
        m_sleep.assert_called_once_with(0.5)

    def test_retry_on_urlerror_wrapped_timeout_and_clear_german_error(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            raise urllib.error.URLError(TimeoutError("timed out"))

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                call_llm(self.cfg, "Sys", "Usr", json_mode=True, timeout=90, max_retries=3, retry_backoff=0.2)

        # Timeout retries are capped to 1 retry (2 attempts total) to avoid multi-minute hangs
        self.assertEqual(calls, 2)
        m_sleep.assert_called_once_with(0.2)
        err_msg = str(ctx.exception)
        self.assertIn("Zeitüberschreitung", err_msg)
        self.assertIn("Mistral AI", err_msg)
        self.assertIn(PROVIDERS["mistral"]["model"], err_msg)
        self.assertIn("2 Versuche", err_msg)

    def test_retry_on_http_429_respects_retry_after(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise _http_error(429, {"message": "Rate limit exceeded"}, headers={"Retry-After": "2"})
            return _mock_response({"choices": [{"message": {"content": "OK nach 429"}}]})

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            reply = call_llm(self.cfg, "Sys", "Usr", max_retries=2, retry_backoff=1.0)

        self.assertEqual(reply, "OK nach 429")
        self.assertEqual(calls, 2)
        m_sleep.assert_called_once_with(2.0)

    def test_retry_on_http_503_exponential_backoff(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            if calls < 3:
                raise _http_error(503, {"error": {"message": "Service temporarily unavailable"}})
            return _mock_response({"choices": [{"message": {"content": "Erfolg beim 3. Versuch"}}]})

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            reply = call_llm(self.cfg, "Sys", "Usr", max_retries=2, retry_backoff=1.0)

        self.assertEqual(reply, "Erfolg beim 3. Versuch")
        self.assertEqual(calls, 3)
        self.assertEqual(m_sleep.call_args_list, [mock.call(1.0), mock.call(2.0)])

    def test_retry_on_remote_disconnected(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise http.client.RemoteDisconnected("Remote end closed connection without response")
            return _mock_response({"choices": [{"message": {"content": "Wieder verbunden"}}]})

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            reply = call_llm(self.cfg, "Sys", "Usr", max_retries=2, retry_backoff=0.5)

        self.assertEqual(reply, "Wieder verbunden")
        self.assertEqual(calls, 2)
        m_sleep.assert_called_once_with(0.5)

    def test_no_retry_on_http_401(self):
        calls = 0

        def fake_urlopen(req, timeout=60):
            nonlocal calls
            calls += 1
            raise _http_error(401, {"message": "Unauthorized"})

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep") as m_sleep,
        ):
            with self.assertRaises(RuntimeError) as ctx:
                call_llm(self.cfg, "Sys", "Usr", max_retries=2)

        self.assertEqual(calls, 1)
        m_sleep.assert_not_called()
        self.assertIn("HTTP-Fehler 401", str(ctx.exception))

    def test_response_format_400_fallback(self):
        payloads: list[dict] = []

        def fake_urlopen(req, timeout=60):
            body = json.loads(req.data.decode("utf-8"))
            payloads.append(body)
            if "response_format" in body:
                raise _http_error(400, {"message": "response_format json_object is not supported"})
            return _mock_response({"choices": [{"message": {"content": '{"name": "Fallback"}'}}]})

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            reply = call_llm(self.cfg, "Sys", "Usr", json_mode=True)

        self.assertEqual(reply, '{"name": "Fallback"}')
        self.assertEqual(len(payloads), 2)
        self.assertIn("response_format", payloads[0])
        self.assertNotIn("response_format", payloads[1])


class TestSuggestAiDesignWithMistral(unittest.TestCase):
    def test_design_payload_timeout_max_tokens_and_recovery(self):
        tree = _sample_tree()
        cfg = AIConfig(provider="mistral", api_key="m-design-key")
        captured: list[tuple[str, dict, dict, int]] = []

        design_json = {
            "name": "Familie Schmalzhaf – Botanik",
            "rationale": "Warme Naturtöne für die Familie aus Stuttgart und Ulm.",
            "motto": "Gemeinsam verwurzelt",
            "monogram": "AS",
            "artwork": "botanical",
            "connector_style": "curved",
            "layout_style": "tree_up",
            "card_style": "banner",
            "card_radius": 10.0,
            "theme": {
                "is_dark": False,
                "bg": "#f7f3e8",
                "accent": "#b87a3d",
                "ornament_color": "#c8d6bf",
            },
        }

        def fake_urlopen(req, timeout=60):
            body = json.loads(req.data.decode("utf-8"))
            headers = {k.lower(): v for k, v in req.header_items()}
            captured.append((req.full_url, headers, body, timeout))
            if len(captured) == 1:
                raise TimeoutError("timed out")
            return _mock_response(
                {"choices": [{"message": {"content": f"```json\n{json.dumps(design_json)}\n```"}}]}
            )

        with (
            mock.patch("urllib.request.urlopen", side_effect=fake_urlopen),
            mock.patch("stammbaum.ai_assistant.time.sleep"),
        ):
            proposal = suggest_ai_design(tree, config=cfg, mood_prompt="warm und edel", use_ai=True)

        self.assertEqual(len(captured), 2)
        url, headers, body, timeout = captured[0]
        self.assertEqual(url, PROVIDERS["mistral"]["base_url"])
        self.assertEqual(headers["accept"], "application/json")
        self.assertEqual(timeout, DESIGN_LLM_TIMEOUT)
        self.assertEqual(body["max_tokens"], 900)
        self.assertEqual(body["response_format"], {"type": "json_object"})
        self.assertEqual(body["model"], PROVIDERS["mistral"]["model"])

        self.assertEqual(proposal["name"], "Familie Schmalzhaf – Botanik")
        self.assertIn(proposal["artwork"], ARTWORK_STYLES)
        self.assertIn(proposal["layout_style"], LAYOUT_STYLES)
        self.assertEqual(proposal["theme"]["bg"], "#f7f3e8")
        self.assertEqual(proposal["theme"]["accent"], "#b87a3d")
        # Omitted secondary keys are automatically filled from the base theme
        self.assertRegex(proposal["theme"]["ui_surface"], r"^#[0-9a-fA-F]{6}$")
        self.assertRegex(proposal["theme"]["couple_married"], r"^#[0-9a-fA-F]{6}$")

    def test_parse_design_proposal_text_with_fences(self):
        tree = _sample_tree()
        raw = '```json\n{"name": "Test-Stil", "artwork": "floral", "theme": {"bg": "#abc"}}\n```'
        prop = parse_design_proposal_text(raw, tree)
        self.assertEqual(prop["name"], "Test-Stil")
        self.assertEqual(prop["artwork"], "floral")
        self.assertEqual(prop["theme"]["bg"], "#aabbcc")


if __name__ == "__main__":
    unittest.main()
