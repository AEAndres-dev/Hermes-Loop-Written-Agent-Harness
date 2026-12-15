"""Propose SOUL.md rewrites from failure hints only.

The mutator is a plain chat call with no tools. Its prompt contains the current
SOUL.md and the sanitized train failure hints for one role (deduplicated and
counted). It never sees scenario inputs, check patterns, expected values,
scenario ids, or anything from the holdout split.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from harness import soul as soul_rules
from harness.runner import LLMError, api_key_from, chat

BEGIN, END = "<<<SOUL_BEGIN>>>", "<<<SOUL_END>>>"
THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)

SYSTEM = (
    "You improve the operating instructions (SOUL.md) of a small AI worker in a software team. "
    "You will get the current SOUL.md and a list of failure messages from an automated exam. "
    "Make surgical edits that prevent those failures in general, without overfitting to one case. "
    "Keep every required section header exactly, keep the fenced json output-contract example, "
    "keep the file short, and never add placeholder text. "
    f"Reply with the complete new SOUL.md between {BEGIN} and {END} and nothing else."
)


def hint_digest(results: list[dict], limit: int = 25) -> list[tuple[str, int]]:
    """Count failure hints across failed scenarios. Only hint text survives; ids are dropped."""
    counts = Counter(h for r in results if not r["passed"] for h in r["hints"])
    return counts.most_common(limit)


def build_prompt(role: str, soul: str, digest: list[tuple[str, int]], max_chars: int) -> list[dict]:
    lines = "\n".join(f"- ({n}x) {h}" for h, n in digest) or "- (none)"
    user = (
        f"Worker role: @{role}\nMaximum length: {max_chars} characters.\n\n"
        f"Failure messages from the exam (count of scenarios):\n{lines}\n\n"
        f"Current SOUL.md:\n{BEGIN}\n{soul.strip()}\n{END}"
    )
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def extract(text: str) -> str | None:
    text = THINK_RE.sub("", text)
    start, end = text.rfind(BEGIN), text.rfind(END)
    if start == -1 or end == -1 or end < start:
        return None
    body = text[start + len(BEGIN) : end].strip()
    return body + "\n" if body else None


def validate(candidate: str | None, current: str, max_chars: int) -> list[str]:
    if candidate is None:
        return ["no SOUL markers in reply"]
    if candidate.strip() == current.strip():
        return ["identical to current"]
    return soul_rules.problems(candidate, max_chars)


@dataclass
class Mutator:
    base_url: str
    model: str
    temperature: float = 0.7
    max_tokens: int = 4096
    timeout: float = 300
    api_key: str | None = field(default=None, repr=False)
    client: Callable[..., str] = chat
    requests: list[list[dict]] = field(default_factory=list)

    @classmethod
    def from_config(cls, cfg: dict, client: Callable[..., str] = chat) -> Mutator:
        m = cfg["evolve"]["mutator"]
        return cls(
            base_url=m["base_url"],
            model=m["model"],
            temperature=m["temperature"],
            max_tokens=m.get("max_tokens", 4096),
            timeout=m.get("timeout_s", 300),
            api_key=api_key_from(m),
            client=client,
        )

    def propose(
        self, role: str, soul: str, digest: list[tuple[str, int]], n: int, max_chars: int
    ) -> list[dict]:
        """Return n attempts: {seed, soul|None, problems}. Seeds are 1..n for reproducibility."""
        messages = build_prompt(role, soul, digest, max_chars)
        out = []
        for seed in range(1, n + 1):
            self.requests.append(messages)
            try:
                reply = self.client(
                    self.base_url,
                    self.model,
                    messages,
                    temperature=self.temperature,
                    seed=seed,
                    max_tokens=self.max_tokens,
                    timeout=self.timeout,
                    api_key=self.api_key,
                )
            except LLMError as exc:
                out.append(
                    {"seed": seed, "soul": None, "problems": [f"mutator call failed: {exc}"]}
                )
                continue
            cand = extract(reply)
            problems = validate(cand, soul, max_chars)
            out.append(
                {
                    "seed": seed,
                    "soul": cand if not problems else None,  # type: ignore[dict-item]
                    "problems": problems,
                }
            )
        return out
