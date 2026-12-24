import asyncio
import os
import sys
import threading
from collections.abc import Sequence
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import anyio
import pytest
from pydantic import SecretStr, ValidationError

from app.ingestion.embedding_service import listen
from app.ingestion.rerank_service import RerankClient, RerankService, load_scorer, model_present
from app.services.rerank import RerankUnavailable
from tests.conftest import settings_for_tests

KEY = b"test-rerank-key-abcdefghijklmnopqrstuvwxyz"
# Where the delay is not the subject: a loaded computer once took more than one second.
PATIENT = 10.0


def client(service: RerankService, *, key: bytes = KEY, timeout: float = 1) -> RerankClient:
    return RerankClient(
        settings_for_tests(
            rerank_service_port=service.address[1],
            rerank_service_key=SecretStr(key.decode()),
            rerank_timeout_seconds=timeout,
        )
    )


async def test_loopback_service_authenticates_and_preserves_score_order() -> None:
    calls = []

    def scorer(question: str, texts: Sequence[str]) -> list[float]:
        calls.append((question, list(texts)))
        return [float(text) for text in texts]

    with RerankService(scorer, KEY, listen("127.0.0.1", 0), timeout=PATIENT) as service:
        assert await client(service, timeout=PATIENT).available()
        assert not await client(service, key=KEY[::-1], timeout=PATIENT).available()
        texts = [str(n) for n in range(7)]
        assert await client(service, timeout=PATIENT).score("question", texts) == [
            float(t) for t in texts
        ]
        assert calls == [("question", texts[:4]), ("question", texts[4:])]


async def test_service_rejects_another_model_revision() -> None:
    class OtherRevision(RerankService):
        def _execute(self, request: object) -> dict[str, Any]:
            return {"ok": True, "model_id": "other-revision", "scores": [1.0]}

    with (
        OtherRevision(lambda q, ts: [], KEY, listen("127.0.0.1", 0), timeout=PATIENT) as service,
        pytest.raises(RerankUnavailable, match="invalid_response"),
    ):
        await client(service, timeout=PATIENT).score("question", ["passage"])


async def test_timeout_stops_at_the_running_micro_batch_and_the_service_recovers() -> None:
    started = threading.Event()
    release = threading.Event()
    calls = []

    def scorer(question: str, texts: Sequence[str]) -> list[float]:
        calls.append(question)
        if question == "slow":
            started.set()
            assert release.wait(5)
        return [1.0] * len(texts)

    with RerankService(scorer, KEY, listen("127.0.0.1", 0), timeout=1) as service:
        try:
            trial = asyncio.create_task(client(service, timeout=0.4).score("slow", ["card"] * 8))
            assert await anyio.to_thread.run_sync(started.wait, 1)
            with pytest.raises(RerankUnavailable, match="busy"):
                await client(service).score("concurrent", ["card"])
            with pytest.raises(RerankUnavailable, match="timeout"):
                await trial
            # The service counts its own deadline from the reception, a few milliseconds later
            # than the client, on a clock that ticks every 16 ms on Windows.
            await anyio.sleep(0.1)
        finally:
            release.set()
        with anyio.fail_after(2):
            while True:
                try:
                    result = await client(service).score("next", ["card"])
                except RerankUnavailable as error:
                    assert error.reason == "busy"
                    await anyio.sleep(0.01)
                else:
                    break
        assert result == [1.0]
        assert calls == ["slow", "next"]


def test_optional_settings_and_missing_weights(tmp_path) -> None:
    assert not settings_for_tests().rerank_enabled
    assert settings_for_tests(rerank_service_key="").rerank_service_key is None
    with pytest.raises(ValidationError):
        settings_for_tests(rerank_service_key="short")
    with pytest.raises(ValidationError):
        settings_for_tests(rerank_timeout_seconds=float("inf"))
    assert not model_present(tmp_path)


def test_offline_loader_preserves_the_question_and_truncates_only_passages(
    monkeypatch, tmp_path
) -> None:
    tokenizer = Mock(return_value={"input_ids": "tokens"})
    tokenizer.encode.return_value = [0] * 10
    tokenizer.num_special_tokens_to_add.return_value = 4
    loader = Mock(return_value=tokenizer)
    model = Mock()
    logits = model.return_value.logits
    logits.flatten.return_value.tolist.return_value = [0.2, 0.9]
    weights = Mock()
    weights.return_value.eval.return_value = model
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            AutoTokenizer=SimpleNamespace(from_pretrained=loader),
            AutoModelForSequenceClassification=SimpleNamespace(from_pretrained=weights),
        ),
    )
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(set_num_threads=Mock(), inference_mode=nullcontext)
    )
    for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        monkeypatch.setenv(key, "0")

    scorer = load_scorer(tmp_path)
    long_passage = "texte " * 1_000
    assert scorer("question", [long_passage, "court"]) == [0.2, 0.9]
    assert os.environ["HF_HUB_OFFLINE"] == os.environ["TRANSFORMERS_OFFLINE"] == "1"
    loader.assert_called_once_with(tmp_path, local_files_only=True, trust_remote_code=False)
    weights.assert_called_once_with(
        tmp_path, local_files_only=True, use_safetensors=True, trust_remote_code=False
    )
    tokenizer.assert_called_once_with(
        ["question", "question"],
        [long_passage, "court"],
        padding=True,
        truncation="only_second",
        max_length=512,
        return_tensors="pt",
    )
    tokenizer.encode.return_value = [0] * 509
    with pytest.raises(RerankUnavailable, match="invalid_response"):
        scorer("question trop longue", ["court"])
