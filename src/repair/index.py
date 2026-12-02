"""Version-scoped hybrid retrieval with reciprocal-rank fusion and explicit coverage."""
import hashlib
import json
import logging
import os
import re
import sqlite3
from pathlib import Path

from .runtime import SOURCE, redact

TEXT = SOURCE | {'.md', '.txt', '.rst', '.json', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.cmake', '.c', '.cc', '.cpp', '.cxx', '.h', '.hpp', '.go', '.java', '.rs', '.rb', '.php', '.swift', '.kt', '.cs', '.sh', '.sql', '.vue', '.svelte', '.html', '.css'}
EXCLUDED = {'.git', '.venv', 'venv', 'node_modules', 'vendor', '__pycache__', 'dist', 'build', 'data'}


def execution_safe(path):
    return (not any(p in ('.git', '.venv', '__pycache__') for p in path.parts) and not any(p.startswith('.env') for p in path.parts)
            and path.name not in ('.npmrc', '.pypirc', '.netrc', 'credentials', 'id_rsa', 'id_ed25519')
            and path.suffix.lower() not in ('.pem', '.key', '.p12', '.pfx'))


def readable(path):
    return execution_safe(path) and not any(p in EXCLUDED for p in path.parts)


class OllamaEmbeddings:
    def encode(self, texts):
        import httpx
        device = os.getenv('REPAIR_EMBEDDING_DEVICE', 'auto').lower()
        if device not in ('auto', 'cpu'):
            raise ValueError('REPAIR_EMBEDDING_DEVICE must be auto or cpu')
        cpu = device == 'cpu' or getattr(self, '_cpu_fallback', False)
        # Omitted/negative num_gpu can reuse a CPU-loaded Ollama runner.
        # Request GPU layers explicitly for the embedding model only.
        body = {'model': os.getenv('REPAIR_EMBEDDING_MODEL', 'nomic-embed-text'),
                'input': [t[:6000] for t in texts], 'truncate': True,
                'options': {'num_gpu': 0 if cpu else 999}}
        url = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434') + '/api/embed'
        response = httpx.post(url, json=body, timeout=120, trust_env=False)
        if not cpu and response.status_code in (500, 503) and any(marker in response.text.lower()[:2000]
                for marker in ('out of memory', 'cuda error', 'insufficient memory', 'failed to allocate', 'unable to allocate')):
            logging.getLogger(__name__).warning('GPU embeddings unavailable; retrying on CPU for this embedding session.')
            body['options'] = {'num_gpu': 0}
            response = httpx.post(url, json=body, timeout=120, trust_env=False)
            response.raise_for_status()
            self._cpu_fallback = True
        response.raise_for_status()
        return response.json()['embeddings']


class EvidenceIndex:
    def __init__(self, path, semantic=False):
        self.path, self.semantic = str(path), semantic
        self.collections = {}
        self.coverage = {}
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS evidence USING fts5(repo UNINDEXED, sha UNINDEXED, path UNINDEXED, line UNINDEXED, content)')
            db.execute('CREATE TABLE IF NOT EXISTS evidence_metadata(repo TEXT,sha TEXT,path TEXT,body TEXT,PRIMARY KEY(repo,sha,path))')

    def collection_for(self, repo):
        if repo not in self.collections:
            import chromadb
            self.encoder = OllamaEmbeddings()
            client = chromadb.PersistentClient(path=str(Path(self.path).parent / 'vectors'))
            self.collections[repo] = client.get_or_create_collection('repo-' + hashlib.sha256(repo.encode()).hexdigest()[:20])
        return self.collections[repo]

    def vectors(self, repo, rows, check_cancel=None):
        if not self.semantic or not rows:
            return
        collection = self.collection_for(repo)
        for start in range(0, len(rows), 64):
            if check_cancel:
                check_cancel()
            batch = rows[start:start + 64]
            docs = [r[4] for r in batch]
            collection.upsert(ids=[hashlib.sha256(str(r[:4]).encode()).hexdigest() for r in batch], documents=docs,
                embeddings=self.encoder.encode(docs), metadatas=[{'repo': r[0], 'sha': r[1], 'path': r[2], 'line': r[3]} for r in batch])
            if check_cancel:
                check_cancel()

    def build(self, repo, sha, root, check_cancel=None):
        rows, files, skipped, total = [], 0, 0, 0
        for file in sorted(Path(root).rglob('*')):
            if check_cancel:
                check_cancel()
            if not file.is_file():
                continue
            total += 1
            rel = file.relative_to(root)
            if not readable(rel) or (file.suffix.lower() not in TEXT and file.name not in ('CMakeLists.txt', 'Makefile', 'Dockerfile')) or file.stat().st_size > 200000:
                skipped += 1
                continue
            content = file.read_text(encoding='utf-8', errors='replace')
            if '\x00' in content:
                skipped += 1
                continue
            files += 1
            lines = redact(content).splitlines()
            for start in range(0, len(lines), 60):
                rows.append((repo, sha, rel.as_posix(), start + 1, '\n'.join(lines[start:start + 80])))
        with sqlite3.connect(self.path) as db:
            db.execute('DELETE FROM evidence WHERE repo=? AND sha=?', (repo, sha))
            db.executemany('INSERT INTO evidence VALUES (?,?,?,?,?)', rows)
        if self.semantic and rows:
            self.collection_for(repo).delete(where={'$and': [{'repo': repo}, {'sha': sha}]})
            self.vectors(repo, rows, check_cancel)
        self.coverage = {'files_seen': total, 'files_indexed': files, 'files_excluded': skipped, 'chunks': len(rows), 'semantic': self.semantic}
        return self.coverage

    def add_records(self, repo, sha, records):
        rows = []
        with sqlite3.connect(self.path) as db:
            for item in records:
                path = item['source']
                content = redact(item['content'])[:24000]
                db.execute('DELETE FROM evidence WHERE repo=? AND sha=? AND path=?', (repo, sha, path))
                db.execute('INSERT OR REPLACE INTO evidence_metadata VALUES (?,?,?,?)', (repo, sha, path, json.dumps({k: v for k, v in item.items() if k != 'content'})))
                lines = content.splitlines()
                for start in range(0, max(1, len(lines)), 60):
                    rows.append((repo, sha, path, start + 1, '\n'.join(lines[start:start + 80])))
            db.executemany('INSERT INTO evidence VALUES (?,?,?,?,?)', rows)
        if self.semantic:
            collection = self.collection_for(repo)
            for item in records:
                collection.delete(where={'$and': [{'sha': sha}, {'path': item['source']}]})
            self.vectors(repo, rows)

    def search(self, repo, sha, queries, limit=12):
        terms = list(dict.fromkeys(re.findall(r'[A-Za-z_][A-Za-z0-9_]{2,}', ' '.join(queries))))[:30]
        rankings = []
        with sqlite3.connect(self.path) as db:
            if terms:
                rows = db.execute('SELECT path,line,content FROM evidence WHERE evidence MATCH ? AND repo=? AND sha=? ORDER BY rank LIMIT ?',
                    (' OR '.join('"' + t + '"' for t in terms), repo, sha, limit * 3)).fetchall()
            else:
                rows = []
            paths = re.findall(r'[A-Za-z0-9_./-]+\.[A-Za-z0-9]+', ' '.join(queries))
            exact = []
            for path in paths[:5]:
                exact.extend(db.execute('SELECT path,line,content FROM evidence WHERE repo=? AND sha=? AND path=? LIMIT ?', (repo, sha, path, limit)).fetchall())
            if exact:
                rankings.append((2, exact))
            if rows:
                rankings.append((1, rows))
            if self.semantic and terms:
                collection = self.collection_for(repo)
                count = collection.count()
                if count:
                    hits = collection.query(query_embeddings=self.encoder.encode([' '.join(queries)]), n_results=min(limit * 3, count), where={'sha': sha})
                    rankings.append((1, [(m['path'], m['line'], d) for m, d in zip(hits['metadatas'][0], hits['documents'][0])]))
            if not rankings:
                rankings.append((1, db.execute('SELECT path,line,content FROM evidence WHERE repo=? AND sha=? LIMIT ?', (repo, sha, limit)).fetchall()))
            results = {}
            for weight, ranked in rankings:
                seen = set()
                for rank, (path, line, content) in enumerate(ranked, 1):
                    key = f'{path}:{line}'
                    if key in seen:
                        continue
                    seen.add(key)
                    if key not in results:
                        meta = db.execute('SELECT body FROM evidence_metadata WHERE repo=? AND sha=? AND path=?', (repo, sha, path)).fetchone()
                        extra = json.loads(meta[0]) if meta else {}
                        results[key] = {**extra, 'source': key, 'sha': sha, 'content': content, 'score': 0, 'line_start': line, 'line_end': line + len(content.splitlines()) - 1}
                    results[key]['score'] += weight / (60 + rank)
        return sorted(results.values(), key=lambda item: (-item['score'], item['source']))[:limit]
