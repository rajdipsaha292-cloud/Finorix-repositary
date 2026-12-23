import os, time, threading, requests
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT=Path(__file__).resolve().parent
FRONT=ROOT.parent/"frontend"
KEY=os.getenv("OTCFEED_API_KEY","").strip()
BASE="https://otcfeed.com"
MAX_PAIRS=5
MIN_REFRESH_SECONDS=86400  # one provider refresh per UTC day to stay within Free-tier limits
app=FastAPI(title="RJ SH Quantum Signals",version="3.0")
app.add_middleware(CORSMiddleware,allow_origins=["*"],allow_methods=["*"],allow_headers=["*"])
if FRONT.exists(): app.mount("/static",StaticFiles(directory=str(FRONT)),name="static")
cache={"symbols":[],"candles":{},"last_scan":None,"last_error":None,"last_refresh":0,"last_data_time":None}
lock=threading.Lock()

def get_json(path,params=None):
    headers={"Authorization":"Bearer "+KEY} if KEY else {}
    r=requests.get(BASE+path,headers=headers,params=params or {},timeout=20)
    try: data=r.json()
    except Exception: data={}
    if r.status_code==429: raise RuntimeError("OTCFeed free API daily/request limit reached (HTTP 429).")
    if r.status_code>=400 or data.get("ok") is False:
        raise RuntimeError(data.get("error",f"OTCFeed HTTP {r.status_code}"))
    return data

def symbol_catalogue():
    data=get_json("/v1/symbols")
    out=[]
    for x in data.get("symbols",[]):
        sym=x.get("symbol","")
        broker=(x.get("broker") or "quotex").lower()
        if sym and "_otc" in sym.lower() and broker=="quotex":
            out.append({"symbol":sym,"name":x.get("name",sym),"last":x.get("last")})
    return sorted(out,key=lambda x:x["symbol"])

def candle_data(symbol):
    data=get_json("/v1/candles",{"symbol":symbol,"tf":"1m","limit":180})
    out=[]
    for x in data.get("candles",[]):
        try:
            if x.get("complete") is False: continue
            out.append({"time":int(x["time"]),"open":float(x["open"]),"high":float(x["high"]),"low":float(x["low"]),"close":float(x["close"])})
        except Exception: continue
    return sorted(out,key=lambda x:x["time"])

def ema(a,n):
    k=2/(n+1); v=a[0]; out=[]
    for x in a: v=x*k+v*(1-k); out.append(v)
    return out

def rsi(a,n=14):
    ds=[a[i]-a[i-1] for i in range(1,len(a))]
    if len(ds)<n:return 50
    up=sum(max(x,0) for x in ds[-n:])/n; dn=sum(max(-x,0) for x in ds[-n:])/n
    return 100 if dn==0 else 100-100/(1+up/dn)

def evaluate(symbol,bars):
    if len(bars)<60:return None
    c=[x["close"] for x in bars]; h=[x["high"] for x in bars]; l=[x["low"] for x in bars]
    e9,e21=ema(c,9),ema(c,21); e12,e26=ema(c,12),ema(c,26)
    mac=[a-b for a,b in zip(e12,e26)]; ms=ema(mac,9); rr=rsi(c)
    mid=sum(c[-20:])/20; sd=(sum((x-mid)**2 for x in c[-20:])/20)**0.5
    tr=[max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(1,len(c))]
    up=sum(max(0,h[i]-h[i-1]) for i in range(-14,0)); dn=sum(max(0,l[i-1]-l[i]) for i in range(-14,0))
    den=sum(tr[-14:]) or 1; pdi=100*up/den; mdi=100*dn/den
    votes=[
      1 if e9[-1]>e21[-1] else -1,
      1 if mac[-1]>ms[-1] else -1,
      1 if 52<rr<70 else (-1 if 30<rr<48 else 0),
      1 if c[-1]>mid else (-1 if c[-1]<mid else 0),
      1 if pdi>mdi else -1,
      1 if c[-1]>max(h[-21:-1]) else (-1 if c[-1]<min(l[-21:-1]) else 0)]
    po,pc=bars[-2]["open"],bars[-2]["close"]; co,cc=bars[-1]["open"],bars[-1]["close"]
    bull=cc>co and pc<po and cc>=po and co<=pc
    bear=cc<co and pc>po and cc<=po and co>=pc
    votes.append(1 if bull else (-1 if bear else 0))
    score=sum(votes)
    if abs(score)<5:return None
    side="CALL" if score>0 else "PUT"
    # Free feed is delayed by 15 minutes; do not represent this as a live signal.
    now=datetime.now(timezone.utc); entry=(now+timedelta(minutes=1)).replace(second=0,microsecond=0)
    return {"symbol":symbol,"market":"QUOTEX OTC","direction":side,"confluence":abs(score),"max_votes":len(votes),"score_pct":round(abs(score)/len(votes)*100),"rsi":round(rr,1),"entry_utc":entry.isoformat(),"expiry_utc":(entry+timedelta(minutes=1)).isoformat(),"duration_minutes":1,"strategies":["EMA 9/21","MACD","RSI","Bollinger midline","Directional movement","20-bar breakout","Engulfing candle"],"data_time_utc":datetime.fromtimestamp(bars[-1]["time"],timezone.utc).isoformat(),"data_delay_note":"OTCFeed Free data is approximately 15 minutes delayed"}

