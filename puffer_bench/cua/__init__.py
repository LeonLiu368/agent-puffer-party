"""Local computer-use (CUA) track: agents play through a real browser page.

Player specs:
  cua:<model>[@provider1,provider2]   vision model via OpenRouter (or --base-url)
  cua-bot:<plankton|deep>             a text bot typing through the browser
"""
from __future__ import annotations

from ..categories import Category


def make_cua_agent(spec: str, bank: dict[str, Category], *, base_url: str | None = None,
                   max_steps: int = 6):
    from ..agents.bots import make_bot
    from .agent import BrowserSeatAgent
    from .policies import BotPolicy, VisionPolicy

    kind, _, rest = spec.partition(":")
    if kind == "cua-bot":
        return BrowserSeatAgent(BotPolicy(make_bot(rest, bank)), max_steps=max_steps)
    if kind == "cua":
        model, _, prov = rest.partition("@")
        pol = VisionPolicy(model=model, provider_order=prov.split(",") if prov else None, base_url=base_url)
        return BrowserSeatAgent(pol, max_steps=max_steps)
    raise ValueError(f"unknown cua spec {spec!r}")
