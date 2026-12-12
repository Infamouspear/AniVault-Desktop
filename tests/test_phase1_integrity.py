"""Actual source/media relationships, conservative grouping and previewed repair."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from anime_hub.database import Database
from anime_hub.parser import classify_file,parse_title
from anime_hub.scanner import scan
from anime_hub.library_integrity import preview,apply,manual_groups
from anime_hub.library_franchises import build_franchises
from anime_hub import scan_state


def files(folder,*names):
    folder.mkdir(parents=True,exist_ok=True)
    for name in names:(folder/name).write_bytes(name.encode())
    return folder


def add(db,folder,title=None,remote=None,kind='TV'):
    aid=db.upsert_anime(str(folder),title or folder.name,'','Other',str(folder),folder.name)
    for path in folder.rglob('*'):
        if path.is_file():db.upsert_media(aid,classify_file(path,release_root=folder))
    if remote:db.set_metadata(aid,remote,{'id':remote,'type':'ANIME','isAdult':False,'format':kind,'title':{'english':title or folder.name}})
    db.connection.commit();return aid


def test_video_discovery_retains_nested_art_but_never_creates_asset_sources(tmp_path):
    root=tmp_path/'Anime';show=files(root/'Example','S01E01.mkv')
    files(show/'arbitrary supporting assets','poster.jpg','info.nfo','captions.ass')
    files(root/'Photos only','fanart0.jpg','poster.png')
    files(root/'Soundtrack','music.flac')
    db=Database(tmp_path/'vault.db');scan(root,db,match_online=False)
    assert len(db.anime_list())==1 and db.anime_list()[0]['root_path']==str(show)
    assert len([m for m in db.media(db.anime_list()[0]['id']) if m['kind']=='artwork'])==1
    db.connection.close()


def test_phantom_preview_is_readonly_and_repair_is_reversible(tmp_path):
    db=Database(tmp_path/'vault.db');p=files(tmp_path/'Anime'/'Any supporting name','fanart0.jpg');aid=add(db,p)
    db.set_favorite(aid,True);db.set_personal_rating('ANIME',aid,7)
    before=db.connection.total_changes;plan=preview(db)
    assert db.connection.total_changes==before and db.anime(aid)['active']
    e=plan['entries'][0];assert e['action']=='retire_nonmedia' and e['category']=='safe'
    backup=apply(db,plan,[aid]);assert backup.is_file()
    assert not db.anime(aid)['active'] and db.anime(aid)['favorite'] and db.anime(aid)['personal_rating_units']==14
    assert db.media(aid) and (p/'fanart0.jpg').is_file()
    old=Database(backup);assert old.anime(aid)['active'];old.connection.close();db.connection.close()


def test_historical_asset_ownership_waits_for_preview(tmp_path):
    db=Database(tmp_path/'vault.db');root=tmp_path/'Anime';parent=files(root/'Example','S01E01.mkv');aid=add(db,parent)
    assets=files(parent/'Pictures','fanart.jpg');ghost=add(db,assets)
    scan(root,db,match_online=False)
    assert db.anime(ghost)['active']
    assert db.connection.execute('SELECT anime_id FROM media WHERE path=?',(str(assets/'fanart.jpg'),)).fetchone()[0]==ghost
    apply(db,preview(db),[ghost],{ghost:aid})
    scan(root,db,match_online=False)
    assert not db.anime(ghost)['active']
    assert db.connection.execute('SELECT anime_id FROM media WHERE path=?',(str(assets/'fanart.jpg'),)).fetchone()[0]==aid
    db.connection.close()


def test_credit_bonus_repair_preserves_ids_progress_and_repeated_scan(tmp_path):
    db=Database(tmp_path/'vault.db');root=tmp_path/'Anime';bundle=root/'Example (Season 1 + OVAs + Specials)'
    show=files(bundle/'Example - S1','S01E01.mkv','S01E02.mkv');extras=files(bundle/'Example - Extras','Example - NCOP.mkv','Example - NCED.mkv')
    owner=add(db,show,'Example',100);orphan=add(db,extras,'Example - Extras')
    rows=db.media(orphan);mid=rows[0]['id'];db.set_watched(mid,True);db.set_resume_position(mid,900)
    cid=db.create_collection('Keep source');db.add_to_collection(cid,orphan)
    plan=preview(db);e=next(e for e in plan['entries'] if e['source_id']==orphan)
    assert e['action']=='attach_extras' and e['owner_id']==owner
    apply(db,plan,[orphan]);before={m['id']:(m['watched'],m['resume_position_ms']) for m in db.connection.execute('SELECT * FROM media')}
    for _ in range(2):scan(root,db,match_online=False)
    after={m['id']:(m['watched'],m['resume_position_ms']) for m in db.connection.execute('SELECT * FROM media')}
    assert before==after and db.media_by_id(mid)['anime_id']==owner
    assert db.media_by_id(mid)['kind']=='bonus' and not db.anime(orphan)['active']
    assert len([m for m in db.playback_media(owner) if m['kind']=='episode'])==2
    first=db.next_unwatched(owner)
    assert first['kind']=='episode'
    assert db.adjacent_episode(owner,first['id'],1)['kind']=='episode'
    assert db.adjacent_episode(owner,first['id'],2) is None
    assert db.anime_collection_ids(orphan)=={cid}
    db.connection.close()


def test_shared_bundle_artwork_requires_explicit_owner(tmp_path):
    db=Database(tmp_path/'vault.db');bundle=tmp_path/'Anime'/'Example Complete Series'
    owners=[add(db,files(bundle/f'Season {n}',f'S{n:02}E01.mkv'),'Example',100+n) for n in (1,2)]
    ghost=add(db,files(bundle/'Pictures','art.jpg'))
    plan=preview(db);e=next(e for e in plan['entries'] if e['source_id']==ghost)
    assert set(e['owner_candidates'])==set(owners)
    apply(db,plan,[ghost],{ghost:owners[1]})
    scan(tmp_path/'Anime',db,match_online=False)
    assert db.media(owners[1])[-1]['anime_id']==owners[1]
    assert db.connection.execute('SELECT anime_id FROM media WHERE path LIKE ?',('%art.jpg',)).fetchone()[0]==owners[1]
    db.connection.close()


@pytest.mark.parametrize('mode',['changed','offline','manual'])
def test_repair_rejects_stale_or_protected_evidence(tmp_path,mode):
    db=Database(tmp_path/'vault.db');folder=files(tmp_path/'Pictures','art.jpg');aid=add(db,folder);plan=preview(db)
    if mode=='changed':(folder/'new.mkv').touch()
    elif mode=='offline':folder.rename(tmp_path/'Offline')
    else:scan_state.manual_match(db,aid,None)
    with pytest.raises(ValueError):apply(db,plan,[aid])
    assert db.anime(aid)['active'];db.connection.close()


def test_ovas_story_specials_and_manual_episode_roles_are_not_auto_attached(tmp_path):
    db=Database(tmp_path/'vault.db');bundle=tmp_path/'Anime'/'Example Complete Series'
    add(db,files(bundle/'Example S1','S01E01.mkv'),'Example',100)
    ova=add(db,files(bundle/'Example OVAs','Example Again OVA 01.mkv','Example Again OVA 02.mkv'),'Example OVAs')
    special=add(db,files(bundle/'Example Specials','Christmas Special.mkv'),'Example Specials')
    plan=preview(db)
    assert all(e['category']=='review' and e['action']=='none' for e in plan['entries'] if e['source_id'] in {ova,special})
    db.connection.close()


def row(i,title,remote=None,path=None,relations=(),kind='TV',adult=False):
    return {'id':i,'title':title,'source_folder_name':title,'root_path':path or '/Anime/'+title,'anilist_id':remote,'metadata_json':json.dumps({'id':remote,'isAdult':adult,'type':'ANIME','format':kind,'title':{'english':title},'relations':{'edges':list(relations)}}) if remote else '{}'}


@pytest.mark.parametrize('base,children',[
    ('Attack on Titan',['Season 1','Season 4 Part 3','OAD-OVA']),
    ('Shakugan no Shana',['','II','Movie']),
    ('Love Hina',['','OVAs','Specials']),
    ('School Rumble',['1st Semester','Extra Class OVA']),
    ('Code Geass',['Season 1','R2 Picture Drama']),
])
def test_explicit_bundles_relate_distinct_local_releases_without_rematching(base,children):
    rows=[row(i+1,(base+' '+c).strip(),100+i if i==0 else None,path=f'/Anime/{base} Complete Collection/{base} {c}') for i,c in enumerate(children)]
    # Picture drama subtitles require explicit official or manual evidence.
    groups=build_franchises(rows)
    if base=='Code Geass':assert not groups
    else:
        assert len(groups)==1 and set(groups[0].local_ids)=={r['id'] for r in rows}
        assert [r['anilist_id'] for r in rows][1:]==[None]*(len(rows)-1)


def test_verified_other_sequel_and_movie_alternative_but_not_tv_remake():
    def edge(i,title,kind,fmt='TV'):
        return {'relationType':kind,'node':{'id':i,'type':'ANIME','isAdult':False,'title':{'english':title},'format':fmt}}
    a=row(1,'Cyberpunk: Edgerunners',10);b=row(2,'Cyberpunk: Edgerunners 2',20,relations=[edge(10,'Cyberpunk: Edgerunners','OTHER')])
    assert build_franchises([a,b])[0].local_ids==(1,2)
    a=row(3,'Example',30);b=row(4,'Example Movie',40,kind='MOVIE',relations=[edge(30,'Example','ALTERNATIVE')])
    assert set(build_franchises([a,b])[0].local_ids)=={3,4}
    b=row(4,'Example remake',40,relations=[edge(30,'Example','ALTERNATIVE')]);assert not build_franchises([a,b])


def test_prefixes_duplicate_metadata_and_cross_scope_do_not_create_groups():
    assert not build_franchises([row(1,'Example',10),row(2,'Example unrelated',20)])
    assert not build_franchises([row(1,'DearS',63),row(2,'DearS',63)])
    rows=[row(1,'Example',10),row(2,'Example Season 2',20,adult=True)]
    assert not build_franchises(rows,manual=[{'name':'Unsafe','ids':[1,2]}])


def test_manual_membership_overrides_catalog_and_preserves_order(tmp_path):
    db=Database(tmp_path/'vault.db');a=add(db,files(tmp_path/'One','S01E01.mkv'),'Unrelated localized name',10);b=add(db,files(tmp_path/'Two','S01E01.mkv'),'Other title',20)
    f=db.create_franchise('Chosen family');db.add_to_franchise(f,b);db.add_to_franchise(f,a)
    rows=db.logical_anime_list();groups=build_franchises(rows,manual=manual_groups(db,rows))
    assert groups[0].local_ids==(b,a) and groups[0].name=='Chosen family'
    scan(tmp_path,db,match_online=False)
    assert [r['id'] for r in db.franchise_anime(f)]==[b,a]
    db.connection.close()


def test_distinct_physical_duplicate_review_preserves_every_row(tmp_path):
    db=Database(tmp_path/'vault.db');ids=[add(db,files(tmp_path/f'DearS {n}','S01E01.mkv'),'DearS',63) for n in (1,2)]
    plan=preview(db)
    assert all('Distinct physical releases' in e['duplicate_review'] for e in plan['entries'])
    assert len(db.anime_list())==2 and {e['source_id'] for e in plan['entries']}==set(ids)
    db.connection.close()


def test_roman_and_semester_evidence_rejects_wrong_season():
    from anime_hub.metadata import evaluate_candidate
    assert parse_title('[Group] Shana II [BD]').season==2
    assert parse_title('School Rumble 3rd Semester').season==3
    candidate={'id':2,'type':'ANIME','isAdult':False,'format':'TV','title':{'english':'Shana: Season III','romaji':'Shana III (Final)'}}
    assert not evaluate_candidate('Shana',candidate,season=1)['eligible']
    assert not evaluate_candidate('Shana',candidate)['eligible']
    assert classify_file(Path('Example_Ep01.mkv')).episode==1


def test_numbered_ova_series_gets_one_identity_job_not_one_per_episode(tmp_path):
    root=tmp_path/'Anime';folder=files(root/'Example OVAs','Example Again - OVA 01.mkv','Example Again - OVA 02.mkv','Example Again - OVA 03.mkv')
    db=Database(tmp_path/'vault.db');scan(root,db,match_online=False)
    aid=db.anime_list()[0]['id'];jobs=list(db.connection.execute("SELECT * FROM metadata_jobs WHERE operation='identify' AND state='pending'"))
    assert len(jobs)==1 and jobs[0]['media_id'] is None
    assert db.anime(aid)['alt_title']=='Example Again'
    assert len([r for r in db.media(aid) if r['kind']=='episode'])==3
    mid=db.media(aid)[0]['id']
    with db.connection:
        db.connection.execute('INSERT INTO scan_file_matches(media_id,parsed_title,format_hint) VALUES(?,?,?)',(mid,'Example Again OVA','OVA'))
    from anime_hub.metadata_jobs import enqueue
    enqueue(db,aid,{'title':'Example Again OVA','format':'OVA'},[db.media_by_id(mid)],media_id=mid);db.connection.commit()
    scan(root,db,match_online=False)
    job=db.connection.execute('SELECT state,outcome FROM metadata_jobs WHERE media_id=?',(mid,)).fetchone()
    assert tuple(job)==('completed','part_of_parent')
    db.connection.close()


@pytest.mark.parametrize('failure',['offline','new_story','cancel'])
def test_approved_extras_scan_failures_keep_last_complete_library(tmp_path,failure):
    db=Database(tmp_path/'vault.db');root=tmp_path/'Anime';bundle=root/'Example Complete Series'
    owner=add(db,files(bundle/'Example S1','S01E01.mkv'),'Example',100)
    folder=files(bundle/'Example Extras','Example NCOP.mkv');source=add(db,folder,'Example Extras')
    apply(db,preview(db),[source]);before=[tuple(r) for r in db.connection.execute('SELECT * FROM media')]
    if failure=='offline':folder.rename(tmp_path/'Disconnected')
    elif failure=='new_story':(folder/'S01E99.mkv').touch()
    scan(root,db,match_online=False,should_cancel=lambda:failure=='cancel')
    assert not db.last_scan_completed
    assert before==[tuple(r) for r in db.connection.execute('SELECT * FROM media')]
    assert db.anime(owner)['active'] and not db.anime(source)['active']
    db.connection.close()


def test_local_identity_survives_shared_remote_metadata_for_details_and_folder(tmp_path,monkeypatch):
    from anime_hub import app
    from PySide6.QtWidgets import QPushButton
    monkeypatch.setattr(app,'APP_DIR',tmp_path/'Profile');w=app.Window()
    try:
        ids=[add(w.db,files(tmp_path/f'Release {n}','S01E01.mkv'),f'Local {n}',2904) for n in (1,2)]
        opened=[];monkeypatch.setattr(w,'open_folder',opened.append)
        for aid in ids:
            w.show_detail(aid)
            button=next(b for b in w.stack.currentWidget().findChildren(QPushButton) if b.text()=='▣  Open Folder')
            button.click();assert opened[-1]==w.db.anime(aid)['root_path']
            assert w.current_anime_id==aid
            assert all(m['anime_id']==aid for m in w.db.playback_media(aid))
        group=build_franchises(w.db.logical_anime_list(),manual=[{'name':'Independent releases','ids':ids}])[0]
        w.show_library_franchise(ids,displayed_group=group)
        cards=w.stack.currentWidget().findChildren(app.Card)
        assert {c.anime_id for c in cards}==set(ids)
        cards[-1].clicked.emit(cards[-1].anime_id)
        assert w.current_anime_id==cards[-1].anime_id
    finally:w.close()


def test_repair_dialog_never_applies_until_checked_and_keeps_manual_owner(tmp_path,monkeypatch):
    from anime_hub import app
    from anime_hub.library_integrity_ui import LibraryRepair
    from PySide6.QtCore import Qt
    monkeypatch.setattr(app,'APP_DIR',tmp_path/'Profile');w=app.Window()
    try:
        folder=files(tmp_path/'Anime'/'Example','S01E01.mkv');owner=add(w.db,folder,'Example',10)
        ghost=add(w.db,files(folder/'Pictures','art.jpg'))
        monkeypatch.setattr(w,'_submit_discover_job',lambda key,work,done,failed,**kwargs:done(work()))
        dialog=LibraryRepair(w)
        assert w.db.anime(ghost)['active']
        dialog.apply();assert w.db.anime(ghost)['active']
        dialog.entries.setCurrentRow(next(i for i in range(dialog.entries.count()) if dialog.entries.item(i).data(Qt.UserRole)['source_id']==ghost))
        dialog.choose_owner();assert dialog.choices[ghost]==owner
        dialog.apply();assert not w.db.anime(ghost)['active']
        assert w.db.connection.execute('SELECT anime_id FROM media WHERE path LIKE ?',('%art.jpg',)).fetchone()[0]==owner
        dialog.close()
    finally:w.close()


def test_integrity_migration_backs_up_without_mutating_existing_media(tmp_path):
    import sqlite3
    db=Database(tmp_path/'vault.db');aid=add(db,files(tmp_path/'Example','S01E01.mkv'));mid=db.media(aid)[0]['id'];db.set_resume_position(mid,1000)
    before=[tuple(r) for r in db.connection.execute('SELECT * FROM media')]
    db.connection.executescript('DROP TABLE library_extra_owners; DROP TABLE library_repair_history;');db.connection.close()
    db=Database(tmp_path/'vault.db')
    assert before==[tuple(r) for r in db.connection.execute('SELECT * FROM media')]
    backup=next((tmp_path/'backups').glob('pre-library-integrity*.db'))
    c=sqlite3.connect(backup);assert c.execute('SELECT resume_position_ms FROM media WHERE id=?',(mid,)).fetchone()[0]==1000;c.close();db.connection.close()


def test_mixed_scope_legacy_manual_group_name_is_never_exposed(tmp_path):
    db=Database(tmp_path/'vault.db');ids=[add(db,files(tmp_path/f'Entry {n}','S01E01.mkv'),f'Entry {n}',100+n) for n in (1,2,3)]
    f=db.create_franchise('Private group label')
    for aid in ids:db.add_to_franchise(f,aid)
    db.set_metadata(ids[2],103,{'id':103,'isAdult':True,'title':{'english':'Private title'}})
    rows=[r for r in db.logical_anime_list() if db.anime_scope(r,fresh=False)=='normal']
    assert manual_groups(db,rows)==[]
    assert 'Private group label' not in json.dumps(preview(db))
    db.connection.close()


def test_repair_reserves_writer_before_fresh_validation_and_backup(tmp_path,monkeypatch):
    import sqlite3
    from anime_hub import library_integrity as integrity
    db=Database(tmp_path/'vault.db');aid=add(db,files(tmp_path/'Pictures','art.jpg'));plan=preview(db)
    original=integrity.preview;blocked=[]
    def validate(database,scope):
        assert database.connection.in_transaction
        other=sqlite3.connect(database.path,timeout=.01)
        try:
            with pytest.raises(sqlite3.OperationalError,match='locked'):
                other.execute('UPDATE anime SET active=0 WHERE id=?',(aid,))
            blocked.append(True)
        finally:other.close()
        return original(database,scope)
    monkeypatch.setattr(integrity,'preview',validate)
    backup=apply(db,plan,[aid]);assert blocked and backup.is_file() and not db.anime(aid)['active']
    assert not db.connection.in_transaction
    db.connection.close()


@pytest.mark.parametrize('move',['owner','extras','bundle'])
def test_approved_extras_follow_stable_ids_after_renames(tmp_path,move):
    db=Database(tmp_path/'vault.db');root=tmp_path/'Anime';bundle=root/'Example Complete Series'
    folder=files(bundle/'Example S1','S01E01.mkv');extras=files(bundle/'Example Extras','Example NCOP.mkv')
    owner=add(db,folder,'Example',100);source=add(db,extras,'Example Extras')
    apply(db,preview(db),[source]);mid=next(m['id'] for m in db.media(owner) if m['kind']=='bonus');db.set_resume_position(mid,1234)
    before={m['id'] for m in db.connection.execute('SELECT id FROM media')}
    if move=='owner':folder.rename(bundle/'Example Season 1')
    elif move=='extras':extras.rename(bundle/'Example Bonus Features')
    else:bundle.rename(root/'Renamed Complete Collection')
    scan(root,db,match_online=False)
    assert db.last_scan_completed and db.media_by_id(mid)['anime_id']==owner
    assert db.media_by_id(mid)['present'] and db.media_by_id(mid)['resume_position_ms']==1234
    assert before=={m['id'] for m in db.connection.execute('SELECT id FROM media')}
    assert not db.anime(source)['active'] and len(db.anime_list())==1
    db.connection.close()


def test_archive_lock_closes_private_repair_preview(tmp_path,monkeypatch):
    from anime_hub import app
    from anime_hub.library_integrity_ui import LibraryRepair
    monkeypatch.setattr(app,'APP_DIR',tmp_path/'Profile');w=app.Window()
    try:
        aid=add(w.db,files(tmp_path/'Private artwork','art.jpg'),'Private title')
        w.db.set_metadata(aid,900,{'id':900,'isAdult':True,'type':'ANIME','title':{'english':'Private title'}})
        w.db.set_setting('restricted_unlocked','1')
        monkeypatch.setattr(w,'_submit_discover_job',lambda key,work,done,failed,**kwargs:done(work()))
        dialog=LibraryRepair(w,'restricted');dialog.show();assert dialog.isVisible()
        w.lock_restricted();assert not dialog.isVisible()
        assert w.db.setting('restricted_unlocked')=='0'
    finally:w.close()
