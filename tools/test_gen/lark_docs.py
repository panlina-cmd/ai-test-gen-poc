"""Lark Docs / Wiki adapter.

Resolves a Lark URL into a structured `{token, type, title, raw_text}`
dict. Supports both:

  - https://traveloka.sg.larksuite.com/wiki/<wiki_token>          (Wiki)
  - https://<host>/docx/<doc_token>                               (Docx)

Auth: tenant_access_token from LARK_APP_ID + LARK_APP_SECRET, same as
the legacy poc.py.

Fallback: if env POC_USE_FIXTURE_PRD=1, the adapter returns a synthetic
doc whose body is `fixtures/pricing-sandbox-prd.txt`. This is what the
E2E test relies on so it can run fully offline.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

LARK_BASE = os.environ.get("LARK_API_BASE", "https://open.larksuite.com/open-apis")
FIXTURE_PRD = Path(__file__).parent / "fixtures/pricing-sandbox-prd.txt"

_WIKI_RE = re.compile(r"/wiki/([A-Za-z0-9]+)")
_DOCX_RE = re.compile(r"/docx/([A-Za-z0-9]+)")
_DOC_RE = re.compile(r"/doc/([A-Za-z0-9]+)")


class LarkDocsError(RuntimeError):
    """Raised on Lark API errors or when a URL can't be parsed."""


def parse_lark_url(url: str) -> tuple[str, str]:
    """Return (token, type) where type is 'wiki' or 'docx'.

    Raises LarkDocsError on unrecognised URLs. The classic /doc/ form
    is mapped onto 'docx' since Lark long ago folded it into Docs v1.
    """
    if not url:
        raise LarkDocsError("empty URL")
    m = _WIKI_RE.search(url)
    if m:
        return m.group(1), "wiki"
    m = _DOCX_RE.search(url)
    if m:
        return m.group(1), "docx"
    m = _DOC_RE.search(url)
    if m:
        return m.group(1), "docx"
    raise LarkDocsError(f"unrecognised Lark URL: {url}")


def is_fixture_mode() -> bool:
    return os.environ.get("POC_USE_FIXTURE_PRD") == "1"


def fetch_lark_doc(url: str) -> dict[str, Any]:
    """Resolve a Lark URL to a doc dict.

    Returns:
        {
          'token': str,           # the doc/wiki token from the URL
          'type': 'wiki'|'docx',
          'doc_token': str,       # for wiki: resolved obj_token; for docx: same as token
          'title': str,
          'raw_text': str,
          'owner': Optional[str],
          'source': 'fixture'|'lark-api',
        }
    """
    token, kind = parse_lark_url(url)

    if is_fixture_mode():
        return _build_fixture_doc(token, kind, url)

    return _fetch_via_api(token, kind, url)


# ────────────────────────────── fixture mode ─────────────────────────────


def _build_fixture_doc(token: str, kind: str, url: str) -> dict[str, Any]:
    if not FIXTURE_PRD.exists():
        raise LarkDocsError(f"POC_USE_FIXTURE_PRD=1 but {FIXTURE_PRD} is missing")
    raw = FIXTURE_PRD.read_text()
    title = _first_nonempty_line(raw) or "Pricing Sandbox PRD"
    return {
        "token": token,
        "type": kind,
        "doc_token": token,
        "title": title,
        "raw_text": raw,
        "owner": "@Ekin Njotoatmodjo",
        "source": "fixture",
        "url": url,
    }


def _first_nonempty_line(text: str) -> Optional[str]:
    for line in text.splitlines():
        stripped = line.strip().lstrip("[").rstrip("]").strip()
        if stripped:
            return stripped
    return None


# ────────────────────────────── live API mode ────────────────────────────


def _tenant_token() -> str:
    import httpx

    app_id = os.environ.get("LARK_APP_ID")
    app_secret = os.environ.get("LARK_APP_SECRET")
    if not (app_id and app_secret):
        raise LarkDocsError(
            "LARK_APP_ID + LARK_APP_SECRET must be set (or POC_USE_FIXTURE_PRD=1)"
        )
    r = httpx.post(
        f"{LARK_BASE}/auth/v3/tenant_access_token/internal",
        json={"app_id": app_id, "app_secret": app_secret},
        timeout=10.0,
    )
    r.raise_for_status()
    payload = r.json()
    if "tenant_access_token" not in payload:
        raise LarkDocsError(f"Lark token endpoint: {payload}")
    return payload["tenant_access_token"]