@app.get("/")
def home():
    p=FRONT/"index.html"
    if p.exists():return FileResponse(p)
    return {"name":"RJ SH Quantum Signals","health":"/api/health"}

@app.get("/api/health")
def health():
    return {"ok":True,"provider":"OTCFeed","api_key_configured":bool(KEY),"free_tier_delay_minutes":15,"max_pairs_per_day":5,"refresh_minimum_seconds":MIN_REFRESH_SECONDS,"time_utc":datetime.now(timezone.utc).isoformat()}

@app.post("/api/refresh")
def refresh(force:bool=False):
    if not KEY: raise HTTPException(503,"OTCFEED_API_KEY is not configured on the hosting service. Add it once as a private environment secret.")
    with lock:
        age=time.time()-cache["last_refresh"]
        if cache["candles"] and age<MIN_REFRESH_SECONDS and not force:
            return {"symbols":[x["symbol"] for x in cache["symbols"]],"symbols_count":len(cache["symbols"]),"candles_loaded":len(cache["candles"]),"cached":True,"next_refresh_seconds":int(MIN_REFRESH_SECONDS-age),"errors":[]}
    try:
        symbols=symbol_catalogue()
        # Free access is restricted; cap this app to five Quotex OTC pairs per refresh/day.
        chosen=symbols[:MAX_PAIRS]
        done=0; errors=[]; loaded={}
        for item in chosen:
            try: loaded[item["symbol"]]=candle_data(item["symbol"]); done+=1
            except Exception as e: errors.append({"symbol":item["symbol"],"error":str(e)[:140]})
        with lock:
            cache["symbols"]=chosen; cache["candles"].update(loaded)
            cache["last_refresh"]=time.time(); cache["last_error"]=errors[:5]
            stamps=[b[-1]["time"] for b in loaded.values() if b]
            cache["last_data_time"]=max(stamps) if stamps else None
        return {"symbols":[x["symbol"] for x in chosen],"symbols_count":len(chosen),"candles_loaded":done,"cached":False,"errors":errors[:5],"data_delay_minutes":15}
    except Exception as e:
        with lock: cache["last_error"]=str(e)
        raise HTTPException(503,str(e))

@app.get("/api/assets")
def assets():
    with lock:return {"assets":cache["symbols"],"last_refresh":cache["last_refresh"]}

@app.post("/api/scan")
def scan():
    with lock:
        symbols=list(cache["symbols"]); snap={k:list(v) for k,v in cache["candles"].items()}; refreshed=cache["last_refresh"]
    if not KEY: raise HTTPException(503,"Free OTCFeed API key is not configured on hosting.")
    if not symbols or not snap: raise HTTPException(503,"No candles loaded yet. Press the one-tap scan button.")
    signals=[]
    for s in symbols:
        sig=evaluate(s["symbol"],snap.get(s["symbol"],[]))
        if sig:signals.append(sig)
    signals.sort(key=lambda x:(x["confluence"],x["score_pct"]),reverse=True)
    now=datetime.now(timezone.utc).isoformat()
    with lock:cache["last_scan"]=now
    return {"signals":signals,"checked":len(symbols),"found":len(signals),"last_scan":now,"data_refreshed_utc":datetime.fromtimestamp(refreshed,timezone.utc).isoformat(),"data_delay_minutes":15,"note":"Free feed is delayed. Confluence is not a win probability; no setup means no signal."}
