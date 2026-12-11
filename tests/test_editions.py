import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from anime_hub.database import Database
from anime_hub.scanner import scan
from anime_hub.editions import auto_group,technical_tags


def release(db,root,name='DearS (2004)',count=13,identifier=99001,adult=False):
    root.mkdir(parents=True,exist_ok=True)
    aid=db.upsert_anime(str(root),name,'','TV Anime',str(root),root.name,name,1,2004)
    for n in range(1,count+1):
        path=root/f'Episode {n:02}.mkv';path.write_bytes((str(n)+'media').encode())
        db.upsert_media(aid,SimpleNamespace(path=path,kind='episode',season=1,episode=n,episode_label=str(n)))
    db.set_metadata(aid,identifier,dict(id=identifier,type='ANIME',isAdult=adult,title={'english':name},seasonYear=2004,format='TV',episodes=13))
    db.connection.execute("UPDATE anime SET last_successful_scan='2026-12-10',availability='Present' WHERE id=?",(aid,));db.connection.commit()
    return aid


@pytest.fixture
def editions(tmp_path):
    db=Database(tmp_path/'vault.db')
    a=release(db,tmp_path/'DearS (2004)'/'US Blu-ray (1080p)')
    b=release(db,tmp_path/'DearS (2004)'/'JP DVD (576p)')
    yield db,a,b,tmp_path
    db.connection.close()


def test_one_logical_entry_two_independent_editions_and_storage(editions):
    db,a,b,_=editions;before={r['id']:r['path'] for aid in (a,b) for r in db.media(aid)}
    gid=db.editions.link(a,b,equivalent=True)
    rows=db.logical_anime_list();assert len(rows)==1 and rows[0]['id']==gid<0
    assert rows[0]['episode_count']==13 and rows[0]['edition_count']==2
    assert rows[0]['edition_storage_bytes']==sum(Path(p).stat().st_size for p in before.values())
    assert {r['id']:r['path'] for aid in (a,b) for r in db.media(aid)}==before
    assert len(db.anime_list())==2 and len(db.editions.files(gid))==26


