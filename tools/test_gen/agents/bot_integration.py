"""Lark Bot integration for LangGraph pipeline.

Provides the `agent` command that runs the multi-agent pipeline
with real-time progress updates sent back to Lark.

Usage in Lark chat:
    @testgen agent <PR summary or PRD text>
    @testgen agent --pr <github_pr_url>
    @testgen agent --prd <lark_doc_url>
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Optional

log = logging.getLogger(__name__)


def run_agent_pipeline_async(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
) -> None:
    """Run the LangGraph pipeline in a background thread with Lark progress updates.
    
    Each agent node completion sends a progress message to the Lark chat.
    Final result (YAML spec) is sent as a card.
    """
    thread = threading.Thread(
        target=_run_pipeline_with_progress,
        args=(input_text, trigger_type),
        kwargs={
            "chat_id": chat_id,
            "message_id": message_id,
            "im_client": im_client,
        },
        daemon=True,
    )
    thread.start()


def _run_pipeline_with_progress(
    input_text: str,
    trigger_type: str,
    *,
    chat_id: str,
    message_id: str,
    im_client: Any,
) -> None:
    """Internal: run pipeline and push progress to Lark."""
    try:
        from .pipeline import build_pipeline, PipelineState
        
        # Pre-process input: fetch Lark doc URLs and replace with actual content
        resolved_input = _resolve_lark_urls(input_text)
        
        graph = build_pipeline()
        app = graph.compile()
        
        initial_state: PipelineState = {
            "trigger_type": trigger_type,
            "input_text": resolved_input,
            "review_round": 0,
            "quality_gate_round": 0,
            "progress": [],
        }
        
        # All messages reply to the user's original message → forms a Lark thread
        _send_progress(im_client, chat_id, message_id,
                       "🚀 **Pipeline Started**\n"
                       f"Trigger: `{trigger_type}`\n"
                       f"Input: {input_text[:200]}...")
        
        # Stream execution — each node emits an event
        start_time = time.time()
        last_progress_count = 0
        final_state = initial_state.copy()
        
        for event in app.stream(initial_state):
            node_name = list(event.keys())[0]
            node_output = event[node_name]
            final_state.update(node_output)
            
            # Send new progress messages inside thread
            progress = node_output.get("progress", [])
            if progress:
                # Only send the latest message from this node
                latest = progress[-1] if progress else None
                if latest:
                    _send_progress(im_client, chat_id, message_id, latest)
        
        elapsed = time.time() - start_time
        
        # Send final result
        spec_yaml = final_state.get("spec_yaml", "")
        quality_verdict = final_state.get("quality_verdict", "N/A")
        coverage = final_state.get("coverage_score", 0)
        confidence = final_state.get("confidence_score", 0)
        review_round = final_state.get("review_round", 0)
        review_score = final_state.get("review_score", 0)
        
        # Build summary card
        summary = (
            f"## ✨ Pipeline Complete ({elapsed:.0f}s)\n\n"
            f"| Metric | Value |\n"
            f"|--------|-------|\n"
            f"| Quality Gate | **{quality_verdict}** |\n"
            f"| Coverage | {coverage}% |\n"
            f"| Confidence | {confidence}% |\n"
            f"| Review Rounds | {review_round} (score: {review_score}) |\n"
            f"| Spec Size | {len(spec_yaml)} chars |\n\n"
        )
        
        # Send summary and spec in same thread
        _send_progress(im_client, chat_id, message_id, summary)
        
        # Send YAML spec in chunks
        _send_spec_chunks(im_client, chat_id, message_id, spec_yaml)
        
    except Exception as exc:
        log.exception("Pipeline failed: %s", exc)
        _send_progress(
            im_client, chat_id, message_id,
            f"❌ **Pipeline Failed**\n\n```\n{str(exc)[:500]}\n```",
        )


def _resolve_lark_urls(input_text: str) -> str:
    """Find Lark doc URLs in input text and replace/append with fetched content.
    
    If a URL is found, fetches the document and injects the raw_text content
    so the LLM agents can work with actual document content instead of just a URL.
    """
    import re
    
    lark_url_pattern = re.compile(
        r'https?://[a-z]+\.(?:sg\.)?larksuite\.com/(?:wiki|docx|docs)/([A-Za-z0-9_-]+)'
    )
    
    urls_found = lark_url_pattern.findall(input_text)
    if not urls_found:
        return input_text
    
    try:
        from .. import lark_docs
    except ImportError:
        log.warning("Cannot import lark_docs — URLs will not be resolved")
        return input_text
    
    resolved_parts = []
    for url_match in lark_url_pattern.finditer(input_text):
        url = url_match.group(0)
        try:
            doc = lark_docs.fetch_lark_doc(url)
            title = doc.get("title", "Untitled")
            raw_text = doc.get("raw_text", "")
            if raw_text:
                # Replace URL with actual content (truncate very large docs)
                max_chars = 15000  # ~15K chars per doc to fit in context
                content = raw_text[:max_chars]
                if len(raw_text) > max_chars:
                    content += f"\n\n... (truncated, {len(raw_text)} total chars)"
                resolved_parts.append((url, f"[Document: {title}]\n{content}"))
                log.info("Resolved Lark URL %s → '%s' (%d chars)", url, title, len(raw_text))
        except Exception as exc:
            log.warning("Failed to fetch Lark doc %s: %s", url, exc)
    
    # Replace URLs with fetched content
    result = input_text
    for url, content in resolved_parts:
        result = result.replace(url, content)
    
    return result


def _send_progress(im_client: Any, chat_id: str, reply_to: str, text: str, **kwargs) -> Optional[str]:
    """Send a progress update to Lark, always replying to the same parent message (thread).
    
    All messages reply_to the user's original message_id, which keeps them
    in the same Lark thread.
    
    Returns the message_id of the sent message.
    """
    try:
        result = im_client.send_text(
            chat_id,
            text,
            receive_id_type="chat_id",
            reply_to_message_id=reply_to,
        )
        return result.get("message_id") if isinstance(result, dict) else None
    except Exception as exc:
        log.warning("Failed to send progress: %s", exc)
        return None


def _send_spec_chunks(im_client: Any, chat_id: str, reply_to: str, spec_yaml: str) -> None:
    """Send YAML spec in chunks to avoid Lark message size limits."""
    MAX_CHUNK = 3000
    
    if len(spec_yaml) <= MAX_CHUNK:
        _send_progress(
            im_client, chat_id, reply_to,
            f"## 📄 Generated Spec\n\n```yaml\n{spec_yaml}\n```",
        )
        return
    
    # Split by scenario boundaries
    lines = spec_yaml.split("\n")
    chunks: list[str] = []
    current_chunk: list[str] = []
    current_len = 0
    
    for line in lines:
        if (line.strip().startswith("- intent:") or line.strip().startswith("- name:")) and current_len > MAX_CHUNK:
            chunks.append("\n".join(current_chunk))
            current_chunk = []
            current_len = 0
        current_chunk.append(line)
        current_len += len(line) + 1
    
    if current_chunk:
        chunks.append("\n".join(current_chunk))
    
    for i, chunk in enumerate(chunks):
        header = f"## 📄 Spec ({i+1}/{len(chunks)})\n\n" if len(chunks) > 1 else "## 📄 Generated Spec\n\n"
        _send_progress(
            im_client, chat_id, reply_to,
            f"{header}```yaml\n{chunk}\n```",
        )
        time.sleep(0.5)  # Rate limit protection
