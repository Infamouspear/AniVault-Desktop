"""Persistent schedule evidence, independent of notification read/dismiss state."""
import json
import time

SCHEMA = '''
CREATE TABLE IF NOT EXISTS airing_schedule_state (
 media_id INTEGER PRIMARY KEY, checked_at INTEGER NOT NULL DEFAULT 0,
 attempted_at INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
 retry_at INTEGER NOT NULL DEFAULT 0, coverage_start INTEGER NOT NULL DEFAULT 0,
 unavailable INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS airing_schedule_entries (
 media_id INTEGER NOT NULL, episode INTEGER NOT NULL, airing_at INTEGER NOT NULL,
 observed_at INTEGER NOT NULL, verified INTEGER NOT NULL DEFAULT 1,
 PRIMARY KEY(media_id,episode));
CREATE TABLE IF NOT EXISTS airing_notified (
 media_id INTEGER NOT NULL, episode INTEGER NOT NULL, PRIMARY KEY(media_id,episode));
'''
FRESH_SECONDS = 2 * 3600


class ScheduleState:
    def __init__(self, store):
        self.store = store
        self.db = store.db
        if not self.db.connection.execute("SELECT 1 FROM sqlite_master WHERE name='airing_schedule_state'").fetchone() and self.db.connection.execute('SELECT 1 FROM airing_updates LIMIT 1').fetchone():
            from .scan_state import backup
            backup(self.db,'pre-airing-state')
        # Additive tables: no historical event or user-state rewrite.
        self.db.connection.executescript(SCHEMA)

    def snapshot(self):
        stamp=self.db.change_stamp()
        cached=getattr(self,'_snapshot',None)
        if cached and cached[0]==stamp:return cached[1]
        c=self.db.connection
        result={'states':{r['media_id']:dict(r) for r in c.execute('SELECT * FROM airing_schedule_state')},
                'sources':{r['anime_id']:dict(r) for r in c.execute('SELECT anime_id,state,locked,format_hint FROM scan_sources')},
                'statuses':dict(c.execute("SELECT entity_key,status FROM manual_status WHERE scope='normal'")),
                'follows':{r[0] for r in c.execute('SELECT media_id FROM airing_follows WHERE enabled=1')},
                'entries':{},'legacy':{}}
        for name,table in [('entries','airing_schedule_entries'),('legacy','airing_updates')]:
            for r in c.execute('SELECT * FROM '+table+' ORDER BY episode'):
                result[name].setdefault(r['media_id'],[]).append(dict(r))
        try:
            result['watching']={e['media']['id'] for e in json.loads(self.db.setting('anilist_user_list_cache','[]')) if e.get('status')=='CURRENT' and (e.get('media') or {}).get('id')}
        except (ValueError,TypeError):result['watching']=set()
        self._snapshot=(stamp,result)
        return result

    def eligible(self, identifier):
        snapshot=self.snapshot()
        if identifier in snapshot['follows']:
            return True, 'Explicitly following'
        manual=False
        for row, _ in self.store.local_titles().get(identifier, []):
            status = snapshot['statuses'].get('local:'+str(row['id']),snapshot['statuses'].get('anilist:'+str(identifier)))
            manual |= bool(status)
            if status == 'Watching' or (not status and row['watched_count'] > 0 and (self.store.local_titles()[identifier][0][1].get('status')=='RELEASING' or row['watched_count']<row['episode_count'])):
                return True, 'Watching'
        if not manual and identifier in snapshot['watching']:
            return True, 'Watching on AniList'
        return False, 'Notifications require Watching or Follow'

    def success(self, identifiers, schedules, now, after, unavailable=()):
        with self.db.connection:
            for identifier in identifiers:
                self.db.connection.execute('''INSERT INTO airing_schedule_state
                  (media_id,checked_at,attempted_at,coverage_start,unavailable) VALUES(?,?,?,?,?)
                  ON CONFLICT(media_id) DO UPDATE SET checked_at=excluded.checked_at,
                  attempted_at=excluded.attempted_at,error='',retry_at=0,
                  coverage_start=excluded.coverage_start,unavailable=excluded.unavailable''',
                  (identifier, now, now, after, int(identifier in unavailable)))
                self.db.connection.execute('UPDATE airing_schedule_entries SET verified=0 WHERE media_id=? AND airing_at>? AND airing_at<?',
                                           (identifier, after, now+14*86400+1))
            for s in schedules:
                self.db.connection.execute('''INSERT INTO airing_schedule_entries VALUES(?,?,?,?,1)
                  ON CONFLICT(media_id,episode) DO UPDATE SET airing_at=excluded.airing_at,
                  observed_at=excluded.observed_at,verified=1''',
                  (s['mediaId'], s['episode'], s['airingAt'], now))

    def failure(self, identifiers, now, retry_at, error):
        # Store a safe category, never raw exceptions, paths or credentials.
        category = 'Rate limited' if getattr(error, 'status', None) == 429 or getattr(error, 'status_code', None) == 429 else 'Schedule unavailable'
        with self.db.connection:
            for identifier in identifiers:
                self.db.connection.execute('''INSERT INTO airing_schedule_state(media_id,attempted_at,error,retry_at)
                  VALUES(?,?,?,?) ON CONFLICT(media_id) DO UPDATE SET attempted_at=excluded.attempted_at,
                  error=excluded.error,retry_at=excluded.retry_at''', (identifier, now, category, retry_at))

    def summary(self, identifier, item, members, inventory, now):
        snapshot=self.snapshot()
        state = snapshot['states'].get(identifier)
        checked = state['checked_at'] if state else 0
        fresh = bool(checked and 0 <= now-checked <= FRESH_SECONDS and not state['error'])
        entries = [e for e in snapshot['entries'].get(identifier,[]) if e['verified']]
        # Legacy events remain evidence of past checks, never proof of freshness.
        if not entries and not state:
            entries = [dict(e,observed_at=e['created_at']) for e in snapshot['legacy'].get(identifier,[])]
        aired = [e for e in entries if e['airing_at'] <= min(now,e['observed_at'])]
        future = sorted((e for e in entries if e['airing_at'] > now), key=lambda e:e['airing_at'])
        # Crossing an unrefreshed schedule requires verification of possible delays.
        due = any(e['airing_at'] <= now and e['airing_at'] > checked for e in entries)
        if due:
            fresh = False
        numbers = {m['episode'] for m in inventory.get(identifier, []) if m['numbering_confident']}
        missing = [e['episode'] for e in aired if self.store.availability(identifier, e['episode'], inventory) in ('missing','not_local')]
        latest = max((e['episode'] for e in aired), default=None)
        availability = self.store.availability(identifier, latest, inventory) if latest else None
        unavailable = bool((state and state['unavailable']) or any(r.get('availability') in ('Source unavailable','Missing') for r,_ in members))
        ambiguous = any(not m['numbering_confident'] for m in inventory.get(identifier, [])) or availability == 'uncertain'
        sources = snapshot['sources']
        ambiguous |= any(sources.get(r['id'], {}).get('state') == 'Needs Review' and not sources.get(r['id'], {}).get('locked') for r,_ in members)
        ambiguous |= any(sources.get(r['id'],{}).get('format_hint') in ('PICTURE_DRAMA','SPECIAL','OVA') and item.get('format') in ('TV','TV_SHORT') for r,_ in members)
        total=item.get('episodes')
        if isinstance(total,int) and total>0 and numbers and max(numbers)>total:
            ambiguous=True
        next_catalog=item.get('nextAiringEpisode')
        next_catalog=next_catalog if isinstance(next_catalog,dict) else {}
        next_at=next_catalog.get('airingAt')
        if isinstance(next_at,int) and next_at<=now and next_catalog.get('episode') not in {e['episode'] for e in aired}:
            fresh=False
        indexed = bool(members and all(r.get('last_successful_scan') for r,_ in members))
        # An earlier gap outside query coverage is not implicitly confirmed aired.
        known=numbers | {e['episode'] for e in aired}
        highest=max(known,default=0)
        covered=bool(aired and numbers and len({n for n in known if 1<=n<=highest})==highest)
        eligible, reason = self.eligible(identifier)
        # A completed catalog can identify collection gaps without supplying
        # historical air dates. Keep that evidence distinct from dated events.
        catalog_missing=[]
        if item.get('status')=='FINISHED' and type(total) is int and 0<total<=100000 and not ambiguous:
            catalog_missing=[n for n in range(1,total+1) if n not in numbers]
        if unavailable:
            status, availability = 'Local source unavailable', 'unavailable'
        elif ambiguous:
            status, availability = 'Episode mapping needs review', 'uncertain'
        elif missing:
            availability = 'missing'
            status = 'Episode '+', '.join(map(str, missing))+' missing'
        elif catalog_missing:
            status='Completed catalog: episodes '+', '.join(map(str,catalog_missing[:6]))+('…' if len(catalog_missing)>6 else '')+' not indexed · air dates unverified'
        elif not fresh:
            status = 'Schedule unavailable' if state and state['error'] else 'Unable to verify latest episode'
        elif not indexed or not covered:
            status = 'Indexing incomplete' if not indexed else 'Unable to verify older episode gaps'
        else:
            status = 'Up to Date'
        if missing and not fresh:
            status += ' · schedule needs refresh'
        if eligible:
            reason += (' · source unavailable' if unavailable else ' · mapping needs review' if ambiguous else
                       ' · awaiting fresh schedule' if not fresh else ' · indexing incomplete' if members and not indexed else
                       ' · missing aired episodes; deduplicated in history' if missing else ' · no verified missing episodes')
        return dict(media_id=identifier,item=item,local_ids=tuple(r['id'] for r,_ in members),
                    episode=latest,availability=availability,missing=missing,catalog_missing=catalog_missing,local_count=len(inventory.get(identifier,[])),
                    local_latest=max(numbers,default=None),status=status,badge='New ep '+str(max(missing)) if missing and not ambiguous and not unavailable else 'Airing',
                    fresh=fresh,checked_at=checked,error=state['error'] if state else '',
                    external_status=item.get('status','UNKNOWN'),next_episode=dict(future[0]) if future else None,
                    eligible=eligible,notification_reason=reason,numbering_confident=not ambiguous,
                    indexing_complete=indexed,source_unavailable=unavailable)

    def reconcile_notifications(self):
        snapshot = {r['media_id']:r for r in self.store.vault_titles()}
        # Notification flag writes do not change media identity. Reuse one
        # inventory throughout this transaction instead of invalidating it per row.
        inventory=self.store.inventory()
        with self.db.connection:
            for row in self.db.connection.execute('SELECT * FROM airing_updates').fetchall():
                current = snapshot.get(row['media_id'])
                if not current:
                    continue
                key = (row['media_id'],row['episode'])
                if current['fresh'] and current['eligible'] and (current['indexing_complete'] or not current['local_ids']) and not current['source_unavailable'] and current['numbering_confident'] and row['episode'] in current['missing']:
                    self.db.connection.execute('INSERT OR IGNORE INTO airing_notified VALUES(?,?)',key)
                elif self.store.availability(*key,inventory) == 'present':
                    self.db.connection.execute('UPDATE airing_updates SET is_read=1 WHERE media_id=? AND episode=? AND is_read=0',key)


def scheduled_request(query, variables):
    """Use the shared budget from the cancellable dedicated airing worker."""
    from .anilist_transport import get_scheduler
    response = get_scheduler().request(query, variables, origin='airing', scope='normal',
                                       priority=20, ttl=60, wait=True, max_retries=0)
    if response.payload.get('errors') or not isinstance(response.payload.get('data'), dict):
        raise RuntimeError('Incomplete airing response')
    return response.payload['data']
