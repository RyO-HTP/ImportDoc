from __future__ import annotations

import json
from random import Random
from types import SimpleNamespace

import httpx
import pymupdf
import pytest
from openai import APIStatusError

from app.config import LLMSettings
from app.services.llm import DEFAULT_OUTPUT_TOKENS, LLMClient, LLMError, LLMInvalidJSON, LLMTimeout, LLMTruncated, LLMUnavailable


def _client(monkeypatch, choices):
    settings = LLMSettings(api_key="k", base_url="http://x/v1", text_model="sonya", vision_model="vision_sonya")

    async def fake_create(**kwargs):
        return SimpleNamespace(choices=choices)

    client = LLMClient(settings)
    client.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    return client


async def test_gateway_http_error_stops_repeating_requests_during_cooldown(monkeypatch):
    from app.services import llm

    now = [100.0]
    monkeypatch.setattr(llm, "monotonic", lambda: now[0])
    client = _client(monkeypatch, [])
    requests = []

    async def unavailable(**kwargs):
        requests.append(kwargs)
        response = httpx.Response(502, request=httpx.Request("POST", "http://x/v1/chat/completions"))
        raise APIStatusError("bad gateway", body=None, response=response)

    client.client.chat.completions.create = unavailable
    for _ in range(2):
        with pytest.raises(LLMUnavailable, match="HTTP 502"):
            await client.complete_json("prompt", "classification")
    assert len(requests) == 1
    assert requests[0]["max_tokens"] == llm.CLASSIFICATION_OUTPUT_TOKENS
    now[0] += llm.GATEWAY_COOLDOWN_SECONDS + 1
    with pytest.raises(LLMUnavailable, match="HTTP 502"):
        await client.complete_json("prompt", "classification")
    assert len(requests) == 2


async def test_classifier_timeout_leaves_other_requests_available(monkeypatch):
    import asyncio

    client = _client(monkeypatch, [])
    client.settings.classification_timeout_seconds = .015

    async def hanging(**kwargs):
        await asyncio.sleep(5)

    client.client.chat.completions.create = hanging
    with pytest.raises(LLMTimeout):
        await asyncio.wait_for(client.complete_json("prompt", "classification"), timeout=1)

    async def reply(**kwargs):
        choice = SimpleNamespace(message=SimpleNamespace(content='{"ok":true}'), finish_reason="stop")
        return SimpleNamespace(choices=[choice])

    client.client.chat.completions.create = reply
    assert await client.complete_json("next document", "classification") == {"ok": True}


async def test_requests_across_documents_share_the_worker_limit(monkeypatch):
    import asyncio

    monkeypatch.setenv("MAX_PARALLEL_DOCUMENTS", "2")
    client = _client(monkeypatch, [])
    release = asyncio.Event()
    both_started = asyncio.Event()
    active = peak = 0

    async def reply(**kwargs):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        if active == 2:
            both_started.set()
        try:
            await release.wait()
            choice = SimpleNamespace(message=SimpleNamespace(content='{}'), finish_reason="stop")
            return SimpleNamespace(choices=[choice])
        finally:
            active -= 1

    client.client.chat.completions.create = reply
    tasks = [asyncio.create_task(client.complete_json("p", "classification")) for _ in range(5)]
    try:
        await asyncio.wait_for(both_started.wait(), timeout=2)
        assert peak == 2
    finally:
        release.set()
        await asyncio.gather(*tasks)
    assert peak == 2


async def test_clear_title_on_single_pdf_can_be_classified_locally(tmp_path):
    from app.services.extract import ExtractionService

    path = tmp_path / "source.pdf"
    contents = "BILL OF LADING\nShipper information and description of the goods"
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((70, 90), contents)
        pdf.save(path)

    result = await ExtractionService(None).classify_document("source.pdf", path, [contents])
    assert result.doc_type == "TRANSPORT_DOCUMENT"
    assert result.sections[0]["page_metadata"][0]["title"] == "BILL OF LADING"


async def test_truncated_reasoning_raises_clear_error(monkeypatch):
    choice = SimpleNamespace(
        message=SimpleNamespace(content="", reasoning_content="suy nghĩ rất dài"),
        finish_reason="length",
    )
    client = _client(monkeypatch, [choice])
    with pytest.raises(LLMTruncated, match="suy luận"):
        await client.complete_json("prompt", "extraction", None)


async def test_json_in_fenced_block_is_parsed(monkeypatch):
    choice = SimpleNamespace(message=SimpleNamespace(content='```json\n{"ok": true}\n```'), finish_reason="stop")
    client = _client(monkeypatch, [choice])
    assert await client.complete_json("prompt", "x", None) == {"ok": True}


async def test_non_json_content_raises(monkeypatch):
    choice = SimpleNamespace(message=SimpleNamespace(content="Tôi không thể trả lời."), finish_reason="stop")
    client = _client(monkeypatch, [choice])
    with pytest.raises(LLMError):
        await client.complete_json("prompt", "x", None)


