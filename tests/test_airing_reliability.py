"""Schedule evidence and notification lifecycle regressions, no live network."""
import time
import pytest
from anime_hub.database import Database
from anime_hub.airing_updates import AiringUpdates, fetch_vault_airing
from test_airing_updates import schedule
from test_cross_media import anime, remote, window


@pytest.fixture
def vault(tmp_path,monkeypatch):
    clock=[2000000000]
    monkeypatch.setattr('anime_hub.airing_updates.time.time',lambda:clock[0])
    db=Database(tmp_path/'airing.db');aid=anime(db,tmp_path/'show',91)
    item={**remote(91),'status':'RELEASING','episodes':12}
    db.set_metadata(aid,91,item);db.set_manual_status('Watching',anime_id=aid)
    db.connection.execute("UPDATE anime SET last_successful_scan='2026-12-08',availability='Present' WHERE id=?",(aid,))
    db.connection.execute('DELETE FROM media WHERE anime_id=?',(aid,))
    for n in range(1,11):
        db.connection.execute("INSERT INTO media(anime_id,path,season,episode,kind,detected_kind,present,episode_label) VALUES(?,?,?,?,?,?,1,?)",(aid,str(tmp_path/f'S01E{n:02}.mkv'),1,n,'episode','episode',str(n)))
    db.connection.commit();store=AiringUpdates(db)
    yield db,store,aid,item,clock
    db.connection.close()


def refresh(vault,episodes=range(1,12),future=None):
    db,s,aid,item,clock=vault;now=clock[0]
    rows=[schedule(91,n,now-1000+n) for n in episodes]
    if future:rows.append(schedule(91,*future))
    s.schedule.success([91],rows,now,now-90*86400)
    s.ingest(rows,now);s.schedule.reconcile_notifications()
    return s.vault_titles()[0]


def test_ten_local_eleven_aired_and_persistent_deduplicated_notification(vault):
    db,s,aid,item,clock=vault;r=refresh(vault)
    assert r['episode']==11 and r['local_latest']==10 and r['missing']==[11], (r,s.inventory())
    assert r['status']=='Episode 11 missing' and r['eligible'] and r['fresh']
    assert len(s.history(unread=True))==1
    refresh(vault);assert len(s.history(unread=True))==1
    s.mark(91,11,dismiss=True);refresh(vault)
    assert not s.history(unread=True) and s.vault_titles()[0]['missing']==[11]
    other=Database(db.path);again=AiringUpdates(other)
    assert again.vault_titles()[0]['missing']==[11] and not again.history(unread=True)
    other.connection.close()


def test_read_and_dismiss_never_resurrect_old_up_to_date(vault):
    db,s,*_=vault;refresh(vault);s.mark(91,11)
    assert not s.history(unread=True) and s.vault_titles()[0]['status']=='Episode 11 missing'
    s.mark(91,11,dismiss=True);assert s.vault_titles()[0]['status']=='Episode 11 missing'


def test_future_clock_boundary_requires_reverification_and_delays_preserve_tombstones(vault):
    db,s,aid,item,clock=vault;r=refresh(vault,range(1,11),future=(11,clock[0]+60))
    assert r['status']=='Up to Date' and not s.history(unread=True)
    clock[0]+=61;r=s.vault_titles()[0]
    assert not r['fresh'] and r['status']!='Up to Date'
    refresh(vault);assert len(s.history(unread=True))==1
    s.mark(91,11,dismiss=True)
    r=refresh(vault,range(1,11),future=(11,clock[0]+3600))
    assert r['missing']==[] and not s.history(unread=True)
    refresh(vault);assert not s.history(unread=True)


def test_stale_failed_null_and_withdrawn_schedules_do_not_claim_success(vault):
    db,s,aid,item,clock=vault;refresh(vault,range(1,11))
    clock[0]+=7201;assert s.vault_titles()[0]['status']!='Up to Date'
    s.schedule.failure([91],clock[0],clock[0]+300,RuntimeError('private path'))
    r=s.vault_titles()[0];assert not r['fresh'] and r['error']=='Schedule unavailable'
    r=refresh(vault,[]);assert r['episode'] is None and r['status']!='Up to Date'
    assert not s.history() # withdrawn evidence cannot fall back to old events


