"""3-layer quality filter tests.

Each layer is exercised with a tiny synthetic input so failures point at
the specific rule that's misbehaving.
"""
from __future__ import annotations

from tools.test_gen import quality_filter


GOOD_FEATURE = """\
@fprtckt @ai-generated @req-x @ignoreAtPRTest
Feature: Sample

  Background:
    * url fprtckt.host
    * path '/api/foo'

  @positive
  Scenario: AC1a — happy path returns specific price
    * def request = read('data/req.json')
    Given request request
    When method POST
    Then status 200
    And match response.price == 100.5

  @negative
  Scenario: AC1b — invalid input rejected
    * def request = read('data/req_bad.json')
    Given request request
    When method POST
    Then status 400
    And match response.errorCode == 'INVALID_INPUT'
"""

BROKEN_FEATURE_NO_FEATURE_LINE = """\
Scenario: nameless
    Given request {}
    When method POST
    Then status 200
"""

TRUTHY_ONLY_FEATURE = """\
@fprtckt
Feature: lazy
  Background:
    * url fprtckt.host
  @positive
  Scenario: only #notnull
    Given request { x: 1 }
    When method POST
    Then status 200
    And match response.value == '#notnull'
"""

GOOD_JSON = '{"a": 1}\n'
BAD_JSON = '{"a": 1\n'  # unterminated


def test_syntax_passes_good_files():
    files = [
        {"path": "service-test/foo.feature", "content": GOOD_FEATURE},
        {"path": "service-test/foo/data/req.json", "content": GOOD_JSON},
    ]
    kept, report = quality_filter.syntax_filter(files)
    assert len(kept) == 2
    assert not report["dropped"]


def test_syntax_drops_invalid_feature_and_json():
    files = [
        {"path": "service-test/bad.feature", "content": BROKEN_FEATURE_NO_FEATURE_LINE},
        {"path": "service-test/bad.json", "content": BAD_JSON},
    ]
    kept, report = quality_filter.syntax_filter(files)
    assert kept == []
    assert {d["file"] for d in report["dropped"]} == {
        "service-test/bad.feature",
        "service-test/bad.json",
    }


def test_syntax_auto_fixes_missing_trailing_newline():
    files = [{"path": "x.json", "content": '{"ok": true}'}]  # no newline
    kept, report = quality_filter.syntax_filter(files)
    assert kept and kept[0]["content"].endswith("\n")
    assert any("trailing newline" in fixes["fixes"][0] for fixes in report["auto_fixed"])


def test_logic_drops_truthy_only_scenario_when_no_correction_offered():
    files = [{"path": "lazy.feature", "content": TRUTHY_ONLY_FEATURE}]
    kept, report = quality_filter.logic_filter(
        files,
        ac_to_scenario_map={"AC1": ["only #notnull"]},
        confirmed_acs=[{"id": "AC1", "test_type": "service_test", "given": "g", "when": "w", "then": "t"}],
        self_correct=None,
    )
    assert kept == []
    assert any("only truthy" in d["reason"] for d in report["dropped"])


def test_logic_self_correction_path():
    """When the corrector returns a fixed file, logic_filter should keep it."""
    files = [{"path": "lazy.feature", "content": TRUTHY_ONLY_FEATURE}]

    def fixer(_file, _issues):
        # pretend the LLM rewrote the assertion to be specific
        return {
            "path": "lazy.feature",
            "content": TRUTHY_ONLY_FEATURE.replace(
                "match response.value == '#notnull'", "match response.value == 42"
            ),
        }

    kept, report = quality_filter.logic_filter(
        files,
        ac_to_scenario_map={"AC1": ["only #notnull"]},
        confirmed_acs=[{"id": "AC1", "test_type": "service_test", "given": "g", "when": "w", "then": "t"}],
        self_correct=fixer,
    )
    assert len(kept) == 1
    assert any(s["file"] == "lazy.feature" for s in report["self_corrected"])


def test_logic_flags_missing_negative_for_error_handling_ac():
    """An AC that says 'MUST NOT' should expect a negative scenario."""
    happy_only = """\
@fprtckt
Feature: x
  Background:
    * url fprtckt.host
  @positive
  Scenario: AC1 happy
    Given request {x: 1}
    When method POST
    Then status 200
    And match response.value == 1
"""
    files = [{"path": "x.feature", "content": happy_only}]
    _, report = quality_filter.logic_filter(
        files,
        ac_to_scenario_map={"AC1": ["AC1 happy"]},
        confirmed_acs=[{
            "id": "AC1", "test_type": "service_test",
            "given": "g", "when": "w",
            "then": "rule MUST NOT be applied when expired",
        }],
    )
    assert "AC1" in report["missing_negatives_for_acs"]


def test_dedup_drops_near_identical_scenario(tmp_path):
    # Build a tiny "target repo" containing one scenario.
    repo = tmp_path / "target_repo"
    (repo / "service-test").mkdir(parents=True)
    (repo / "service-test/existing.feature").write_text(GOOD_FEATURE)

    # New file is byte-identical → cosine similarity ≈ 1.0.
    new_files = [{"path": "new.feature", "content": GOOD_FEATURE}]
    kept, report = quality_filter.dedup_filter(
        new_files, target_repo=repo / "service-test", threshold=0.85
    )
    assert kept == []  # both scenarios got dropped
    assert len(report["dropped"]) == 2
    for d in report["dropped"]:
        assert d["similarity"] >= 0.85


def test_orchestrator_produces_summary(tmp_path):
    files = [
        {"path": "x.feature", "content": GOOD_FEATURE},
        {"path": "x/data/req.json", "content": GOOD_JSON},
    ]
    # Use an empty corpus dir so dedup is a no-op.
    empty_repo = tmp_path / "empty"
    empty_repo.mkdir()
    out, report = quality_filter.run_filters(
        files,
        ac_to_scenario_map={"AC1": ["AC1a — happy path returns specific price"]},
        confirmed_acs=[{
            "id": "AC1", "test_type": "service_test",
            "given": "g", "when": "w", "then": "rule applies",
        }],
        target_repo=empty_repo,
    )
    assert report["summary"]["input_count"] == 2
    assert report["summary"]["output_count"] == 2
    assert report["summary"]["pass_rate"] == 1.0
    assert len(out) == 2
