"""Public GitHub reading and exact-candidate fork publication. No upstream App required."""
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

from .github import GitHub
from .models import digest


def repository_name(value):
    value = value.strip().rstrip('/')
    if value.startswith('https://'):
        url = urlparse(value)
        if url.hostname != 'github.com' or url.username or url.password or url.query or url.fragment:
            raise ValueError('Use a public https://github.com/owner/repository URL')
        value = url.path.lstrip('/')
    value = value.removesuffix('.git')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', value) or any(p in ('.', '..') for p in value.split('/')):
        raise ValueError('Expected owner/repository or its GitHub HTTPS URL')
    return value


def cli_path():
    executable = shutil.which('gh')
    if executable:
        return executable
    candidate = os.path.join(os.environ.get('ProgramFiles', 'C:/Program Files'), 'GitHub CLI', 'gh.exe')
    if os.path.isfile(candidate):
        return candidate
    portable = Path(__file__).resolve().parents[2] / 'data/tools/github-cli/gh.exe'
    return str(portable) if portable.is_file() else None


def connection_status():
    executable = cli_path()
    if not executable:
        return {'connected': False, 'cli_installed': False, 'instruction': 'Install GitHub CLI and run gh auth login --web --git-protocol https'}
    try:
        result = subprocess.run([executable, 'api', 'user', '--jq', '.login'], capture_output=True, text=True, timeout=15, check=False)
        login = result.stdout.strip()
        if result.returncode == 0 and re.fullmatch(r'[A-Za-z0-9-]+', login):
            return {'connected': True, 'cli_installed': True, 'login': login, 'credential_ref': 'github-cli:' + login}
    except (OSError, subprocess.SubprocessError):
        pass
    return {'connected': False, 'cli_installed': True, 'instruction': 'Run gh auth login --web --git-protocol https, then refresh'}


