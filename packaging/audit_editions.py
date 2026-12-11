"""Offline representative edition acceptance and 400-title desktop workload.

Uses an isolated profile and tiny generated media fixtures, never a live library.
Screenshots are captures of the actual Qt application with fixture data.
"""
import argparse,json,os,sys,time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--large-database',type=Path)
args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QScrollArea,QFrame
from PySide6.QtCore import QCoreApplication,QEvent
from PySide6.QtGui import QFontDatabase,QFont
from anime_hub import app
from anime_hub.editions_ui import EditionDialog,MappingDialog
from anime_hub.database import Database

app.APP_DIR=out/'profile';app.APP_DIR.mkdir();qt=QApplication.instance() or QApplication([])
QFontDatabase.addApplicationFont('C:/Windows/Fonts/segoeui.ttf');qt.setFont(QFont('Segoe UI',10))
def flush():
 for _ in range(4):qt.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
def fixture(db,base,title,identifier,physical=True):
 ids=[]
 for label in ('US Blu-ray (1080p) [AstroRes]','JP DVD (576p)'):
  root=base/title/label
  if physical:root.mkdir(parents=True,exist_ok=True)
  aid=db.upsert_anime(str(root),title,'','TV Anime',str(root),label,title,1,2004)
  item=dict(id=identifier,type='ANIME',isAdult=False,title={'english':title},seasonYear=2004,format='TV',episodes=13,description='Multi-edition acceptance fixture. Tiny generated files; indexed sizes are real. Technical labels come from folder names, not a media probe.',genres=['Comedy','Romance'])
  db.set_metadata(aid,identifier,item)
  db.connection.execute("UPDATE anime SET availability='Present',last_successful_scan='2026-12-10' WHERE id=?",(aid,))
  for number in range(1,14):
   path=root/f'Episode {number:02}.mkv'
   if physical:
    path.write_bytes(b'edition-test-'+str(number).encode());db.upsert_media(aid,SimpleNamespace(path=path,kind='episode',season=1,episode=number,episode_label=str(number)))
   else:db.connection.execute("INSERT INTO media(anime_id,path,kind,detected_kind,season,episode,episode_label,size_bytes,file_identity) VALUES(?,?,'episode','episode',1,?,?,?,?)",(aid,str(path),number,str(number),1000000,str(path)))
  ids.append(aid)
 db.connection.commit()
 return ids,db.editions.link(*ids,equivalent=True)

results=[];queries=[]
with patch.object(app.Window,'_submit_discover_job',lambda *_a,**_k:None),patch.object(app.Window,'_request_library_relations',lambda *_a,**_k:None):
 w=app.Window();w._metadata_start_timer.stop();w.db.set_setting('metadata_paused','1');w.db.set_setting('airing_auto','0')
 w.resize(1600,1000);w.show();flush()
 (a,b),gid=fixture(w.db,out/'media','DearS (2004)',99001)
 extras=Path(w.db.anime(b)['root_path'])/'Extras';extras.mkdir();f=extras/'NCOP.mkv';f.write_bytes(b'dvd-extra')
 w.db.upsert_media(b,SimpleNamespace(path=f,kind='ncop',season=1,episode=None));w.db.connection.commit()
 w.db.editions.rename(a,'US Blu-ray — AstroRes');w.db.editions.rename(b,'Original Japanese DVD')
 for row in w.db.media(a)[:4]:w.db.set_watched(row['id'],True)
 w.db.set_resume_position(w.db.media(a)[4]['id'],120000);w.db.set_resume_position(w.db.media(b)[4]['id'],30000)
 w.db.set_manual_status('Watching','normal',anime_id=gid);w.db.set_favorite(gid,True);w.db.set_personal_rating('ANIME',gid,8)
 w._library_cache_dirty=True;w.show_library(view_mode='Individual Titles');flush();w.grab().save(str(out/'01-library.png'))
 w.show_detail(gid);flush();w.grab().save(str(out/'02-detail.png'))
 page=w.stack.currentWidget();panel=page.findChild(QFrame,'editionsPanel');scroll=page.findChild(QScrollArea)
 if panel and scroll:scroll.ensureWidgetVisible(panel);flush();w.grab().save(str(out/'03-editions-section.png'))
 d=EditionDialog(w,gid);d.show();flush();d.grab().save(str(out/'04-manage-editions.png'));d.close();flush()
 d=MappingDialog(w,gid,b);d.show();flush();d.grab().save(str(out/'05-episode-mappings.png'));d.close();flush()
 w.show_statistics();flush();w.grab().save(str(out/'06-statistics.png'))
 assert len(w.db.logical_anime_list())==1 and w.db.anime_progress(gid)==(4,13)
 assert w.db.media_by_id(w.db.media(b)[4]['id'])['resume_position_ms']==30000
 acceptance=dict(logical_titles=1,editions=2,logical_episodes=13,physical_regular_files=26,extras=1,progress=[4,13],independent_resume_ms=[120000,30000],storage_bytes=w.db.anime(gid)['edition_storage_bytes'])
 w.close();flush()

# Build the large fixture in one transaction, without thousands of filesystem probes.
if args.large_database:large_path=args.large_database
else:
 large_path=out/'large.db';db=Database(large_path)
 for index in range(400):
  (a,b),gid=fixture(db,out/'virtual-media',f'Fixture Anime {index:03}',100000+index,physical=False)
 db.set_setting('metadata_paused','1');db.set_setting('airing_auto','0');db.connection.close()
app.APP_DIR=out/'large-profile';app.APP_DIR.mkdir()
import shutil
shutil.copyfile(large_path,app.APP_DIR/'anime_hub.db')
with patch.object(app.Window,'_submit_discover_job',lambda *_a,**_k:None),patch.object(app.Window,'_request_library_relations',lambda *_a,**_k:None):
 w=app.Window();w._metadata_start_timer.stop();w.resize(1600,1000);w.show();flush()
 w.db.connection.set_trace_callback(queries.append)
 for cycle in range(3):
  for name,fn in [('Home',w.show_home),('Library',lambda:w.show_library(view_mode='Individual Titles')),('Statistics',w.show_statistics),('Search',lambda:w.show_global_search('Fixture Anime 100')),('Detail',lambda:w.show_detail(-101)),('Airing inventory',w.airing_updates.inventory)]:
   queries.clear();start=time.perf_counter();fn();flush();results.append(dict(scenario=name,cycle=cycle+1,ms=round((time.perf_counter()-start)*1000,3),queries=len(queries)))
 _,_,_,data=w._dashboard_data();assert data['indexed']==5200 and data['physical_episode_files']==10400 and data['editions_owned']==800
 w.close();flush()
(out/'results.json').write_text(json.dumps(dict(acceptance=acceptance,large_fixture=dict(titles=400,editions=800,logical_episodes=5200,physical_regular_files=10400),measurements=results),indent=2),encoding='utf-8')
print(json.dumps(dict(acceptance=acceptance,measurements=results),indent=2))
