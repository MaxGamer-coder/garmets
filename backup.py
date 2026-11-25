"""Create a checked SQLite backup or restore one while the server is stopped."""
from pathlib import Path
import sqlite3, datetime, argparse, os, tempfile
root=Path(__file__).resolve().parent
source=root/'store.sqlite3'
folder=root/'backups'
def check(path):
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as con:
        if con.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise RuntimeError('Database integrity check failed')
        tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'products','orders','config'}<=tables:raise RuntimeError('Not an Other Garments database')
def backup():
    if not source.is_file():raise SystemExit('Run server.py first')
    folder.mkdir(exist_ok=True)
    path=folder/('store-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite3')
    with sqlite3.connect(source) as a, sqlite3.connect(path) as b:a.backup(b)
    check(path);print('Verified backup saved:',path);return path
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--restore',type=Path);p.add_argument('--server-stopped',action='store_true');args=p.parse_args()
    if not args.restore:backup()
    else:
        if not args.server_stopped:raise SystemExit('Stop server.py and mail_tools.py first, then pass --server-stopped.')
        path=args.restore.resolve();check(path)
        if path==source:raise SystemExit('Select a separate backup file.')
        if source.exists():backup()
        fd,tmp=tempfile.mkstemp(prefix='restore-',suffix='.sqlite3',dir=root);os.close(fd)
        try:
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as a, sqlite3.connect(tmp) as b:a.backup(b)
            check(Path(tmp));
            if any(Path(str(source)+s).exists() for s in ('-wal','-shm','-journal')):raise RuntimeError('Database sidecar files exist; stop all database users and resolve before restoration.')
            os.replace(tmp,source); print('Restored:',path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
