"""Read-only source inspection; migration/reconciliation run only on a DB copy."""
import argparse,hashlib,json,sqlite3,sys
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--database',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from anime_hub.database import Database
from anime_hub.scanner import scan

def digest(connection,table):
 rows=[tuple(r) for r in connection.execute('SELECT * FROM "'+table+'" ORDER BY rowid')]
 return dict(rows=len(rows),sha256=hashlib.sha256(json.dumps(rows,ensure_ascii=False,default=str).encode()).hexdigest())

source=sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True)
assert source.execute('PRAGMA quick_check').fetchone()[0]=='ok'
tables=[r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
before={table:digest(source,table) for table in tables}
copy=out/'profile'/'anime_hub.db';copy.parent.mkdir()
target=sqlite3.connect(copy);source.backup(target);target.close();source.close()
db=Database(copy);after={table:digest(db.connection,table) for table in tables}
assert before==after,'Migration altered existing table contents'
assert db.connection.execute('PRAGMA foreign_key_check').fetchall()==[]
backup=list((copy.parent/'backups').glob('pre-editions-*.db'));assert len(backup)==1
rollback=sqlite3.connect(backup[0]);assert {table:digest(rollback,table) for table in tables}==before;rollback.close()
physical=[tuple(r) for r in db.connection.execute('SELECT id,anime_id,path,watched,watched_at,resume_position_ms FROM media ORDER BY id')]
ids=[tuple(r) for r in db.connection.execute('SELECT id,identity,root_path FROM anime ORDER BY id')]
root=Path(db.setting('library_root'));available=root.is_dir()
messages=[]
scan(root,db,match_online=False,metadata_status=messages.append)
assert [tuple(r) for r in db.connection.execute('SELECT id,anime_id,path,watched,watched_at,resume_position_ms FROM media ORDER BY id')]==physical
assert [tuple(r) for r in db.connection.execute('SELECT id,identity,root_path FROM anime ORDER BY id')]==ids
report=dict(source_opened_read_only=True,source_quick_check='ok',migration_original_tables_unchanged=True,rollback_backup_verified=True,original_table_count=len(tables),anime_rows=len(ids),media_rows=len(physical),root_accessible=available,scan_completed=db.last_scan_completed,scan_status=messages[-1] if messages else '',physical_id_path_watch_resume_preserved=True,logical_titles=len(db.logical_anime_list()),edition_groups=len(db.editions.snapshot()['groups']),foreign_key_check='ok',note='DearS not present in the inspected database; representative two-edition acceptance uses isolated generated fixtures.')
db.connection.close();(out/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
