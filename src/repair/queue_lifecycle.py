"""Reversible queue cancellation and repository history visibility."""
import json
import time


class WorkCancelled(RuntimeError):
    """Stop at a safe worker boundary, without treating cancellation as failure."""


ACTIVE = {'QUEUED', 'RUNNING', 'CANCEL_REQUESTED', 'DECISION_QUEUED', 'APPROVED'}


class QueueLifecycle:
    @staticmethod
    def _archived_names(db):
        row = db.execute("SELECT body FROM kv WHERE key='archived_repositories'").fetchone()
        return set(json.loads(row[0])) if row else set()

    def repository_archived(self, name):
        with self.connect() as db:
            return name.lower() in self._archived_names(db)

    def _check_repository(self, db, name):
        if name and name.lower() in self._archived_names(db):
            raise WorkCancelled('Repository is archived; restore it before starting new work')

    def _job_repo(self, db, body):
        name = body.get('full_name') or body.get('url') or body.get('repo')
        if not name and body.get('repository_id'):
            row = db.execute('SELECT name FROM connections WHERE id=?', (body['repository_id'],)).fetchone()
            name = row[0] if row else None
        return name

    def _check_item(self, db, body):
        if body.get('archived') or body.get('status') in ('CANCELLED', 'CANCEL_REQUESTED'):
            raise WorkCancelled('Work cancelled or archived by operator')
        self._check_repository(db, self._job_repo(db, body))

    def check_active(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
            row = row or db.execute('SELECT body FROM incidents WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            self._check_item(db, json.loads(row[0]))

    @staticmethod
    def _cancel_record(db, table, body):
        if body['status'] in ACTIVE:
            body['status'] = 'CANCEL_REQUESTED' if body['status'] in ('RUNNING', 'CANCEL_REQUESTED') else 'CANCELLED'
            body['cancel_requested'] = True
            body['reason'] = 'Cancelled by operator; saved artifacts are preserved'
            db.execute(f'UPDATE {table} SET status=?,body=?,updated=? WHERE id=?',
                (body['status'], json.dumps(body), time.time(), body['id']))
            db.execute('INSERT INTO events(incident,at,kind,body) VALUES (?,?,?,?)',
                (body['id'], time.time(), 'cancellation_requested', json.dumps({'status': body['status']})))
        return body

    def cancel_job(self, identifier):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            body = json.loads(row[0])
            if body['status'] not in ACTIVE | {'CANCELLED'}:
                raise ValueError('Only queued or running work can be cancelled')
            return self._cancel_record(db, 'jobs', body)

    def archive_record(self, table, identifier, archived):
        if table not in ('jobs', 'incidents'):
            raise ValueError('Invalid history kind')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute(f'SELECT body FROM {table} WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            body = json.loads(row[0])
            if body['status'] in ACTIVE:
                raise ValueError('Cancel active work before hiding it')
            body['archived'] = archived
            db.execute(f'UPDATE {table} SET body=?,updated=? WHERE id=?', (json.dumps(body), time.time(), identifier))
            return body

    def archive_repository(self, name, archived=True):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            names = self._archived_names(db)
            if archived:
                names.add(name.lower())
            else:
                names.discard(name.lower())
            db.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('archived_repositories', json.dumps(sorted(names))))
            row = db.execute('SELECT id,body FROM connections WHERE lower(name)=lower(?)', (name,)).fetchone()
            if row:
                body = json.loads(row['body'])
                body['archived'] = archived
                if archived:
                    body['watch'] = False
                db.execute('UPDATE connections SET body=? WHERE id=?', (json.dumps(body), row['id']))
            for table in ('jobs', 'incidents'):
                for row in db.execute(f'SELECT body FROM {table}').fetchall():
                    body = json.loads(row[0])
                    if (self._job_repo(db, body) or '').lower() != name.lower():
                        continue
                    if archived:
                        self._cancel_record(db, table, body)
                    body['archived'] = archived
                    db.execute(f'UPDATE {table} SET status=?,body=?,updated=? WHERE id=?',
                        (body['status'], json.dumps(body), time.time(), body['id']))
            return {'full_name': name, 'archived': archived, 'watch': False}

    def focus_request(self, identifier):
        """Atomically preserve one selected import and archive/cancel other work."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM jobs WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            kept = json.loads(row[0])
            if kept.get('kind') != 'import' or kept['status'] != 'QUEUED':
                raise ValueError('The selected import must still be queued')
            target = kept['url'].lower()
            names = {r[0].lower() for r in db.execute('SELECT name FROM connections')}
            for table in ('jobs', 'incidents'):
                for row in db.execute(f'SELECT body FROM {table}').fetchall():
                    body = json.loads(row[0])
                    if table == 'jobs' and body['id'] == identifier:
                        continue
                    name = self._job_repo(db, body)
                    if name and name.lower() != target:
                        names.add(name.lower())
                    self._cancel_record(db, table, body)
                    body['archived'] = True
                    db.execute(f'UPDATE {table} SET status=?,body=?,updated=? WHERE id=?',
                        (body['status'], json.dumps(body), time.time(), body['id']))
            names = (names | self._archived_names(db)) - {target}
            db.execute('INSERT OR REPLACE INTO kv VALUES (?,?)', ('archived_repositories', json.dumps(sorted(names))))
            for row in db.execute('SELECT id,name,body FROM connections').fetchall():
                body = json.loads(row['body'])
                body.update(archived=row['name'].lower() != target, watch=False)
                db.execute('UPDATE connections SET body=? WHERE id=?', (json.dumps(body), row['id']))
            kept['archived'] = False
            db.execute('UPDATE jobs SET body=? WHERE id=?', (json.dumps(kept), identifier))
            return kept
