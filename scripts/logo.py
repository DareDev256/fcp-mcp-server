"""Draw the fcp-mcp-server logo: the red clapperboard (0.40.0).

    uv run --with playwright scripts/logo.py        # from the repo root

Writes ``docs/assets/logo.svg`` and ``docs/assets/logo-400.png`` (transparent
outside the tile), and the no-glyph mark ``logo-small.svg`` / ``logo-small-400.png``
for anything drawn at ``SMALL`` px or less (the social card's mark). The design
is James's red clapperboard (2026-12-09), drawn here to the same geometry as
his generator: a rounded near-black tile with a hairline; a white clapper arm
with red diagonal stripes, tilted 13 degrees; under it a timeline in a white
outline, three lane slots, two red clips, a white playhead with its head, and
a ``>_`` prompt in the bottom lane. Its colours are ``palette.MARK``, the
logo's own (tests/test_palette.py keeps them to the logo and the card). The
prompt is strokes, not text, so the SVG looks the same wherever it is
rendered.

Until 0.39 this drew the 0.14 layout in the cyan accent (three lanes, three
clips, two ``</>`` glyphs). The committed logo is frozen (tests/
test_front_door.py pins it); regenerating it is a deliberate act that moves
the pin. ``svg(glyphs=False)`` drops the ``>_`` prompt for anything drawn at
96 px or smaller, where it turns to noise.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from fcpxml import palette  # noqa: E402

ASSETS = REPO / "docs" / "assets"
SMALL = 96  # px: at or below this, use the no-glyph mark (logo-small.*)
SIZE = 400  # px: the width and height the SVG states, and the PNG's


def _stripes(x: float, y: float, w: float, h: float, n: int) -> str:
    """Every other of ``n`` slanted bands across the arm, in the mark's red."""
    sw, out = w / n, []
    for i in range(0, n, 2):
        x0 = x + i * sw
        out.append(f'<polygon points="{x0 - 40},{y + h} {x0 + sw - 40},{y + h} {x0 + sw + h - 40},{y} '
                   f'{x0 + h - 40},{y}" fill="{palette.MARK["red"]}"/>')
    return "".join(out)


def svg(glyphs: bool = True) -> str:
    m = palette.MARK
    arm = (
        '<g transform="rotate(-13 262 366)">'
        '<clipPath id="arm"><rect x="262" y="262" width="520" height="104" rx="22"/></clipPath>'
        f'<rect x="262" y="262" width="520" height="104" rx="22" fill="{m["white"]}"/>'
        f'<g clip-path="url(#arm)">{_stripes(262, 262, 520, 104, 8)}</g></g>'
    )
    lanes = "".join(
        f'<rect x="306" y="{y}" width="412" height="62" rx="16" fill="{m["lane"]}"/>' for y in (440, 530, 620)
    )
    # ">_" in strokes, in the bottom lane
    prompt = (
        f'<polyline points="336,636 376,651 336,666" fill="none" stroke="{m["white"]}" stroke-width="16" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
        f'<rect x="396" y="664" width="46" height="12" rx="5" fill="{m["white"]}"/>'
    ) if glyphs else ""
    body = (
        f'<rect x="262" y="384" width="500" height="388" rx="34" fill="{m["panel"]}" stroke="{m["white"]}" '
        'stroke-width="22"/>'
        f'{lanes}'
        f'<rect x="306" y="440" width="200" height="62" rx="16" fill="{m["red"]}"/>'
        f'<rect x="420" y="530" width="238" height="62" rx="16" fill="{m["red"]}"/>'
        f'{prompt}'
        f'<rect x="580" y="410" width="14" height="300" rx="7" fill="{m["white"]}"/>'
        f'<circle cx="587" cy="410" r="19" fill="{m["white"]}"/>'
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" width="{SIZE}" height="{SIZE}">'
        '<title>fcp-mcp-server</title>'
        f'<rect x="64" y="64" width="896" height="896" rx="214" fill="{m["tile"]}"/>'
        f'<rect x="67" y="67" width="890" height="890" rx="211" fill="none" stroke="{m["edge"]}" stroke-width="6"/>'
        f'<g transform="translate(512 512) scale(1.07) translate(-512 -516)">{arm}{body}</g>'
        '</svg>'
    )


def plugin_icon() -> None:
    """The plugin listing icon (Claude Code and Codex marketplaces): the same
    red mark at 1024 px, written to .claude-plugin/icon.png. Kept out of
    main() so making the icon never re-renders the frozen 400 px files."""
    from playwright.sync_api import sync_playwright

    out = REPO / ".claude-plugin" / "icon.png"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": SIZE, "height": SIZE}, device_scale_factor=1024 / SIZE)
        page.set_content(f'<html><body style="margin:0;background:transparent">{svg()}</body></html>')
        page.screenshot(path=str(out), omit_background=True)
        browser.close()
    print(".claude-plugin/icon.png")


def main() -> None:
    from playwright.sync_api import sync_playwright

    ASSETS.mkdir(parents=True, exist_ok=True)
    outputs = {"logo": svg(), "logo-small": svg(glyphs=False)}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": SIZE, "height": SIZE})
        for name, drawing in outputs.items():
            (ASSETS / f"{name}.svg").write_text(drawing + "\n", encoding="utf-8")
            page.set_content(f'<html><body style="margin:0;background:transparent">{drawing}</body></html>')
            page.screenshot(path=str(ASSETS / f"{name}-400.png"), omit_background=True)
        browser.close()
    print("docs/assets/logo{,-small}.svg, docs/assets/logo{,-small}-400.png")


if __name__ == "__main__":
    plugin_icon() if sys.argv[1:] == ["icon"] else main()