def test_shared_watch_but_no_resume_timestamp_transfer(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    left=db.media(a)[4];right=db.media(b)[4]
    db.set_resume_position(left['id'],120000);db.set_resume_position(right['id'],30000)
    db.set_watched(left['id'],True)
    assert db.media_by_id(right['id'])['watched']==1
    assert db.media_by_id(right['id'])['resume_position_ms']==30000
    assert db.anime_progress(gid)==(1,13)
    db.editions.set_choice(gid,b,default=True)
    assert db.next_unwatched(gid)['anime_id']==b


def test_equal_numbers_are_not_automatic_equivalence(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b)
    db.set_watched(db.media(a)[0]['id'],True)
    assert db.editions.playback_rows(gid,b)[0]['watched']==0
    assert not db.editions.snapshot()['links'].get(db.media(b)[0]['id'])


def test_different_counts_require_mapping(editions):
    db,a,b,_=editions;db.connection.execute('DELETE FROM media WHERE anime_id=? AND episode=13',(b,));db.connection.commit()
    gid=db.editions.link(a,b,equivalent=True)
    assert db.anime_progress(gid)==(0,13)
    assert not any(db.editions.snapshot()['links'].get(r['id']) for r in db.media(b))


def test_manual_combined_and_split_episode_mapping(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b)
    files=db.media(b);keys=list(db.editions.snapshot()['episodes'][-gid])
    db.editions.mapping(files[0]['id'],keys[:2])
    db.set_watched(files[0]['id'],True);assert db.anime_progress(gid)[0]==2
    db.editions.mapping(files[1]['id'],[keys[2]]);db.editions.mapping(files[2]['id'],[keys[2]])
    db.set_watched(files[1]['id'],True);assert db.anime_progress(gid)[0]==2
    db.set_watched(files[2]['id'],True);assert db.anime_progress(gid)[0]==3
    db.set_all_watched(gid,False)
    db.set_watched(files[1]['id'],True);assert db.anime_progress(gid)[0]==0
    db.set_watched(files[2]['id'],True);assert db.anime_progress(gid)[0]==1


def test_rewatching_one_piece_never_erases_shared_completion(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b)
    key=list(db.editions.snapshot()['episodes'][-gid])[0];files=db.media(b)
    db.editions.mapping(files[0]['id'],[key]);db.editions.mapping(files[1]['id'],[key])
    db.set_watched(db.media(a)[0]['id'],True)
    db.set_watched(files[0]['id'],True)
    assert db.anime_progress(gid)[0]==1


def test_favorite_rating_status_collection_are_shared(editions):
    from anime_hub.organization import Organization
    from anime_hub.manga_library import MangaStore
    db,a,b,_=editions;db.set_manual_status('Planning',anime_id=a);cid=db.create_collection('Favorites')
    db.add_to_collection(cid,a);gid=db.editions.link(a,b,equivalent=True)
    db.set_favorite(b,True);db.set_personal_rating('ANIME',b,8.5);db.set_manual_status('Watching',anime_id=b)
    assert db.anime(gid)['favorite']==1 and db.personal_rating('ANIME',a)==17
    assert db.manual_status(anime_id=a)=='Watching' and db.manual_status(anime_id=gid)=='Watching'
    org=Organization(db,MangaStore(db));assert len(org.collection(cid))==1
    assert org.resolve('local:'+str(b)).key=='local:'+str(gid)
    assert len(org.search('DVD'))==1


def test_default_removal_offline_fallback_and_restoration(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    assert db.next_unwatched(gid)['anime_id']==a
    db.editions.remove(a);assert db.next_unwatched(gid)['anime_id']==b
    assert db.anime(gid)['edition_count']==1
    db.editions.remove(a,False);db.connection.execute("UPDATE anime SET availability='Source unavailable' WHERE id=?",(a,));db.connection.commit()
    assert db.next_unwatched(gid)['anime_id']==b
    db.connection.execute("UPDATE anime SET availability='Present' WHERE id=?",(a,));db.connection.commit()
    assert db.next_unwatched(gid)['anime_id']==a


def test_ungroup_preserves_ids_state_files_and_manual_separation(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    db.set_favorite(gid,True);db.set_watched(db.media(a)[0]['id'],True)
    paths=[Path(r['path']) for aid in (a,b) for r in db.media(aid)]
    db.editions.detach(b);db.editions.detach(a)
    assert len(db.logical_anime_list())==2 and db.anime(b)['favorite']==1
    assert db.media(b)[0]['watched']==1 and all(p.read_bytes() for p in paths)
    auto_group(db);assert len(db.logical_anime_list())==2


def test_ungroup_can_restore_original_preferences(editions):
    db,a,b,_=editions;db.set_personal_rating('ANIME',b,5);gid=db.editions.link(a,b,equivalent=True)
    db.set_personal_rating('ANIME',gid,9);db.editions.detach(b,True)
    assert db.personal_rating('ANIME',b)==10 and db.personal_rating('ANIME',gid)==18


def test_cross_scope_grouping_rejected_and_reclassification_quarantined(editions):
    from anime_hub.organization import Organization
    from anime_hub.manga_library import MangaStore
    db,a,b,_=editions
    info=json.loads(db.anime(b)['metadata_json']);info['isAdult']=True;db.set_metadata(b,99001,info)
    with pytest.raises(ValueError):db.editions.link(a,b,equivalent=True)
    info['isAdult']=False;db.set_metadata(b,99001,info);gid=db.editions.link(a,b,equivalent=True)
    info['isAdult']=True;db.connection.execute('UPDATE anime SET metadata_json=? WHERE id=?',(json.dumps(info),b));db.connection.commit()
    public=Organization(db,MangaStore(db))
    assert len(public.entities)==1
    entity=next(iter(public.entities.values()));assert entity.local['id']==a
    assert not entity.local.get('edition_count') and 'DVD' not in str(entity.local)
    assert db.editions.group(gid) is None


def test_reordered_mapping_drives_next_episode(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True);files=db.media(b);keys=list(db.editions.snapshot()['episodes'][-gid])
    db.editions.mapping(files[0]['id'],[keys[1]]);db.editions.mapping(files[1]['id'],[keys[0]])
    first=db.next_unwatched(gid,b);assert first['id']==files[1]['id']
    assert db.adjacent_episode(gid,first['id'],1)['id']==files[0]['id']


def test_missing_default_episode_uses_mapped_other_edition(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    first=db.media(a)[0];db.connection.execute('UPDATE media SET present=0 WHERE id=?',(first['id'],));db.connection.commit()
    assert db.next_unwatched(gid)['anime_id']==b
    assert db.next_unwatched(gid,a) is None


def test_auto_sibling_editions_and_extras_survive_rescans(tmp_path):
    root=tmp_path/'Anime';parent=root/'DearS (2004)';a=parent/'US Blu-ray (1080p)';b=parent/'JP DVD (576p)'
    for folder in (a,b):
        folder.mkdir(parents=True)
        for n in range(1,14):(folder/f'Episode {n:02}.mkv').write_bytes(b'media')
    (b/'Extras').mkdir();(b/'Extras'/'NCOP.mkv').write_bytes(b'creditless')
    db=Database(tmp_path/'vault.db');scan(root,db,match_online=False)
    rows=db.logical_anime_list();assert len(rows)==1 and rows[0]['edition_count']==2 and rows[0]['episode_count']==13
    sources={r['root_path']:r['id'] for r in db.anime_list()};gid=rows[0]['id']
    extras=[r for r in db.editions.files(gid) if r['kind']!='episode'];assert len(extras)==1 and extras[0]['anime_id']==sources[str(b)]
    db.editions.rename(sources[str(b)],'Original Japanese DVD');db.editions.set_choice(gid,sources[str(b)],default=True)
    scan(root,db,match_online=False)
    assert db.logical_anime_list()[0]['id']==gid and db.editions.chosen(gid)==sources[str(b)]
    assert any(r['edition_name']=='Original Japanese DVD' for r in db.editions.members(gid))
    db.editions.detach(sources[str(b)]);scan(root,db,match_online=False);assert len(db.logical_anime_list())==2
    db.connection.close()


def test_existing_single_parent_identity_survives_edition_narrowing(tmp_path):
    root=tmp_path/'Anime';folder=root/'DearS (2004)'/'US Blu-ray (1080p)';db=Database(tmp_path/'vault.db')
    old=release(db,folder.parent,count=0);folder.mkdir()
    for n in range(1,14):
        f=folder/f'Episode {n:02}.mkv';f.write_bytes(b'media');db.upsert_media(old,SimpleNamespace(path=f,kind='episode',season=1,episode=n))
    db.set_favorite(old,True);db.set_personal_rating('ANIME',old,9);media_ids=[r['id'] for r in db.media(old)]
    scan(root,db,match_online=False)
    rows=db.logical_anime_list();assert len(rows)==1 and rows[0]['id']==old
    assert db.anime(old)['favorite'] and db.personal_rating('ANIME',old)==18
    assert [r['id'] for r in db.media(old)]==media_ids
    db.connection.close()


def test_resolution_or_same_remote_id_alone_never_auto_groups(editions):
    db,a,b,path=editions
    db.connection.execute('UPDATE anime SET root_path=? WHERE id=?',(str(path/'Show 720p'),b));db.connection.commit()
    auto_group(db);assert len(db.logical_anime_list())==2


def test_filename_tags_are_explicit_hints_not_probed_facts():
    tags=technical_tags('[AstroRes] DearS US Blu-ray 1080p HEVC 10bit Dual FLAC')
    assert tags['source']=='Blu-ray' and tags['resolution']=='1080p' and tags['audio']=='FLAC'
    assert technical_tags('DearS')=={}


def test_collections_and_franchises_count_once_and_remove_shared(editions):
    db,a,b,_=editions
    cid=db.create_collection('Classics');db.add_to_collection(cid,a)
    fid=db.create_franchise('DearS');db.add_to_franchise(fid,a)
    gid=db.editions.link(a,b,equivalent=True)
    assert db.collections()[0]['item_count']==1
    assert [r['id'] for r in db.collection_anime(cid)]==[gid]
    assert [r['id'] for r in db.franchise_anime(fid)]==[gid]
    db.remove_from_collection(cid,b)
    assert db.collections()[0]['item_count']==0
    db.remove_from_franchise(fid,b)
    assert db.franchise_anime(fid)==[]


def test_zero_fractional_labels_alternates_and_extras_are_not_collapsed(editions):
    db,a,b,path=editions
    for aid in (a,b):
        for number,label in enumerate(('0','0.25','0.923'),100):
            file=Path(db.anime(aid)['root_path'])/f'Stage {label}.mkv';file.write_bytes(b'bonus')
            db.upsert_media(aid,SimpleNamespace(path=file,kind='episode',season=1,episode=number,episode_label=label))
    gid=db.editions.link(a,b,equivalent=True)
    eps=db.editions.snapshot()['episodes'][-gid]
    assert {'1:0','1:0.25','1:0.923'}<=set(eps)
    assert db.anime_progress(gid)==(0,16)
    extra=path/'alternate.mkv';extra.write_bytes(b'alt')
    db.upsert_media(b,SimpleNamespace(path=extra,kind='alternate',season=1,episode=1))
    db.editions.reconcile()
    assert db.anime_progress(gid)==(0,16)
    assert not db.editions.snapshot()['links'].get(next(r['id'] for r in db.media(b) if r['path']==str(extra)))


def test_storage_deduplicates_same_file_identity(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    left,right=db.media(a)[0],db.media(b)[0]
    db.connection.execute('UPDATE media SET file_identity=? WHERE id IN (?,?)',('same-file',left['id'],right['id']));db.connection.commit()
    rows=db.editions.storage_rows({gid})
    assert sum(r[0] for r in rows)==25
    assert db.anime(gid)['edition_storage_files']==25


def test_airing_and_lan_use_logical_identity_and_physical_paths(editions):
    from anime_hub.airing_updates import AiringUpdates
    from anime_hub.lan_catalog import Catalog
    from anime_hub.manga_library import MangaStore
    from anime_hub.lan_auth import APIError
    db,a,b,path=editions;gid=db.editions.link(a,b,equivalent=True)
    store=AiringUpdates(db)
    assert len(store.local_titles()[99001])==1
    assert store.availability(99001,1)=='present'
    catalog=Catalog(db,MangaStore(db),'normal',path)
    assert len(catalog.anime_list())==1
    file=db.media(b)[0]
    assert catalog.episode(catalog.media(file['id']))['edition_id']==b
    assert catalog.media_path(file['id'])==Path(file['path']).resolve()
    db.editions.remove(b)
    with pytest.raises(APIError):catalog.media(file['id'])


def test_full_ungroup_removes_orphan_presentation_keys(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    cid=db.create_collection('Test');db.add_to_collection(cid,gid)
    db.set_manual_status('Watching','normal',anime_id=gid)
    db.editions.detach(b);db.editions.detach(a)
    assert db.editions.snapshot()['groups']=={}
    assert not db.connection.execute('SELECT 1 FROM collection_entries WHERE entity_key=?',(f'local:{gid}',)).fetchone()
    assert len(db.logical_anime_list())==2


def test_real_window_edition_selector_and_statistics(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QComboBox,QLabel
    from PySide6.QtTest import QTest
    from anime_hub import app
    from anime_hub.editions_ui import EditionDialog,MappingDialog
    application=QApplication.instance() or QApplication([])
    monkeypatch.setattr(app,'APP_DIR',tmp_path)
    window=app.Window();window.resize(1600,950);window.show()
    try:
        a=release(window.db,tmp_path/'DearS'/'US Blu-ray (1080p)')
        b=release(window.db,tmp_path/'DearS'/'JP DVD (576p)')
        gid=window.db.editions.link(a,b,equivalent=True)
        window._library_cache_dirty=True;window.show_detail(gid);QTest.qWait(30)
        combo=window.stack.currentWidget().findChild(QComboBox,'editionSelector')
        assert combo and combo.count()==2
        combo.setCurrentIndex(combo.findData(b));QTest.qWait(30)
        assert window.db.editions.chosen(gid,selected=True)==b
        assert window.db.editions.chosen(gid)==a
        dialog=EditionDialog(window,gid);assert dialog.list.count()==2;dialog.close()
        mapping=MappingDialog(window,gid,b);assert mapping.table.rowCount()==13;mapping.close()
        window.db.set_watched(window.db.media(a)[0]['id'],True)
        window._library_cache_dirty=True;window.show_library(view_mode='Individual Titles');QTest.qWait(30)
        cards=window.stack.currentWidget().findChildren(app.Card);assert len(cards)==1
        card=cards[0]
        assert not card._poster_art.geometry().intersects(card.title_label.geometry())
        assert card.findChild(QLabel,'editionCardInfo').geometry().bottom()<card.height()
        _,_,_,data=window._dashboard_data()
        assert data['indexed']==13 and data['physical_episode_files']==26 and data['editions_owned']==2
        window.show_statistics();QTest.qWait(30)
        assert any('26 physical regular files' in label.text() for label in window.stack.currentWidget().findChildren(QLabel))
    finally:
        window.close();application.processEvents()


def test_migration_backup_and_restoration_preserve_original_rows(tmp_path):
    import sqlite3
    db=Database(tmp_path/'old.db');aid=release(db,tmp_path/'Standalone')
    db.set_watched(db.media(aid)[0]['id'],True);db.set_resume_position(db.media(aid)[1]['id'],12345)
    db.set_favorite(aid,True);db.set_personal_rating('ANIME',aid,8)
    # Model the released schema, which has no edition tables.
    for table in ('edition_episode_links','edition_episodes','edition_members','edition_franchises','edition_history','edition_separations','edition_groups'):
        db.connection.execute('DROP TABLE '+table)
    db.connection.commit()
    before={table:[tuple(row) for row in db.connection.execute('SELECT * FROM '+table)] for table in ('anime','media','manual_status','collection_entries')}
    db.connection.close();upgraded=Database(tmp_path/'old.db')
    assert {table:[tuple(row) for row in upgraded.connection.execute('SELECT * FROM '+table)] for table in before}==before
    assert upgraded.logical_anime_list()[0]['id']==aid
    backups=list((tmp_path/'backups').glob('pre-editions-*.db'));assert len(backups)==1
    original=sqlite3.connect(backups[0])
    assert original.execute('PRAGMA quick_check').fetchone()[0]=='ok'
    assert original.execute("SELECT 1 FROM sqlite_master WHERE name='edition_groups'").fetchone() is None
    assert {table:original.execute('SELECT * FROM '+table).fetchall() for table in before}==before
    original.close();upgraded.connection.close()


def test_metadata_queue_has_one_title_job_for_group(editions):
    from anime_hub.metadata_jobs import enqueue_existing
    db,a,b,_=editions
    for aid in (a,b):db.set_metadata(aid,None,{})
    enqueue_existing(db);assert db.connection.execute("SELECT COUNT(*) FROM metadata_jobs WHERE operation='identify' AND state='pending'").fetchone()[0]==2
    gid=db.editions.link(a,b,equivalent=True);enqueue_existing(db)
    assert db.connection.execute("SELECT COUNT(*) FROM metadata_jobs WHERE operation='identify' AND state='pending'").fetchone()[0]==1
    # Scanning the non-default edition also refreshes the one logical owner.
    enqueue_existing(db,{b})
    assert db.connection.execute("SELECT COUNT(*) FROM metadata_jobs WHERE operation='identify' AND state='pending'").fetchone()[0]==1


def test_clearing_shared_status_does_not_reveal_original_status(editions):
    from anime_hub.organization import Organization
    from anime_hub.manga_library import MangaStore
    db,a,b,_=editions;db.set_manual_status('Watching','normal',anime_id=a)
    gid=db.editions.link(a,b,equivalent=True);db.set_manual_status(None,'normal',anime_id=b)
    assert db.manual_status('normal',anime_id=a) is None
    assert Organization(db,MangaStore(db)).resolve(f'local:{gid}').status is None


def test_reconciliation_retiring_and_restoring_one_edition(tmp_path):
    root=tmp_path/'Anime';parent=root/'DearS (2004)'
    for name in ('US Blu-ray (1080p)','JP DVD (576p)'):
        folder=parent/name;folder.mkdir(parents=True)
        for n in range(1,14):(folder/f'Episode {n:02}.mkv').write_bytes(b'media')
    db=Database(tmp_path/'vault.db');scan(root,db,match_online=False)
    row=db.logical_anime_list()[0];gid=row['id'];members=db.editions.members(gid);a,b=[r['id'] for r in members]
    db.set_watched(db.media(a)[0]['id'],True)
    original=Path(db.anime(a)['root_path']);parked=tmp_path/'parked';original.rename(parked)
    scan(root,db,match_online=False)
    assert db.anime_progress(gid)==(1,13) and len(db.logical_anime_list())==1
    assert db.editions.chosen(gid)==b
    parked.rename(original);scan(root,db,match_online=False)
    assert {r['id'] for r in db.editions.members(gid)}=={a,b}
    assert db.anime_progress(gid)==(1,13)
    root.rename(tmp_path/'disconnected')
    scan(root,db,match_online=False)
    assert db.last_scan_completed is False and len(db.logical_anime_list())==1
    assert db.anime_progress(gid)==(1,13)
    db.connection.close()


def test_manual_cross_root_link_and_move_preserve_file_resume(editions):
    db,a,b,path=editions;gid=db.editions.link(a,b,equivalent=True)
    c=release(db,path/'Other Root'/'DearS DVD')
    db.set_resume_position(db.media(b)[0]['id'],42000)
    moved=db.editions.move(b,c,equivalent=True)
    assert moved!=gid and db.editions.same(b,c) and not db.editions.same(a,b)
    assert db.media_by_id(db.media(b)[0]['id'])['resume_position_ms']==42000
    assert len(db.logical_anime_list())==2


def test_quarantined_source_can_be_separated_without_borrowing_private_state(editions):
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    private=json.loads(db.anime(b)['metadata_json']);private['isAdult']=True
    db.connection.execute('UPDATE anime SET metadata_json=? WHERE id=?',(json.dumps(private),b));db.connection.commit()
    before=db.anime(b)['metadata_json'];db.editions.detach(a)
    assert db.editions.group(a) is None
    assert db.anime(b)['metadata_json']==before and db.anime_scope(b)=='restricted'
    assert db.anime_scope(a)=='normal'


def test_unknown_edition_file_sizes_are_not_reported_as_zero(editions):
    from anime_hub.editions_ui import group_size_text,files_size_text
    db,a,b,_=editions;gid=db.editions.link(a,b,equivalent=True)
    db.connection.execute('UPDATE media SET size_bytes=NULL');db.connection.commit()
    assert group_size_text(db.anime(gid))=='Size unknown'
    assert files_size_text(db.editions.files(gid))=='Size unknown'


def test_alternate_revision_does_not_become_a_required_split_piece(editions):
    db,a,b,path=editions;gid=db.editions.link(a,b,equivalent=True)
    old=db.media(b)[0]
    db.connection.execute("UPDATE media SET kind='alternate' WHERE id=?",(old['id'],))
    newer=Path(db.anime(b)['root_path'])/'Episode 01v2.mkv';newer.write_bytes(b'revision')
    db.upsert_media(b,SimpleNamespace(path=newer,kind='episode',season=1,episode=1,episode_label='1'))
    db.connection.commit();db.editions.reconcile()
    current=next(r for r in db.media(b) if r['path']==str(newer))
    assert not db.editions.snapshot()['links'].get(old['id'])
    db.set_watched(current['id'],True)
    assert db.anime_progress(gid)==(1,13)
    assert db.media_by_id(old['id'])['watched']==0
