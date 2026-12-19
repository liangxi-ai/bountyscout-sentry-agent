"""Offline behavioral tests: no installed SDK, credentials, or network required."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import agent
import tools


class FakeSpan:
    # SDK 3.1 has a status property, not the legacy set_status method.
    def __init__(self, sdk, name, attributes, parent_span="active"):
        self.sdk, self.name = sdk, name
        self.attributes = copy.deepcopy(attributes)
        self.parent = sdk.stack[-1] if sdk.stack and parent_span is not None else None
        self.status = "ok"

    def set_attribute(self, key, value):
        self.attributes[key] = copy.deepcopy(value)

    def __enter__(self):
        self.sdk.spans.append(self)
        self.sdk.stack.append(self)
        return self

    def __exit__(self, kind, value, tb):
        self.sdk.stack.pop()
        if kind:
            self.status = "error"


class FakeSentry:
    def __init__(self):
        self.spans, self.stack, self.errors, self.conversations = [], [], [], []
        self.ai = self
        self.flushed = []

    def init(self, **kwargs):
        self.init_options = kwargs

    def isolation_scope(self):
        return contextlib.nullcontext()

    def set_conversation_id(self, value):
        self.conversations.append(value)

    def start_span(self, *, name, attributes, parent_span="active"):
        return FakeSpan(self, name, attributes, parent_span)

    def capture_exception(self, exc):
        self.errors.append(exc)

    def flush(self, *, timeout):
        self.flushed.append(timeout)


class Response(io.BytesIO):
    status = 200


class AgentTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {
            "LLM_BASE_URL": "https://llm.example/v1", "LLM_API_KEY": "test-only",
            "LLM_MODEL": "test-model", "SENTRY_DSN": "", "SCOUT_REGION": "GLOBAL",
        }, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.sdk = FakeSentry()
        net = patch("urllib.request.urlopen", side_effect=self.llm_response)
        self.http = net.start()
        self.addCleanup(net.stop)
        opener = patch("urllib.request.OpenerDirector.open",
                       side_effect=lambda request, **kw: self.http(request, **kw))
        opener.start()
        self.addCleanup(opener.stop)
        self.requests = []

    def llm_response(self, request, **kwargs):
        self.assertEqual(request.full_url, "https://llm.example/v1/chat/completions")
        payload = json.loads(request.data)
        self.requests.append(payload)
        tokens = max(1, len(json.dumps(payload["messages"], ensure_ascii=False)) // 4)
        return Response(json.dumps({
            "model": "served-model", "choices": [{"message": {"role": "assistant",
            "content": "Assess rules; never deposit funds."}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": tokens, "completion_tokens": 11},
        }).encode())

    def run_mode(self, mode):
        return agent.run_agent(mode, sdk=self.sdk, conversation_id="test-conversation")

    def test_comparison_retries_short_circuit_and_tokens(self):
        naive, hardened = self.run_mode("naive"), self.run_mode("hardened")
        self.assertEqual(naive["llm_calls"], 9)
        self.assertEqual(naive["retries"], 3)
        self.assertEqual(hardened["llm_calls"], 2)
        self.assertEqual(hardened["retries"], 0)
        self.assertEqual(hardened["short_circuits"], 3)
        self.assertEqual(hardened["failed_tools"], 1)
        self.assertEqual(hardened["circuit_breaks"], 1)
        self.assertEqual(naive["failed_tools"], 0)
        reduction = 1 - hardened["input_tokens"] / naive["input_tokens"]
        self.assertGreaterEqual(reduction, .5)
        sizes = [len(json.dumps(p["messages"])) for p in self.requests[:9]]
        self.assertEqual(sizes, sorted(sizes))
        self.assertGreater(sizes[-1], sizes[0] * 4)
        self.assertNotIn("<script", json.dumps(self.requests[9:]))
        print(f"\nMeasured input tokens: naive={naive['input_tokens']}, "
              f"hardened={hardened['input_tokens']}, saved={reduction:.2%}")

    def test_span_contract_and_hierarchy(self):
        report = self.run_mode("hardened")
        roots = [s for s in self.sdk.spans if s.attributes["sentry.op"] == "gen_ai.invoke_agent"]
        self.assertEqual(len(roots), 1)
        root = roots[0]
        self.assertIsNone(root.parent)
        self.assertEqual(root.attributes["gen_ai.pipeline.name"], "bountyscout-triage")
        self.assertEqual(self.sdk.conversations, ["test-conversation"])
        for span in self.sdk.spans:
            attrs = span.attributes
            op = attrs["sentry.op"].removeprefix("gen_ai.")
            self.assertEqual(attrs["gen_ai.operation.name"], op)
            self.assertEqual(attrs["gen_ai.conversation.id"], "test-conversation")
            self.assertEqual(attrs["gen_ai.agent.name"], "BountyScout v2-hardened")
            self.assertTrue(span.name.startswith(op + " "))
            if span is not root:
                self.assertIs(span.parent, root)
            if op in ("chat", "invoke_agent"):
                for key in ("input", "output"):
                    messages = json.loads(attrs[f"gen_ai.{key}.messages"])
                    self.assertTrue(all("role" in m and "parts" in m for m in messages))
                for key in ("input", "output", "total"):
                    self.assertIsInstance(attrs[f"gen_ai.usage.{key}_tokens"], int)
            if op == "chat":
                for key in ("provider.name", "request.model", "response.model",
                            "system_instructions", "tool.definitions", "response.finish_reasons"):
                    self.assertIn("gen_ai." + key, attrs)
                self.assertEqual(attrs["gen_ai.response.model"], "served-model")
            if op == "execute_tool":
                for key in ("name", "input", "output"):
                    self.assertIn("gen_ai.tool." + key, attrs)
        errors = [s for s in self.sdk.spans if s.status == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0].attributes["error.type"], "SemanticEmptyPageError")
        self.assertEqual(len(self.sdk.errors), 1)
        self.assertEqual(root.attributes["gen_ai.usage.input_tokens"], report["input_tokens"])
        chats = [s for s in self.sdk.spans if s.attributes["sentry.op"] == "gen_ai.chat"]
        self.assertEqual(sum(s.attributes["gen_ai.usage.input_tokens"] for s in chats), report["input_tokens"])

    def test_tools_boundaries(self):
        listings = tools.fetch_live_listings()
        self.assertEqual(len(listings), 6)
        self.assertEqual(tools.fetch_live_listings(0), [])
        with self.assertRaises(ValueError):
            tools.fetch_live_listings(-1)
        self.assertTrue(tools.check_eligibility(listings[0])["eligible"])
        for item in listings[1:4]:
            self.assertFalse(tools.check_eligibility(item)["eligible"])
        self.assertFalse(tools.check_eligibility(dict(listings[0], region=123))["eligible"])
        self.assertTrue(tools.check_eligibility(dict(listings[0], applicant_region=None))["eligible"])
        for deadline in ("2000-01-01", "not-a-date"):
            self.assertFalse(tools.check_eligibility(dict(listings[0], deadline=deadline))["eligible"])
        for field in ("deposit_usdc", "min_volume_usd"):
            self.assertFalse(tools.check_eligibility(dict(listings[0], **{field: -1}))["eligible"])
        for item in (listings[0], listings[-1]):
            compact = tools.fetch_rules_page(item, compact=True)
            self.assertLessEqual(len(compact), 600)
            self.assertNotIn("<script", compact)
            self.assertNotIn("hydration", compact)
        self.assertIn('id="root"', tools.fetch_rules_page(listings[4]))
        for html in ('<div id="root"></div>Please enable JavaScript',
                     '<h1>Verify you are human</h1>', '<p>short</p>'):
            with self.assertRaises(tools.SemanticEmptyPageError):
                tools.fetch_rules_page(dict(listings[0], html=html), compact=True)
        rejected = tools.score_opportunity(listings[2], tools.check_eligibility(listings[2]))
        self.assertEqual((rejected["score"], rejected["rating"]), (0, "C"))
        self.assertIn("breakdown", tools.score_opportunity(listings[0], {"eligible": True}))

    def test_corpus_empty_invalid_and_repeatable(self):
        with tempfile.TemporaryDirectory(dir=".") as temp:
            corpus = Path(temp) / "corpus.json"
            corpus.write_text("[]", encoding="utf-8")
            self.assertEqual(tools.fetch_live_listings(corpus=corpus), [])
            corpus.write_text('[{"id":"missing-required-fields"}]', encoding="utf-8")
            with self.assertRaises(ValueError):
                tools.fetch_live_listings(corpus=corpus)
            corpus.write_text(json.dumps(tools.fetch_live_listings()), encoding="utf-8")
            self.assertEqual(tools.fetch_live_listings(corpus=corpus), tools.fetch_live_listings())
        first = tools.fetch_live_listings()
        first[0]["title"] = "mutated"
        self.assertNotEqual(first, tools.fetch_live_listings())

    def test_missing_usage_estimation_and_bad_response(self):
        response = {"choices": [{"message": {"content": "ok"}}]}
        self.http.side_effect = lambda *a, **k: Response(json.dumps(response).encode())
        report = self.run_mode("hardened")
        self.assertGreater(report["input_tokens"], 0)
        self.assertEqual(report["estimated_usage_calls"], 2)
        self.http.side_effect = lambda *a, **k: Response(b'{"choices": []}')
        with self.assertRaises(ValueError):
            self.run_mode("hardened")

    def test_cli_compare_smoke_and_flush(self):
        with tempfile.TemporaryDirectory(dir=".") as temp:
            out = Path(temp) / "report.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = agent.main(["--mode", "compare", "--out", str(out)], sdk=self.sdk)
            self.assertEqual(code, 0)
            report = json.loads(out.read_text())
            self.assertGreaterEqual(report["savings_pct"]["input_tokens"], 50)
            self.assertIn("| input_tokens |", stdout.getvalue())
            self.assertEqual(self.sdk.flushed, [15])
            self.assertEqual(self.sdk.init_options["traces_sample_rate"], 1.0)
            self.assertEqual(self.sdk.init_options["data_collection"], {"gen_ai": {"inputs": True, "outputs": True}})
            self.assertEqual(len(self.sdk.conversations), 2)
        self.http.side_effect = OSError("offline")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(agent.main(["--mode", "hardened"], sdk=self.sdk), 1)
        self.assertEqual(self.sdk.flushed, [15, 15])

    def test_live_fetch_without_network(self):
        self.http.side_effect = lambda *a, **k: Response(b'<a href="/listings/bounty/test/">x</a>')
        items = tools.fetch_live_listings(1, live=True)
        self.assertEqual(items[0]["url"], "https://earn.superteam.fun/listings/bounty/test/")
        with self.assertRaises(ValueError):
            tools.fetch_rules_page({"url": "http://localhost/private"})


if __name__ == "__main__":
    unittest.main()
