import subprocess

from src.repair.local_repository import LocalRepository
from src.repair.models import Package, RepositoryProfile


def test_local_publication_preserves_checkout_and_reconciles_branch(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    def git(*args):
        return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=True).stdout.strip()
    git('init', '-b', 'main')
    (root / 'app.py').write_text('x = 1\n', encoding='utf-8')
    git('add', '.')
    git('-c', 'user.name=Test', '-c', 'user.email=test@localhost', 'commit', '-m', 'baseline')
    profile = RepositoryProfile(source='local', full_name='own/repo', local_root=str(root), installation_id=1,
        allowed_paths=['.'], packages=[Package(language='python', image='test', checks=[['pytest']], test_paths=['tests'])])
    source = LocalRepository(profile)
    base = source.head(profile)
    candidate = {'base_sha': base, 'files': {'app.py': 'x = 2 # café\n'}, 'hash': 'candidate'}
    published = source.publish(profile, {'id': 'a' * 32}, candidate)
    assert source.head(profile) == base
    assert (root / 'app.py').read_text() == 'x = 1\n'
    assert source.publish(profile, {'id': 'a' * 32}, candidate)['sha'] == published['sha']
    assert 'x = 2' in git('show', published['sha'] + ':app.py')


def test_schema_upgrade_backs_up_old_incidents_and_retains_v1_default(tmp_path):
    import json
    import sqlite3

    from src.repair.store import Store
    path = tmp_path / 'old.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE incidents(id TEXT PRIMARY KEY,dedup TEXT UNIQUE,repo TEXT,status TEXT,body TEXT,updated REAL)')
        db.execute('INSERT INTO incidents VALUES (?,?,?,?,?,?)', ('old', 'old', 'a/b', 'AWAITING_APPROVAL', json.dumps({'id': 'old', 'status': 'AWAITING_APPROVAL'}), 0))
    store = Store(path)
    assert store.incident('old')['status'] == 'AWAITING_APPROVAL'
    assert 'workflow_version' not in store.incident('old')
    assert (tmp_path / 'old.sqlite.v1-backup').exists()
