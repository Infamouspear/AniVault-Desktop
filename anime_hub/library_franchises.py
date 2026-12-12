"""Read-only franchise presentations built exclusively from explicit anime links."""
import json,re,time,heapq
from dataclasses import dataclass,field
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QScrollArea
from shiboken6 import isValid
from .organization import display_title

LINKS={'PREQUEL','SEQUEL','SIDE_STORY','SPIN_OFF','PARENT','ALTERNATIVE','OTHER','SUMMARY'}

def relation_allowed(kind,source,target):
    if kind not in LINKS:return False
    if kind in {'ALTERNATIVE','SUMMARY'}:
        # Film retellings belong beside their TV source; do not infer a shared
        # franchise between two unrelated/reimagined TV series from this edge.
        return 'MOVIE' in {source.get('format'),target.get('format')}
    if kind=='OTHER':
        from .library_integrity import family_title
        a=display_title(source);b=display_title(target)
        return family_title(a)==family_title(b) and a.casefold()!=b.casefold() and bool(re.search(r'(?i)\b(?:[2-9]|season\s*\d+|part\s*\d+|II|III)\b',a+' '+b))
    return True

def metadata(row):
    if '_franchise_item' in row.keys():return row['_franchise_item']
    try:
        value=json.loads(row['metadata_json'] or '{}');return value if isinstance(value,dict) else {}
    except (ValueError,TypeError):return {}

@dataclass
class LibraryFranchise:
    name:str
    rows:list
    edges:list
    scope:str='normal'
    provenance:dict=field(default_factory=dict)
    @property
    def local_ids(self):return tuple(row['id'] for row in self.rows)

def _catalog_franchises(rows,relations=None,scope='normal'):
    """No title similarity, manual group or cross-media edge can join records."""
    relations=relations or {};by_id={};parent={};edges=[];raw=[]
    for row in rows:
        item=metadata(row)
        if (item.get('isAdult') is True)!=(scope=='restricted') or not row['anilist_id']:continue
        try:identifier=int(row['anilist_id'])
        except (TypeError,ValueError,OverflowError):continue
        if identifier<=0:continue
        row={**dict(row),'anilist_id':identifier}
        by_id.setdefault(identifier,[]).append(row);parent[identifier]=identifier
        for edge in (item.get('relations') or {}).get('edges') or []:
            if isinstance(edge,dict) and isinstance(edge.get('node'),dict):raw.append((identifier,edge.get('relationType'),edge['node']))
    for source,items in relations.items():
        try:source=int(source)
        except (ValueError,TypeError):continue
        if source in by_id and isinstance(items,list):
            for item in items:
                if isinstance(item,dict):raw.append((source,item.get('relationType'),item))
    def root(identifier):
        while parent[identifier]!=identifier:parent[identifier]=parent[parent[identifier]];identifier=parent[identifier]
        return identifier
    source_items={identifier:metadata(members[0]) for identifier,members in by_id.items()}
    # Known normal intermediate entries may connect two owned seasons even when
    # the intermediate season is not local. No guessed title links or crawling.
    allowed_remote={int(node['id']) for source,relation,node in raw if relation_allowed(relation,source_items[source],node) and isinstance(node.get('id'),int) and node.get('type')=='ANIME' and node.get('isAdult') is (scope=='restricted')}
    parent.update({identifier:identifier for identifier in allowed_remote if identifier not in parent})
    seen=set()
    for source,relation,node in raw:
        target=node.get('id')
        try:target=int(target)
        except (ValueError,TypeError):continue
        if not relation_allowed(relation,source_items[source],node) or node.get('type')!='ANIME' or target not in parent or source not in parent or source==target:continue
        if node.get('isAdult') is True and scope=='normal':continue
        key=(source,target,relation)
        if key in seen:continue
        seen.add(key)
        if source in by_id and target in by_id:edges.append(key)
        parent[root(source)]=root(target)
    components={}
    for identifier in by_id:components.setdefault(root(identifier),[]).append(identifier)
    groups=[]
    for ids in components.values():
        if len(ids)<2:continue
        links=[edge for edge in edges if edge[0] in ids and edge[1] in ids]
        members=order_titles([row for i in ids for row in by_id[i]],links)
        names=[display_title(metadata(row)) for row in members]
        words=[re.findall(r"[\w’'-]+",name) for name in names];common=[]
        for parts in zip(*words):
            if len({word.casefold() for word in parts})!=1:break
            common.append(parts[0])
        # Only name the already-verified group; this never creates membership.
        name=' '.join(common) if len(common)>=2 or (common and len(common[0])>=4) else names[0]
        if not name or name=='Untitled':name=members[0]['title']
        groups.append(LibraryFranchise(name,members,links,scope))
    return groups