def _resolve_wiki_to_obj_token(wiki_token: str, bearer: str) -> str:
    """A wiki node points to an underlying docx doc; resolve it."""
    import httpx

    r = httpx.get(
        f"{LARK_BASE}/wiki/v2/spaces/get_node",
        params={"token": wiki_token},
        headers={"Authorization": f"Bearer {bearer}"},
        timeout=10.0,
    )
    r.raise_for_status()
    data = r.json()
    if data.get("code") != 0:
        raise LarkDocsError(f"wiki get_node: {data}")
    node = data.get("data", {}).get("node", {})
    obj_token = node.get("obj_token")
    if not obj_token:
        raise LarkDocsError(f"wiki node has no obj_token: {data}")
    return obj_token


def _fetch_docx_raw_content(doc_token: str, bearer: str) -> tuple[str, str]:
    """Return (title, raw_text) for a docx document.

    Uses /docx/v1/documents/{token}/raw_content for the body (plain text)
    and /docx/v1/documents/{token} for metadata (title).
    """
    import httpx

    headers = {"Authorization": f"Bearer {bearer}"}
    raw_r = httpx.get(
        f"{LARK_BASE}/docx/v1/documents/{doc_token}/raw_content",
        headers=headers,
        timeout=20.0,
    )
    raw_r.raise_for_status()
    raw_payload = raw_r.json()
    if raw_payload.get("code") != 0:
        raise LarkDocsError(f"docx raw_content: {raw_payload}")
    raw_text = raw_payload.get("data", {}).get("content", "")

    meta_r = httpx.get(
        f"{LARK_BASE}/docx/v1/documents/{doc_token}",
        headers=headers,
        timeout=10.0,
    )
    title = ""
    if meta_r.status_code == 200:
        meta = meta_r.json()
        if meta.get("code") == 0:
            title = meta.get("data", {}).get("document", {}).get("title", "")

    return title or "(untitled)", raw_text


def _fetch_via_api(token: str, kind: str, url: str) -> dict[str, Any]:
    bearer = _tenant_token()
    if kind == "wiki":
        doc_token = _resolve_wiki_to_obj_token(token, bearer)
    else:
        doc_token = token
    title, raw_text = _fetch_docx_raw_content(doc_token, bearer)
    return {
        "token": token,
        "type": kind,
        "doc_token": doc_token,
        "title": title,
        "raw_text": raw_text,
        "owner": None,
        "source": "lark-api",
        "url": url,
    }


# ────────────────────────────── Gherkin doc builder ───────────────────────


def build_gherkin_doc(
    prd_title: str,
    acs: list[dict[str, Any]],
) -> str:
    """Build a complete Gherkin Feature document from extracted ACs.

    Returns a formatted string like:
        Feature: Campaign Apply 接口改造
          Scenario: AC1 — 正常申请 flight campaign
            Given ...
            When ...
            Then ...
    """
    lines = [f"Feature: {prd_title}", ""]
    for ac in acs:
        ac_id = ac.get("id", "?")
        # Use the 'then' as a short scenario title
        then_text = (ac.get("then") or "").split("\n")[0]
        scenario_title = f"{ac_id} — {then_text}" if then_text else ac_id
        source = ac.get("source", "prd")
        source_tag = "@code-analysis" if source == "code_analysis" else "@prd"
        test_type_tag = f"@{ac.get('test_type', 'service_test')}"

        lines.append(f"  {source_tag} {test_type_tag}")
        lines.append(f"  Scenario: {scenario_title}")
        if ac.get("given"):
            lines.append(f"    Given {ac['given']}")
        if ac.get("when"):
            lines.append(f"    When {ac['when']}")
        if ac.get("then"):
            for i, then_line in enumerate(ac["then"].split("\n")):
                kw = "Then" if i == 0 else "And"
                lines.append(f"    {kw} {then_line.strip()}")
        lines.append("")
    return "\n".join(lines)


# ────────────────────────────── Wiki sub-page creation ───────────────────


