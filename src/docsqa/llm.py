"""Minimal Ollama HTTP client (stdlib urllib only — no `ollama` package).

Endpoints used (all verified against the real server, Ollama 0.40.14):
  GET  /api/version    -> {"version": "0.40.14"}
  GET  /api/tags       -> {"models": [{name, digest, details: {context_length,
                                           embedding_length, ...}}, ...]}
  POST /api/show       -> raw model info incl. the generated Modelfile
  POST /api/embed      -> {"embeddings": [[...], ...], "prompt_eval_count": N, ...}
                          `truncate: false` is always sent: an overlong input then fails
                          loudly with HTTP 400 "the input length exceeds the context
                          length" instead of being silently truncated (decision 22).
                          NOTE: with a list input, `prompt_eval_count` is the TOTAL over
                          all inputs, so per-input counts require one-at-a-time calls.
  POST /api/embeddings -> legacy single-input endpoint, returns no token counts; not used.

All failures raise OllamaError with a one-line message; callers turn that into a clean
stderr message + exit 1 (no tracebacks).
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass


class OllamaError(Exception):
    """A clean, one-line Ollama failure (server down, model missing, bad input...)."""


@dataclass
class EmbedResult:
    embeddings: list[list[float]]
    prompt_eval_count: int | None  # total over all inputs in the request, if the server sent it


@dataclass
class ModelInfo:
    name: str
    digest: str
    context_length: int | None
    embedding_length: int | None
    capabilities: list[str]


class OllamaClient:
    """Small client with bounded retries + backoff for transient errors only.

    Retries: connection errors, timeouts, HTTP 5xx (max_retries attempts, backoff
    base * attempt seconds). HTTP 4xx and malformed responses are NOT retried.
    """

    def __init__(
        self,
        base_url: str = "http://localhost:11434",
        timeout: float = 120.0,
        max_retries: int = 3,
        backoff: float = 0.5,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff

    # -- transport ---------------------------------------------------------

    def _request(self, method: str, path: str, payload: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            req = urllib.request.Request(
                url,
                data=data,
                method=method,
                headers={"Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    body = resp.read()
                return json.loads(body.decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                if exc.code >= 500 and attempt < self.max_retries:
                    last_err = OllamaError(f"server error {exc.code}: {detail}")
                    time.sleep(self.backoff * attempt)
                    continue
                # 4xx (or final 5xx): not transient — fail loudly with the server's message
                try:
                    msg = json.loads(detail).get("error", detail)
                except json.JSONDecodeError:
                    msg = detail
                raise OllamaError(f"Ollama {method} {path} -> HTTP {exc.code}: {msg}") from exc
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(self.backoff * attempt)
                    continue
                raise OllamaError(
                    f"cannot connect to Ollama at {self.base_url} ({exc}) — "
                    "is the server running? try `ollama serve`"
                ) from exc
        raise OllamaError(
            f"Ollama {method} {path} failed after {self.max_retries} attempts: {last_err}"
        )

    def _get(self, path: str) -> dict:
        return self._request("GET", path)

    def _post(self, path: str, payload: dict) -> dict:
        return self._request("POST", path, payload)

    # -- endpoints ---------------------------------------------------------

    def version(self) -> str:
        """Ollama server version, GET /api/version."""
        return str(self._get("/api/version").get("version", "unknown"))

    def list_models(self) -> dict[str, ModelInfo]:
        """name -> ModelInfo, from GET /api/tags (this is where 0.40.14 exposes `digest`)."""
        data = self._get("/api/tags")
        out: dict[str, ModelInfo] = {}
        for m in data.get("models", []):
            details = m.get("details", {}) or {}
            out[m["name"]] = ModelInfo(
                name=m["name"],
                digest=m.get("digest", ""),
                context_length=details.get("context_length"),
                embedding_length=details.get("embedding_length"),
                capabilities=list(m.get("capabilities", [])),
            )
        return out

    def model_info(self, model: str) -> ModelInfo:
        """Model digest + context/embedding sizes. Prefers /api/show's digest if present,
        falls back to /api/tags (on 0.40.14 the digest lives in /api/tags)."""
        models = self.list_models()
        info = models.get(model)
        if info is None:
            # try with/without :latest to give a helpful message
            alt = model if ":" in model else f"{model}:latest"
            if alt in models:
                info = models[alt]
            else:
                raise OllamaError(
                    f"model {model!r} not found in Ollama — pull it first: `ollama pull {model}`"
                )
        try:
            show = self._post("/api/show", {"model": info.name})
            digest = show.get("digest") or info.digest
            info.digest = digest
        except OllamaError:
            pass  # digest from /api/tags is enough
        return info

    def embed(self, model: str, inputs: list[str], truncate: bool = False) -> EmbedResult:
        """POST /api/embed. truncate=False (default here) so overlong inputs fail loudly
        (HTTP 400) instead of being silently truncated (decision 22)."""
        if not inputs:
            return EmbedResult(embeddings=[], prompt_eval_count=0)
        data = self._post(
            "/api/embed", {"model": model, "input": list(inputs), "truncate": truncate}
        )
        embs = data.get("embeddings")
        if not isinstance(embs, list) or len(embs) != len(inputs):
            raise OllamaError(
                f"Ollama /api/embed returned {len(embs) if isinstance(embs, list) else 'no'} "
                f"embeddings for {len(inputs)} inputs"
            )
        return EmbedResult(
            embeddings=[list(map(float, e)) for e in embs],
            prompt_eval_count=data.get("prompt_eval_count"),
        )

    def embed_one(self, model: str, text: str) -> tuple[list[float], int | None]:
        """One-at-a-time embedding; prompt_eval_count then belongs to this single input."""
        res = self.embed(model, [text])
        return res.embeddings[0], res.prompt_eval_count
