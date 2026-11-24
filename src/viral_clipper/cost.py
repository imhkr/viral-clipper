"""Token usage → dollar estimate. Prices are USD per 1M tokens (TokenHarbor, Nov 2026)."""
from typing import Optional, Tuple

PRICES = {
    "qwen3.7-flash": (0.03, 0.13),
    "deepseek-v4.1-flash-1017": (0.15, 0.60),
    "deepseek-v4.1-flash-1017-fast": (0.60, 2.40),
    "minimax-m3.1-flash": (0.15, 0.60),
    "gemini-3.8-flash": (0.75, 3.75),
    "gpt-6-luna": (0.10, 0.50),
    "glm-5.3-flash": (0.15, 0.50),
}


class Ledger:
    def __init__(self) -> None:
        self.calls = []

    def add(self, stage: str, model: str, usage) -> None:
        self.calls.append(
            {
                "stage": stage,
                "model": model,
                "prompt_tokens": getattr(usage, "prompt_tokens", 0) or 0,
                "completion_tokens": getattr(usage, "completion_tokens", 0) or 0,
            }
        )

    def estimate(self, model: str) -> Optional[float]:
        price = PRICES.get(model)
        if not price:
            return None
        tin, tout = price
        total = 0.0
        for call in self.calls:
            if call["model"] != model:
                continue
            total += call["prompt_tokens"] * tin / 1e6
            total += call["completion_tokens"] * tout / 1e6
        return total

    def summary(self) -> Tuple[dict, list]:
        tokens = {"prompt": 0, "completion": 0}
        for call in self.calls:
            tokens["prompt"] += call["prompt_tokens"]
            tokens["completion"] += call["completion_tokens"]
        models = sorted({call["model"] for call in self.calls})
        costs = [self.estimate(m) for m in models]
        cost_usd = None if any(c is None for c in costs) else round(sum(costs), 6)
        return tokens, [{"model": m, "calls": sum(1 for c in self.calls if c["model"] == m),
                         "usd": self.estimate(m)} for m in models] + [
            {"total_usd": cost_usd, "tokens": tokens}
        ]
