"""Transactional local job queue and audit store; one worker owns a process lock."""
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from .models import RepositoryProfile
from .queue_lifecycle import QueueLifecycle, WorkCancelled


class Store(QueueLifecycle):
    def __init__(self, path, workflow_version=2):
        self.path = str(path)
        self.workflow_version = workflow_version
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        backup = Path(str(path) + '.v1-backup')
        if Path(path).exists() and not backup.exists():
            with self.connect() as original:
                if original.execute('PRAGMA user_version').fetchone()[0] < 2 and original.execute("SELECT name FROM sqlite_master WHERE name='incidents'").fetchone():
                    destination = sqlite3.connect(str(backup))
                    try:
                        original.backup(destination)
                    finally:
                        destination.close()
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS repos(name TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS incidents(
              id TEXT PRIMARY KEY, dedup TEXT UNIQUE, repo TEXT NOT NULL,
              status TEXT NOT NULL, body TEXT NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS events(
              seq INTEGER PRIMARY KEY AUTOINCREMENT, incident TEXT NOT NULL,
              at REAL NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS usage(day TEXT PRIMARY KEY, calls INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS memory(id TEXT PRIMARY KEY, repo TEXT NOT NULL, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS deployments(id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY, incident TEXT NOT NULL);
            """)
        self.upgrade_v3()

    def upgrade_v3(self):
        with self.connect() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version < 3:
                backup = sqlite3.connect(self.path + '.v2-backup')
                try:
                    db.backup(backup)
                finally:
                    backup.close()
            db.executescript('''
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, kind TEXT NOT NULL, status TEXT NOT NULL, body TEXT NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS connections(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, body TEXT NOT NULL);
                PRAGMA user_version=3;
            ''')
            for row in db.execute('SELECT id,repo,body FROM incidents').fetchall():
                item = json.loads(row['body'])
                if 'profile_snapshot' not in item:
                    profile = db.execute('SELECT body FROM repos WHERE name=?', (row['repo'],)).fetchone()
                    if profile:
                        item['profile_snapshot'] = json.loads(profile[0])
                        db.execute('UPDATE incidents SET body=? WHERE id=?', (json.dumps(item), row['id']))

    def save_connection(self, body):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            body = dict(body)
            body['archived'] = body['full_name'].lower() in self._archived_names(db)
            if body['archived']:
                body['watch'] = False
            db.execute('INSERT OR REPLACE INTO connections VALUES (?,?,?)', (body['id'], body['full_name'], json.dumps(body)))
        return body

    def connections(self, *, include_archived=True):
        with self.connect() as db:
            return [body for r in db.execute('SELECT body FROM connections ORDER BY name')
                for body in [json.loads(r[0])] if include_archived or not body.get('archived')]

    def connection(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT body FROM connections WHERE id=? OR name=?', (identifier, identifier)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return json.loads(row[0])

    def create_job(self, kind, body, dedup=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_item(db, body)
            if body.get('parent_job_id'):
                parent = db.execute('SELECT body FROM jobs WHERE id=?', (body['parent_job_id'],)).fetchone()
                if parent:
                    self._check_item(db, json.loads(parent[0]))
            if dedup:
                row = db.execute("SELECT body FROM jobs WHERE json_extract(body,'$.dedup')=?", (dedup,)).fetchone()
                if row:
                    return json.loads(row[0])
            item = {'id': uuid.uuid4().hex, 'kind': kind, 'status': 'QUEUED', 'created': time.time(), **body}
            if dedup:
                item['dedup'] = dedup
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?)', (item['id'], kind, item['status'], json.dumps(item), time.time()))
        return item

    def job(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return json.loads(row[0])

    def jobs(self, kind=None, *, include_archived=True):
        with self.connect() as db:
            rows = db.execute('SELECT body FROM jobs WHERE (? IS NULL OR kind=?) ORDER BY updated DESC', (kind, kind)).fetchall()
        return [body for r in rows for body in [json.loads(r[0])] if include_archived or not body.get('archived')]

    def update_job(self, identifier, **changes):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            body = json.loads(row[0])
            if body.get('status') in ('CANCEL_REQUESTED', 'CANCELLED') and changes.get('status') != 'CANCELLED' and set(changes) != {'elapsed_seconds'}:
                raise WorkCancelled('Job was cancelled by operator')
            body.update(changes)
            db.execute('UPDATE jobs SET status=?,body=?,updated=? WHERE id=?', (body['status'], json.dumps(body), time.time(), identifier))
        return body

    def claim_job(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT id,body FROM jobs WHERE status='QUEUED' AND COALESCE(json_extract(body,'$.archived'),0)=0 ORDER BY updated LIMIT 1").fetchone()
            if row is None:
                return None
            body = json.loads(row['body']) | {'status': 'RUNNING'}
            db.execute('UPDATE jobs SET status=?,body=? WHERE id=?', ('RUNNING', json.dumps(body), row['id']))
        return body

    def connect(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        return db

    def profiles(self):
        with self.connect() as db:
            return [RepositoryProfile.model_validate_json(r[0]) for r in db.execute("SELECT body FROM repos")]

    def profile(self, name):
        return next((p for p in self.profiles() if p.full_name == name), None)

    def save_profile(self, profile):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO repos VALUES (?,?)", (profile.full_name, profile.model_dump_json()))

    def get(self, key, default=None):
        with self.connect() as db:
            row = db.execute("SELECT body FROM kv WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def put(self, key, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (key, json.dumps(value)))

    def enqueue(self, repo, sha, trigger, dedup, details, *, workflow_version=None):
        profile = self.profile(repo)
        version = workflow_version or (3 if profile and profile.policy_version >= 3 else self.workflow_version)
        incident = {"id": uuid.uuid4().hex, "repo": repo, "sha": sha, "trigger": trigger, "details": details,
                    "status": "QUEUED", "model_calls": 0, "attempts": 0,
                    "workflow_version": version}
        if profile:
            incident['profile_snapshot'] = profile.model_dump()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self._check_repository(db, repo)
            parent_id = details.get('analysis_id')
            if parent_id:
                parent = db.execute('SELECT body FROM jobs WHERE id=?', (parent_id,)).fetchone()
                if parent:
                    self._check_item(db, json.loads(parent[0]))
            db.execute("INSERT OR IGNORE INTO incidents VALUES (?,?,?,?,?,?)",
                       (incident["id"], dedup, repo, "QUEUED", json.dumps(incident), time.time()))
            row = db.execute("SELECT body FROM incidents WHERE dedup=?", (dedup,)).fetchone()
        return json.loads(row[0])

    def incident(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT body FROM incidents WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise KeyError(identifier)
        return json.loads(row[0])

    def incidents(self, *, include_archived=True):
        with self.connect() as db:
            return [body for r in db.execute("SELECT body FROM incidents ORDER BY updated DESC")
                for body in [json.loads(r[0])] if include_archived or not body.get('archived')]

    def update(self, identifier, **changes):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM incidents WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            body = json.loads(row[0])
            if body.get('status') in ('CANCEL_REQUESTED', 'CANCELLED') and changes.get('status') != 'CANCELLED':
                raise WorkCancelled('Investigation was cancelled by operator')
            body.update(changes)
            db.execute("UPDATE incidents SET status=?,body=?,updated=? WHERE id=?",
                       (body["status"], json.dumps(body), time.time(), identifier))
        return body

    def claim(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT id FROM incidents WHERE status='QUEUED' AND COALESCE(json_extract(body,'$.archived'),0)=0 ORDER BY updated LIMIT 1").fetchone()
            if not row:
                return None
            body = json.loads(db.execute("SELECT body FROM incidents WHERE id=?", (row[0],)).fetchone()[0])
            body["status"] = "RUNNING"
            db.execute("UPDATE incidents SET status='RUNNING',body=? WHERE id=?", (json.dumps(body), row[0]))
            return body

    def recover(self):
        for job in self.jobs():
            if job['status'] == 'CANCEL_REQUESTED':
                self.update_job(job['id'], status='CANCELLED', stage='cancelled')
            elif job['status'] == 'RUNNING':
                self.update_job(job['id'], status='QUEUED')
        for incident in self.incidents():
            if incident['status'] == 'CANCEL_REQUESTED':
                self.update(incident['id'], status='CANCELLED')
            elif incident["status"] == "RUNNING":
                self.update(incident["id"], status="QUEUED")

    def event(self, identifier, kind, body):
        with self.connect() as db:
            db.execute("INSERT INTO events(incident,at,kind,body) VALUES (?,?,?,?)",
                       (identifier, time.time(), kind, json.dumps(body)))

    def events(self, identifier, after=0, limit=500):
        with self.connect() as db:
            return [dict(r) | {"body": json.loads(r["body"])} for r in db.execute(
                "SELECT * FROM events WHERE incident=? AND seq>? ORDER BY seq LIMIT ?", (identifier, after, limit))]

    def reserve_call(self, identifier, daily_limit):
        day = time.strftime("%Y-%m-%d", time.gmtime())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute('SELECT body FROM incidents WHERE id=?', (identifier,)).fetchone()
            table = 'incidents' if row else 'jobs'
            row = row or db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            body = json.loads(row[0])
            self._check_item(db, body)
            row = db.execute("SELECT calls FROM usage WHERE day=?", (day,)).fetchone()
            used = row[0] if row else 0
            default_limit = {1: 20, 2: 32, 3: 64}[body.get('workflow_version', 1)]
            if body["model_calls"] >= body.get("model_call_limit", default_limit) or used >= daily_limit:
                raise RuntimeError("Model budget exhausted; operator retry required")
            body["model_calls"] += 1
            db.execute("INSERT OR REPLACE INTO usage VALUES (?,?)", (day, used + 1))
            db.execute('UPDATE ' + table + ' SET body=? WHERE id=?', (json.dumps(body), identifier))

    def run_record(self, identifier):
        try:
            return self.incident(identifier)
        except KeyError:
            return self.job(identifier)

    def update_run(self, identifier, **changes):
        try:
            self.incident(identifier)
        except KeyError:
            return self.update_job(identifier, **changes)
        return self.update(identifier, **changes)

    def queue_decision(self, identifier, decision):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body FROM incidents WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            body = json.loads(row[0])
            if body["status"] != "AWAITING_APPROVAL":
                raise ValueError("Incident is not awaiting approval")
            candidate = body["candidate"]
            if decision.candidate_hash != candidate["hash"] or decision.base_sha != candidate["base_sha"]:
                raise ValueError("Stale candidate approval")
            body["status"] = "DECISION_QUEUED"
            db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", ("decision:" + identifier, decision.model_dump_json()))
            db.execute("UPDATE incidents SET status=?,body=?,updated=? WHERE id=?", (body["status"], json.dumps(body), time.time(), identifier))

    def remember(self, identifier):
        incident = self.incident(identifier)
        if incident["status"] not in ("LOCAL_PATCH_READY", "PATCH_READY", "PR_OPEN", "MERGED", "POST_MERGE_VERIFIED"):
            raise ValueError("Only verified, human-approved outcomes may enter successful memory")
        record = {"id": identifier, "commit": incident["sha"], "incident": incident["details"],
                  "summary": incident["candidate"]["summary"], "diff": incident["candidate"]["diff"],
                  "outcome": incident["status"], "candidate_hash": incident["candidate"]["hash"]}
        record['milestones'] = {'sandbox_verified': True, 'human_approved': True,
                                'published': incident['status'] in ('PR_OPEN', 'MERGED', 'POST_MERGE_VERIFIED'),
                                'merged': incident['status'] in ('MERGED', 'POST_MERGE_VERIFIED'),
                                'post_merge_checks_passed': incident['status'] == 'POST_MERGE_VERIFIED',
                                'recovery_confirmed': False}
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO memory VALUES (?,?,?)", (identifier, incident["repo"], json.dumps(record)))

    def memories(self, repo):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT body FROM memory WHERE repo=?", (repo,))]

    def deployment(self, identifier):
        with self.connect() as db:
            row = db.execute("SELECT body FROM deployments WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise KeyError(identifier)
        return json.loads(row[0])

    def deployments(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute("SELECT body FROM deployments")]

    def save_deployment(self, body):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO deployments VALUES (?,?)", (body["id"], json.dumps(body)))

    def patch_deployment(self, identifier, changes):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM deployments WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            body = json.loads(row[0])
            body.update(changes)
            db.execute('UPDATE deployments SET body=? WHERE id=?', (json.dumps(body), identifier))
            return body

    def runtime_incident(self, event):
        from .models import digest
        from .runtime import redact
        deployment = self.deployment(event.deployment_id)
        if not deployment.get("active") or event.commit != deployment["commit"]:
            raise ValueError("Event does not match an active registered deployment")
        signature = digest(json.dumps([deployment["repo"], event.commit, event.error_type, event.location]))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            self._check_repository(db, deployment['repo'])
            delivered = db.execute("SELECT incident FROM deliveries WHERE id=?", (event.deployment_id + ':' + event.event_id,)).fetchone()
            if delivered:
                return self.incident(delivered[0])
            rows = db.execute("SELECT body FROM incidents WHERE repo=? ORDER BY updated DESC", (deployment["repo"],)).fetchall()
            active = next((json.loads(r[0]) for r in rows if json.loads(r[0]).get("signature") == signature
                           and json.loads(r[0])["status"] in ("QUEUED", "RUNNING", "AWAITING_APPROVAL", "DECISION_QUEUED", "APPROVED")), None)
            if active:
                active["occurrences"] = active.get("occurrences", 1) + 1
                active["last_seen"] = event.timestamp
                db.execute("UPDATE incidents SET body=?,updated=? WHERE id=?", (json.dumps(active), time.time(), active["id"]))
                body = active
            else:
                profile = RepositoryProfile.model_validate(deployment['profile_snapshot']) if deployment.get('profile_snapshot') else self.profile(deployment['repo'])
                version = 3 if profile and profile.policy_version >= 3 else 2
                if version == 3 and profile.snapshot_sha != event.commit:
                    raise ValueError('Runtime source requires the prepared exact commit profile')
                body = {"id": uuid.uuid4().hex, "repo": deployment["repo"], "sha": event.commit, "trigger": "runtime",
                        "details": {k: redact(v) if isinstance(v, str) else v for k, v in event.model_dump().items()}, "status": "QUEUED", "model_calls": 0,
                        "attempts": 0, "workflow_version": version, "signature": signature, "occurrences": 1, "last_seen": event.timestamp}
                if profile:
                    body['profile_snapshot'] = profile.model_dump()
                db.execute("INSERT INTO incidents VALUES (?,?,?,?,?,?)", (body["id"], uuid.uuid4().hex, body["repo"], body["status"], json.dumps(body), time.time()))
            db.execute("INSERT INTO deliveries VALUES (?,?)", (event.deployment_id + ':' + event.event_id, body["id"]))
            return body


@contextmanager
def worker_lock(path):
    """OS lock is released on process death; no stale lease can run a second worker."""
    handle = open(path, "a+b")  # noqa: SIM115 -- released in finally across the yielded process lock
    try:
        handle.seek(0)
        if handle.read(1) == b"":
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if __import__("os").name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        handle.close()
