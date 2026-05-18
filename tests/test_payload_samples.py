"""Tests for tools/test_gen/payload_samples."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools.test_gen.payload_samples import PayloadSampleStore, Sample


@pytest.fixture
def store_with_inline(tmp_path):
    mapping = {
        "id": "abc",
        "request": {
            "url": "/api/pricing/calculate",
            "method": "POST",
            "bodyPatterns": [
                {"equalToJson": json.dumps({"params": [{"currency": "IDR"}]})}
            ],
        },
        "response": {
            "status": 200,
            "body": json.dumps({"result": [{"fare": 100}]}),
        },
    }
    (tmp_path / "calc-1.json").write_text(json.dumps(mapping))
    return PayloadSampleStore(mappings_dir=tmp_path)


@pytest.fixture
def store_with_file_response(tmp_path):
    mapping = {
        "request": {"urlPath": "/api/foo", "method": "GET"},
        "response": {
            "status": 200,
            "bodyFileName": "foo-resp.json",
        },
    }
    (tmp_path / "foo.json").write_text(json.dumps(mapping))
    recordings = tmp_path / "recordings"
    files = recordings / "__files"
    files.mkdir(parents=True)
    (files / "foo-resp.json").write_text(json.dumps({"hello": "world"}))
    return PayloadSampleStore(mappings_dir=tmp_path, recordings_dir=recordings)


class TestParsing:
    def test_inline_body_is_decoded_to_json(self, store_with_inline):
        samples = store_with_inline.all_samples()
        assert len(samples) == 1
        s = samples[0]
        assert s.method == "POST"
        assert s.url == "/api/pricing/calculate"
        assert s.request_body == {"params": [{"currency": "IDR"}]}
        assert s.response_body == {"result": [{"fare": 100}]}
        assert s.response_status == 200

    def test_body_file_is_loaded_from_recordings_dir(self, store_with_file_response):
        samples = store_with_file_response.all_samples()
        assert len(samples) == 1
        assert samples[0].response_body == {"hello": "world"}

    def test_skips_malformed_json_silently(self, tmp_path):
        (tmp_path / "bad.json").write_text("{ not really json")
        store = PayloadSampleStore(mappings_dir=tmp_path)
        assert store.all_samples() == []

    def test_unknown_request_url_field_falls_back(self, tmp_path):
        (tmp_path / "x.json").write_text(json.dumps({
            "request": {"urlPattern": "/api/x/[0-9]+", "method": "DELETE"},
            "response": {"status": 204},
        }))
        s = PayloadSampleStore(mappings_dir=tmp_path).all_samples()[0]
        assert s.url == "/api/x/[0-9]+"
        assert s.method == "DELETE"


class TestPick:
    def test_substring_match_on_path(self, store_with_inline):
        out = store_with_inline.pick("/api/pricing/calc")
        assert len(out) == 1

    def test_method_filter(self, store_with_inline):
        assert store_with_inline.pick("/api/pricing", method="GET") == []
        assert len(store_with_inline.pick("/api/pricing", method="POST")) == 1

    def test_max_samples_bounds(self, tmp_path):
        for i in range(5):
            (tmp_path / f"m{i}.json").write_text(json.dumps({
                "request": {"url": f"/api/foo/{i}", "method": "POST"},
                "response": {"status": 200, "body": "{}"},
            }))
        store = PayloadSampleStore(mappings_dir=tmp_path)
        assert len(store.pick("/api/foo", max_samples=3)) == 3

    def test_no_match_returns_empty(self, store_with_inline):
        assert store_with_inline.pick("/totally/different") == []

    def test_missing_dir_returns_none_from_factory(self, tmp_path):
        store = PayloadSampleStore.from_domain_context(
            {"payload_samples": {"mappings_dir": "does/not/exist"}},
            project_root=tmp_path,
        )
        assert store is None


class TestPromptDict:
    def test_truncates_large_bodies(self):
        big = "x" * 5000
        s = Sample(
            source="big.json", method="POST", url="/a",
            request_body=big, response_status=200, response_body=big,
        )
        out = s.to_prompt_dict(max_chars=100)
        assert isinstance(out["request"], str)
        assert out["request"].endswith("... [truncated]")
        assert len(out["request"]) <= 100 + len("... [truncated]")

    def test_preserves_structured_bodies(self):
        s = Sample(
            source="x.json", method="POST", url="/a",
            request_body={"k": "v"}, response_status=200,
            response_body={"out": 1},
        )
        out = s.to_prompt_dict(max_chars=1000)
        assert out["request"] == {"k": "v"}
        assert out["response"] == {"out": 1}


class TestRealWiremockFixture:
    """Sanity check against the actual wiremock-poc mappings shipped in repo."""

    def test_loads_real_mappings(self):
        repo = Path(__file__).resolve().parents[1]
        store = PayloadSampleStore.from_domain_context(
            {"payload_samples": {
                "mappings_dir": "wiremock-poc/mappings",
                "recordings_dir": "wiremock-poc/recordings",
            }},
            project_root=repo,
        )
        assert store is not None
        samples = store.all_samples()
        # The repo currently ships 4 mappings.
        assert len(samples) >= 1
        urls = {s.url for s in samples}
        assert any("/calculate" in u for u in urls)
