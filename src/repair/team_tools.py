"""Validated evidence tools. Models choose actions but cannot choose shell commands."""
import json
import re
import subprocess
from pathlib import Path

from .models import digest
from .runtime import redact, target
from .team_models import EvidenceRecord, ToolObservation


def evidence(source, kind, content, commit):
    content = redact(content)
    return EvidenceRecord(id=digest(source + commit + content)[:20], source=source, kind=kind, content=content[:16000], commit=commit)


def source_kind(source):
    if source.startswith('incident:'):
        return 'incident'
    if source.startswith(('history:', 'pull_request:', 'issue:')):
        return 'history'
    return 'documentation' if source.split(':')[0].endswith(('.md', '.txt')) else 'code'


class TeamTools:
    def __init__(self, service, profile, baseline, sha):
        self.service, self.profile, self.baseline, self.sha = service, profile, Path(baseline), sha

    def execute(self, action):
        rows = []
        try:
            if action.action in ("search_code", "search_docs"):
                hits = self.service.index.search(self.profile.full_name, self.sha, [action.query], limit=8)
                for hit in hits:
                    kind = source_kind(hit['source'])
                    if action.action == "search_docs" and kind != "documentation":
                        continue
                    rows.append(evidence(hit["source"], kind, hit["content"], self.sha))
            elif action.action == "read_source":
                path = target(self.baseline, action.path)
                if path.stat().st_size > 200000 or path.suffix not in (".py", ".js", ".ts", ".tsx", ".jsx", ".md", ".txt"):
                    raise ValueError("Unsupported evidence file")
                lines = path.read_text(encoding="utf-8").splitlines()
                rows = [evidence(f"{action.path}:{action.line}", "code", '\n'.join(lines[action.line - 1:action.line + 79]), self.sha)]
            elif action.action in ("search_history", "inspect_commit"):
                source = self.service.source_for(self.profile)
                if action.action == "inspect_commit":
                    text = source.inspect(action.commit)
                else:
                    text = source.history(action.query)
                rows = [evidence("history:" + (action.commit or self.sha), "history", text, self.sha)]
                self.service.index.add_records(self.profile.full_name, self.sha, [r.model_dump() for r in rows])
            elif action.action == "search_incidents":
                terms = re.findall(r"\w+", action.query.lower())
                for memory in self.service.store.memories(self.profile.full_name):
                    text = json.dumps(memory)
                    if not terms or any(t in text.lower() for t in terms):
                        rows.append(evidence("incident:" + memory["id"], "incident", text, memory["commit"]))
            elif action.action == "run_check":
                package = self.profile.packages[action.package_index]
                result = self.service.runner.execute(self.baseline, package, package.checks[action.check_index])
                from .adapters import failure_excerpt
                value = result.model_dump()
                value['output'] = failure_excerpt(value['output'])
                rows = [evidence(f"experiment:{action.package_index}:{action.check_index}", "experiment", json.dumps(value), self.sha)]
        except (ValueError, OSError, AttributeError, IndexError, RuntimeError, subprocess.SubprocessError) as exc:
            return ToolObservation(action=action, error=redact(str(exc)))
        return ToolObservation(action=action, evidence=rows[:8])


class PublicTeamTools(TeamTools):
    def execute(self, action):
        from pathlib import PurePosixPath

        from .index import TEXT, readable
        try:
            if action.action == 'run_diagnostic':
                return self.diagnostic(action)
            if action.action == 'read_discussion':
                match = re.fullmatch(r'(issue|pull_request):([1-9][0-9]*)', action.query)
                if not match:
                    raise ValueError('Use issue:NUMBER or pull_request:NUMBER observed in retrieved evidence')
                kind, number = match.groups()
                source = self.service.source_for(self.profile)
                cutoff = getattr(source, 'cutoff', '') or source.request('GET', f'/repos/{self.profile.full_name}/commits/{self.sha}').json()['commit']['committer']['date']
                content = source.discussion(kind, int(number), cutoff)
                return ToolObservation(action=action, evidence=[evidence(action.query, 'history', content, self.sha)])
            if action.action == 'read_source':
                path = PurePosixPath(action.path)
                if path.is_absolute() or '..' in path.parts or '\\' in action.path or ':' in action.path or not readable(path):
                    raise ValueError('Unsupported or protected evidence path')
                file = self.baseline / action.path
                if not file.resolve().is_relative_to(self.baseline.resolve()) or file.is_symlink() or file.stat().st_size > 200000:
                    raise ValueError('Evidence path escapes source or exceeds size limit')
                if file.suffix not in TEXT and file.name not in ('CMakeLists.txt', 'Makefile', 'Dockerfile'):
                    raise ValueError('Unsupported evidence file')
                lines = file.read_text(encoding='utf-8').splitlines()
                item = evidence(f'{action.path}:{action.line}', source_kind(action.path), '\n'.join(lines[action.line - 1:action.line + 79]), self.sha)
                if self.profile.source in ('github', 'github_public'):
                    item.url = f'https://github.com/{self.profile.full_name}/blob/{self.sha}/{action.path}#L{action.line}'
                item.line_start, item.line_end = action.line, min(action.line + 79, len(lines))
                return ToolObservation(action=action, evidence=[item])
        except (OSError, ValueError, RuntimeError, SyntaxError, subprocess.SubprocessError) as exc:
            return ToolObservation(action=action, error=redact(str(exc)))
        result = super().execute(action)
        if not result.error and action.action in ('search_code', 'search_docs'):
            for item in result.evidence:
                path, _, line = item.source.rpartition(':')
                if self.profile.source in ('github', 'github_public') and not path.startswith(('history:', 'issue:', 'pull_request:', 'incident:')):
                    item.url = f'https://github.com/{self.profile.full_name}/blob/{self.sha}/{path}#L{line}'
        return result

    def diagnostic(self, action):
        import shutil

        from .adapters import classify_execution, test_command, test_paths
        from .models import Edit
        from .runtime import apply_edits
        if not action.test_code.strip() or action.package_index >= len(self.profile.packages):
            raise ValueError('Select a registered package and supply a concise diagnostic test')
        package = self.profile.packages[action.package_index]
        if not package.prepared or self.profile.policy_version < 3:
            raise ValueError('Diagnostic programs require a prepared v3 adapter environment')
        key = 'diagnostic:' + digest(self.profile.full_name + self.sha + action.model_dump_json())
        cached = self.service.store.get(key)
        if cached is None:
            identifier = digest(key)[:24]
            root = self.service.root / 'diagnostics' / identifier
            if not root.exists():
                shutil.copytree(self.baseline, root)
            path = test_paths(package)[2]
            file = Path(path)
            name = file.name.replace('.test.', '_probe_' + identifier[:8] + '.test.') if '.test.' in file.name else file.stem + '_probe_' + identifier[:8] + file.suffix
            path = (file.parent / name).as_posix()
            destination = target(root, path)
            if not destination.exists():
                apply_edits(root, [Edit(path=path, after=action.test_code)], self.profile, tests_only=True)
            elif destination.read_text(encoding='utf-8') != action.test_code:
                raise ValueError('Diagnostic artifact content changed')
            result = self.service.runner.execute(root, package, test_command(package, path)).model_dump()
            cached = {'test_path': path, 'test_code': action.test_code, 'execution': result,
                      'classification': classify_execution(result, package), 'image_digest': package.image,
                      'scope': 'New diagnostic test in an isolated copy. Original repository files were not edited.'}
            self.service.store.put(key, cached)
        return ToolObservation(action=action, evidence=[evidence('experiment:' + digest(key)[:20], 'experiment', json.dumps(cached), self.sha)])