def test_watch_follow_independent_and_source_unavailable_suppresses_bell(vault):
    db,s,aid,item,clock=vault;db.set_manual_status('Paused',anime_id=aid)
    refresh(vault);assert not s.history(unread=True)
    s.set_follow(item,True);refresh(vault);assert len(s.history(unread=True))==1
    s.set_follow(item,False);assert not s.history(unread=True)
    db.set_manual_status('Watching',anime_id=aid);refresh(vault)
    s.schedule.success([91],[],clock[0],clock[0]-90*86400,[91])
    assert s.vault_titles()[0]['status']=='Local source unavailable' and not s.history(unread=True)


def test_arrival_resolves_notification_and_history_reads_do_not_write(vault):
    db,s,aid,item,clock=vault;refresh(vault)
    db.connection.execute("INSERT INTO media(anime_id,path,season,episode,episode_label,kind,detected_kind,present) VALUES(?, 'S01E11.mkv',1,11,'11','episode','episode',1)",(aid,));db.connection.commit()
    s.schedule.reconcile_notifications();assert not s.history(unread=True)
    assert s.vault_titles()[0]['status']=='Up to Date'
    changes=db.connection.total_changes;s.history();s.history();assert db.connection.total_changes==changes


def test_notification_flag_writes_reuse_one_inventory(vault,monkeypatch):
    db,s,aid,item,clock=vault;refresh(vault)
    db.connection.execute('UPDATE airing_updates SET is_read=0');db.connection.commit()
    reads=[];original=s.inventory
    monkeypatch.setattr(s,'inventory',lambda:reads.append(1) or original())
    s.schedule.reconcile_notifications()
    assert len(reads)<=2 # One summary snapshot plus one transaction snapshot, not one per event.
    assert len(s.history(unread=True))==1


def test_fractional_bonus_does_not_count_playback_ordinal_and_gaps_detected(vault):
    db,s,aid,item,clock=vault
    db.connection.execute("UPDATE media SET episode_label='0.25' WHERE episode=5")
    db.connection.execute("INSERT INTO media(anime_id,path,season,episode,episode_label,kind,detected_kind,present) VALUES(?,'S00E00.mkv',0,99,'0','episode','episode',1)",(aid,));db.connection.commit()
    r=refresh(vault);assert r['missing']==[5,11] and r['numbering_confident']
    db.connection.execute("UPDATE media SET season=2 WHERE episode=10");db.connection.commit()
    r=refresh(vault);assert r['status']=='Episode mapping needs review' and not s.history(unread=True)


def test_incomplete_index_never_notifies_or_claims_up_to_date(vault):
    db,s,aid,item,clock=vault
    db.connection.execute('UPDATE anime SET last_successful_scan=NULL WHERE id=?',(aid,));db.connection.commit()
    refresh(vault);assert not s.history(unread=True)
    assert not s.vault_titles()[0]['indexing_complete']


def test_partial_or_wrong_catalog_is_failure():
    for payload in ({'Page':{'media':[]}}, {'Page':{'media':[{**remote(92),'status':'RELEASING'}]}}):
        with pytest.raises(RuntimeError):fetch_vault_airing([91],2000000000,request=lambda *_:payload)


def test_finished_incomplete_collection_still_has_missing_event(vault):
    db,s,aid,item,clock=vault
    db.set_metadata(aid,91,{**item,'status':'FINISHED'})
    r=refresh(vault)
    assert r['missing']==[11] and len(s.history(unread=True))==1
    assert r['external_status']=='FINISHED'


def test_finished_catalog_gaps_without_air_dates_are_not_invented_notifications(vault):
    db,s,aid,item,clock=vault
    db.set_metadata(aid,91,{**item,'status':'FINISHED'})
    r=refresh(vault,[])
    assert r['catalog_missing']==[11,12] and r['episode'] is None
    assert 'air dates unverified' in r['status'] and not s.history(unread=True)


