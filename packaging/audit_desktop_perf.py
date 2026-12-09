"""Repeatable offline desktop workload on an isolated database copy."""
import argparse,cProfile,ctypes,json,os,platform,pstats,sqlite3,sys,time
import faulthandler
from pathlib import Path
from unittest.mock import patch

parser=argparse.ArgumentParser()
parser.add_argument('--source',type=Path,required=True)
parser.add_argument('--database',type=Path,required=True)
parser.add_argument('--output',type=Path,required=True)
parser.add_argument('--idle-seconds',type=int,default=15)
parser.add_argument('--cycles',type=int,default=3)
args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(args.source.resolve()))
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer,QCoreApplication,QEvent
from anime_hub import app
from anime_hub.database import Database
from anime_hub.scanner import scan

profile=args.output/'profile';profile.mkdir();target=profile/'anime_hub.db'
src=sqlite3.connect(args.database.resolve().as_uri()+'?mode=ro',uri=True);dst=sqlite3.connect(target);src.backup(dst);src.close()
for key,value in [('metadata_paused','1'),('airing_auto','0')]:dst.execute('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,value))
dst.commit();dst.close();app.APP_DIR=profile
qt=QApplication.instance() or QApplication([]);results=[];ticks=[];timer=QTimer();timer.setInterval(10);timer.timeout.connect(lambda:ticks.append(time.perf_counter()));timer.start()
queries=[];prof=cProfile.Profile();prof.enable()

def resources():
 from ctypes import wintypes as wt
 class Memory(ctypes.Structure):
  _fields_=[('cb',wt.DWORD),('PageFaultCount',wt.DWORD)]+[(n,ctypes.c_size_t) for n in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
 class IO(ctypes.Structure):
  _fields_=[(n,ctypes.c_ulonglong) for n in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
 process=ctypes.windll.kernel32.GetCurrentProcess;process.restype=wt.HANDLE
 mem=Memory();mem.cb=ctypes.sizeof(mem);io=IO()
 read_mem=ctypes.windll.psapi.GetProcessMemoryInfo;read_mem.argtypes=[wt.HANDLE,ctypes.POINTER(Memory),wt.DWORD]
 read_io=ctypes.windll.kernel32.GetProcessIoCounters;read_io.argtypes=[wt.HANDLE,ctypes.POINTER(IO)]
 assert read_mem(process(),ctypes.byref(mem),mem.cb) and read_io(process(),ctypes.byref(io))
 return dict(working_set=mem.WorkingSetSize,peak_working_set=mem.PeakWorkingSetSize,private_bytes=mem.PagefileUsage,read_bytes=io.ReadTransferCount,write_bytes=io.WriteTransferCount)

resource_samples=[resources()]
def flush():
 for _ in range(5):
  qt.processEvents();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
def measure(name,fn):
 queries.clear();start=time.perf_counter();cpu=time.process_time();fn();flush()
 results.append({'scenario':name,'ms':round((time.perf_counter()-start)*1000,3),'cpu_ms':round((time.process_time()-cpu)*1000,3),'queries':len(queries)})
with patch('urllib.request.urlopen',side_effect=AssertionError('No network during offline benchmark')),patch.object(app.Window,'_request_library_relations',lambda *_a,**_k:None),patch.object(app.Window,'_request_discover_page',lambda *_a,**_k:None),patch.object(app.Window,'_load_remote_artwork',lambda *_a,**_k:None),patch.object(app.Window,'_submit_discover_job',lambda *_a,**_k:None),patch.object(app,'_append_playback_log',lambda *_:None):
 start=time.perf_counter();w=app.Window();w.show();flush();results.append({'scenario':'process-cold window startup','ms':round((time.perf_counter()-start)*1000,3),'queries':None})
 w._metadata_start_timer.stop();w.db.connection.set_trace_callback(queries.append)
 for cycle in range(args.cycles):
  for name,fn in [('Home',w.show_home),('All Anime',lambda:w.show_library(view_mode='Individual Titles')),('Manga',w.show_manga_library),('Favorites',w.show_favorites),('Collections',w.show_collections),('Statistics',w.show_statistics),('Search',lambda:w.show_global_search('Code Geass')),('Discover offline shell',w.show_discover),('Airing vault',w.show_airing_updates)]:measure(f'{name} {cycle+1}',fn)
  measure(f'Detail {cycle+1}',lambda:w.show_detail(75))
  def review():
   from anime_hub.scanner_review import ScannerReview
   d=ScannerReview(w,anime_id=75);d.show();flush();d.close();flush()
  measure(f'Scanner Review {cycle+1}',review)
  measure(f'Restricted locked guard {cycle+1}',lambda:w._organization_allowed('restricted'))
  resource_samples.append(resources())
 measure('airing inventory cold',lambda:w.airing_updates.inventory())
 measure('airing inventory warm',lambda:w.airing_updates.inventory())
 plan=[tuple(r) for r in w.db.connection.execute("EXPLAIN QUERY PLAN SELECT anime_id,season,episode,path,kind FROM media WHERE present=1 AND kind IN ('episode','movie','other','special')")]
 w.db.connection.set_trace_callback(None);queries.clear();w.show_home();flush();w._manga_cover_timer.stop()
 idle_start=time.perf_counter();idle_cpu=time.process_time()
 while time.perf_counter()-idle_start<args.idle_seconds:qt.processEvents();time.sleep(.01)
 idle={'seconds':round(time.perf_counter()-idle_start,3),'cpu_ms':round((time.process_time()-idle_cpu)*1000,3)}
 resource_samples.append(resources())
 w.close();deadline=time.monotonic()+10
 while not w._shutdown_complete and time.monotonic()<deadline:qt.processEvents();time.sleep(.01)
 assert w._shutdown_complete
prof.disable();prof.dump_stats(str(args.output/'desktop.prof'))
with (args.output/'profile-top.txt').open('w',encoding='utf-8') as f:pstats.Stats(prof,stream=f).sort_stats('cumtime').print_stats(35)
faulthandler.dump_traceback_later(30,repeat=True)
print('Desktop workload complete; starting offline scans',flush=True)
db=Database(target);db.connection.commit();scans=[]
for cycle in range(2):
 start=time.perf_counter();n=scan(Path(db.setting('library_root')),db,match_online=False);scans.append({'seconds':round(time.perf_counter()-start,3),'roots':n,'complete':db.last_scan_completed})
db.connection.close()
faulthandler.cancel_dump_traceback_later()
gaps=[(b-a)*1000 for a,b in zip(ticks,ticks[1:])]
report={'environment':{'platform':platform.platform(),'python':platform.python_version(),'logical_cpus':os.cpu_count(),'ui':'Qt offscreen; actual cached artwork; no live network; OS disk cache not flushed'},'measurements':results,'idle':idle,'resources':resource_samples,'ui_timer_max_gap_ms':round(max(gaps,default=0),3),'inventory_query_plan':plan,'scans':scans}
(args.output/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print(json.dumps(report,indent=2))
