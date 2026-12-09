"""Loopback-only LAN measurements with synthetic authenticated test media."""
import argparse,json,statistics,sys,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
args=p.parse_args();sys.path.insert(0,str(args.source.resolve()));sys.path.append(str(Path(__file__).resolve().parents[1]/'tests'))
from test_lan import vault,request

args.output.mkdir(parents=True)
fixture=vault.__wrapped__(args.output/'fixture');v=next(fixture);results=[]
try:
 media=v.db.media(v.normal)[0]['id']
 for name,path,headers in [('metadata','/api/v1/anime',None),('artwork',f'/api/v1/anime/{v.normal}/artwork/poster',None),('64KiB stream',f'/api/v1/media/{media}',None),('16KiB range',f'/api/v1/media/{media}',{'Range':'bytes=0-16383'})]:
  samples=[]
  for _ in range(20):
   start=time.perf_counter();status,_,body=request(v,path,headers=headers);samples.append((time.perf_counter()-start)*1000)
   assert status in (200,206)
  results.append(dict(scenario=name,median_ms=statistics.median(samples),p95_ms=sorted(samples)[18],bytes=len(body)))
 start=time.perf_counter()
 with ThreadPoolExecutor(max_workers=4) as pool:
  responses=list(pool.map(lambda _:request(v),range(20)))
 assert all(r[0]==200 for r in responses)
 results.append(dict(scenario='20 metadata requests, 4 clients',seconds=time.perf_counter()-start))
 cpu=time.process_time();time.sleep(1);results.append(dict(scenario='1 second server idle',cpu_ms=(time.process_time()-cpu)*1000))
finally:
 fixture.close()
(args.output/'results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps(results,indent=2))