class PublicGitHub(GitHub):
    archive_limit = 50_000_000
    expanded_limit = 100_000_000
    file_limit = 10000
    def __init__(self, repo=None, sha=None, client=None, authenticated=True):
        super().__init__(None, client=client or httpx.Client(timeout=45, trust_env=False, follow_redirects=False))
        self.repository, self.sha = repo, sha
        self.authenticated = authenticated
        self.auth_checked = False
        self.coverage = {}

    def auth(self):
        if not self.auth_checked:
            self.auth_checked = True
            executable = cli_path() if self.authenticated else None
            if executable:
                try:
                    result = subprocess.run([executable, 'auth', 'token', '--hostname', 'github.com'], capture_output=True, text=True, timeout=10, check=False)
                    if result.returncode == 0:
                        self.token = result.stdout.strip()
                except (OSError, subprocess.SubprocessError):
                    pass
        return self.token

    def request(self, method, path, **kwargs):
        redirects = kwargs.pop('_redirects', 0)
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Expected a GitHub API relative path')
        if time.time() < self.retry_at:
            raise RuntimeError(f'GitHub quota paused until {int(self.retry_at)}')
        token = self.auth()
        if method not in ('GET', 'HEAD') and not token:
            raise RuntimeError('Connect GitHub CLI before approving fork publication')
        headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        headers.update(kwargs.pop('headers', {}))
        if method not in ('GET', 'HEAD'):
            time.sleep(max(0, 1 - (time.monotonic() - getattr(self, 'last_write', 0))))
            self.last_write = time.monotonic()
        result = self.client.request(method, 'https://api.github.com' + path, headers=headers, **kwargs)
        if result.is_redirect and method in ('GET', 'HEAD'):
            location = httpx.URL(result.headers.get('location', ''))
            if location.scheme == 'https' and location.host == 'api.github.com':
                if redirects >= 3:
                    raise ValueError('Too many GitHub API redirects')
                return self.request(method, location.raw_path.decode(), _redirects=redirects + 1, **kwargs)
        if result.status_code in (403, 429) and (result.headers.get('x-ratelimit-remaining') == '0' or result.status_code == 429 or 'retry-after' in result.headers):
            self.retry_at = max(time.time() + int(result.headers.get('retry-after', '60')), float(result.headers.get('x-ratelimit-reset', '0')))
            raise RuntimeError(f'GitHub quota paused until {int(self.retry_at)}; cached work is retained')
        if result.status_code != 304 and not result.is_redirect:
            result.raise_for_status()
        self.rate = {k: result.headers.get(k) for k in ('x-ratelimit-remaining', 'x-ratelimit-reset')}
        return result

    def resolve(self, name, ref=None):
        name = repository_name(name)
        metadata = self.request('GET', '/repos/' + name).json()
        if 'full_name' not in metadata or 'default_branch' not in metadata:
            raise ValueError('GitHub did not return readable repository metadata')
        if metadata.get('private'):
            raise ValueError('Public import does not authorize private repositories')
        name = metadata['full_name']
        reference = ref or metadata['default_branch']
        branch = metadata['default_branch']
        live_branch = reference == branch
        if ref and not live_branch and not re.fullmatch(r'[a-f0-9]{40}', ref):
            try:
                self.request('GET', f'/repos/{name}/git/ref/heads/{quote(ref, safe="")}')
                branch, live_branch = ref, True
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    raise
        commit = self.request('GET', f'/repos/{name}/commits/{quote(reference, safe="")}').json()
        self.repository, self.sha = metadata['full_name'], commit['sha']
        self.cutoff = datetime.now(UTC).isoformat().replace('+00:00', 'Z') if live_branch else commit['commit']['committer']['date']
        return {'full_name': metadata['full_name'], 'branch': branch, 'default_branch': metadata['default_branch'],
                'sha': commit['sha'], 'url': metadata['html_url'], 'languages': self.request('GET', '/repos/' + name + '/languages').json(),
                'commit_time': commit['commit']['committer']['date'], 'archived': metadata.get('archived', False),
                'reference': reference, 'history_cutoff': self.cutoff, 'historical': not live_branch}

    def records(self, query='', limit=100):
        commits = self.request('GET', f'/repos/{self.repository}/commits', params={'sha': self.sha, 'per_page': min(limit, 100)}).json()
        records = [{'source': 'history:' + c['sha'], 'content': c['commit']['message'], 'url': c['html_url'],
                    'commit': c['sha'], 'timestamp': c['commit']['committer']['date'], 'kind': 'history'} for c in commits]
        terms = re.findall(r'[A-Za-z_][A-Za-z_0-9]{2,}', query.lower())
        return sorted(records, key=lambda r: -sum(t in r['content'].lower() for t in terms))

    def snapshot(self, repo, sha, destination):
        """Complete bounded snapshots, or explicitly partial tree-based source analysis."""
        from .index import execution_safe
        if not re.fullmatch(r'[a-f0-9]{40}', sha):
            raise ValueError('Snapshot requires an immutable full commit SHA')
        root = Path(destination).resolve()
        root.mkdir(parents=True, exist_ok=True)
        response = self.request('GET', f'/repos/{repo}/zipball/{sha}')
        data = bytearray()
        oversized = False
        if response.is_redirect:
            url = httpx.URL(response.headers['location'])
            if url.scheme != 'https' or url.host != 'codeload.github.com':
                raise ValueError('Unexpected archive destination')
            with self.client.stream('GET', str(url)) as archive:
                archive.raise_for_status()
                for chunk in archive.iter_bytes():
                    if len(data) + len(chunk) > self.archive_limit:
                        oversized = True
                        break
                    data.extend(chunk)
        else:
            data.extend(response.content)
            oversized = len(data) > self.archive_limit
        if oversized:
            return self.partial_snapshot(repo, sha, root, 'Compressed archive exceeds the complete-snapshot limit')
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            items = archive.infolist()
            if len(items) > self.file_limit or sum(i.file_size for i in items) > self.expanded_limit:
                return self.partial_snapshot(repo, sha, root, 'Repository exceeds complete-snapshot file or expanded-size limits')
            files, omitted = 0, 0
            partial = False
            for item in items:
                parts = item.filename.split('/')[1:]
                if not parts or not any(parts):
                    continue
                if any(p in ('..', '.git') or '\\' in p or ':' in p for p in parts):
                    raise ValueError('Unsafe archive path')
                path = root.joinpath(*parts)
                if not path.resolve().is_relative_to(root):
                    raise ValueError('Archive path escape')
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    partial, omitted = True, omitted + 1
                    continue
                if not execution_safe(path.relative_to(root)):
                    omitted += 1
                    continue
                if item.is_dir():
                    path.mkdir(parents=True, exist_ok=True)
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(archive.read(item))
                    files += 1
            self.snapshot_coverage = {'partial': partial, 'files_downloaded': files, 'files_omitted': omitted,
                                      'reason': 'Repository symlinks were omitted; execution is disabled' if partial else None}
        (root.parent / 'snapshot.coverage.json').write_text(json.dumps(self.snapshot_coverage), encoding='utf-8')
        return self.snapshot_coverage

    def partial_snapshot(self, repo, sha, root, reason):
        from .index import TEXT, readable
        commit = self.request('GET', f'/repos/{repo}/git/commits/{sha}').json()
        tree = self.request('GET', f'/repos/{repo}/git/trees/{commit["tree"]["sha"]}', params={'recursive': '1'}).json()
        entries = [e for e in tree.get('tree', []) if e['type'] == 'blob' and e.get('mode') != '120000' and e.get('size', 0) <= 200000
                   and readable(Path(e['path'])) and (Path(e['path']).suffix in TEXT or Path(e['path']).name == 'CMakeLists.txt')]
        entries.sort(key=lambda e: (len(Path(e['path']).parts), e['path']))
        manifests = [e for e in entries if Path(e['path']).name in ('package.json', 'pyproject.toml', 'requirements.txt', 'CMakeLists.txt', 'pnpm-workspace.yaml')][:40]
        docs = [e for e in entries if e['path'].lower().endswith(('.md', '.rst'))][:15]
        candidates = [e for e in entries if e not in manifests and e not in docs]
        code = {'.py', '.js', '.ts', '.tsx', '.cpp', '.cc', '.c', '.h', '.hpp', '.java', '.go', '.rs', '.rb', '.php', '.cs', '.swift', '.kt'}
        candidates.sort(key=lambda e: (Path(e['path']).suffix not in code, 'src' not in Path(e['path']).parts, len(Path(e['path']).parts), e['path']))
        source = candidates[:65]
        selected = list({e['path']: e for e in manifests + docs + source}.values())
        remaining = getattr(self, 'rate', {}).get('x-ratelimit-remaining')
        budget = min(120, max(0, int(remaining) - 5)) if remaining is not None else 120
        downloaded, size = 0, 0
        for entry in selected[:budget]:
            path = root / entry['path']
            if not path.resolve().is_relative_to(root) or '\\' in entry['path'] or ':' in entry['path']:
                raise ValueError('Unsafe tree path')
            blob = self.request('GET', f'/repos/{repo}/git/blobs/{entry["sha"]}').json()
            if blob.get('encoding') != 'base64':
                continue
            content = base64.b64decode(blob['content'])
            if len(content) > 200000 or size + len(content) > 3_000_000:
                continue
            if hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\x00' + content).hexdigest() != entry['sha']:
                raise ValueError('Downloaded Git blob hash mismatch')
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            downloaded, size = downloaded + 1, size + len(content)
        self.snapshot_coverage = {'partial': True, 'reason': reason, 'tree_truncated': tree.get('truncated', False),
                                  'eligible_files': len(entries), 'files_downloaded': downloaded, 'file_budget': budget, 'bytes_downloaded': size,
                                  'execution': 'Disabled for a partial snapshot'}
        (root.parent / 'snapshot.coverage.json').write_text(json.dumps(self.snapshot_coverage), encoding='utf-8')
        return self.snapshot_coverage

    def historical_records(self, cutoff):
        records = self.records()
        commits = len(records)
        for kind, suffix in [('pull_request', 'pulls?state=closed&sort=updated&direction=desc&per_page=50'),
                             ('issue', 'issues?state=closed&sort=updated&direction=desc&per_page=50')]:
            items = self.request('GET', f'/repos/{self.repository}/{suffix}').json()
            count = 0
            for item in items:
                if kind == 'issue' and 'pull_request' in item:
                    continue
                when = item.get('merged_at') if kind == 'pull_request' else item.get('closed_at')
                if not when or when > cutoff or item.get('updated_at', '') > cutoff:
                    continue
                records.append({'source': f'{kind}:{item["number"]}', 'content': item['title'] + '\n' + (item.get('body') or '')[:14000],
                                'url': item['html_url'], 'timestamp': when, 'kind': kind, 'commit': self.sha})
                count += 1
            self.coverage[kind] = {'indexed': count, 'window': 50, 'historical_cutoff': cutoff, 'limited': len(items) == 50}
        self.coverage['commits'] = {'indexed': commits, 'window': 100, 'limited': commits == 100}
        # Patch text from the most recent ancestors, deeper patches are fetched by the agent.
        for record in records[:min(1, commits)]:
            record['content'] += '\n' + self.inspect(record['commit'])
        return records

    def history(self, query=''):
        records = self.records(query)
        return json.dumps(records[:12])

    def inspect(self, commit):
        text = super().inspect(commit)
        # Only permit ancestors of the analysis SHA, including on-demand tool requests.
        relation = self.request('GET', f'/repos/{self.repository}/compare/{commit}...{self.sha}').json()
        if relation.get('status') not in ('ahead', 'identical'):
            raise ValueError('Commit is not an ancestor of this analysis snapshot')
        associated = self.request('GET', f'/repos/{self.repository}/commits/{commit}/pulls').json()
        return text + '\nAssociated pull requests: ' + json.dumps([{'number': p['number'], 'title': p['title'], 'url': p['html_url']} for p in associated
            if p.get('merged_at') and p['merged_at'] <= getattr(self, 'cutoff', '') and p.get('updated_at', '') <= getattr(self, 'cutoff', '')])[:4000]

    def discussion(self, kind, number, cutoff):
        number = int(number)
        if kind not in ('issue', 'pull_request') or number < 1:
            raise ValueError('Expected a repository issue or pull request')
        item = self.request('GET', f'/repos/{self.repository}/issues/{number}').json()
        comments = self.request('GET', f'/repos/{self.repository}/issues/{number}/comments?per_page=100').json()
        return json.dumps({'title': item['title'], 'body': item.get('body') if item.get('updated_at', '') <= cutoff else '[changed after snapshot]',
                           'comments': [c['body'][:4000] for c in comments if c['created_at'] <= cutoff and c.get('updated_at', '') <= cutoff]})[:16000]

    def publish(self, profile, incident, candidate):
        if digest(json.dumps({k: v for k, v in candidate.items() if k != 'hash'}, sort_keys=True)) != candidate['hash']:
            raise ValueError('Candidate content does not match approved hash')
        if self.head(profile) != candidate['base_sha']:
            raise ValueError('Upstream reference changed; revalidation and approval required')
        upstream = profile.full_name
        login = self.request('GET', '/user').json()['login']
        fork_name = login + '/' + upstream.split('/')[1]
        existing = None
        # Do not swallow errors other than a missing fork.
        try:
            existing = self.request('GET', '/repos/' + fork_name).json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                raise
        if existing is None:
            existing = self.request('POST', f'/repos/{upstream}/forks', json={'default_branch_only': False}).json()
            for _ in range(20):
                try:
                    existing = self.request('GET', '/repos/' + fork_name).json()
                    break
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code != 404:
                        raise
                    time.sleep(2)
        if fork_name != upstream and existing.get('parent', {}).get('full_name', '').lower() != upstream.lower():
            raise ValueError('The destination name is not a fork of the selected upstream')
        # Preserve original modes for forked and directly owned destinations alike.
        base = candidate['base_sha']
        commit = self.request('GET', f'/repos/{upstream}/git/commits/{base}').json()
        original_tree = self.request('GET', f'/repos/{upstream}/git/trees/{commit["tree"]["sha"]}', params={'recursive': '1'}).json()
        if original_tree.get('truncated'):
            raise ValueError('Upstream tree is too large to preserve file modes safely; download the patch')
        modes = {f['path']: f['mode'] for f in original_tree.get('tree', []) if f['type'] == 'blob'}
        tree = []
        for path, content in sorted(candidate['files'].items()):
            blob = self.request('POST', f'/repos/{fork_name}/git/blobs', json={'content': content, 'encoding': 'utf-8'}).json()
            tree.append({'path': path, 'mode': modes.get(path, '100644'), 'type': 'blob', 'sha': blob['sha']})
        new_tree = self.request('POST', f'/repos/{fork_name}/git/trees', json={'base_tree': commit['tree']['sha'], 'tree': tree}).json()['sha']
        branch = 'agent/fix/' + incident['id']
        refs = self.request('GET', f'/repos/{fork_name}/git/matching-refs/heads/{branch}').json()
        ref = next((r for r in refs if r['ref'] == 'refs/heads/' + branch), None)
        if ref:
            published = self.request('GET', f'/repos/{fork_name}/git/commits/{ref["object"]["sha"]}').json()
            if published['tree']['sha'] != new_tree or [p['sha'] for p in published['parents']] != [base]:
                raise ValueError('Repair branch contains human changes')
            sha = ref['object']['sha']
        else:
            if self.head(profile) != base:
                raise ValueError('Upstream reference changed before publication')
            sha = self.request('POST', f'/repos/{fork_name}/git/commits', json={'tree': new_tree, 'parents': [base], 'message': 'fix: ' + candidate['summary'][:100]}).json()['sha']
            self.request('POST', f'/repos/{fork_name}/git/refs', json={'ref': 'refs/heads/' + branch, 'sha': sha})
        marker = '<!-- repair-incident:' + incident['id'] + ' -->'
        prs = self.request('GET', f'/repos/{upstream}/pulls', params={'state': 'all', 'head': login + ':' + branch}).json()
        found = next((p for p in prs if marker in (p.get('body') or '')), None)
        if not found:
            if self.head(profile) != base:
                raise ValueError('Upstream reference changed before PR creation')
            body = marker + '\n' + candidate['summary'] + '\n\nBase: ' + base + '\nCandidate: ' + candidate['hash']
            body += '\n\nSandbox checks and review:\n```json\n' + json.dumps(candidate['verification'], indent=2)[:20000] + '\n```\n'
            body += candidate['review']['explanation'] + '\n\nHuman approved proposal. Production recovery has not been established.'
            found = self.request('POST', f'/repos/{upstream}/pulls', json={'title': 'fix: ' + candidate['summary'][:100], 'head': login + ':' + branch, 'base': profile.branch, 'body': body, 'draft': True}).json()
        return {'number': found['number'], 'url': found['html_url'], 'sha': sha, 'branch': branch, 'fork': fork_name, 'upstream': upstream}
