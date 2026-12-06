"""
Tests for SSEEventBuilder.success() envelope protection (backlog item 21).

Kept separate from test_sse_batch_processor.py so the coverage survives if
BatchProcessor is deleted (backlog item 20): the builder is shared with
StreamEventReporter.
"""
import json

import pytest

from src.api.utils import sse
from src.api.utils.sse import ProgressInfo, SSEEventBuilder


ENVELOPE_KEYS = ("status", "file_index", "filename", "progress", "timestamp")


def build(result_data, **extra):
    raw = SSEEventBuilder.success(
        index=3,
        identifier="r.jpg",
        result_data=result_data,
        progress=ProgressInfo(current=1, total=2),
        **extra,
    )
    assert raw.startswith("data: ") and raw.endswith("\n\n")
    return json.loads(raw[len("data: "):])


@pytest.fixture
def logged(monkeypatch):
    """Capture logger.error calls without depending on ContextLogger internals."""
    calls = []

    class Recorder:
        def error(self, msg, *args, **kwargs):
            calls.append(msg)

        def __getattr__(self, name):  # debug/info/warning: ignore
            return lambda *args, **kwargs: None

    monkeypatch.setattr(sse, "logger", Recorder())
    return calls


@pytest.mark.parametrize("key", ENVELOPE_KEYS)
def test_payload_cannot_overwrite_any_envelope_key(key, logged):
    assert build({key: "hijacked"})[key] != "hijacked"


def test_envelope_values_survive_a_hostile_payload(logged):
    event = build({
        "status": "error",
        "file_index": 99,
        "filename": "evil.jpg",
        "progress": None,
        "timestamp": "1970-01-01",
    })
    assert event["status"] == "success"
    assert event["file_index"] == 3
    assert event["filename"] == "r.jpg"
    assert event["progress"] == {"current": 1, "total": 2, "percentage": 50.0}
    assert event["timestamp"] != "1970-01-01"


def test_collision_is_logged_once_with_the_offending_keys(logged):
    build({"status": "x", "filename": "y", "receipt_id": 1})
    assert len(logged) == 1
    assert "['filename', 'status']" in logged[0]


def test_non_colliding_payload_is_flattened_and_not_logged(logged):
    event = build({"receipt_id": 7, "receipt_status": "pending",
                   "extracted_data": {"vendor": "Acme"}})
    assert event["receipt_id"] == 7
    assert event["receipt_status"] == "pending"
    assert event["extracted_data"] == {"vendor": "Acme"}
    assert logged == []


def test_envelope_keys_come_first_in_the_output(logged):
    event = build({"receipt_id": 7})
    assert list(event)[:5] == list(ENVELOPE_KEYS)


def test_result_data_is_not_mutated(logged):
    data = {"status": "x", "receipt_id": 1}
    build(data)
    assert data == {"status": "x", "receipt_id": 1}


def test_extra_still_overrides_the_envelope(logged):
    """**extra is an explicit caller choice, unlike worker payloads.
    Pinned so any change to this is deliberate."""
    assert build({}, status="custom")["status"] == "custom"