def create_wiki_subpage(
    parent_wiki_token: str,
    title: str,
    markdown_body: str,
) -> dict[str, str]:
    """Create a sub-page under a parent wiki node via Lark Open API.

    Returns {"wiki_token": "...", "url": "https://..."}.
    Raises LarkDocsError on failure.

    If POC_USE_FIXTURE_PRD=1 (fixture mode), returns a mock result.
    """
    if is_fixture_mode():
        return {
            "wiki_token": "mock_wiki_subpage_token",
            "url": f"https://traveloka.sg.larksuite.com/wiki/mock_wiki_subpage_token",
        }

    import httpx

    bearer = _tenant_token()
    headers = {"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"}

    # Step 1: Get space_id from parent node
    r = httpx.get(
        f"{LARK_BASE}/wiki/v2/spaces/get_node",
        params={"token": parent_wiki_token},
        headers=headers,
        timeout=10.0,
    )
    r.raise_for_status()
    data = r.json()
    if data.get("code") != 0:
        raise LarkDocsError(f"wiki get_node for parent: {data}")
    node = data.get("data", {}).get("node", {})
    space_id = node.get("space_id")
    if not space_id:
        raise LarkDocsError(f"parent wiki node has no space_id: {data}")

    # Step 2: Create sub-page node under parent
    create_body = {
        "space_id": space_id,
        "parent_node_token": parent_wiki_token,
        "obj_type": "docx",
        "title": title,
    }
    r2 = httpx.post(
        f"{LARK_BASE}/wiki/v2/spaces/{space_id}/nodes",
        headers=headers,
        json=create_body,
        timeout=15.0,
    )
    r2.raise_for_status()
    create_data = r2.json()
    if create_data.get("code") != 0:
        raise LarkDocsError(f"wiki create node: {create_data}")
    new_node = create_data.get("data", {}).get("node", {})
    new_wiki_token = new_node.get("node_token", "")
    obj_token = new_node.get("obj_token", "")

    # Step 3: Write content to the docx via blocks API (markdown-like)
    _write_docx_content(obj_token, markdown_body, headers)

    host = LARK_BASE.replace("/open-apis", "").replace("https://open.", "https://")
    if "larksuite" not in host:
        host = "https://traveloka.sg.larksuite.com"
    url = f"{host}/wiki/{new_wiki_token}"

    return {"wiki_token": new_wiki_token, "url": url}


def _write_docx_content(doc_token: str, markdown_body: str, headers: dict) -> None:
    """Write plain-text content blocks into a docx document.

    Uses the docx/v1 block API to insert text blocks.
    For simplicity, we write the whole Gherkin doc as a single code block.
    """
    import httpx

    # Get document's root block id
    r = httpx.get(
        f"{LARK_BASE}/docx/v1/documents/{doc_token}",
        headers=headers,
        timeout=10.0,
    )
    r.raise_for_status()
    doc_data = r.json()
    if doc_data.get("code") != 0:
        raise LarkDocsError(f"docx get document: {doc_data}")
    document = doc_data.get("data", {}).get("document", {})
    revision_id = document.get("revision_id", 1)

    # Insert a code block with the Gherkin content
    body = {
        "children": [
            {
                "block_type": 14,  # code block
                "code": {
                    "style": {"language": 1},  # PlainText
                    "elements": [
                        {
                            "text_run": {
                                "content": markdown_body,
                            }
                        }
                    ],
                },
            }
        ],
        "index": 0,
    }
    r2 = httpx.post(
        f"{LARK_BASE}/docx/v1/documents/{doc_token}/blocks/{doc_token}/children",
        headers=headers,
        json=body,
        params={"document_revision_id": revision_id},
        timeout=20.0,
    )
    r2.raise_for_status()
    result = r2.json()
    if result.get("code") != 0:
        raise LarkDocsError(f"docx create block: {result}")


if __name__ == "__main__":
    os.environ.setdefault("POC_USE_FIXTURE_PRD", "1")
    doc = fetch_lark_doc("https://traveloka.sg.larksuite.com/wiki/RBB4w5jdLiVytEkWMJelj6xWgFZ")
    print(doc["type"], doc["token"], doc["title"], "len=", len(doc["raw_text"]))
