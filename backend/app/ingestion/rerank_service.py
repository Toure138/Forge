"""Optional CPU reranker in a dedicated local process using the shared model transport."""

import argparse
import json
import logging
import os
import sys
import threading
import time
from collections.abc import Callable, Sequence
from multiprocessing import AuthenticationError
from multiprocessing.connection import Connection, Listener
from pathlib import Path
from typing import Any, Final

import anyio
from pydantic import ValidationError

from app.core.config import RERANK_MODEL_FOLDER, Settings, get_settings
from app.core.security_log import install_secret_redaction
from app.ingestion.embedding_service import (
    MAX_FRAME_BYTES,
    MAX_QUERY_CHARS,
    LocalModelService,
    _connect,
    _encode,
    _remaining,
    _set_io_timeout,
    answer_challenge,
    deliver_challenge,
    listen,
)
from app.services.rerank import CANDIDATE_LIMIT, RerankFailure, RerankUnavailable, scores_of

HOST: Final = "127.0.0.1"
MODEL_REVISION: Final = "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"
MODEL_ID: Final = f"BAAI/{RERANK_MODEL_FOLDER}@{MODEL_REVISION}"
WEIGHT_BYTES: Final = 2_271_071_852
FILES: Final = (
    "config.json",
    "model.safetensors",
    "sentencepiece.bpe.model",
    "special_tokens_map.json",
    "tokenizer.json",
    "tokenizer_config.json",
)
MICRO_BATCH: Final = 4
MAX_TOKENS: Final = 512
TORCH_THREADS: Final = 4
BatchScorer = Callable[[str, Sequence[str]], list[float]]
logger = logging.getLogger("forge.rerank")


class RerankService(LocalModelService):
    def __init__(
        self, scorer: BatchScorer, key: bytes, listener: Listener, *, timeout: float
    ) -> None:
        super().__init__(key, listener, name="rerank", service_logger=logger)
        self._scorer = scorer
        self._timeout = timeout
        self._model_lock = threading.Lock()

    def _exchange(self, connection: Connection) -> None:
        try:
            request = json.loads(connection.recv_bytes(MAX_FRAME_BYTES))
            response = self._execute(request)
        except (ValueError, RecursionError):
            response = {"ok": False, "error": "invalid_response"}
        except RerankUnavailable as error:
            response = {"ok": False, "error": error.reason}
        self._answer(connection, response)

    def _execute(self, request: object) -> dict[str, Any]:
        if request == {"op": "info"}:
            return {"ok": True, "model_id": MODEL_ID}
        if not isinstance(request, dict) or request.get("op") != "rank":
            raise RerankUnavailable("invalid_response")
        question, texts, budget = (request.get(key) for key in ("question", "texts", "budget"))
        if (
            not isinstance(question, str)
            or not 1 <= len(question) <= MAX_QUERY_CHARS
            or not isinstance(texts, list)
            or not 1 <= len(texts) <= CANDIDATE_LIMIT
            or not all(isinstance(text, str) and text for text in texts)
            or not isinstance(budget, float | int)
            or isinstance(budget, bool)
            or not 0 < budget <= self._timeout
        ):
            raise RerankUnavailable("invalid_response")
        deadline = time.monotonic() + budget
        if not self._model_lock.acquire(blocking=False):
            raise RerankUnavailable("busy")
        try:
            scores = self._score(question, texts, deadline)
        finally:
            self._model_lock.release()
        return {"ok": True, "model_id": MODEL_ID, "scores": scores}

    def _score(self, question: str, texts: list[str], deadline: float) -> list[float]:
        scores: list[float] = []
        for offset in range(0, len(texts), MICRO_BATCH):
            if time.monotonic() >= deadline:
                raise RerankUnavailable("timeout")
            batch = texts[offset : offset + MICRO_BATCH]
            try:
                result = scores_of(self._scorer(question, batch), len(batch))
            except RerankUnavailable:
                raise
            except Exception as error:
                logger.warning("rerank_model_error error_class=%s", type(error).__name__)
                raise RerankUnavailable("unavailable") from None
            if result is None:
                raise RerankUnavailable("invalid_response")
            scores.extend(result)
        if time.monotonic() >= deadline:
            raise RerankUnavailable("timeout")
        return scores


