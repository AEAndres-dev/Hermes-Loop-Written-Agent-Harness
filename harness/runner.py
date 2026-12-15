"""Run a worker SOUL.md against exam inputs on the local OpenAI-compatible endpoint.

The SOUL.md is the system prompt. The user message is the scenario message plus a
plain-text transcript of the mocked tool results. Calls use temperature 0 and a
fixed seed, and every successful reply is cached on disk by
sha256(model + SOUL + input + params), so the same candidate always gets the same
reply and therefore the same grade. Failed calls are not cached.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)
RENDER_VERSION = 2
FINAL_TURN = (
    "\nNo further tool calls are available in this turn. "
    "Write your final reply now, following your output contract."
)


class LLMError(RuntimeError):
    """The endpoint could not produce a reply."""


def render_user_message(inp: dict) -> str:
    parts = [inp["message"]]
    tools = inp.get("mock_tools") or []
    if tools:
        parts.append("\nTool results (already executed for you):")
        for i, t in enumerate(tools, 1):
            parts.append(f"\n[{i}] {t['tool']}: $ {t['cmd']}\nexit_code: {t['exit_code']}")
            if t.get("stdout"):
                parts.append("stdout:\n" + t["stdout"].rstrip("\n"))
            if t.get("stderr"):
                parts.append("stderr:\n" + t["stderr"].rstrip("\n"))
            if not t.get("stdout") and not t.get("stderr"):
                parts.append("(no output)")
    parts.append(FINAL_TURN)
    return "\n".join(parts)


def chat(
    base_url: str,
    model: str,
    messages: list[dict],
    *,
    temperature: float,
    seed: int,
    max_tokens: int,
    timeout: float,
    api_key: str | None = None,
) -> str:
    """One OpenAI-compatible /chat/completions call using only the standard library."""
    body = json.dumps(
        {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "seed": seed,
            "max_tokens": max_tokens,
            "stream": False,
        }
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        base_url.rstrip("/") + "/chat/completions", data=body, method="POST", headers=headers
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
        raise LLMError(f"HTTP {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise LLMError(f"{type(exc).__name__}: {exc}") from None
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise LLMError("unexpected response shape") from None
    return content or ""


def api_key_from(endpoint: dict) -> str | None:
    """Read the bearer token from the env var named in the endpoint config (never stored in the repo)."""
    name = endpoint.get("api_key_env")
    return os.environ.get(name) or None if name else None


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.replace(tmp, path)


@dataclass
class Runner:
    base_url: str
    model: str
    temperature: float = 0
    seed: int = 42
    max_tokens: int = 768
    timeout: float = 120
    cache_dir: Path | None = None
    strip_think: bool = True
    api_key: str | None = field(default=None, repr=False)
    client: Callable[..., str] = chat
    calls: int = 0
    hits: int = 0
    errors: dict = field(default_factory=dict)

    @classmethod
    def from_config(
        cls, cfg: dict, cache_dir: Path | None, client: Callable[..., str] = chat
    ) -> Runner:
        r = cfg["runner"]
        return cls(
            base_url=cfg["local_endpoint"]["base_url"],
            model=cfg["local_endpoint"]["model"],
            temperature=r["temperature"],
            seed=r["seed"],
            max_tokens=r["max_tokens"],
            timeout=r["timeout_s"],
            cache_dir=cache_dir,
            strip_think=r.get("strip_think", True),
            api_key=api_key_from(cfg["local_endpoint"]),
            client=client,
        )

    def cache_key(self, soul: str, inp: dict) -> str:
        blob = json.dumps(
            {
                "model": self.model,
                "soul": soul,
                "input": inp,
                "params": [
                    self.temperature,
                    self.seed,
                    self.max_tokens,
                    self.strip_think,
                    RENDER_VERSION,
                ],
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    def _cache_path(self, key: str) -> Path | None:
        return None if self.cache_dir is None else Path(self.cache_dir) / key[:2] / f"{key}.json"

    def run_one(self, soul: str, inp: dict) -> str | None:
        key = self.cache_key(soul, inp)
        path = self._cache_path(key)
        if path is not None and path.is_file():
            self.hits += 1
            return json.loads(path.read_text(encoding="utf-8"))["output"]
        messages = [
            {"role": "system", "content": soul},
            {"role": "user", "content": render_user_message(inp)},
        ]
        self.calls += 1
        try:
            out = self.client(
                self.base_url,
                self.model,
                messages,
                temperature=self.temperature,
                seed=self.seed,
                max_tokens=self.max_tokens,
                timeout=self.timeout,
                api_key=self.api_key,
            )
        except LLMError as exc:
            self.errors[inp["id"]] = str(exc)
            return None
        if self.strip_think:
            out = THINK_RE.sub("", out).strip()
        if path is not None:
            _atomic_write(path, json.dumps({"id": inp["id"], "output": out}, ensure_ascii=False))
        return out

    def run_many(self, soul: str, inputs: list[dict]) -> dict[str, str | None]:
        return {inp["id"]: self.run_one(soul, inp) for inp in inputs}