def build_franchises(rows,relations=None,scope='normal',manual=()):
    """Combine verified catalog, explicit manual and conservative bundle evidence.

    Presentation only: never changes AniList, local or edition identities.
    """
    from .library_integrity import family_title,bundle_key
    from .organization import local_title
    decoded=[]
    for row in rows:
        item=metadata(row)
        if (item.get('isAdult') is True)==(scope=='restricted'):decoded.append({**dict(row),'_franchise_item':item})
    rows=decoded
    by_local={r['id']:r for r in rows};parent={i:i for i in by_local};labels={};reasons={};edges=[]
    def root(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    memberships={i:n for n,g in enumerate(manual) for i in g['ids'] if i in parent}
    component_owners={i:({memberships[i]} if i in memberships else set()) for i in parent}
    def join(a,b,why):
        ra,rb=root(a),root(b)
        owners=component_owners[ra]|component_owners[rb]
        if len(owners)>1:return
        parent[ra]=rb;component_owners[rb]=owners;reasons.setdefault(a,[]).append(why);reasons.setdefault(b,[]).append(why)
    for n,g in enumerate(manual):
        ids=[i for i in g['ids'] if i in parent]
        for i in ids:labels[i]=g['name']
        for a,b in zip(ids,ids[1:]):join(a,b,'Explicit manual franchise membership')
    catalogs=_catalog_franchises(rows,relations,scope)
    catalog_sets={frozenset(g.local_ids):g for g in catalogs}
    for g in catalogs:
        edges.extend(g.edges)
        for a,b in zip(g.local_ids,g.local_ids[1:]):join(a,b,'Verified AniList anime relationship')
    # A parent explicitly advertising a release bundle plus exact family names
    # can relate unmatched local releases without inventing a catalog identity.
    bundles={}
    for row in rows:
        key=bundle_key(row) if row.get('root_path') else None
        if not key:continue
        family=family_title(row.get('source_folder_name') or row['title'])
        if key and len(family)>=4:bundles.setdefault((key,family),[]).append(row['id'])
    for ids in bundles.values():
        # At least one identified work anchors the bundle. Mere common parent
        # or common title prefix is never sufficient.
        if not any(by_local[i].get('anilist_id') for i in ids):continue
        for a,b in zip(ids,ids[1:]):join(a,b,'Exact title family inside an explicit physical release bundle')
    components={}
    for i in parent:components.setdefault(root(i),[]).append(i)
    result=[]
    for ids in components.values():
        if len(ids)<2:continue
        # Shared AniList IDs alone are physical duplicate review, not a franchise.
        if not any(reasons.get(i) for i in ids):continue
        existing=catalog_sets.get(frozenset(ids))
        if existing and not any(i in labels for i in ids):
            existing.provenance={i:reasons.get(i,[]) for i in ids};result.append(existing);continue
        members=[by_local[i] for i in ids]
        matched=[r for r in members if r.get('anilist_id')]
        local_edges=[e for e in edges if e[0] in {r['anilist_id'] for r in matched} and e[1] in {r['anilist_id'] for r in matched}]
        ordered=order_titles(matched,local_edges) if matched else []
        ordered.extend(sorted([r for r in members if not r.get('anilist_id')],key=lambda r:(r.get('detected_season') or 999,r['id'])))
        named=next((labels[i] for i in ids if i in labels),None)
        if named:
            order={i:n for g in manual if g['name']==named for n,i in enumerate(g['ids'])}
            ordered.sort(key=lambda r:(order.get(r['id'],999999),r['id']))
        names=[local_title(r) for r in ordered];common=[]
        for parts in zip(*(re.findall(r"[\w’'-]+",name) for name in names)):
            if len({x.casefold() for x in parts})!=1:break
            common.append(parts[0])
        name=named or (' '.join(common) if common else names[0])
        result.append(LibraryFranchise(name,ordered,local_edges,scope,{i:reasons.get(i,[]) for i in ids}))
    return result

def order_titles(rows,edges):
    # Prefer complete start dates; otherwise follow explicit prequel/sequel order.
    def date(row):
        data=metadata(row);value=data.get('startDate') or {}
        return (value.get('year') or data.get('seasonYear') or 9999,value.get('month') or 1,value.get('day') or 1,row['id'])
    nodes={int(row['anilist_id']) for row in rows};out={i:set() for i in nodes};indegree={i:0 for i in nodes}
    for source,target,relation in edges:
        if relation not in {'PREQUEL','SEQUEL','PARENT','SIDE_STORY','SPIN_OFF'}:continue
        before,after=(target,source) if relation in {'PREQUEL','PARENT'} else (source,target)
        if after not in out[before]:out[before].add(after);indegree[after]+=1
    keys={i:min(date(row) for row in rows if row['anilist_id']==i) for i in nodes}
    queue=[(keys[i],i) for i in nodes if not indegree[i]];heapq.heapify(queue);ordered=[]
    while queue:
        _,i=heapq.heappop(queue);ordered.append(i)
        for child in sorted(out[i]):
            indegree[child]-=1
            if not indegree[child]:heapq.heappush(queue,(keys[child],child))
    ordered.extend(sorted(nodes-set(ordered),key=lambda i:keys[i]));positions={i:n for n,i in enumerate(ordered)}
    return sorted(rows,key=lambda row:(positions[row['anilist_id']],date(row)))


def franchise_relationship(edges, anchor, title):
    """Describe the title relative to the first displayed entry."""
    if title == anchor:
        return 'First in this group'
    inverse = {'PREQUEL':'SEQUEL','SEQUEL':'PREQUEL','SIDE_STORY':'PARENT',
               'SPIN_OFF':'PARENT'}
    kinds = {kind for source,target,kind in edges if (source,target)==(anchor,title)}
    kinds.update(inverse[kind] for source,target,kind in edges
                 if (source,target)==(title,anchor) and kind in inverse)
    if 'PARENT' in kinds and kinds & {'SIDE_STORY','SPIN_OFF'}:
        return 'Related'
    return next(iter(kinds)).replace('_',' ').title() if len(kinds)==1 else 'Related'


class LibraryFranchiseMixin:
    def _library_franchises(self,scope='normal'):
        self._load_library_relations()
        stamp=(self.db.change_stamp(),getattr(self,'_library_relation_revision',0),scope)
        cached=getattr(self,'_library_franchise_cache',{})
        if cached.get('stamp')!=stamp:
            rows=[]
            for row in self.db.logical_anime_list():
                if self.db.anime_scope(row)==scope:
                    row=dict(row);row['metadata_json']=json.dumps({**metadata(row),'isAdult':scope=='restricted'});rows.append(row)
            from .library_integrity import manual_groups
            cached={'stamp':stamp,'groups':build_franchises(rows,getattr(self,'_library_relation_data',{}),scope,manual_groups(self.db,rows))};self._library_franchise_cache=cached
        return cached['groups']

    def _load_library_relations(self):
        if hasattr(self,'_library_relation_data'):return
        from .app import APP_DIR
        self._library_relation_path=APP_DIR/'cache'/'library_relations.json';self._library_relation_data={};self._library_relation_dates={};self._library_relation_revision=0;self._library_relations_loading=False
        try:
            data=json.loads(self._library_relation_path.read_text())
            relations=data.get('relations');timestamps=data.get('timestamps') if data.get('schema')==2 else {}
            self._library_relation_data=relations if isinstance(relations,dict) else {};self._library_relation_dates={key:float(value) for key,value in (timestamps or {}).items() if isinstance(value,(int,float))}
        except (OSError,ValueError,TypeError,AttributeError):pass

    def _relationship_notice(self,text):
        reference=getattr(self,'_library_relation_label',None);label=reference() if reference else None
        if label is not None and isValid(label):label.setText(text)
        self.statusBar().showMessage(text,7000)

    def _request_library_relations(self,force=False):
        from .anilist_integration import fetch_anime_relations,AniListHTTPError
        from .app import _append_playback_log
        self._load_library_relations()
        if self._closing:return
        if self._library_relations_loading:
            if force:self._relationship_notice('Relationships are already being checked…')
            return
        if time.time()<self._discover_cooldown_until:
            self._relationship_notice('AniList is rate-limiting requests. Existing franchise groups are kept; try again shortly.');return
        ids=sorted({int(row['anilist_id']) for row in self.db.logical_anime_list() if isinstance(row['anilist_id'],int) and row['anilist_id']>0 and self.db.anime_scope(row,fresh=False)=='normal' and (force or time.time()-self._library_relation_dates.get(str(row['anilist_id']),0)>7*86400)})
        if not ids:
            self._relationship_notice(f'{len(self._library_franchises())} franchise groups. Match titles to AniList if no relationships are available.');return
        batch=ids[:20];self._library_relations_loading=True
        self._relationship_notice(f'Checking relationships for {len(batch)} titles…')
        def loaded(items):
            self._library_relations_loading=False
            if self._closing:return
            for identifier in batch:
                self._library_relation_data[str(identifier)]=[item for item in items if item.get('sourceAniListId')==identifier and item.get('type')=='ANIME' and item.get('isAdult') is not True];self._library_relation_dates[str(identifier)]=time.time()
            self._library_relation_revision+=1;self._library_franchise_cache={}
            self._relationship_notice(f'Updated franchise groups: {len(self._library_franchises())}. Active filters still apply; unrelated titles remain individual.')
            self._library_relation_path.parent.mkdir(parents=True,exist_ok=True);temporary=self._library_relation_path.with_suffix('.tmp')
            try:temporary.write_text(json.dumps({'schema':2,'relations':self._library_relation_data,'timestamps':self._library_relation_dates}));temporary.replace(self._library_relation_path)
            except OSError as exc:_append_playback_log(f'LibraryRelations cache_error={type(exc).__name__}')
            _append_playback_log(f'LibraryRelations sources={len(batch)} edges={len(items)} groups={len(self._library_franchises())}')
            active=self.stack.currentWidget();normal_return=self._normal_return_state[0] if self._normal_return_state else None
            retired_pages={entry[0] for entry in self._library_page_cache.values()};self._library_page_cache.clear()
            for retired in retired_pages:
                if retired is not active and retired is not normal_return and isValid(retired):self.stack.removeWidget(retired);retired.deleteLater()
            if self.current_view=='library' and self.active_nav_key=='all':
                page=self.stack.currentWidget();scroll=page.findChild(QScrollArea)
                # Group on the first screen, never move a user's scrolled viewport.
                from PySide6.QtWidgets import QComboBox
                view=page.findChild(QComboBox,'libraryViewMode')
                if scroll is not None and scroll.verticalScrollBar().value()==0 and view is not None and view.currentText()=='Franchises':
                    rebuild=getattr(page,'refresh_franchises',None)
                    if rebuild:rebuild()
                else:self.statusBar().showMessage('Franchise relationships updated. Reopen All Anime to see groups.',5000)
            # Complete the queue even when the user leaves All Anime between batches.
            QTimer.singleShot(500,lambda:self._request_library_relations() if not self._closing else None)
        def failed(exc):
            self._library_relations_loading=False
            self._relationship_notice('Could not refresh relationships. Existing groups are kept. Try again later.')
            if isinstance(exc,AniListHTTPError) and exc.status_code==429:self._discover_cooldown_until=max(self._discover_cooldown_until,time.time()+int(exc.retry_after or 15))
            _append_playback_log(f'LibraryRelations failure={type(exc).__name__} fallback=individual_titles')
        def fetch():
            from .anilist_transport import request_context
            with request_context(origin='relationships',force=force):return fetch_anime_relations(batch)
        self._submit_discover_job('library-relations:'+str(batch),fetch,loaded,failed)

    def _franchise_card(self,group):
        from .polish_ui import CoverListCard
        store=self.organization(group.scope);entities=[store.resolve('local:'+str(row['id'])) for row in group.rows]
        covers=self._entity_cover_paths([e for e in entities if e]);watched=sum(row['watched_count'] or 0 for row in group.rows);total=sum(row['episode_count'] or 0 for row in group.rows)
        card=CoverListCard(group.name,f'{len(group.rows)} local anime titles',covers,width=184,height=350,art_height=235)
        card.setProperty('posterCard',True);card.count_label.setToolTip(f'{watched}/{total} watched')
        self._register_status_card(card,group.scope,'local:'+str(group.rows[0]['id']))
        card.setProperty('franchiseName',group.name);card.setProperty('franchiseLocalIds',group.local_ids);card.clicked.connect(lambda:self.show_library_franchise(group.local_ids,group.scope,displayed_group=group));self._decorate_airing_card(card,group.local_ids,group.scope);return card

    def show_library_franchise(self,local_ids,scope='normal',displayed_group=None):
        if not self._organization_allowed(scope):return
        rows=[row for row in self.db.logical_anime_list() if row['id'] in local_ids and self.db.anime_scope(row)==scope]
        if len(rows)==1:
            self.show_detail(rows[0]['id']);return
        if not rows:
            self.show_library();return
        candidate=displayed_group
        if candidate is None:
            candidate=next((g for g in self._library_franchises(scope) if set(local_ids)<=set(g.local_ids)),None)
        by_local={row['id']:row for row in rows}
        if candidate is not None and candidate.scope==scope:
            ordered=[by_local.pop(i) for i in candidate.local_ids if i in by_local]
            group=LibraryFranchise(candidate.name,ordered+list(by_local.values()),candidate.edges,scope,candidate.provenance)
        else:
            group=LibraryFranchise('Related library titles',rows,[],scope)
        self.current_view='restricted_library_franchise' if scope=='restricted' else 'library_franchise';self.current_anime_id=None;self.current_library_franchise=(tuple(local_ids),scope);self._set_active_nav('restricted' if scope=='restricted' else 'all')
        page=QWidget();page.setProperty('transientPage',True);outer=QVBoxLayout(page);self._top_header(outer);header=QHBoxLayout();back=QPushButton('← Back');back.clicked.connect(self.navigate_back);header.addWidget(back);title=QLabel(group.name);title.setObjectName('title');header.addWidget(title);header.addStretch();outer.addLayout(header)
        outer.addWidget(QLabel(f'{len(group.rows)} local anime titles · Individual watch state and playback remain separate'))
        from .app import ResponsiveLibraryGrid
        scroll=QScrollArea();scroll.setWidgetResizable(True);host=QWidget();flow=QVBoxLayout(host);flow.setSpacing(10);flow.setContentsMargins(0,0,0,8);grid=ResponsiveLibraryGrid();flow.addWidget(grid)
        store=self.organization(scope)
        anchor=group.rows[0]['anilist_id']
        for row in group.rows:
            entity=store.resolve('local:'+str(row['id']));card=self._entity_card(entity)
            relation=('First in this group' if row['id']==group.rows[0]['id'] else 'Related') if not anchor or not row['anilist_id'] else franchise_relationship(group.edges,anchor,row['anilist_id'])
            card.status_label.setText(relation)
            card.status_label.setToolTip(f"{relation} · {row['watched_count'] or 0}/{row['episode_count'] or 0} watched")
            if group.provenance.get(row['id']):card.setToolTip('\n'.join(group.provenance[row['id']]))
            grid.add_card(card)
        remote_nodes={}
        local_anilist={row['anilist_id'] for row in group.rows}
        for row in group.rows:
            nodes=[dict(edge.get('node') or {},relationType=edge.get('relationType')) for edge in (metadata(row).get('relations') or {}).get('edges') or [] if edge.get('relationType') in LINKS]
            nodes.extend(getattr(self,'_library_relation_data',{}).get(str(row['anilist_id']),[]))
            for node in nodes:
                if node.get('type')=='ANIME' and node.get('id') not in local_anilist and (node.get('isAdult') is True)==(scope=='restricted'):remote_nodes.setdefault(node['id'],{**node,'relationSource':display_title(metadata(row))})
        if remote_nodes:
            title=QLabel('Related anime outside this group');title.setObjectName('section');flow.addWidget(title);remote_grid=ResponsiveLibraryGrid();flow.addWidget(remote_grid)
            for node in sorted(remote_nodes.values(),key=lambda value:(value.get('seasonYear') or 9999,display_title(value))):
                entity=store.resolve('anilist:'+str(node['id']),node)
                if entity is None:continue
                card=self._entity_card(entity)
                relation=str(node.get('relationType') or 'Related').replace('_',' ').title()
                label=QLabel(f"{node.get('format') or 'Anime'} · {'In Vault' if entity.local else 'AniList-only'}\n{entity.status or 'No manual status'} · {relation} relative to {node['relationSource']}");label.setWordWrap(True);label.setObjectName('muted');label.setAlignment(Qt.AlignCenter)
                target=getattr(card,'note',card.status_label)
                target.setText(label.text() if not entity.local else 'In Vault · '+relation);target.setToolTip(label.text());label.deleteLater();card.setToolTip(('In Vault' if entity.local else 'AniList-only')+' · '+relation+' relative to '+node['relationSource']);remote_grid.add_card(card)
        flow.addStretch();scroll.setWidget(host);outer.addWidget(scroll);self.replace(page)
