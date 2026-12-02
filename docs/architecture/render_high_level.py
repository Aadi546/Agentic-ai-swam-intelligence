"""Render the implementation architecture as editable SVG and presentation PNG."""
import html
import math
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
W, H = 3000, 2260
BG, INK, EDGE = '#f4f7fb', '#12253c', '#647b95'
canvas = Image.new('RGB', (W, H), BG)
draw = ImageDraw.Draw(canvas)
svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
       '<title>Autonomous AI SRE Swarm — high-level implemented architecture</title>',
       '<desc>GitHub ingestion and monitoring feed a durable LangGraph workflow. Specialist agents retrieve versioned evidence and propose repairs, which Podman tests before human-approved publication.</desc>',
       f'<rect width="{W}" height="{H}" fill="{BG}"/>']
FONTS = Path('C:/Windows/Fonts')


def text(x, y, value, size=29, color=INK, bold=False, anchor='middle'):
    font = ImageFont.truetype(str(FONTS / ('segoeuib.ttf' if bold else 'segoeui.ttf')), size)
    draw.text((x, y), value, font=font, fill=color, anchor={'middle': 'mt', 'start': 'lt'}[anchor])
    svg.append(f'<text x="{x}" y="{y + size * .86:.1f}" text-anchor="{anchor}" font-family="Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}">{html.escape(value)}</text>')


def rect(x, y, w, h, fill, stroke, radius=20, width=2):
    draw.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=fill, outline=stroke, width=width)
    svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>')


def card(x, y, w, h, title, lines, kind='service', small=False):
    fills = {'service': ('#eaf2ff', '#9db9e2'), 'agent': ('#f0eaff', '#b9a4df'),
             'data': ('#e3f5f1', '#8dbfb4'), 'sandbox': ('#fff1de', '#ddb785'),
             'approval': ('#e6f4e8', '#91bd97'), 'external': ('#ffffff', '#bac8d7')}
    fill, border = fills[kind]
    rect(x, y, w, h, fill, border)
    text(x + w / 2, y + 19, title, 31 if small else 34, bold=True)
    line_size, spacing = (25, 34) if small else (28, 39)
    for index, line in enumerate(lines):
        text(x + w / 2, y + 68 + index * spacing, line, line_size, '#344b64')


