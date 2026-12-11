"""Logical anime above stable physical scanner sources. Never writes media files.

Positive anime IDs remain physical edition IDs. Negative presentation IDs resolve
to the separate edition_groups table; they are never AniList identities.
"""
import json
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS edition_groups (
 id INTEGER PRIMARY KEY, state_json TEXT NOT NULL, default_id INTEGER,
 selected_id INTEGER, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS edition_members (
 anime_id INTEGER PRIMARY KEY REFERENCES anime(id), group_id INTEGER NOT NULL REFERENCES edition_groups(id),
 name TEXT NOT NULL, removed INTEGER NOT NULL DEFAULT 0, original_json TEXT NOT NULL,
 origin TEXT NOT NULL DEFAULT 'manual', auto_map INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS edition_members_group ON edition_members(group_id);
CREATE TABLE IF NOT EXISTS edition_episodes (
 group_id INTEGER NOT NULL REFERENCES edition_groups(id), episode_key TEXT NOT NULL,
 label TEXT NOT NULL, sequence INTEGER NOT NULL, watched INTEGER NOT NULL DEFAULT 0,
 watched_at TEXT, PRIMARY KEY(group_id,episode_key));
CREATE TABLE IF NOT EXISTS edition_episode_links (
 media_id INTEGER NOT NULL REFERENCES media(id), group_id INTEGER NOT NULL,
 episode_key TEXT NOT NULL, method TEXT NOT NULL,
 PRIMARY KEY(media_id,episode_key),
 FOREIGN KEY(group_id,episode_key) REFERENCES edition_episodes(group_id,episode_key));
CREATE INDEX IF NOT EXISTS edition_links_group ON edition_episode_links(group_id);
CREATE TABLE IF NOT EXISTS edition_separations (
 left_id INTEGER NOT NULL, right_id INTEGER NOT NULL, PRIMARY KEY(left_id,right_id));
CREATE TABLE IF NOT EXISTS edition_history (
 id INTEGER PRIMARY KEY, group_id INTEGER NOT NULL, action TEXT NOT NULL,
 snapshot_json TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS edition_franchises (
 group_id INTEGER PRIMARY KEY REFERENCES edition_groups(id), franchise_id INTEGER NOT NULL REFERENCES franchises(id),
 sort_order INTEGER NOT NULL DEFAULT 0, relation_type TEXT NOT NULL DEFAULT '');
'''


def migrate(db):
    if not db.connection.execute("SELECT 1 FROM sqlite_master WHERE name='edition_groups'").fetchone():
        if db.connection.execute('SELECT 1 FROM anime LIMIT 1').fetchone():
            from .scan_state import backup
            backup(db,'pre-editions')
    db.connection.executescript(SCHEMA)
    if 'auto_map' not in {r[1] for r in db.connection.execute('PRAGMA table_info(edition_members)')}:
        db.connection.execute('ALTER TABLE edition_members ADD COLUMN auto_map INTEGER NOT NULL DEFAULT 0')
        db.connection.commit()


def unpack(value):
    try:return json.loads(value or '{}')
    except (ValueError,TypeError):return {}


def identifier(row):
    """Exact decimal labels, not floating point or a playback ordinal."""
    if row['kind']!='episode' or row.get('episode_end') is not None:return None
    label=row.get('episode_label')
    if label is None:label=row.get('episode')
    try:
        n=Decimal(str(label))
        if not n.is_finite() or n<0 or n>1000000:return None
        label=format(n.normalize(),'f')
    except (InvalidOperation,ValueError,TypeError):return None
    return f"{row.get('season') or 1}:{label}"


SOURCE = re.compile(r'(?i)\b(?:blu[ ._-]?ray|bd(?:rip|remux)?|dvd(?:rip)?|web(?:[ ._-]?(?:dl|rip))?|broadcast|hdtv|remaster(?:ed)?)\b')


def technical_tags(value):
    """Hints explicitly advertised by filenames; never presented as a media probe."""
    value=value.replace('_',' ')
    result={}
    if re.search(r'(?i)blu[ ._-]?ray|\bbd(?:rip|remux)?\b',value):result['source']='Blu-ray'
    elif re.search(r'(?i)\bdvd(?:rip)?\b',value):result['source']='DVD'
    elif re.search(r'(?i)\bweb(?:[ ._-]?(?:dl|rip))?\b',value):result['source']='WEB'
    elif re.search(r'(?i)\b(?:broadcast|hdtv)\b',value):result['source']='Broadcast'
    if re.search(r'(?i)\bremaster(?:ed)?\b',value):result['remaster']='Remaster'
    for key,pattern in [('resolution',r'(?i)\b(?:2160|1080|720|576|480)[pi]\b'),('codec',r'(?i)\b(?:hevc|avc|x26[45]|h\.?26[45])\b'),('depth',r'(?i)\b(?:10|12)[ ._-]?bit\b'),('audio',r'(?i)\b(?:flac|aac|dts|ac3|opus)\b')]:
        match=re.search(pattern,value)
        if match:result[key]=match[0]
    if re.search(r'(?i)\buncensored\b',value):result['cut']='Uncensored'
    elif re.search(r'(?i)\bcensored\b',value):result['cut']='Censored'
    if re.search(r'(?i)\bdual(?:[ ._-]?audio)?\b',value):result['language']='Dual audio'
    elif re.search(r'(?i)\b(?:japanese|jpn|jp)\b',value):result['language']='Japanese'
    match=re.search(r'^\[([^\]]+)\]',Path(value).name)
    if match:result['release_group']=match[1]
    return result


FILTERS=('Multiple editions','Blu-ray','DVD','WEB','Broadcast','Remaster','Uncensored','Censored')


def matches_filter(row,name):
    row=dict(row)
    if name=='Multiple editions':return row.get('edition_count',1)>1
    values=row.get('edition_tags') or list(technical_tags(row.get('source_folder_name') or Path(row['root_path']).name).values())
    return name in values


def edition_parent(path):
    """Only neutral edition descriptors inherit a meaningful parent's title."""
    path=Path(path);name=path.name
    # Fully bracketed releases can contain the actual show name, not merely
    # neutral edition tags. Do not discard that title and inherit a container.
    if not re.sub(r'\[[^\]]*\]','',name).strip():return None
    if not SOURCE.search(name) or re.search(r'(?i)\b(?:season|cour|part|s\d+|ova|oad|special|movie|picture[ ._-]?drama)\b',name):return None
    neutral=SOURCE.sub(' ',name)
    neutral=re.sub(r'\[[^\]]+\]|\([^)]*\)', ' ',neutral)
    neutral=re.sub(r'(?i)\b(?:us|usa|jp|jpn|japanese|original|uk|eu|edition|release|dual|audio|flac|aac|hevc|avc|x26[45]|\d{3,4}[pi]|10[ ._-]?bit)\b',' ',neutral)
    if re.search(r'[A-Za-z0-9]',neutral):return None
    from .parser import parse_title,is_meaningful_title
    parent=parse_title(path.parent.name)
    return path.parent if is_meaningful_title(parent.title) else None


class Editions:
    def __init__(self,db):self.db=db;self._cache=None

    def snapshot(self):
        if getattr(self,'_projection_snapshot',None) is not None:return self._projection_snapshot
        stamp=self.db.change_stamp()
        if self._cache and self._cache[0]==stamp:return self._cache[1]
        c=self.db.connection
        if not getattr(self.db,'_editions_ready',False) and not c.execute("SELECT 1 FROM sqlite_master WHERE name='edition_groups'").fetchone():
            return {'groups':{},'members':{},'by_group':{},'episodes':{},'links':{},'files':{}}
        groups={r['id']:{**dict(r),'state':unpack(r['state_json'])} for r in c.execute('SELECT * FROM edition_groups g WHERE EXISTS(SELECT 1 FROM edition_members e WHERE e.group_id=g.id)')}
        members={};by_group=defaultdict(list);episodes=defaultdict(dict);links=defaultdict(list);files=defaultdict(list)
        if groups:
            for row in c.execute('SELECT a.*,e.group_id,e.name edition_name,e.removed,e.original_json,e.origin,e.auto_map FROM edition_members e JOIN anime a ON a.id=e.anime_id'):
                row=dict(row);members[row['id']]=row;by_group[row['group_id']].append(row)
            for row in c.execute('SELECT * FROM edition_episodes ORDER BY sequence'):
                episodes[row['group_id']][row['episode_key']]=dict(row)
            for row in c.execute("SELECT l.* FROM edition_episode_links l JOIN media m ON m.id=l.media_id JOIN edition_members e ON e.anime_id=m.anime_id AND e.group_id=l.group_id WHERE m.kind='episode'"):links[row['media_id']].append(dict(row))
            for row in c.execute('SELECT m.*,e.group_id FROM media m JOIN edition_members e ON e.anime_id=m.anime_id'):files[row['group_id']].append(dict(row))
        result=dict(groups=groups,members=members,by_group=by_group,episodes=episodes,links=links,files=files)
        self._cache=(stamp,result);return result

    def group(self,anime_id):
        s=self.snapshot();gid=-anime_id if anime_id<0 else (s['members'].get(anime_id) or {}).get('group_id')
        group=s['groups'].get(gid)
        if not group:return None
        rows=s['by_group'].get(gid,[])
        scopes={self.db.anime_scope(r,fresh=False) for r in rows}
        # Reclassification never borrows names, state or existence across scopes.
        return group if len(scopes)==1 and rows else None

    def logical_id(self,anime_id):
        group=self.group(anime_id)
        return -group['id'] if group else anime_id

    def same(self,left,right):
        group=self.group(left)
        return bool(group and self.group(right) and group['id']==self.group(right)['id'])

    def members(self,anime_id,include_removed=False):
        group=self.group(anime_id)
        if not group:return []
        return [r for r in self.snapshot()['by_group'][group['id']] if include_removed or not r['removed']]

    def available(self,row):
        return bool(row['active'] and not row['removed'] and row.get('availability') not in ('Source unavailable','Missing'))

    def chosen(self,anime_id,selected=False):
        group=self.group(anime_id)
        if not group:return anime_id if anime_id>0 else None
        rows=self.members(anime_id);preferred=group['selected_id'] if selected else group['default_id']
        available=[r for r in rows if self.available(r)]
        return next((r['id'] for r in available if r['id']==preferred),available[0]['id'] if available else rows[0]['id'] if rows else None)

    def set_choice(self,anime_id,edition_id,default=False):
        group=self.group(anime_id)
        if not group or edition_id not in {r['id'] for r in self.members(anime_id)}:raise ValueError('Choose an edition in this anime.')
        with self.db.connection:self.db.connection.execute('UPDATE edition_groups SET '+('default_id' if default else 'selected_id')+'=? WHERE id=?',(edition_id,group['id']))

    def set_shared(self,anime_id,**values):
        group=self.group(anime_id)
        if not group:raise ValueError('Edition group is unavailable or has incompatible privacy classifications.')
        state={**group['state'],**values}
        with self.db.connection:self.db.connection.execute('UPDATE edition_groups SET state_json=? WHERE id=?',(json.dumps(state),group['id']))

    def decorate_source(self,row):
        if row is None:return None
        group=self.group(row['id'])
        if not group:return row
        result=dict(row)
        for field in ('anilist_id','metadata_json','favorite','personal_rating_units'):
            if field in group['state']:result[field]=group['state'][field]
        item=unpack(result['metadata_json']);item['isAdult']=self.db.anime_scope(self.snapshot()['members'][row['id']],fresh=False)=='restricted'
        result['metadata_json']=json.dumps(item)
        return result

    def logical_row(self,anime_id):
        group=self.group(anime_id)
        if not group:return None
        rows=self.members(anime_id);active=[r for r in rows if r['active']]
        chosen=self.chosen(anime_id);source=next((r for r in rows if r['id']==chosen),None)
        result={**group['state'],'id':-group['id'],'identity':'edition-group:'+str(group['id'])}
        item=unpack(result.get('metadata_json'));item['isAdult']=self.db.anime_scope(self.members(anime_id,True)[0],fresh=False)=='restricted'
        result['metadata_json']=json.dumps(item)
        result.update(active=int(bool(active)),edition_count=len(rows),edition_group_id=group['id'],
                      root_path=source['root_path'] if source else '',availability='Present' if any(self.available(r) for r in rows) else 'Source unavailable',
                      edition_search=' '.join(r['edition_name']+' '+r['root_path'] for r in rows))
        eps=self.snapshot()['episodes'].get(group['id'],{})
        result['episode_count']=len(eps);result['watched_count']=sum(bool(e['watched']) for e in eps.values())
        files=self.files(anime_id);result['media_count']=len(files);result['available_count']=sum(m['kind']=='episode' for m in files)
        result['edition_search']+=' '+' '.join(Path(m['path']).name for m in files)
        result['edition_tags']=sorted({value for r in rows for value in technical_tags(r['edition_name']+' '+Path(r['root_path']).name).values()})
        result['extras_count']=sum(m['kind'] not in ('episode','ignore') for m in files)
        result['edition_storage_bytes']=sum(r['size_bytes'] or 0 for r in self.unique_files(files))
        result['edition_storage_known']=sum(r['size_bytes'] is not None for r in self.unique_files(files))
        result['edition_storage_files']=len(self.unique_files(files))
        latest=max((e['watched_at'] for e in eps.values() if e['watched'] and e['watched_at']),default=None)
        result['last_watched_at']=latest or result.get('last_watched_at')
        result['last_successful_scan']=min((r.get('last_successful_scan') or '' for r in active),default='') or None
        return result

    def project(self,rows):
        if not self.snapshot()['groups']:return rows
        previous=getattr(self,'_projection_snapshot',None);self._projection_snapshot=self.snapshot()
        try:return self._project_rows(rows)
        finally:self._projection_snapshot=previous

    def _project_rows(self,rows):
        output=[];seen=set()
        for row in rows:
            member=self.snapshot()['members'].get(row['id'])
            if member and member['removed']:continue
            group=self.group(row['id'])
            if not group:output.append(row);continue
            if group['id'] in seen:continue
            seen.add(group['id']);logical=self.logical_row(-group['id'])
            if logical and logical['active']:output.append(logical)
        return sorted(output,key=lambda r:r['title'].casefold())

    @staticmethod
    def unique_files(rows):
        seen=set();result=[]
        for row in rows:
            row=dict(row)
            key=row.get('file_identity') or os.path.normcase(os.path.abspath(row['path']))
            if key not in seen:seen.add(key);result.append(row)
        return result

    def files(self,anime_id,edition_id=None):
        group=self.group(anime_id)
        if not group:return []
        ids={r['id'] for r in self.members(anime_id) if r['active']}
        if edition_id is not None:ids &= {edition_id}
        # One indexed read for the group, never a traversal or per-file probe.
        return [r for r in self.snapshot()['files'].get(group['id'],[]) if r['anime_id'] in ids and r['present'] and r['kind']!='ignore']

    def storage_rows(self,logical_ids):
        previous=getattr(self,'_projection_snapshot',None);self._projection_snapshot=self.snapshot()
        try:return self._storage_rows(logical_ids)
        finally:self._projection_snapshot=previous

    def _storage_rows(self,logical_ids):
        totals=defaultdict(lambda:[0,0,0]);seen=set()
        for raw in self.db.connection.execute("SELECT * FROM media WHERE present=1 AND kind<>'ignore'"):
            row=dict(raw);owner=self.logical_id(row['anime_id'])
            if owner not in logical_ids:continue
            member=self.snapshot()['members'].get(row['anime_id'])
            if member and (member['removed'] or not member['active']):continue
            if owner>0 and row['kind'] not in ('episode','extra','movie','special','ova','trailer'):continue
            key=row.get('file_identity') or os.path.normcase(os.path.abspath(row['path']))
            if key in seen:continue
            seen.add(key);totals[owner][0]+=1;totals[owner][1]+=row['size_bytes'] is not None;totals[owner][2]+=row['size_bytes'] or 0
        return list(totals.values())

    def decorate_media(self,row):
        if row is None:return None
        group=self.group(row['anime_id'])
        if not group:return row
        links=self.snapshot()['links'].get(row['id'],[]);eps=self.snapshot()['episodes'].get(group['id'],{})
        result=dict(row)
        if links:result['watched']=int(all(eps.get(l['episode_key'],{}).get('watched',False) for l in links))
        return result

    def playback_rows(self,anime_id,edition_id=None):
        edition_id=self.chosen(anime_id) if edition_id is None else edition_id
        return [self.decorate_media(r) for r in self.db.media(edition_id)] if edition_id else []

    def progress(self,anime_id):
        group=self.group(anime_id);eps=self.snapshot()['episodes'].get(group['id'],{}) if group else {}
        return sum(bool(e['watched']) for e in eps.values()),len(eps)

    def next_episode(self,anime_id,edition_id=None):
        explicit=edition_id is not None;chosen=edition_id if explicit else self.chosen(anime_id)
        rows=[r for r in self.playback_rows(anime_id,chosen) if r['kind']=='episode' and r['present']]
        group=self.group(anime_id);snap=self.snapshot()
        linked=any(snap['links'].get(r['id']) for r in rows)
        if not linked:return next((r for r in rows if not r['watched']),None)
        eps=snap['episodes'][group['id']]
        key=next((key for key,e in eps.items() if not e['watched']),None)
        if key is None:return next((r for r in rows if not snap['links'].get(r['id']) and not r['watched']),None)
        candidates=[r for r in rows if any(l['episode_key']==key for l in snap['links'].get(r['id'],[]))]
        # Skip already-completed pieces of a split episode, not the entire
        # still-unfinished logical episode.
        reset=eps[key]['watched_at']
        raw={r['id']:r for r in snap['files'][group['id']]}
        pending=[r for r in candidates if not (r.get('watched_at') and r['watched_at']>=(reset or '') and raw[r['id']]['watched'])]
        if pending:return pending[0]
        if explicit:return None
        for member in self.members(anime_id):
            if member['id']==chosen or not self.available(member):continue
            for row in self.playback_rows(anime_id,member['id']):
                if row['kind']=='episode' and row['present'] and any(l['episode_key']==key for l in snap['links'].get(row['id'],[])):return row
        return None

    def adjacent(self,anime_id,media_id,offset):
        group=self.group(anime_id);current=self.db.connection.execute('SELECT * FROM media WHERE id=?',(media_id,)).fetchone()
        if not group or not current or not self.same(anime_id,current['anime_id']):return None
        snap=self.snapshot();links=snap['links'].get(media_id,[])
        rows=[r for r in self.playback_rows(anime_id,current['anime_id']) if r['kind']=='episode' and r['present']]
        ids=[r['id'] for r in rows]
        if not links:
            if media_id not in ids:return None
            i=ids.index(media_id)+offset;return rows[i] if 0<=i<len(rows) else None
        keys={l['episode_key'] for l in links};eps=snap['episodes'][group['id']]
        if media_id in ids:
            i=ids.index(media_id)+offset
            while 0<=i<len(rows):
                if keys & {l['episode_key'] for l in snap['links'].get(rows[i]['id'],[])}:return rows[i]
                i+=offset
        low=min(eps[k]['sequence'] for k in keys);high=max(eps[k]['sequence'] for k in keys)
        if offset>0:target=next((k for k,e in eps.items() if e['sequence']>high),None)
        else:target=next((k for k,e in reversed(list(eps.items())) if e['sequence']<low),None)
        if target is None:return None
        for member_id in [current['anime_id'],*[r['id'] for r in self.members(anime_id) if r['id']!=current['anime_id'] and self.available(r)]]:
            for row in self.playback_rows(anime_id,member_id):
                if row['kind']=='episode' and row['present'] and any(l['episode_key']==target for l in snap['links'].get(row['id'],[])):return row
        return None

    def mapping(self,media_id,keys):
        row=self.db.connection.execute('SELECT * FROM media WHERE id=?',(media_id,)).fetchone()
        if not row or row['kind']!='episode':raise ValueError('Only regular playable files can map to logical episodes.')
        group=self.group(row['anime_id'])
        if not group:raise ValueError('No compatible edition group.')
        eps=self.snapshot()['episodes'].get(group['id'],{})
        if any(key not in eps for key in keys):raise ValueError('Unknown logical episode.')
        with self.db.connection:
            self.db.connection.execute('UPDATE edition_members SET auto_map=0 WHERE anime_id=?',(row['anime_id'],))
            self.db.connection.execute('DELETE FROM edition_episode_links WHERE media_id=?',(media_id,))
            self.db.connection.executemany('INSERT INTO edition_episode_links VALUES(?,?,?,?)',[(media_id,group['id'],key,'manual') for key in dict.fromkeys(keys)])
            self._seed_progress(group['id'])

    def add_episode(self,anime_id,label):
        import uuid
        label=label.strip();group=self.group(anime_id)
        if not group or not label or len(label)>120:raise ValueError('Provide a logical episode label.')
        if any(e['label'].casefold()==label.casefold() for e in self.snapshot()['episodes'][group['id']].values()):raise ValueError('That episode label already exists.')
        key='manual:'+uuid.uuid4().hex
        sequence=max((e['sequence'] for e in self.snapshot()['episodes'][group['id']].values()),default=0)+1
        with self.db.connection:self.db.connection.execute('INSERT INTO edition_episodes VALUES(?,?,?,?,0,NULL)',(group['id'],key,label,sequence))
        return key

    def mark(self,media_id,watched,through=False):
        row=self.db.connection.execute('SELECT * FROM media WHERE id=?',(media_id,)).fetchone()
        if not row or row['kind']!='episode':return 0
        group=self.group(row['anime_id'])
        if not group:return 0
        links=self.snapshot()['links'].get(media_id,[]);eps=self.snapshot()['episodes'][group['id']]
        keys={l['episode_key'] for l in links};ids={media_id}
        if through and keys:
            limit=max(eps[k]['sequence'] for k in keys)
            earlier={k for k,e in eps.items() if e['sequence']<=limit}
            by_key=defaultdict(list)
            for r in self.db.connection.execute("SELECT l.*,m.anime_id FROM edition_episode_links l JOIN media m ON m.id=l.media_id WHERE l.group_id=? AND m.kind='episode' AND m.present=1",(group['id'],)):
                if r['anime_id']==row['anime_id']:by_key[r['episode_key']].append(r['media_id'])
            if all(len(by_key[k])==1 for k in earlier):
                keys=earlier;ids.update(by_key[k][0] for k in earlier)
        at=datetime.now(timezone.utc).isoformat()
        with self.db.connection:
            self.db.connection.executemany('UPDATE media SET watched=?,watched_at=?,resume_position_ms=CASE WHEN ? THEN 0 ELSE resume_position_ms END WHERE id=?',[(int(watched),at,int(watched),i) for i in ids])
            for key in keys:
                # A manually split logical episode is complete only after all of
                # its pieces in this physical edition have actually completed.
                pieces=self.db.connection.execute("SELECT m.watched,m.watched_at FROM edition_episode_links l JOIN media m ON m.id=l.media_id WHERE l.group_id=? AND l.episode_key=? AND m.anime_id=? AND m.kind='episode'",(group['id'],key,row['anime_id'])).fetchall()
                prior=eps[key];reset=prior['watched_at'] if not prior['watched'] else None
                done=bool(watched and (prior['watched'] or (pieces and all(r[0] and (not reset or (r[1] and r[1]>=reset)) for r in pieces))))
                stamp=at if done or not watched else reset
                self.db.connection.execute('UPDATE edition_episodes SET watched=?,watched_at=? WHERE group_id=? AND episode_key=?',(int(done),stamp,group['id'],key))
        return len(ids)

    def mark_all(self,anime_id,watched):
        group=self.group(anime_id);at=datetime.now(timezone.utc).isoformat()
        with self.db.connection:self.db.connection.execute('UPDATE edition_episodes SET watched=?,watched_at=? WHERE group_id=?',(int(watched),at,group['id']))

    def _original(self,row):
        scope=self.db.anime_scope(row,fresh=False);keys=[f"local:{row['id']}"]
        if row['anilist_id']:keys.append('anilist:'+str(row['anilist_id']))
        statuses=[dict(r) for r in self.db.connection.execute('SELECT * FROM manual_status WHERE scope=?',(scope,)) if r['entity_key'] in keys]
        collections=[r[0] for r in self.db.connection.execute('SELECT e.collection_id,e.entity_key FROM collection_entries e JOIN collections c ON c.id=e.collection_id WHERE c.scope=?',(scope,)) if r[1] in keys]
        franchise=self.db.connection.execute('SELECT * FROM franchise_items WHERE anime_id=?',(row['id'],)).fetchone()
        return dict(row=dict(row),statuses=statuses,collections=collections,franchise=dict(franchise) if franchise else None)

    def link(self,anchor_id,edition_id,*,name=None,equivalent=False,automatic=False,commit=True):
        if anchor_id==edition_id:raise ValueError('Choose another release as the edition.')
        c=self.db.connection;group=self.group(anchor_id)
        anchor=c.execute('SELECT * FROM anime WHERE id=?',(anchor_id,)).fetchone() if anchor_id>0 else None
        target=c.execute('SELECT * FROM anime WHERE id=?',(edition_id,)).fetchone()
        if not target or (not group and not anchor):raise ValueError('Choose existing local releases.')
        if self.snapshot()['members'].get(edition_id):raise ValueError('Ungroup this edition before changing its association.')
        source=group['state'] if group else {**dict(anchor),'_primary_id':anchor_id}
        if not source.get('anilist_id') and target['anilist_id']:
            source={**source,'anilist_id':target['anilist_id'],'metadata_json':target['metadata_json']}
        scope=self.db.anime_scope(self.members(anchor_id,True)[0],fresh=False) if group else self.db.anime_scope(anchor,fresh=False)
        if self.db.anime_scope(target,fresh=False)!=scope:raise ValueError('Edition privacy classifications must match.')
        try:
            if not group:
                original=self._original(anchor)
                prior_status=next((r['status'] for r in original['statuses'] if r['entity_key']==f'local:{anchor_id}'),next((r['status'] for r in original['statuses']),None))
                gid=c.execute('INSERT INTO edition_groups(state_json,default_id,selected_id) VALUES(?,?,?)',(json.dumps(source),anchor_id,anchor_id)).lastrowid
                self._add_member(gid,dict(anchor),Path(anchor['root_path']).name,'manual' if not automatic else 'automatic',True)
                self._seed(gid,anchor_id)
                franchise=c.execute('SELECT * FROM franchise_items WHERE anime_id=?',(anchor_id,)).fetchone()
                if franchise:c.execute('INSERT INTO edition_franchises VALUES(?,?,?,?)',(gid,franchise['franchise_id'],franchise['sort_order'],franchise['relation_type']))
                for cid in self._original(anchor)['collections']:
                    c.execute('INSERT OR IGNORE INTO collection_entries(collection_id,entity_key,metadata_json) VALUES(?,?,?)',(cid,f'local:{-gid}',source['metadata_json']))
                status=prior_status
                if status:c.execute('INSERT OR REPLACE INTO manual_status(scope,entity_key,status,metadata_json) VALUES(?,?,?,?)',(scope,f'local:{-gid}',status,source['metadata_json']))
            else:gid=group['id']
            self._add_member(gid,dict(target),name or Path(target['root_path']).name,'automatic' if automatic else 'manual',equivalent)
            if equivalent:self._map_equal(gid,edition_id)
            for cid in self._original(target)['collections']:
                c.execute('INSERT OR IGNORE INTO collection_entries(collection_id,entity_key,metadata_json) VALUES(?,?,?)',(cid,f'local:{-gid}',source['metadata_json']))
            if target['favorite']:
                shared={**source,'favorite':1};c.execute('UPDATE edition_groups SET state_json=? WHERE id=?',(json.dumps(shared),gid))
            # Identification belongs to the logical title. Keep physical aliases
            # synchronized atomically so trusted reclassification reaches every
            # edition; original associations remain in each member's snapshot.
            c.execute('UPDATE anime SET anilist_id=?,metadata_json=? WHERE id IN (SELECT anime_id FROM edition_members WHERE group_id=?)',(source.get('anilist_id'),source.get('metadata_json','{}'),gid))
            self._seed_progress(gid)
            ids=[r[0] for r in c.execute('SELECT anime_id FROM edition_members WHERE group_id=?',(gid,))]
            for other in ids:
                c.execute('DELETE FROM edition_separations WHERE left_id=? AND right_id=?',tuple(sorted((other,edition_id))))
            c.execute('INSERT INTO edition_history(group_id,action,snapshot_json) VALUES(?,?,?)',(gid,'link',json.dumps({'edition_id':edition_id,'equivalence_confirmed':bool(equivalent)})))
            if commit:c.commit()
            return -gid
        except Exception:
            self._cache=None
            if commit:c.rollback()
            raise

    def _add_member(self,gid,row,name,origin,auto_map=False):
        self.db.connection.execute('INSERT INTO edition_members(anime_id,group_id,name,original_json,origin,auto_map) VALUES(?,?,?,?,?,?)',(row['id'],gid,name,json.dumps(self._original(row)),origin,int(auto_map)))

    def _seed(self,gid,edition_id):
        rows=[dict(r) for r in self.db.media(edition_id) if r['kind']=='episode']
        counts=defaultdict(int)
        for row in rows:counts[identifier(row)]+=1
        for sequence,row in enumerate(rows,1):
            key=identifier(row)
            if not key or counts[key]!=1:key='file:'+str(row['id'])
            label=row.get('episode_label') or str(row.get('episode') if row.get('episode') is not None else sequence)
            self.db.connection.execute('INSERT INTO edition_episodes VALUES(?,?,?,?,?,?)',(gid,key,label,sequence,int(bool(row['watched'])),row['watched_at']))
            self.db.connection.execute('INSERT INTO edition_episode_links VALUES(?,?,?,?)',(row['id'],gid,key,'primary'))

    def _map_equal(self,gid,edition_id):
        rows=[dict(r) for r in self.db.media(edition_id) if r['kind']=='episode']
        keys=[identifier(r) for r in rows]
        expected={r[0] for r in self.db.connection.execute('SELECT episode_key FROM edition_episodes WHERE group_id=?',(gid,))}
        if None in keys or len(keys)!=len(set(keys)) or set(keys)!=expected: return False
        self.db.connection.executemany('INSERT OR IGNORE INTO edition_episode_links VALUES(?,?,?,?)',[(r['id'],gid,key,'confirmed-sequence') for r,key in zip(rows,keys)])
        return True

    def _seed_progress(self,gid):
        rows=self.db.connection.execute("SELECT l.episode_key,m.anime_id,MIN(m.watched) done,MIN(COALESCE(m.watched_at,'')) oldest,MAX(m.watched_at) stamp FROM edition_episode_links l JOIN media m ON m.id=l.media_id JOIN edition_members e ON e.anime_id=m.anime_id AND e.group_id=l.group_id WHERE l.group_id=? AND m.kind='episode' GROUP BY l.episode_key,m.anime_id",(gid,)).fetchall()
        states={r['episode_key']:dict(r) for r in self.db.connection.execute('SELECT * FROM edition_episodes WHERE group_id=?',(gid,))}
        for row in rows:
            state=states[row['episode_key']];reset=state['watched_at'] if not state['watched'] else None
            if row['done'] and (not reset or row['oldest']>=reset):self.db.connection.execute('UPDATE edition_episodes SET watched=1,watched_at=COALESCE(?,watched_at) WHERE group_id=? AND episode_key=?',(row['stamp'],gid,row['episode_key']))

    def rename(self,edition_id,name):
        name=name.strip()
        if not name:raise ValueError('An edition name is required.')
        with self.db.connection:self.db.connection.execute('UPDATE edition_members SET name=? WHERE anime_id=?',(name,edition_id))

    def remove(self,edition_id,removed=True):
        if not self.group(edition_id):raise ValueError('Edition group is unavailable.')
        with self.db.connection:self.db.connection.execute('UPDATE edition_members SET removed=? WHERE anime_id=?',(int(removed),edition_id))

    def detach(self,edition_id,restore_original=False,commit=True):
        group=self.group(edition_id)
        if not group:
            # A trusted reclassification can quarantine a former group. Release
            # this source alone; never borrow another scope's metadata/progress.
            member=self.snapshot()['members'].get(edition_id)
            if not member:raise ValueError('No edition association.')
            c=self.db.connection;gid=member['group_id']
            try:
                c.execute('INSERT INTO edition_history(group_id,action,snapshot_json) VALUES(?,?,?)',(gid,'detach-quarantined',json.dumps({'member':member})))
                for other in self.snapshot()['by_group'][gid]:
                    if other['id']!=edition_id:c.execute('INSERT OR IGNORE INTO edition_separations VALUES(?,?)',tuple(sorted((edition_id,other['id']))))
                c.execute('DELETE FROM edition_episode_links WHERE media_id IN (SELECT id FROM media WHERE anime_id=?)',(edition_id,))
                c.execute('DELETE FROM edition_members WHERE anime_id=?',(edition_id,))
                if commit:c.commit()
                return
            except Exception:
                if commit:c.rollback()
                raise
        c=self.db.connection;member=self.snapshot()['members'][edition_id];original=unpack(member['original_json'])
        keys=self.snapshot()['episodes'][group['id']]
        try:
            # Preserve the entire original preference snapshot in reversible history.
            c.execute('INSERT INTO edition_history(group_id,action,snapshot_json) VALUES(?,?,?)',(group['id'],'detach',json.dumps({'member':member,'logical_state':group['state'],'episodes':keys,'files':[dict(r) for r in c.execute('SELECT * FROM media WHERE anime_id=?',(edition_id,))],'preferences':self._original(member),'shared_collections':[dict(r) for r in c.execute('SELECT * FROM collection_entries WHERE entity_key=?',(f"local:{-group['id']}",))]})))
            values=original['row'] if restore_original else group['state']
            for field in ('favorite','personal_rating_units','metadata_json','anilist_id'):
                if field in values:c.execute('UPDATE anime SET '+field+'=? WHERE id=?',(values[field],edition_id))
            scope=self.db.anime_scope(member,fresh=False)
            franchise=original.get('franchise') if restore_original else c.execute('SELECT * FROM edition_franchises WHERE group_id=?',(group['id'],)).fetchone()
            c.execute('DELETE FROM franchise_items WHERE anime_id=?',(edition_id,))
            if franchise and c.execute('SELECT 1 FROM franchises WHERE id=?',(franchise['franchise_id'],)).fetchone():
                c.execute('INSERT INTO franchise_items(franchise_id,anime_id,sort_order,relation_type) VALUES(?,?,?,?)',(franchise['franchise_id'],edition_id,franchise['sort_order'],franchise['relation_type']))
            c.execute('DELETE FROM manual_status WHERE scope=? AND entity_key=?',(scope,f'local:{edition_id}'))
            if restore_original:
                for saved in original['statuses']:
                    c.execute('INSERT OR REPLACE INTO manual_status(scope,entity_key,status,metadata_json) VALUES(?,?,?,?)',(scope,f'local:{edition_id}',saved['status'],saved['metadata_json']))
                for cid in original['collections']:
                    if c.execute('SELECT 1 FROM collections WHERE id=? AND scope=?',(cid,scope)).fetchone():c.execute('INSERT OR IGNORE INTO collection_entries(collection_id,entity_key,metadata_json) VALUES(?,?,?)',(cid,f'local:{edition_id}',values['metadata_json']))
            if not restore_original:
                for row in c.execute('SELECT m.* FROM media m JOIN edition_episode_links l ON l.media_id=m.id WHERE m.anime_id=? GROUP BY m.id',(edition_id,)).fetchall():
                    state=self.decorate_media(row)
                    mapped=[keys[l['episode_key']] for l in self.snapshot()['links'].get(row['id'],[]) if l['episode_key'] in keys]
                    stamp=max((e['watched_at'] for e in mapped if e['watched_at']),default=row['watched_at'])
                    c.execute('UPDATE media SET watched=?,watched_at=? WHERE id=?',(state['watched'],stamp,row['id']))
                status=self.db.manual_status(self.db.anime_scope(member,fresh=False),anime_id=-group['id'])
                if status:c.execute('INSERT OR REPLACE INTO manual_status(scope,entity_key,status,metadata_json) VALUES(?,?,?,?)',(self.db.anime_scope(member,fresh=False),f'local:{edition_id}',status,values['metadata_json']))
                for row in c.execute('SELECT collection_id FROM collection_entries WHERE entity_key=?',(f"local:{-group['id']}",)).fetchall():
                    c.execute('INSERT OR IGNORE INTO collection_entries(collection_id,entity_key,metadata_json) VALUES(?,?,?)',(row[0],f'local:{edition_id}',values['metadata_json']))
            for other in self.snapshot()['by_group'][group['id']]:
                if other['id']!=edition_id:c.execute('INSERT OR IGNORE INTO edition_separations VALUES(?,?)',tuple(sorted((edition_id,other['id']))))
            c.execute('DELETE FROM edition_episode_links WHERE media_id IN (SELECT id FROM media WHERE anime_id=?)',(edition_id,))
            c.execute('DELETE FROM edition_members WHERE anime_id=?',(edition_id,))
            if not c.execute('SELECT 1 FROM edition_members WHERE group_id=?',(group['id'],)).fetchone():
                c.execute('DELETE FROM collection_entries WHERE entity_key=?',(f"local:{-group['id']}",))
                c.execute('DELETE FROM manual_status WHERE entity_key=?',(f"local:{-group['id']}",))
                c.execute('DELETE FROM edition_franchises WHERE group_id=?',(group['id'],))
            self.db._refresh_last_watched(edition_id)
            if commit:c.commit()
        except Exception:
            self._cache=None
            if commit:c.rollback()
            raise

    def move(self,edition_id,new_anime_id,equivalent=False):
        try:
            self.detach(edition_id,commit=False)
            result=self.link(new_anime_id,edition_id,equivalent=equivalent,commit=False)
            self.db.connection.commit();return result
        except Exception:self._cache=None;self.db.connection.rollback();raise

    def reconcile(self):
        """Add mappings only to new regular files; never override manual mappings."""
        for gid,group in list(self.snapshot()['groups'].items()):
            if not self.group(-gid):continue
            rows=self.members(-gid)
            primary=group['state'].get('_primary_id')
            if any(r['id']==primary and r['auto_map'] for r in rows):
                known=self.snapshot()['episodes'].get(gid,{})
                sequence=max((e['sequence'] for e in known.values()),default=0)
                files=[dict(r) for r in self.db.media(primary) if r['kind']=='episode' and r['present']]
                for row in files:
                    key=identifier(row)
                    if key and key not in known and sum(identifier(f)==key for f in files)==1:
                        sequence+=1
                        self.db.connection.execute('INSERT OR IGNORE INTO edition_episodes VALUES(?,?,?,?,0,NULL)',(gid,key,row.get('episode_label') or str(row['episode']),sequence))
            for member in rows:
                if member['auto_map']:
                    self._map_equal(gid,member['id'])
            # Existing manual link decisions remain authoritative, including empty maps.
        self.db.connection.commit()


def auto_group(db,root=None):
    """Strong sibling-layout evidence only. No title/ID/resolution-only merges."""
    store=db.editions;families=defaultdict(list)
    for row in db.anime_list():
        parent=edition_parent(row['root_path'])
        if parent and parent!=root and parent.name.casefold() not in {'anime','library','media','videos','collection'}:families[str(parent)].append(dict(row))
    decisions={tuple(r) for r in db.connection.execute('SELECT left_id,right_id FROM edition_separations')}
    for rows in families.values():
        if len(rows)<2:continue
        ids=[r['id'] for r in rows]
        if any(tuple(sorted((a,b))) in decisions for a in ids for b in ids if a!=b):continue
        if len({db.anime_scope(r,fresh=False) for r in rows})!=1:continue
        if len({r['detected_season'] for r in rows if r['detected_season'] is not None})>1:continue
        hints={r[0] for row in rows for r in db.connection.execute('SELECT format_hint FROM scan_sources WHERE anime_id=?',(row['id'],)) if r[0]}
        if len(hints)>1:continue
        sequences=[]
        for row in rows:
            files=[dict(m) for m in db.media(row['id']) if m['kind']=='episode' and m['present']]
            keys=[identifier(m) for m in files]
            sequences.append(set(keys) if keys and None not in keys and len(keys)==len(set(keys)) else set())
        if not sequences[0] or any(s!=sequences[0] for s in sequences):continue
        known={r['anilist_id'] for r in rows if r['anilist_id']}
        if len(known)>1:continue
        anchor=next((r for r in rows if store.group(r['id'])),next((r for r in rows if r['anilist_id']),rows[0]))
        for row in rows:
            if row['id']==anchor['id'] or store.group(row['id']):continue
            store.link(store.logical_id(anchor['id']),row['id'],equivalent=True,automatic=True)
    store.reconcile()
