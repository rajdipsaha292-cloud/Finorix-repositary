import os, time, threading, requests
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT=Path(__file__).resolve().parent
FRONT=ROOT.parent/"frontend"
KEY=os.getenv("OTCHARTS_API_KEY","").strip()
TD_KEY=os.getenv("TWELVE_DATA_API_KEY","").strip()
BASE="https://otcharts.com"
app=FastAPI(title="RJ SH Quantum Signals",version="2.0")
app.add_middleware(CORSMiddleware,allow_origins=["*"],allow_methods=["*"],allow_headers=["*"])
if FRONT.exists(): app.mount("/static",StaticFiles(directory=str(FRONT)),name="static")
cache={"symbols":[],"candles":{},"last_scan":None,"last_error":None,"last_refresh":0}
lock=threading.Lock()

def get_json(path,params):
    if not KEY: raise RuntimeError("OTCHARTS_API_KEY secret is not configured")
    r=requests.get(BASE+path,headers={"Authorization":"Bearer "+KEY},params=params,timeout=25)
    if r.status_code==402: raise RuntimeError("OTCharts has refused this key/plan (HTTP 402). Check active plan and venue access.")
    r.raise_for_status()
    return r.json()

def symbol_catalogue():
    data=get_json("/v1/symbols",{"venue":"quotex"})
    arr=data.get("symbols",[])
    result=[]
    for x in arr:
        s=x.get("symbol") if isinstance(x,dict) else str(x)
        if s and "_otc" in s.lower(): result.append(s)
    return sorted(set(result))

def candle_data(symbol):
    data=get_json("/v1/candles",{"venue":"quotex","symbol":symbol,"tf":60,"limit":160})
    arr=data.get("candles",[])
    out=[]
    for x in arr:
        try:
            out.append({"time":int(x.get("time",x.get("timestamp"))),"open":float(x["open"]),"high":float(x["high"]),"low":float(x["low"]),"close":float(x["close"])})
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

def evaluate(symbol, bars):
    if len(bars)<60:return None
    c=[x["close"] for x in bars]; h=[x["high"] for x in bars]; l=[x["low"] for x in bars]
    e9,e21=ema(c,9),ema(c,21); e12,e26=ema(c,12),ema(c,26)
    mac=[a-b for a,b in zip(e12,e26)]; sig=ema(mac,9)
    rr=rsi(c); mid=sum(c[-20:])/20
    sd=(sum((x-mid)**2 for x in c[-20:])/20)**0.5
    upper,lower=mid+2*sd,mid-2*sd
    tr=[max(h[i]-l[i],abs(h[i]-c[i-1]),abs(l[i]-c[i-1])) for i in range(1,len(c))]
    atr=sum(tr[-14:])/14
    up=down=0
    for i in range(-14,0):
        up += max(0,h[i]-h[i-1]); down += max(0,l[i-1]-l[i])
    pdi=100*up/(sum(tr[-14:]) or 1); mdi=100*down/(sum(tr[-14:]) or 1)
    votes=[]
    votes.append(1 if e9[-1]>e21[-1] else -1)
    votes.append(1 if mac[-1]>sig[-1] else -1)
    votes.append(1 if 52<rr<70 else (-1 if 30<rr<48 else 0))
    votes.append(1 if c[-1]>mid else (-1 if c[-1]<mid else 0))
    votes.append(1 if pdi>mdi else -1)
    votes.append(1 if c[-1]>max(h[-21:-1]) else (-1 if c[-1]<min(l[-21:-1]) else 0))
    # Candle body confirmation
    prev_o,prev_c=bars[-2]["open"],bars[-2]["close"]; cur_o,cur_c=bars[-1]["open"],bars[-1]["close"]
    bull=cur_c>cur_o and prev_c<prev_o and cur_c>=prev_o and cur_o<=prev_c
    bear=cur_c<cur_o and prev_c>prev_o and cur_c<=prev_o and cur_o>=prev_c
    votes.append(1 if bull else (-1 if bear else 0))
    score=sum(votes)
    if abs(score)<4:return None
    side="CALL" if score>0 else "PUT"
    now=datetime.now(timezone.utc); entry=(now+timedelta(minutes=1)).replace(second=0,microsecond=0)
    return {"symbol":symbol,"market":"QUOTEX OTC","direction":side,"confluence":abs(score),"max_votes":len(votes),"score_pct":round(abs(score)/len(votes)*100),"rsi":round(rr,1),"atr":round(atr,6),"entry_utc":entry.isoformat(),"expiry_utc":(entry+timedelta(minutes=1)).isoformat(),"duration_minutes":1,"strategies":["EMA 9/21","MACD","RSI","Bollinger midline","Directional movement","20-bar breakout","Engulfing candle"],"data_time_utc":datetime.fromtimestamp(bars[-1]["time"],timezone.utc).isoformat()}

@app.get("/")
def home():
    p=FRONT/"index.html"
    if p.exists():return FileResponse(p)
    return {"name":"RJ SH Quantum Signals","health":"/api/health"}

@app.get("/api/health")
def health():
    return {"ok":True,"otc_key_configured":bool(KEY),"time_utc":datetime.now(timezone.utc).isoformat(),"refresh_seconds":60}

@app.post("/api/refresh")
def refresh():
    try:
        symbols=symbol_catalogue()
        # Respect API plan instrument limits; API returns only instruments accessible to this key.
        with lock: cache["symbols"]=symbols
        done=0; failures=[]
        for s in symbols:
            try:
                bars=candle_data(s)
                with lock: cache["candles"][s]=bars
                done+=1
            except Exception as e: failures.append({"symbol":s,"error":str(e)[:150]})
        with lock:
            cache["last_refresh"]=time.time(); cache["last_error"]=failures[:8]
        return {"symbols":symbols,"symbols_count":len(symbols),"candles_loaded":done,"errors":failures[:8]}
    except Exception as e:
        with lock: cache["last_error"]=str(e)
        raise HTTPException(503,str(e))

@app.get("/api/assets")
def assets():
    with lock:return {"assets":[{"symbol":s,"market":"OTC"} for s in cache["symbols"]],"last_refresh":cache["last_refresh"]}

@app.post("/api/scan")
def scan():
    with lock:
        symbols=list(cache["symbols"]); snap={k:list(v) for k,v in cache["candles"].items()}
    if not KEY: raise HTTPException(503,"Add OTCHARTS_API_KEY as a private hosting environment secret before scanning.")
    if not symbols: raise HTTPException(503,"No OTC symbols loaded. Press refresh or check API plan/venue.")
    signals=[]
    for s in symbols:
        sig=evaluate(s,snap.get(s,[]))
        if sig:signals.append(sig)
    signals.sort(key=lambda x:(x["confluence"],x["score_pct"]),reverse=True)
    with lock:cache["last_scan"]=datetime.now(timezone.utc).isoformat()
    return {"signals":signals,"checked":len(symbols),"found":len(signals),"last_scan":cache["last_scan"],"note":"Confluence score is not a win probability. No setup means no signal."}