def test_range_like_parent_name_does_not_poison_numbering(vault):
    db,s,aid,item,clock=vault
    db.connection.execute("UPDATE media SET path=replace(path,'S01E','E12-13/S01E')")
    db.connection.commit();r=refresh(vault)
    assert r['numbering_confident'] and r['missing']==[11]


def test_rate_limit_persists_safe_error_and_keeps_dismissal(vault):
    from anime_hub.anilist_transport import Deferred
    db,s,aid,item,clock=vault;refresh(vault);s.mark(91,11,dismiss=True)
    s.schedule.failure([91],clock[0],clock[0]+120,Deferred('rate_limited',clock[0]+120,429))
    r=s.vault_titles()[0]
    assert not r['fresh'] and r['error']=='Rate limited' and r['missing']==[11]
    refresh(vault);assert not s.history(unread=True)


def test_shared_scheduler_receives_airing_requests(monkeypatch):
    from types import SimpleNamespace
    from anime_hub.airing_state import scheduled_request
    calls=[]
    fake=SimpleNamespace(request=lambda *a,**kw:calls.append(kw) or SimpleNamespace(payload={'data':{'Page':{}}}))
    monkeypatch.setattr('anime_hub.anilist_transport.get_scheduler',lambda:fake)
    assert scheduled_request('query',{})=={'Page':{}}
    assert calls[0]['origin']=='airing' and calls[0]['ttl']==60 and calls[0]['max_retries']==0


def test_season_card_status_updates_in_place(window):
    from anime_hub.app import SeasonCard
    w,qt,aid,*_=window;item={**remote(11),'status':'RELEASING'};w.db.set_metadata(aid,11,item)
    card=SeasonCard(item,True,w._load_remote_artwork,compact=True)
    w._register_status_card(card,'normal',w.db.entity_key_for_anime(aid));w._add_airing_card_menu(card,item)
    assert card.secondary.text()!='Up to Date'
    w.airing_updates.ingest([schedule(11,11,int(time.time())-10)])
    w._refresh_airing_card_markers()
    assert '11 missing' in card.secondary.text()
    card.deleteLater()


def test_background_callback_updates_season_text_without_reopening(window,monkeypatch):
    from anime_hub.app import SeasonCard
    w,qt,aid,*_=window;item={**remote(11),'status':'RELEASING'}
    w.db.set_metadata(aid,11,item)
    card=SeasonCard(item,True,w._load_remote_artwork,compact=True)
    w._register_status_card(card,'normal',w.db.entity_key_for_anime(aid));w._add_airing_card_menu(card,item)
    w.current_view='airing';captured={}
    monkeypatch.setattr(w,'_submit_discover_job',lambda key,op,ok,fail:captured.update(ok=ok))
    w._airing_check_after=0;w.check_airing_updates(True)
    captured['ok']({'catalog':[item],'schedules':[schedule(11,11,int(time.time())-10)]})
    assert '11 missing' in card.secondary.text() and w.current_view=='airing'
    card.deleteLater()


def test_open_vault_freshness_ages_even_with_automatic_network_checks_off(window,monkeypatch):
    from PySide6.QtWidgets import QLabel
    w,qt,aid,*_=window;clock=[int(time.time())]
    monkeypatch.setattr('anime_hub.airing_updates.time.time',lambda:clock[0])
    item={**remote(11),'status':'RELEASING'};w.db.set_metadata(aid,11,item)
    w.db.connection.execute("UPDATE anime SET last_successful_scan='2026-12-09' WHERE id=?",(aid,));w.db.connection.commit()
    rows=[schedule(11,1,clock[0]-10)]
    w.airing_updates.schedule.success([11],rows,clock[0],clock[0]-86400);w.airing_updates.ingest(rows,clock[0])
    w.db.set_setting('airing_auto',0);w._configure_airing_timer();w.show_airing_updates()
    label=next(l for l in w.stack.currentWidget().findChildren(QLabel) if l.property('airingVaultMediaId')==11)
    assert 'Up to Date' in label.text()
    clock[0]+=7201;calls=[];monkeypatch.setattr(w,'check_airing_updates',lambda *a:calls.append(a))
    w._airing_tick()
    assert 'Up to Date' not in label.text() and 'Unable to verify' in label.text() and not calls