def arrow(points, color=EDGE, dashed=False, both=False, width=4):
    if dashed:
        for p, q in pairwise(points):
            length = math.dist(p, q)
            for offset in range(0, int(length), 22):
                a, b = offset / length, min(offset + 12, length) / length
                draw.line([(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for t in (a, b)], fill=color, width=width)
    else:
        draw.line(points, fill=color, width=width, joint='curve')
    svg.append(f'<polyline points="{" ".join(f"{x},{y}" for x, y in points)}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" {"stroke-dasharray=\"12 10\"" if dashed else ""}/>')
    for end, prev in [(points[-1], points[-2]), *([(points[0], points[1])] if both else [])]:
        angle = math.atan2(end[1] - prev[1], end[0] - prev[0])
        wing = [(end[0] - 16 * math.cos(angle) + s * 7 * math.sin(angle),
                 end[1] - 16 * math.sin(angle) - s * 7 * math.cos(angle)) for s in (-1, 1)]
        polygon = [end, *wing]
        draw.polygon(polygon, fill=color)
        svg.append(f'<polygon points="{" ".join(f"{x:.1f},{y:.1f}" for x, y in polygon)}" fill="{color}"/>')


# Titles, local workflow grouping and connector routes.
text(70, 40, 'AUTONOMOUS AI SRE SWARM', 56, bold=True, anchor='start')
text(70, 118, 'Implemented high-level architecture · GitHub analysis → agentic RAG → tested repair proposals → human approval', 30, anchor='start')
rect(750, 1045, 1500, 780, '#faf7ff', '#b9a4df', 25)
text(790, 1066, 'LANGGRAPH SPECIALIST WORKFLOW', 28, '#65468d', True, 'start')
text(70, 201, 'INPUTS', 25, '#647b95', True, 'start')
text(70, 425, 'LOCAL CONTROL AND MONITORING', 25, '#647b95', True, 'start')
text(70, 665, 'INGESTION, DURABLE WORK AND ENVIRONMENT PREPARATION', 25, '#647b95', True, 'start')
arrow([(500, 390), (500, 460)])
arrow([(930, 540), (1070, 540)])
arrow([(1500, 390), (1500, 460)])
arrow([(1500, 418), (2500, 418), (2500, 460)])
arrow([(2500, 390), (2500, 460)])
arrow([(1500, 620), (1500, 710)])
arrow([(2500, 620), (2500, 650), (1700, 650), (1700, 710)])
arrow([(1070, 820), (930, 820)], both=True)
arrow([(1930, 820), (2070, 820)], both=True)
arrow([(1500, 970), (1500, 1010), (1715, 1010), (1715, 1120)])
arrow([(375, 970), (375, 1110)])
arrow([(2500, 970), (2500, 1110)])
arrow([(1070, 940), (1000, 940), (1000, 1010), (710, 1010), (710, 1665), (680, 1665)], both=True)
arrow([(820, 1180), (680, 1180)], both=True)
arrow([(1300, 1180), (1220, 1180)], both=True, color='#8a6aad')
arrow([(1715, 1245), (1715, 1280), (1520, 1280), (1520, 1320)])
arrow([(1520, 1435), (1520, 1470), (1120, 1470), (1120, 1510)])
arrow([(1520, 1470), (1880, 1470), (1880, 1510)])
arrow([(1120, 1620), (1120, 1642), (2270, 1642), (2270, 1220), (2320, 1220)])
arrow([(1880, 1620), (1880, 1642)])
arrow([(2320, 1330), (2300, 1330), (2300, 1740), (1920, 1740)])
arrow([(1420, 1690), (1420, 1565), (1400, 1565)], dashed=True, color='#a18bad')
arrow([(1580, 1690), (1580, 1565), (1600, 1565)], dashed=True, color='#a18bad')
arrow([(2250, 1560), (2320, 1560)], both=True, color='#8a6aad')
arrow([(1520, 1795), (1520, 1865), (500, 1865), (500, 1925)])
arrow([(70, 850), (35, 850), (35, 2010), (70, 2010)], dashed=True)
arrow([(930, 2010), (1070, 2010)])
arrow([(1930, 2010), (2070, 2010)])

# Input / application process layers.
card(70, 240, 860, 150, 'Developer / professor', ['Repository URL, selected branch or commit', 'Review evidence and approve an exact patch'], 'external', True)
card(1070, 240, 860, 150, 'GitHub', ['Public source, commits, docs, issues and PRs', 'Failed CI runs · CLI account / optional GitHub App'], 'external', True)
card(2070, 240, 860, 150, 'Connected application logs', ['Managed local services or trusted collectors', 'Repository + deployment + commit-bound events'], 'external', True)
card(70, 460, 860, 160, 'Streamlit workbench', ['Repositories · Investigation · Repair comparison', 'Approval · live progress · cancel / archived history'], small=True)
card(1070, 460, 860, 160, 'FastAPI control API', ['Local authenticated requests and repository policy', 'Secrets stay server-side; no browser token widget'], small=True)
card(2070, 460, 860, 160, 'Monitor services — deterministic', ['GitHub polling in worker / installed-App webhooks', 'Separate runtime log collector; deduplicate incidents'], small=True)
card(70, 710, 860, 260, 'GitHub import and discovery', ['Resolve branch to an immutable commit SHA', 'Inspect manifests, packages and bounded history', 'Discovery Agent assesses source / observed failures', 'Unconfirmed and analysis-only outcomes stay explicit'])
card(1070, 710, 860, 260, 'Durable queue + LangGraph worker', ['SQLite jobs: imports → analyses → incidents', 'One repair worker; checkpointed agent execution', 'Deduplication, cancellation, quotas and recovery', 'Separate agent roles; sequential calls on this PC'])
card(2070, 710, 860, 260, 'Runtime adapters + preparation', ['Python · JavaScript / TypeScript · C++', 'Registry-restricted dependency fetch proxy', 'Cached images tied to source and toolchain', 'Trusted images; repository code stays off the host'], 'sandbox')

# Retrieval, specialist roles and execution / inference integrations.
card(70, 1110, 610, 350, 'Agentic RAG / evidence', ['Code, docs and bounded GitHub history', 'Chroma semantic vectors + SQLite FTS', 'Local nomic-embed-text embeddings', 'Hybrid ranking and SHA-scoped citations', 'Prior incident outcomes with resolution status'], 'data', True)
card(70, 1530, 610, 295, 'SQLite + local artifacts', ['Jobs, checkpoints, events and quotas', 'Approval records and candidate hashes', 'Source snapshots, frozen tests and diffs', 'Check output and incident memory'], 'data', True)
card(820, 1120, 400, 125, 'Retrieval Agent', ['Choose tools; follow evidence'], 'agent', True)
card(1300, 1120, 830, 125, 'Triage → Hypothesis Agent', ['Classify failures; compare competing explanations'], 'agent', True)
card(1120, 1320, 800, 115, 'Test Agent', ['Reproduce failure; freeze shared challenge tests'], 'agent', True)
card(840, 1510, 560, 110, 'Remediation Agent A', ['Independent source repair'], 'agent', True)
card(1600, 1510, 560, 110, 'Remediation Agent B', ['Isolated alternative + bounded revision'], 'agent', True)
card(1120, 1690, 800, 105, 'Independent Review Agent', ['Challenge passing candidates; request revision'], 'agent', True)
text(800, 1800, 'Evidence loops are bounded; only verified and accepted repairs become eligible.', 23, '#65468d', anchor='start')
card(2320, 1110, 610, 300, 'Podman verifier', ['Credential-free, unprivileged containers', 'Offline checks with CPU / RAM / time limits', 'Same frozen tests for both candidates', 'Real before / after output and diagnostics'], 'sandbox', True)
card(2320, 1495, 610, 330, 'Shared model gateway', ['Structured JSON + schema validation', 'Call budgets and free-quota handling', 'Ollama: local inference', 'Groq / Gemini: explicit repository opt-in', 'API keys server-side; no paid fallback'], 'agent', True)

# Selection and publication gates.
card(70, 1925, 860, 185, 'Selector + analysis report', ['Compare eligible repairs; show findings and limits', 'No eligible repair → report / human help', 'Downloadable source patch, tests and evidence'], 'service', True)
card(1070, 1925, 860, 185, 'Human approval gate', ['Review the exact patch + base SHA + candidate hash', 'Reject, download, or approve the publication', 'Approval does not prove production recovery'], 'approval', True)
card(2070, 1925, 860, 185, 'GitHub publication service', ['Recheck source SHA, hash, permissions and destination', 'Create / reuse fork, incident branch and draft PR', 'Stale source blocks publication; retries preserve changes'], 'approval', True)
text(70, 2145, 'Local processes: Streamlit dashboard · FastAPI API · repair worker · runtime collector. Credentials: .env / GitHub CLI credential store / optional App.', 25, '#435971', anchor='start')
text(70, 2192, 'No automatic merge or deployment. Unsupported environments and insufficient evidence produce explicit limits. Live fork/PR publication remains to be demonstrated.', 25, '#435971', anchor='start')
svg.append('</svg>')
ROOT.mkdir(parents=True, exist_ok=True)
(ROOT / 'high-level.svg').write_text('\n'.join(svg), encoding='utf-8')
canvas.save(ROOT / 'high-level.png', optimize=True)
print('Created high-level.svg and high-level.png')
