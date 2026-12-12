"""Local, previewed library repairs. No network calls, media writes or row deletion."""
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

from .parser import VIDEO_EXTS, parse_title
from .reconciliation import inventory, artwork_status, within
from .scan_state import safe_json, source_state, path_key

BONUS_VIDEO=re.compile(r'(?i)(?<![a-z0-9])(?:NCOP|NCED|creditless|opening|ending|trailer|preview|PV|CM|menu)(?:\d+)?(?![a-z])')

def bonus_video(path):return bool(BONUS_VIDEO.search(Path(path).stem.replace('_',' ')))

def primary_source(row):
    hint=parse_title(row.get('source_folder_name') or Path(row['root_path']).name).format_hint
    item=safe_json(row['metadata_json'])
    return hint not in {'OVA','SPECIAL','MOVIE','PICTURE_DRAMA'} and item.get('format') not in {'OVA','SPECIAL','MOVIE'}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS library_extra_owners (
 source_id INTEGER PRIMARY KEY REFERENCES anime(id), owner_id INTEGER NOT NULL REFERENCES anime(id),
 role TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(source_id<>owner_id));
CREATE TABLE IF NOT EXISTS library_repair_history (
 id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL, action TEXT NOT NULL,
 evidence TEXT NOT NULL, created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
'''

def migrate(db):
    if not db.connection.execute("SELECT 1 FROM sqlite_master WHERE name='library_extra_owners'").fetchone() and db.connection.execute('SELECT 1 FROM anime LIMIT 1').fetchone():
        from .scan_state import backup
        backup(db,'pre-library-integrity')
    db.connection.executescript(SCHEMA)


@lru_cache(maxsize=2048)
def family_title(value):
    """Exact family evidence only, never prefix/substring similarity."""
    p=parse_title(value)
    text=p.title
    text=re.sub(r'(?i)\s*[-+:]?\s*\b(?:season\s*\d+|\d+(?:st|nd|rd|th)\s+(?:season|semester)|part\s*\d+|cour\s*\d+|[IVX]+|[2-9]|OVA|OAD|OVAs|OADs|specials?|extras?|movie|movies|extra class)\b\s*$', '',text)
    # A second suffix may precede a trailing OVA marker.
    text=re.sub(r'(?i)\s*[-+:]?\s*\b(?:extra class|specials?|extras?|OVAs?|OADs?)\s*$','',text)
    return ''.join(c for c in text.casefold() if c.isalnum())


def bundle_key(row):
    """A named physical multi-release bundle is evidence beyond a title prefix."""
    return _bundle_path(row['root_path'])

@lru_cache(maxsize=1024)
def _bundle_path(value):
    path=Path(value)
    for parent in list(path.parents)[:3]:
        if re.search(r'(?i)\b(?:complete|collection|franchise)\b|(?:S\d+|season\s*\d+)\s*\+|\+\s*(?:OVA|movie|special)',parent.name):
            return path_key(parent)
    return None


def manual_groups(db, rows):
    """Read manual memberships once, including the existing edition projection."""
    groups={}
    logical={r['id'] for r in rows}
    scope=db.anime_scope(rows[0],fresh=False) if rows else 'normal'
    stored=list(db.connection.execute('SELECT fi.*,f.name FROM franchise_items fi JOIN franchises f ON f.id=fi.franchise_id ORDER BY fi.sort_order,fi.anime_id'))
    editions=list(db.connection.execute('SELECT e.*,f.name FROM edition_franchises e JOIN franchises f ON f.id=e.franchise_id ORDER BY e.sort_order,e.group_id'))
    blocked={r['franchise_id'] for r in stored if db.anime_scope(r['anime_id'])!=scope}
    blocked.update(r['franchise_id'] for r in editions if db.anime_scope(-r['group_id'])!=scope)
    for r in stored:
        if r['franchise_id'] in blocked:continue
        identifier=db.editions.logical_id(r['anime_id'])
        if identifier in logical:
            g=groups.setdefault(r['franchise_id'],{'name':r['name'],'ids':[]})
            if identifier not in g['ids']:g['ids'].append(identifier)
    for r in editions:
        if r['franchise_id'] in blocked:continue
        if -r['group_id'] in logical:groups.setdefault(r['franchise_id'],{'name':r['name'],'ids':[]})['ids'].append(-r['group_id'])
    return list(groups.values())


def _evidence(db, row):
    snapshot=inventory(Path(row['root_path']))
    files=sorted((p,v) for p,v in snapshot.items())
    state=source_state(db,row['id'])
    media=[tuple(r) for r in db.connection.execute('SELECT id,anime_id,path,kind,present,file_identity FROM media WHERE anime_id=? ORDER BY id',(row['id'],))]
    return hashlib.sha256(json.dumps([dict(row),state,files,media],sort_keys=True).encode()).hexdigest(), snapshot


def preview(db,scope='normal'):
    if scope not in {'normal','restricted'} or (scope=='restricted' and db.setting('restricted_unlocked','0')!='1'):
        raise ValueError('Unlock the requested workspace first.')
    rows=[dict(r) for r in db.anime_list() if db.anime_scope(r,fresh=False)==scope]
    states={r['anime_id']:dict(r) for r in db.connection.execute('SELECT * FROM scan_sources')}
    mapped={r['source_id'] for r in db.connection.execute('SELECT source_id FROM library_extra_owners')}
    result=[];by_remote={}
    for row in rows:
        aid=row['id'];path=Path(row['root_path']);s=states.get(aid,{})
        entry={'source_id':aid,'title':row['title'],'path':str(path),'category':'unchanged','action':'none','reason':'No demonstrated structural problem.'}
        if row['anilist_id']:by_remote.setdefault(row['anilist_id'],[]).append(row)
        try:
            fingerprint,snapshot=_evidence(db,row)
        except OSError:
            result.append({**entry,'category':'review','reason':'Source unavailable or unreadable; retain all records. No cleanup proposed.'});continue
        entry['fingerprint']=fingerprint
        videos=[Path(p) for p in snapshot if Path(p).suffix.lower() in VIDEO_EXTS]
        playable_owner=[r for r in rows if r['id']!=aid and r.get('episode_count') and primary_source(r) and (within(path,r['root_path']) or (Path(r['root_path']).parent==path.parent and (family_title(r['title'])==family_title(row['title']) or (not videos and bundle_key(row) and bundle_key(row)==bundle_key(r)))))]
        # Prefer the nearest actual enclosing release. Shared bundle assets are ambiguous.
        enclosing=[r for r in playable_owner if within(path,r['root_path'])]
        owners=sorted(enclosing,key=lambda r:len(r['root_path']),reverse=True)[:1] if enclosing else playable_owner
        protected=bool(s.get('locked') or db.editions.group(aid) or db.anime_franchise(aid) or db.connection.execute("SELECT 1 FROM media m JOIN overrides o ON o.path=m.path WHERE m.anime_id=? AND o.kind='episode'",(aid,)).fetchone())
        if not videos:
            entry.update(category='review' if protected else 'safe',action='retire_nonmedia' if not protected else 'none',reason='Readable source contains no anime video. Hide its card reversibly; preserve all rows and assets.'+(' A manual identity/group protects this entry.' if protected else ''))
            entry['owner_candidates']=[r['id'] for r in owners]
        elif not row['anilist_id'] and not protected and aid not in mapped:
            # Only unmistakable technical bonus files qualify automatically. Story
            # specials, OVAs, picture dramas and generic numbered videos do not.
            if all(bonus_video(p) for p in videos):
                entry.update(category='safe' if len(owners)==1 else 'review',action='attach_extras' if len(owners)==1 else 'none',reason='Only credit/promotional/menu videos; '+('one supported local owner.' if len(owners)==1 else 'choose an owner after reviewing the layout.'),owner_candidates=[r['id'] for r in owners])
                if len(owners)==1:
                    try:entry['owner_id']=owners[0]['id'];entry['owner_fingerprint']=_evidence(db,owners[0])[0]
                    except OSError:entry.update(category='review',action='none',reason='Possible owner unavailable; retain all mappings.')
            elif not row['anilist_id']:
                entry.update(category='review',reason='Unidentified playable release; retain its identity. Review catalog match and standalone special/OVA ownership.')
        item=safe_json(row['metadata_json']);entry['artwork']=artwork_status(item)
        if s.get('locked'):entry['manual_protected']=True
        if s.get('state')=='Needs Review':entry['metadata_review']=True
        result.append(entry)
    for remote,members in by_remote.items():
        if len(members)<2:continue
        paths={path_key(r['root_path']) for r in members}
        ids={r['id'] for r in members}
        signatures={r['id']:{x[0] for x in db.connection.execute('SELECT file_identity FROM media WHERE anime_id=? AND file_identity IS NOT NULL',(r['id'],))} for r in members}
        overlap=any(signatures[a]&signatures[b] for a in ids for b in ids if a<b)
        reason='Duplicate physical source references' if len(paths)<len(members) or overlap else 'Distinct physical releases sharing metadata; potential alternate editions or incorrect match'
        for e in result:
            if e['source_id'] in ids:e['duplicate_review']=reason+'; retained without merging or deleting.'
    from .library_franchises import build_franchises
    groups=build_franchises(rows,scope=scope,manual=manual_groups(db,rows))
    grouped={i:g for g in groups for i in g.local_ids}
    for e in result:
        g=grouped.get(e['source_id'])
        e['franchise']=g.name if g else None
        e['grouping_reason']=g.provenance.get(e['source_id'],[]) if g else ['No supported local franchise relationship; keep this release independent.']
    return {'schema':1,'scope':scope,'entries':result,'counts':{k:sum(e['category']==k for e in result) for k in ('safe','review','unchanged')}}


def apply(db,plan,source_ids,owner_choices=None):
    """Apply only selected safe actions, with fresh evidence and an on-disk backup."""
    if db.connection.in_transaction:raise ValueError('Finish other library changes before repairing.')
    # Reserve the writer before revalidation/backup: scanner, metadata and LAN
    # writers must not change ownership after the fresh preview was checked.
    with db.connection:
        db.connection.execute('BEGIN IMMEDIATE')
        return _apply_locked(db,plan,set(source_ids),owner_choices)


def _apply_locked(db,plan,source_ids,owner_choices):
    fresh=preview(db,plan['scope']);by_id={e['source_id']:e for e in fresh['entries']}
    chosen=[e for e in plan['entries'] if e['source_id'] in source_ids]
    owner_choices=owner_choices or {}
    if not chosen:return None
    for e in chosen:
        current=by_id.get(e['source_id'])
        if current!=e:raise ValueError('Library evidence changed. Refresh the preview before applying repairs.')
        if e['category']!='safe' and e['source_id'] not in owner_choices:raise ValueError('This action requires review.')
        if e['source_id'] in owner_choices:
            if e.get('manual_protected') or owner_choices[e['source_id']] not in e.get('owner_candidates',[]):raise ValueError('Choose an authorized owner from the preview.')
            owner=db.anime(owner_choices[e['source_id']])
            if not owner or db.anime_scope(owner,fresh=False)!=plan['scope']:raise ValueError('Owner is outside the authorized workspace.')
            inventory(Path(owner['root_path']))
    from .scan_state import backup
    target=backup(db,'before-library-repair')
    with db.connection:
        for e in chosen:
            aid=e['source_id']
            if e['action']=='attach_extras' or aid in owner_choices:
                owner=owner_choices.get(aid,e.get('owner_id'))
                from .scan_state import file_identity
                for identifier in (aid,owner):
                    row=db.anime(identifier)
                    db.connection.execute('UPDATE anime SET source_identity=? WHERE id=?',(file_identity(Path(row['root_path'])),identifier))
                db.connection.execute('INSERT OR REPLACE INTO library_extra_owners(source_id,owner_id,role) VALUES(?,?,?)',(aid,owner,'artwork' if e['action']=='retire_nonmedia' else 'bonus'))
                # Manual file roles are authoritative; regular overrides require review.
                if db.connection.execute("SELECT 1 FROM media m JOIN overrides o ON o.path=m.path WHERE m.anime_id=? AND o.kind='episode'",(aid,)).fetchone():raise ValueError('A manual episode classification protects these files.')
                db.connection.execute("UPDATE media SET anime_id=?,kind=CASE WHEN kind IN ('artwork','audio') OR EXISTS(SELECT 1 FROM overrides o WHERE o.path=media.path) THEN kind ELSE 'bonus' END,detected_kind=CASE WHEN kind IN ('artwork','audio') THEN kind ELSE 'bonus' END WHERE anime_id=?",(owner,aid))
            elif e['action']!='retire_nonmedia':raise ValueError('Unsupported repair action.')
            db.connection.execute("UPDATE anime SET active=0,availability=? WHERE id=?",('Extras attached' if e['action']=='attach_extras' or aid in owner_choices else 'Supporting assets',aid))
            db.connection.execute("UPDATE metadata_jobs SET state='completed',outcome='retired',revision=revision+1,owner=NULL,lease_until=0 WHERE anime_id=?",(aid,))
            db.connection.execute('INSERT INTO library_repair_history(source_id,action,evidence) VALUES(?,?,?)',(aid,e['action'],json.dumps({**e,'approved_owner':owner_choices.get(aid,e.get('owner_id'))})))
    return target


def extra_sources(db):
    return [dict(r) for r in db.connection.execute('SELECT e.*,s.root_path source_path,s.source_identity,o.root_path owner_path FROM library_extra_owners e JOIN anime s ON s.id=e.source_id JOIN anime o ON o.id=e.owner_id')]