class RerankClient:
    def __init__(self, settings: Settings) -> None:
        self._address = (HOST, settings.rerank_service_port)
        key = settings.rerank_service_key
        self._key = key.get_secret_value().encode("utf-8") if key is not None else None
        self._timeout = settings.rerank_timeout_seconds
        self._slot = threading.Lock()

    async def available(self) -> bool:
        try:
            await self._request({"op": "info"})
        except RerankUnavailable:
            return False
        return True

    async def score(self, question: str, texts: Sequence[str]) -> list[float]:
        response = await self._request({"op": "rank", "question": question, "texts": list(texts)})
        scores = scores_of(response.get("scores"), len(texts))
        if scores is None:
            raise RerankUnavailable("invalid_response")
        return scores

    async def _request(self, request: dict[str, Any]) -> dict[str, Any]:
        deadline = time.monotonic() + self._timeout
        try:
            with anyio.fail_after(self._timeout):
                return await anyio.to_thread.run_sync(
                    self._call, request, deadline, abandon_on_cancel=True
                )
        except TimeoutError:
            raise RerankUnavailable("timeout") from None

    def _call(self, request: dict[str, Any], deadline: float) -> dict[str, Any]:
        if self._key is None:
            raise RerankUnavailable("unavailable")
        if not self._slot.acquire(blocking=False):
            raise RerankUnavailable("busy")
        try:
            with _connect(self._address, deadline) as connection:
                _set_io_timeout(connection, _remaining(deadline))
                answer_challenge(connection, self._key)
                _set_io_timeout(connection, _remaining(deadline))
                deliver_challenge(connection, self._key)
                if request["op"] == "rank":
                    request["budget"] = _remaining(deadline)
                frame = _encode(request)
                if len(frame) > MAX_FRAME_BYTES:
                    raise RerankUnavailable("invalid_response")
                _set_io_timeout(connection, _remaining(deadline))
                connection.send_bytes(frame)
                _set_io_timeout(connection, _remaining(deadline))
                answer = connection.recv_bytes(MAX_FRAME_BYTES)
        except TimeoutError:
            raise RerankUnavailable("timeout") from None
        except (AuthenticationError, EOFError, OSError):
            reason: RerankFailure = "timeout" if time.monotonic() >= deadline else "unavailable"
            raise RerankUnavailable(reason) from None
        finally:
            self._slot.release()
        try:
            response = json.loads(answer)
        except (ValueError, RecursionError):
            raise RerankUnavailable("invalid_response") from None
        if not isinstance(response, dict):
            raise RerankUnavailable("invalid_response")
        if response.get("ok") is not True:
            code = response.get("error")
            if code in ("unavailable", "busy", "timeout", "invalid_response"):
                raise RerankUnavailable(code)
            raise RerankUnavailable("invalid_response")
        if response.get("model_id") != MODEL_ID:
            raise RerankUnavailable("invalid_response")
        return response


def model_dir(settings: Settings) -> Path:
    return settings.local_models_dir / RERANK_MODEL_FOLDER / MODEL_REVISION


def model_present(path: Path) -> bool:
    try:
        return (
            all((path / name).is_file() and (path / name).stat().st_size > 0 for name in FILES)
            and (path / "model.safetensors").stat().st_size == WEIGHT_BYTES
        )
    except OSError:
        return False


def load_scorer(path: Path) -> BatchScorer:
    # Imports and weights stay in this process. No model or remote code may be fetched.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    torch.set_num_threads(TORCH_THREADS)
    tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True, trust_remote_code=False)
    model = AutoModelForSequenceClassification.from_pretrained(
        path, local_files_only=True, use_safetensors=True, trust_remote_code=False
    ).eval()
    pair_overhead = tokenizer.num_special_tokens_to_add(pair=True)

    def score(question: str, texts: Sequence[str]) -> list[float]:
        question_tokens = tokenizer.encode(question, add_special_tokens=False, verbose=False)
        if len(question_tokens) + pair_overhead >= MAX_TOKENS:
            raise RerankUnavailable("invalid_response")
        inputs = tokenizer(
            [question] * len(texts),
            list(texts),
            padding=True,
            truncation="only_second",
            max_length=MAX_TOKENS,
            return_tensors="pt",
        )
        with torch.inference_mode():
            scores: list[float] = model(**inputs).logits.flatten().tolist()
        return scores

    return score


def main(settings: Settings | None = None, *, check_only: bool = False) -> int:
    try:
        settings = get_settings() if settings is None else settings
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]).upper() for item in error.errors() if item["loc"]})
        print(f"Configuration invalide ({', '.join(fields)}).", file=sys.stderr)
        return 1
    path = model_dir(settings)
    if not model_present(path):
        print(f"Modèle de reclassement absent ou incomplet ({path}).", file=sys.stderr)
        return 1
    if check_only:
        print(f"Reclasseur disponible sur disque ({MODEL_ID}).")
        return 0
    key = settings.rerank_service_key
    if not settings.rerank_enabled or key is None:
        print(
            "Renseignez RERANK_ENABLED et RERANK_SERVICE_KEY avant le démarrage.", file=sys.stderr
        )
        return 1
    try:
        listener = listen(HOST, settings.rerank_service_port)
    except OSError:
        print(
            f"Port de reclassement indisponible ({settings.rerank_service_port}).", file=sys.stderr
        )
        return 1
    try:
        scorer = load_scorer(path)
        scorer("Question de test.", ["Passage fictif d'échauffement."])
    except Exception as error:
        listener.close()
        print(f"Chargement du reclasseur impossible ({type(error).__name__}).", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    install_secret_redaction(settings)
    with RerankService(
        scorer,
        key.get_secret_value().encode("utf-8"),
        listener,
        timeout=settings.rerank_timeout_seconds,
    ) as service:
        logger.info("rerank_ready port=%s", service.address[1])
        try:
            while service.running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Service local de reclassement.")
    parser.add_argument(
        "--check", action="store_true", help="Vérifier les fichiers sans charger le modèle."
    )
    raise SystemExit(main(check_only=parser.parse_args().check))
