# own fetch: exchange trades of each bet's market, 10 min before to 60 min after the signal, by binary search inside the daily files
import requests,json,re,sys,pandas as pd,time,threading
from concurrent.futures import ThreadPoolExecutor
U='https://www.polymarketexchange.com/files/time-and-sales/'; L=threading.local()
def rng(f,a,b):
    if not hasattr(L,'s'):L.s=requests.Session();L.s.headers['User-Agent']='Mozilla/5.0'
    for i in range(5):
        try:
            r=L.s.get(U+f,headers={'Range':f'bytes={a}-{b-1}'},timeout=(10,40))
            if r.status_code==206:return r.content
        except requests.RequestException:pass
        time.sleep(1+i)
    return b''
fs=sorted((x['filename'],x['size']) for x in requests.get(U+'manifest.json',headers={'User-Agent':'Mozilla/5.0'}).json()['files'])
def ts(x):
    m=re.search(rb'\n(\d{4}-\d\d-\d\dT[\d:]+)(?:\.\d+)?([+-]\d\d:\d\d|Z)',x); return pd.Timestamp((m[1]+m[2]).decode()).timestamp() if m else None
def find(f,n,t):
    lo,hi=0,n
    while hi-lo>400000:
        mid=(lo+hi)//2; v=ts(rng(f,mid,min(mid+2000,n)))
        if v is None:hi=mid
        elif v<t:lo=mid
        else:hi=mid
    return lo,hi
def files(a,b):   # file D holds D-1 17:00 to D 17:00 New York
    d=lambda t:(pd.Timestamp(t,unit='s',tz='UTC').tz_convert('America/New_York')+pd.Timedelta(hours=7)).strftime('%Y%m%d')
    return [(f,n) for f,n in fs if f[:8] in {d(a),d(b)}]
CAP=int(sys.argv[2]); LEN=int(sys.argv[3])*60
def one(r):
    out=[];ok=True
    for f,n in files(r.ts-300,r.ts+LEN):
        a,b=find(f,n,r.ts-300)[0],find(f,n,r.ts+LEN)[1]
        if b-a>CAP*1e6: ok=False;b=a+int(CAP*1e6)
        k=('aec-'+r.us).encode()
        out+=[x.decode().split(',') for x in rng(f,a,b).split(b'\n') if b','+k+b',' in x and x[:2]==b'20']
    return dict(event=r.event,ok=ok,t=out)
b=pd.read_csv('esports_gap_bets.csv');b=b[b.rule==3].sample(frac=1,random_state=1);n=int(sys.argv[1])
b=pd.concat([b[b.start>=pd.Timestamp('2026-10-01').timestamp()],b[b.start<pd.Timestamp('2026-10-01').timestamp()]]).iloc[:n]
t0=time.time();R=[];BUDGET=13*60
from concurrent.futures import as_completed
import gzip,os
ex=ThreadPoolExecutor(8)
F=[ex.submit(one,r) for r in b.itertuples()]
try:
    for f in as_completed(F,timeout=BUDGET):
        R.append(f.result())
        if len(R)%20==0: print(len(R),round(time.time()-t0),flush=True)
except Exception as e: print('stopped',repr(e)[:80])
json.dump(R,gzip.open('tape2.json.gz','wt'));print(len(R),sum(x['ok'] for x in R),sum(bool(x['t']) for x in R),round(time.time()-t0),flush=True)
os._exit(0)
