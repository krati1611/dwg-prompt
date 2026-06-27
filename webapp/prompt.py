"""Build a marketing-render prompt from an Extraction.

Deterministic spec → facts → prompt. The image-generation step is intentionally
absent for now; this module's output (the prompt string) is the deliverable.
"""
from __future__ import annotations

DEFAULT_STYLE = ("contemporary tropical Bali boutique-hotel, natural materials, "
                 "warm light, professional architectural photography")


def describe(ex) -> str:
    """Extraction → plain-English facts block."""
    bits = []
    if ex.project:
        bits.append(ex.project)
    if ex.total_area:
        bits.append(f"total floor area {ex.total_area} m²")
    if ex.rooms:
        rooms = []
        for r in ex.rooms:
            sqm = f" {r['sqm']} m²" if r.get("sqm") else ""
            rooms.append(f"{r['name']}{sqm}")
        bits.append("rooms: " + ", ".join(rooms))
    return "; ".join(bits) if bits else "an architectural floor plan"


def build_prompt(ex, target: str = "exterior", style: str = DEFAULT_STYLE) -> str:
    facts = describe(ex)
    if target.startswith("interior"):
        room = target.split(":", 1)[1].strip() if ":" in target else "interior"
        view = f"interior view of the {room}"
    else:
        view = "exterior hero view of the building"
    return (f"A photorealistic {view}. Layout and proportions follow the "
            f"floor-plan reference exactly. {facts}. Style: {style}.")