async def test_malformed_json_is_retried_before_schema_validation(monkeypatch):
    client = _client(monkeypatch, [])
    requests = []
    replies = iter(['{"value":"4/4""}', '{"value":"4/4\\\""}'])

    async def create(**kwargs):
        requests.append(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=next(replies)), finish_reason="stop")])

    client.client.chat.completions.create = create
    assert await client.complete_json_validated("prompt", "extraction", None, lambda data: data["value"]) == '4/4"'
    assert len(requests) == 2
    assert "đóng đủ ngoặc" in requests[1]["messages"][-1]["content"]


async def test_arrival_notice_accepts_wrapped_row_metadata_on_first_reply(monkeypatch, tmp_path):
    from app.services.extract import ExtractionService

    contents = (
        "ARRIVAL NOTICE\nBill of lading: AN12345678\nVessel: TEST VESSEL\n"
        "Place of delivery: HO CHI MINH CITY\nCargo container: HMMU6849510\n"
        "Container packages: 24 CARTONS\nPlease present this notice when collecting the goods."
    )
    path = tmp_path / "arrival.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), contents)
        pdf.save(path)

    detail_box = [0.1, 0.3, 0.9, 0.4]
    payload = {
        "waybill_no": "AN12345678",
        "line_items": [
            {
                "row_kind": {"value": "DETAIL", "source_quote": None, "bbox": None},
                "row_bbox": {"value": detail_box},
                "container_no": "HMMU6849510",
                "package_count": "24",
            },
            {"row_kind": {"value": "TOTAL"}, "package_count": "999"},
        ],
    }
    client = _client(monkeypatch, [])
    requests = []

    async def create(**kwargs):
        requests.append(kwargs)
        choice = SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)), finish_reason="stop")
        return SimpleNamespace(choices=[choice])

    client.client.chat.completions.create = create
    fields = await ExtractionService(client).extract("ARRIVAL_NOTICE", path.name, path, [contents], None)
    assert len(requests) == 1
    assert [r.raw_value for r in fields if r.field_key == "transport.waybill_no"] == ["AN12345678"]
    line_fields = [r for r in fields if r.field_key == "line.container_no"]
    assert [(r.raw_value, r.row_bbox) for r in line_fields] == [("HMMU6849510", detail_box)]
    assert all(r.raw_value != "999" for r in fields)


async def test_json_array_is_rejected_for_object_contract(monkeypatch):
    choice = SimpleNamespace(message=SimpleNamespace(content='[{"value":"1"}]'), finish_reason="stop")
    client = _client(monkeypatch, [choice])
    with pytest.raises(LLMInvalidJSON):
        await client.complete_json("prompt", "extraction")


async def test_incomplete_json_at_token_limit_is_reported_as_truncated(monkeypatch):
    choice = SimpleNamespace(message=SimpleNamespace(content='{"line_items":[{"spec":"4/4"}'), finish_reason="length")
    client = _client(monkeypatch, [choice])
    with pytest.raises(LLMTruncated, match="giới hạn đầu ra"):
        await client.complete_json("prompt", "extraction")


async def test_large_deepseek_scan_uses_compressed_jpeg_and_streams_json(monkeypatch):
    client = _client(monkeypatch, [])
    client.settings.vision_model = "bioturing/deepseek-v4.1-flash"
    samples = Random(2).randbytes(500 * 500 * 3)
    png = pymupdf.Pixmap(pymupdf.csRGB, 500, 500, samples, False).tobytes("png")
    requests = []

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def __aiter__(self):
            for content, finish_reason in [('{"ok":', None), ('true}', "stop")]:
                choice = SimpleNamespace(delta=SimpleNamespace(content=content), finish_reason=finish_reason)
                yield SimpleNamespace(choices=[choice])

    async def create(**kwargs):
        requests.append(kwargs)
        return Stream()

    client.client.chat.completions.create = create
    assert await client.complete_json("prompt", "extraction", image_png=png) == {"ok": True}
    request, = requests
    assert request["stream"] is True
    url = request["messages"][1]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    assert len(url) < len(png)


async def test_default_output_budget_is_generous():
    assert DEFAULT_OUTPUT_TOKENS >= 16000


async def test_truncation_is_not_retried(monkeypatch):
    """Regression: a reasoning model that burns the whole budget must fail once, not 3x."""
    calls = {"n": 0}

    class TruncatingClient:
        def __init__(self):
            self.settings = SimpleNamespace(max_tokens=32000)

        async def complete_json(self, prompt, schema_name, schema=None, image_png=None, max_tokens=None, model_override=None):
            calls["n"] += 1
            raise LLMTruncated("hết budget")

    from app.services.llm import LLMClient as RealClient

    client = RealClient.__new__(RealClient)
    client.settings = SimpleNamespace(max_tokens=32000)
    client.capability = "json_prompt"
    client.client = None
    client.complete_json = TruncatingClient().complete_json  # type: ignore[method-assign]
    with pytest.raises(LLMTruncated):
        await RealClient.complete_json_validated(client, "p", "extraction", None, lambda d: d)
    assert calls["n"] == 1


def test_budget_covers_reasoning_plus_answer():
    from app.services.llm import MIN_OUTPUT_TOKENS, budget_for

    small = budget_for(3, False)
    large = budget_for(14, True)
    assert small >= MIN_OUTPUT_TOKENS
    assert large > small
    assert large >= 10000
