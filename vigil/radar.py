from __future__ import annotations

from html import escape
from math import cos, radians
from pathlib import Path

from .models import TurfScore


COLORS = {
    "hot": "#ff4d2e",
    "warm": "#f7b731",
    "watch": "#38a3ff",
    "cold": "#758195",
}


def render_radar_html(
    path: Path,
    scores: list[TurfScore],
    center_lat: float,
    center_lon: float,
    radius_mi: float,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    visible = [_with_position(score, center_lat, center_lon, radius_mi) for score in scores]
    visible = [item for item in visible if item is not None]
    top_items = scores[:12]

    point_markup = "\n".join(_point_markup(item) for item in visible)
    list_markup = "\n".join(_list_item(score) for score in top_items)
    generated = escape(scores[0].generated_at.isoformat(timespec="seconds") if scores else "")

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>VIGIL Radar</title>
  <style>
    :root {{
      color-scheme: dark;
      --bg: #09100f;
      --panel: #101918;
      --line: #28413c;
      --text: #e6f1ed;
      --muted: #8fa29c;
      --accent: #2de2a7;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      background: radial-gradient(circle at 50% 45%, #10221f 0%, var(--bg) 62%);
      color: var(--text);
      font-family: Arial, Helvetica, sans-serif;
    }}
    main {{
      display: grid;
      grid-template-columns: minmax(320px, 1fr) 420px;
      gap: 24px;
      min-height: 100vh;
      padding: 28px;
    }}
    .radar-wrap {{
      min-height: calc(100vh - 56px);
      display: grid;
      place-items: center;
    }}
    .radar {{
      width: min(88vmin, 920px);
      aspect-ratio: 1;
      filter: drop-shadow(0 0 24px rgba(45, 226, 167, 0.15));
    }}
    .ring {{ fill: none; stroke: var(--line); stroke-width: 0.45; }}
    .axis {{ stroke: #1e3430; stroke-width: 0.35; }}
    .sweep {{
      transform-origin: 50px 50px;
      animation: sweep 7s linear infinite;
      opacity: 0.85;
    }}
    @keyframes sweep {{ to {{ transform: rotate(360deg); }} }}
    .dot {{
      stroke: rgba(255, 255, 255, 0.8);
      stroke-width: 0.35;
    }}
    .label {{
      fill: var(--muted);
      font-size: 2.4px;
    }}
    aside {{
      align-self: center;
      background: rgba(16, 25, 24, 0.82);
      border: 1px solid rgba(143, 162, 156, 0.18);
      border-radius: 8px;
      padding: 18px;
      max-height: calc(100vh - 56px);
      overflow: auto;
    }}
    h1 {{
      margin: 0 0 4px;
      font-size: 24px;
      letter-spacing: 0;
    }}
    .sub {{
      margin: 0 0 18px;
      color: var(--muted);
      font-size: 13px;
    }}
    .legend {{
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 8px;
      margin-bottom: 18px;
    }}
    .legend span {{
      display: flex;
      align-items: center;
      gap: 6px;
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
    }}
    .swatch {{
      width: 9px;
      height: 9px;
      border-radius: 50%;
      display: inline-block;
    }}
    ol {{
      list-style: none;
      padding: 0;
      margin: 0;
      display: grid;
      gap: 10px;
    }}
    li {{
      border: 1px solid rgba(143, 162, 156, 0.14);
      border-radius: 8px;
      padding: 11px;
      background: rgba(9, 16, 15, 0.52);
    }}
    .row {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: baseline;
    }}
    .addr {{
      font-size: 14px;
      font-weight: 700;
    }}
    .score {{
      font-size: 20px;
      font-weight: 800;
    }}
    .meta {{
      margin-top: 5px;
      color: var(--muted);
      font-size: 12px;
      line-height: 1.35;
    }}
    @media (max-width: 880px) {{
      main {{
        grid-template-columns: 1fr;
        padding: 16px;
      }}
      .radar-wrap {{
        min-height: auto;
      }}
      aside {{
        max-height: none;
      }}
    }}
  </style>
</head>
<body>
  <main>
    <section class="radar-wrap" aria-label="Radar map">
      <svg class="radar" viewBox="0 0 100 100" role="img" aria-label="VIGIL turf radar">
        <circle cx="50" cy="50" r="48" fill="#07100e" stroke="#2de2a7" stroke-width="0.55"></circle>
        <circle class="ring" cx="50" cy="50" r="12"></circle>
        <circle class="ring" cx="50" cy="50" r="24"></circle>
        <circle class="ring" cx="50" cy="50" r="36"></circle>
        <circle class="ring" cx="50" cy="50" r="48"></circle>
        <line class="axis" x1="2" y1="50" x2="98" y2="50"></line>
        <line class="axis" x1="50" y1="2" x2="50" y2="98"></line>
        <g class="sweep">
          <path d="M50 50 L50 2 A48 48 0 0 1 61.6 3.4 Z" fill="rgba(45,226,167,0.18)"></path>
          <line x1="50" y1="50" x2="50" y2="2" stroke="#2de2a7" stroke-width="0.55"></line>
        </g>
        <text class="label" x="51.5" y="48">center</text>
        {point_markup}
      </svg>
    </section>
    <aside>
      <h1>VIGIL Radar</h1>
      <p class="sub">Generated {generated}. Radius: {radius_mi:g} mi.</p>
      <div class="legend">
        <span><i class="swatch" style="background:{COLORS["hot"]}"></i>Hot</span>
        <span><i class="swatch" style="background:{COLORS["warm"]}"></i>Warm</span>
        <span><i class="swatch" style="background:{COLORS["watch"]}"></i>Watch</span>
        <span><i class="swatch" style="background:{COLORS["cold"]}"></i>Cold</span>
      </div>
      <ol>
        {list_markup}
      </ol>
    </aside>
  </main>
</body>
</html>
"""
    path.write_text(html, encoding="utf-8")


def _with_position(score: TurfScore, center_lat: float, center_lon: float, radius_mi: float):
    lon_scale = 69.0 * max(cos(radians(center_lat)), 0.1)
    dx = (score.lon - center_lon) * lon_scale
    dy = (score.lat - center_lat) * 69.0
    distance_ratio = ((dx * dx + dy * dy) ** 0.5) / radius_mi
    if distance_ratio > 1:
        return None
    x = 50 + (dx / radius_mi) * 48
    y = 50 - (dy / radius_mi) * 48
    return score, x, y


def _point_markup(item) -> str:
    score, x, y = item
    color = COLORS.get(score.score_band, COLORS["cold"])
    radius = 1.5 + (score.score / 100) * 2.5
    title = escape(f"{score.address} - {score.score:.1f} - {score.recommended_action}")
    return (
        f'<circle class="dot" cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" '
        f'fill="{color}"><title>{title}</title></circle>'
    )


def _list_item(score: TurfScore) -> str:
    color = COLORS.get(score.score_band, COLORS["cold"])
    reasons = escape("; ".join(score.top_reasons[:3]) or "No strong reason yet")
    address = escape(score.address)
    neighborhood = escape(score.neighborhood)
    action = escape(score.recommended_action)
    status = escape(score.current_status)
    return f"""
        <li>
          <div class="row">
            <div class="addr">{address}</div>
            <div class="score" style="color:{color}">{score.score:.0f}</div>
          </div>
          <div class="meta">{neighborhood} · {status} · {action}</div>
          <div class="meta">{reasons}</div>
        </li>
    """
