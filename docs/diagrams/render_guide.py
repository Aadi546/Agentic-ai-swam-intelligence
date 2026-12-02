"""Generate three concise, editable diagrams of the implemented SRE workbench."""
import html
import math
import zipfile
from itertools import pairwise
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONT_DIR = Path('C:/Windows/Fonts')
COLORS = {'blue': '#365fb0', 'purple': '#7956b5', 'teal': '#16877e', 'amber': '#b87a23',
          'green': '#36815a', 'red': '#b85e56', 'muted': '#60718b'}
FILLS = {'blue': '#edf3ff', 'purple': '#f2edfc', 'teal': '#eaf7f3', 'amber': '#fff5e5',
         'green': '#edf8ef', 'red': '#fff0ed', 'muted': '#f0f3f8'}


class Diagram:
    def __init__(self, filename, title, subtitle, height=1940, width=2000, number='01'):
        self.filename, self.width, self.height = filename, width, height
        self.image = Image.new('RGB', (width, height), '#f7f9fd')
        self.draw = ImageDraw.Draw(self.image)
        self.svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
            '<title>' + html.escape(title) + '</title>', '<rect width="100%" height="100%" fill="#f7f9fd"/>']
        self.rect(60, 45, 114, 43, '#e4ebf9', '#e4ebf9', 12)
        self.text(117, 49, number + ' / GUIDE', 21, '#365fb0', True)
        self.text(60, 108, title, 48, '#15283e', True, anchor='start')
        self.text(60, 173, subtitle, 25, '#60718b', anchor='start')

    @staticmethod
    def font(size, bold=False):
        return ImageFont.truetype(str(FONT_DIR / ('segoeuib.ttf' if bold else 'segoeui.ttf')), size)

    def text(self, x, y, value, size=27, color='#15283e', bold=False, anchor='middle'):
        self.draw.text((x, y), value, font=self.font(size, bold), fill=color, anchor='mt' if anchor == 'middle' else 'lt')
        self.svg.append(f'<text x="{x}" y="{y + size * .86:.2f}" font-family="Segoe UI,Arial,sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{anchor}">{html.escape(value)}</text>')

    def wrap(self, value, width, size, bold=False):
        font = self.font(size, bold)
        words, lines, current = value.split(), [], ''
        for word in words:
            candidate = (current + ' ' + word).strip()
            if current and self.draw.textlength(candidate, font=font) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        return lines + [current]

    def rect(self, x, y, w, h, fill, stroke, radius=20):
        self.draw.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=fill, outline=stroke, width=2)
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')

    def box(self, x, y, w, h, title, lines, kind='blue', title_size=31, body_size=25):
        self.rect(x, y + 5, w, h, '#e7ecf4', '#e7ecf4')
        self.rect(x, y, w, h, FILLS[kind], '#cbd6e5')
        self.rect(x + 17, y + 22, 6, h - 44, COLORS[kind], COLORS[kind], 3)
        top = y + 22
        for line in self.wrap(title, w - 76, title_size, True):
            self.text(x + w / 2, top, line, title_size, COLORS[kind], True)
            top += title_size + 6
        top += 13
        for value in lines:
            for line in self.wrap(value, w - 70, body_size):
                self.text(x + w / 2, top, line, body_size, '#354b65')
                top += body_size + 9
        if top > y + h - 9:
            raise ValueError(f'Text overflow in {self.filename}: {title}')

    def arrow(self, points, label=None, at=None, color='#72859e', dashed=False, both=False):
        if dashed:
            for a, b in pairwise(points):
                length = math.dist(a, b)
                for offset in range(0, int(length), 21):
                    p = offset / length
                    q = min(offset + 11, length) / length
                    self.draw.line([(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for t in (p, q)], fill=color, width=4)
        else:
            self.draw.line(points, fill=color, width=4, joint='curve')
        dash = 'stroke-dasharray="11 10"' if dashed else ''
        self.svg.append(f'<polyline points="{" ".join(f"{x},{y}" for x, y in points)}" fill="none" stroke="{color}" stroke-width="4" stroke-linejoin="round" {dash}/>')
        for end, before in [(points[-1], points[-2]), *([(points[0], points[1])] if both else [])]:
            angle = math.atan2(end[1] - before[1], end[0] - before[0])
            polygon = [end, *[(end[0] - 15 * math.cos(angle) + sign * 7 * math.sin(angle),
                              end[1] - 15 * math.sin(angle) - sign * 7 * math.cos(angle)) for sign in (-1, 1)]]
            self.draw.polygon(polygon, fill=color)
            self.svg.append(f'<polygon points="{" ".join(f"{x:.2f},{y:.2f}" for x, y in polygon)}" fill="{color}"/>')
        if label:
            label_width = self.draw.textlength(label, font=self.font(24, True))
            self.rect(at[0] - label_width / 2 - 7, at[1] - 3, label_width + 14, 35, '#f7f9fd', '#f7f9fd', 8)
            self.text(*at, label, 24, color, True)

    def decision(self, cx, cy, w, h, title, subtitle):
        points = [(cx, cy - h / 2), (cx + w / 2, cy), (cx, cy + h / 2), (cx - w / 2, cy)]
        self.draw.polygon(points, fill='#fff5e5', outline='#b87a23', width=3)
        self.svg.append(f'<polygon points="{" ".join(f"{x},{y}" for x, y in points)}" fill="#fff5e5" stroke="#b87a23" stroke-width="3"/>')
        self.text(cx, cy - 33, title, 28, '#97601b', True)
        self.text(cx, cy + 7, subtitle, 23, '#805f34')

    def save(self, mermaid):
        self.svg.append('</svg>')
        ROOT.mkdir(parents=True, exist_ok=True)
        (ROOT / (self.filename + '.svg')).write_text('\n'.join(self.svg), encoding='utf-8')
        (ROOT / (self.filename + '.mmd')).write_text(mermaid.strip() + '\n', encoding='utf-8')
        self.image.save(ROOT / (self.filename + '.png'), optimize=True)


def website():
    d = Diagram('website-flow', 'YOUR JOURNEY THROUGH THE WEBSITE',
        'A new run is a new investigation. An older or newer commit can both reach approval.', height=1980)
    for x, title, line in [(60, '1  Repositories', 'Choose code and start a run'), (550, '2  Investigation', 'Follow evidence and agents'),
                            (1040, '3  Repair comparison', 'Compare checked candidates'), (1530, '4  Approval', 'Review the exact patch')]:
        d.box(x, 245, 410, 130, title, [line], title_size=28, body_size=22)
    for x in (470, 960, 1450):
        d.arrow([(x, 310), (x + 80, 310)])
    # Main processing and the distinct outcome branches.
    d.arrow([(1000, 540), (1000, 620)])
    d.arrow([(1000, 800), (1000, 855)])
    d.arrow([(1000, 1005), (1000, 1090)], 'Investigate', (1000, 1027))
    d.arrow([(720, 930), (630, 930)], 'No', (670, 890))
    d.arrow([(1280, 710), (1370, 710)], 'Error', (1325, 668))
    d.arrow([(720, 1195), (630, 1195)], 'No fix', (670, 1245))
    d.arrow([(1000, 1290), (1000, 1355)])
    d.arrow([(1000, 1505), (1000, 1580)], 'Pass + accepted', (1000, 1523))
    d.arrow([(720, 1430), (675, 1430), (675, 1235), (630, 1235)], dashed=True)
    d.arrow([(720, 1660), (630, 1660)], 'Reject', (670, 1615))
    d.arrow([(1280, 1660), (1370, 1660)], 'Approve', (1327, 1615), color=COLORS['green'])
    d.box(720, 420, 560, 120, 'Submit repository', ['URL + branch / commit + provider'], 'blue')
    d.box(720, 620, 560, 180, 'QUEUED → RUNNING', ['Import → index → prepare environment', 'Run the available baseline checks'], 'blue')
    d.decision(1000, 930, 560, 150, 'Finding or failure?', 'An AI suspicion is not yet a proven bug')
    d.box(60, 840, 570, 185, 'Analysis report', ['No confirmed defect, or analysis-only', 'Read coverage, findings and limitations', 'No repair approval at this point'], 'teal', body_size=24)
    d.box(1370, 620, 570, 180, 'BLOCKED', ['Quota or an unrecoverable setup error', 'Read the reason; resolve it and resume'], 'amber')
    d.box(720, 1090, 560, 200, 'Agents investigate', ['Triage → hypotheses ↔ retrieval', 'Test Agent freezes reproduction checks', 'Independent authors A and B propose fixes'], 'purple', body_size=24)
    d.box(60, 1090, 570, 200, 'NEEDS_HUMAN', ['Cause not established, or repairs failed', 'No eligible repair was produced', 'Later agents may not have been reached'], 'amber', body_size=24)
    d.box(720, 1355, 560, 150, 'Repair comparison', ['Podman checks + independent review', 'Only an eligible patch moves forward'], 'purple', body_size=24)
    d.box(720, 1580, 560, 185, 'AWAITING_APPROVAL', ['Inspect the patch, tests and destination', 'You choose Approve or Reject'], 'green', body_size=24)
    d.box(60, 1580, 570, 185, 'REJECTED', ['No publication is performed', 'The run stays available in history'], 'muted')
    d.box(1370, 1545, 570, 255, 'Publication checks', ['Matching SHA / hash / permissions:', 'PR_OPEN → fork branch + draft PR', 'Changed source or permissions failure:', 'PUBLICATION_BLOCKED → resolve first'], 'green', body_size=24)
    d.box(60, 1840, 1880, 115, 'Optional controls',
        ['Watch = future changes while app runs   •   Live updates = screen only   •   Cancel = stop work   •   Hide / restore = history'], 'muted', title_size=25, body_size=23)
    d.save('''flowchart TD
      Form[Repositories: URL + version + provider] --> Running[QUEUED / RUNNING: import, index, prepare, check]
      Running --> Decision{Finding or reported failure?}
      Running -->|Quota / setup error| Blocked[BLOCKED: read reason and resume]
      Decision -->|No / unsupported execution| Report[Read analysis report and limitations]
      Decision -->|Yes| Agents[Investigation: hypotheses, retrieval, frozen tests, authors A/B]
      Agents -->|Insufficient evidence| Help[NEEDS_HUMAN: no eligible repair]
      Agents --> Compare[Repair comparison: Podman checks + independent review]
      Compare -->|Failed gates| Help
      Compare -->|Eligible repair| Await[AWAITING_APPROVAL]
      Await -->|Reject| Rejected[REJECTED: no publication]
      Await -->|Approve| Checks{Exact hash, base SHA and permissions match?}
      Checks -->|Yes| PR[PR_OPEN: fork branch + draft PR]
      Checks -->|No| PubBlocked[PUBLICATION_BLOCKED]
      PubBlocked -->|Changed source: start new analysis and approve new patch| Form
    ''')


def stack():
    d = Diagram('tech-stack', 'TECH STACK — WHAT EACH PART DOES',
        'The SRE platform uses Python + Streamlit. React / Vite / MongoDB belong to the analysed chat-dashboard.',
        height=1510, width=2000, number='02')
    cards = [
        ('01  Interface', ['Streamlit', 'Website forms, four views and live progress', 'Compare diffs; review and download patches'], 'blue'),
        ('02  API and typed contracts', ['FastAPI + Uvicorn', 'Pydantic validates requests and AI output', 'HTTPX sends local / provider / GitHub requests'], 'blue'),
        ('03  Agent orchestration', ['Python 3.13 + LangGraph', 'Route specialist roles and evidence loops', 'SQLite checkpointer resumes saved work'], 'purple'),
        ('04  Model inference', ['Ollama: local models', 'Groq / Gemini: optional hosted inference', 'Per-repository permission, budgets and quotas'], 'purple'),
        ('05  Agentic RAG', ['ChromaDB + SQLite FTS', 'Ollama nomic-embed-text: local embeddings', 'Hybrid search with commit-scoped citations'], 'teal'),
        ('06  Persistence', ['SQLite + local files', 'Jobs, incidents, events, approvals and quotas', 'Snapshots, frozen tests, diffs and results'], 'teal'),
        ('07  Safe execution', ['Podman + trusted Linux toolchain images', 'Python 3.13 / Node 22 / GCC 14 + CMake', 'npm, pnpm, Yarn; offline checks', 'Registry proxy controls dependency downloads'], 'amber'),
        ('08  GitHub integration', ['GitHub REST API + GitHub CLI', 'Read source, commits, PRs, issues and CI', 'Optional GitHub App / signed webhooks', 'After approval: fork branch and draft PR'], 'green'),
        ('09  Security and quality', ['python-dotenv: server-side configuration', 'PyJWT + cryptography: GitHub App auth', 'pytest: platform regression tests', 'Ruff: Python linting; credentials stay backend'], 'muted'),
    ]
    for index, (title, lines, kind) in enumerate(cards):
        x, y = 60 + index % 3 * 650, 250 + index // 3 * 390
        d.box(x, y, 580, 345, title, lines, kind, body_size=26)
    d.text(60, 1455, 'Choose one inference provider per repository. Remote inference needs consent; local embedding search can still use Ollama.', 24, '#60718b', anchor='start')
    d.save('''flowchart LR
      Platform[Autonomous AI SRE Swarm]
      Platform --> UI[Streamlit: forms, timeline, diffs, approval]
      Platform --> API[FastAPI + Uvicorn + Pydantic + HTTPX: typed API and communication]
      Platform --> Agents[Python + LangGraph: specialist workflow and checkpoints]
      Platform --> Models[Ollama local / Groq or Gemini optional: model inference]
      Platform --> RAG[Chroma + SQLite FTS + local nomic embeddings: hybrid retrieval]
      Platform --> State[SQLite + local artifacts: durable history and evidence]
      Platform --> Runtime[Podman + Python / Node / GCC / CMake: isolated execution]
      Platform --> GitHub[REST API + CLI + optional App: source, monitoring and draft PRs]
      Platform --> Quality[dotenv + PyJWT + cryptography + pytest + Ruff: configuration, auth and quality]
    ''')


def architecture():
    d = Diagram('simple-architecture', 'SIMPLIFIED HIGH-LEVEL ARCHITECTURE',
        'Read top to bottom. Agents propose; tools retrieve and test; a human authorises publication.',
        height=2010, number='03')
    d.arrow([(1000, 360), (1000, 435)])
    d.arrow([(1000, 605), (1000, 690)])
    d.arrow([(630, 520), (675, 520), (675, 775), (720, 775)])
    d.arrow([(1370, 520), (1325, 520), (1325, 775), (1280, 775)])
    d.arrow([(1000, 890), (1000, 990)])
    d.arrow([(350, 605), (350, 990)])
    d.arrow([(720, 1100), (630, 1100)], both=True, label='RAG', at=(675, 1055))
    d.arrow([(1280, 1100), (1370, 1100)], both=True, label='Checks', at=(1325, 1055))
    d.arrow([(720, 1195), (680, 1195), (680, 1470), (630, 1470)], both=True)
    d.arrow([(1280, 1200), (1325, 1200), (1325, 1470), (1370, 1470)], both=True)
    d.arrow([(1000, 1240), (1000, 1370)])
    d.arrow([(1000, 1580), (1000, 1720)], 'Approve + checks pass', (1000, 1630), color=COLORS['green'])
    d.arrow([(720, 1220), (655, 1220), (655, 1810), (630, 1810)], dashed=True)
    d.arrow([(1280, 1535), (1305, 1535), (1305, 1810), (1370, 1810)], dashed=True)
    d.box(720, 245, 560, 115, 'Developer / operator', ['Choose a repository; review results'], 'blue')
    d.box(720, 435, 560, 170, 'Streamlit website', ['Repositories → Investigation', 'Repair comparison → Approval'], 'blue')
    d.box(60, 435, 570, 170, 'GitHub source and events', ['Exact commits, docs, issues, PRs and CI', 'CLI sign-in / optional installed App'], 'blue')
    d.box(1370, 435, 570, 170, 'Connected runtime logs', ['Only explicitly connected services', 'Public source does not expose private logs'], 'blue')
    d.box(720, 690, 560, 200, 'Backend + durable queue', ['FastAPI control API', 'Import / discovery / GitHub watcher', 'One worker + runtime collector'], 'blue')
    d.box(60, 990, 570, 250, 'Retrieval and memory', ['Code + docs + bounded GitHub history', 'Chroma vectors + SQLite full-text search', 'Local embeddings; versioned citations'], 'teal')
    d.box(720, 990, 560, 250, 'LangGraph agent team', ['Triage + Hypothesis ↔ Retrieval', 'Test → independent authors A / B', 'Review → select eligible repair'], 'purple')
    d.box(1370, 990, 570, 250, 'Podman sandbox', ['Prepare dependencies via registry proxy', 'Offline Python / JS / TS / C++ checks', 'Actual reproduction and repair results'], 'amber')
    d.box(60, 1370, 570, 210, 'Model gateway', ['Ollama locally', 'Groq / Gemini with repository consent', 'Structured output, budgets and retries'], 'purple')
    d.box(720, 1370, 560, 210, 'Human approval', ['Review the exact diff and shared tests', 'Approval belongs to this patch and run', 'Check candidate hash and source version'], 'green')
    d.box(1370, 1370, 570, 210, 'Persistent state', ['SQLite: jobs, checkpoints, events, quotas', 'Files: source, tests, patches and results', 'History, cancel / archive and approvals'], 'teal')
    d.box(60, 1720, 570, 185, 'Report / human help', ['No confirmed defect, limited execution', 'or no eligible repair → explain outcome'], 'muted')
    d.box(720, 1720, 560, 185, 'GitHub publication', ['Matching commit + exact approval', 'Fork branch → draft upstream PR', 'No automatic merge or deployment'], 'green', body_size=24)
    d.box(1370, 1720, 570, 185, 'Publication blocked', ['Source changed or permissions failed', 'Resolve the reason; changed code needs', 'fresh validation and approval'], 'amber', body_size=24)
    d.text(60, 1955, 'The Monitor, verifier and selector are deterministic services. LLM roles run sequentially by default. No verified fix is guaranteed.', 24, '#60718b', anchor='start')
    d.save('''flowchart TD
      User[Developer] --> UI[Streamlit website: four views]
      UI --> Backend[FastAPI + durable queue + worker / collectors]
      GitHub[GitHub source, changes and failures] --> Backend
      Logs[Explicitly connected application logs] --> Backend
      Backend --> Agents[LangGraph specialist team: hypothesis, retrieval, tests, authors A/B, review]
      Agents <--> RAG[Chroma + SQLite FTS + local embeddings: cited evidence]
      Agents <--> Sandbox[Podman: prepare dependencies and run offline checks]
      Agents <--> Models[Model gateway: Ollama / Groq / Gemini]
      Agents <--> State[SQLite checkpoints + local artifacts]
      Agents -->|No eligible repair| Report[Report findings and limitations]
      Agents -->|Verified and accepted repair| Approval[Human reviews exact patch]
      Approval -->|Source matches and approval valid| PR[Fork branch + draft upstream PR]
      Approval -->|Changed source / permissions failure| Blocked[Publication blocked]
    ''')


if __name__ == '__main__':
    website()
    stack()
    architecture()
    with zipfile.ZipFile(ROOT / 'presentation-diagrams.zip', 'w', zipfile.ZIP_DEFLATED) as bundle:
        for basename in ('website-flow', 'tech-stack', 'simple-architecture'):
            for extension in ('png', 'svg', 'mmd'):
                file = ROOT / (basename + '.' + extension)
                bundle.write(file, arcname=file.name)
    print('Created three PNG/SVG/Mermaid diagrams and presentation-diagrams.zip')
