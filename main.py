import asyncio
import hashlib
import hmac
import json
import os
import random
import secrets
import sqlite3
import time
from collections import defaultdict
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Literal

import jwt
from fastapi import FastAPI, HTTPException, Depends, Header, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from ai import AI, question_category
from realtime import Gateway
from notifications import WebPush, valid_subscription

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

BASE = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", str(BASE/"data"/"krikbuzz.sqlite")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
db = sqlite3.connect(DB_PATH, isolation_level=None, check_same_thread=False)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA foreign_keys=ON")
db.execute("PRAGMA busy_timeout=5000")
db.executescript("""
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY,email TEXT UNIQUE NOT NULL,name TEXT NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN ('fan','admin')));
CREATE TABLE IF NOT EXISTS balls(seq INTEGER PRIMARY KEY AUTOINCREMENT,match_id TEXT NOT NULL,innings INTEGER NOT NULL,over INTEGER NOT NULL,legal INTEGER NOT NULL,runs INTEGER NOT NULL,body TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS balls_match_seq ON balls(match_id,seq);
CREATE INDEX IF NOT EXISTS balls_innings_over ON balls(match_id,innings,over);
CREATE TABLE IF NOT EXISTS predictions(match_id TEXT NOT NULL,innings INTEGER NOT NULL,over INTEGER NOT NULL,user_id TEXT NOT NULL REFERENCES users(id),bucket TEXT NOT NULL,points INTEGER,actual TEXT,PRIMARY KEY(match_id,innings,over,user_id));
CREATE TABLE IF NOT EXISTS chat(id INTEGER PRIMARY KEY AUTOINCREMENT,match_id TEXT NOT NULL,user_id TEXT NOT NULL REFERENCES users(id),name TEXT NOT NULL,text TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS chat_attempts(user_id TEXT NOT NULL,created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS chat_attempts_user_time ON chat_attempts(user_id,created);
CREATE TABLE IF NOT EXISTS event_log(id INTEGER PRIMARY KEY AUTOINCREMENT,body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_jobs(seq INTEGER PRIMARY KEY REFERENCES balls(seq),lease_until REAL NOT NULL DEFAULT 0,lease_token TEXT,done INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ai_style_cache(style_key TEXT PRIMARY KEY,choice TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS push_subscriptions(endpoint TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),p256dh TEXT NOT NULL,auth TEXT NOT NULL,created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS push_test_attempts(user_id TEXT PRIMARY KEY REFERENCES users(id),created REAL NOT NULL);
""")
def get_secret():
    configured = os.getenv("JWT_SECRET", "").strip()
    if configured:
        if len(configured)<32: raise RuntimeError("JWT_SECRET must contain at least 32 characters")
        return configured
    # Local single-instance fallback persists across restart.
    db.execute("INSERT OR IGNORE INTO settings VALUES('jwt_secret',?)",(secrets.token_urlsafe(48),))
    return db.execute("SELECT value FROM settings WHERE key='jwt_secret'").fetchone()[0]
SECRET = get_secret()
INTERVAL = min(2.85,max(.2,float(os.getenv("BALL_INTERVAL","2.7"))))
OVERS = max(1,int(os.getenv("OVERS_PER_INNINGS","5")))
TEAMS = [
    {"code":"IND","name":"India","flag":"🇮🇳","players":["Rohit Sharma","Shubman Gill","Virat Kohli","Suryakumar Yadav","Hardik Pandya","Ravindra Jadeja","Rishabh Pant","Axar Patel","Kuldeep Yadav","Jasprit Bumrah","Mohammed Siraj"]},
    {"code":"AUS","name":"Australia","flag":"🇦🇺","players":["Travis Head","David Warner","Mitchell Marsh","Glenn Maxwell","Marcus Stoinis","Matthew Wade","Tim David","Pat Cummins","Mitchell Starc","Adam Zampa","Josh Hazlewood"]}
]
BUCKETS = ("0-5","6-10","11+")
ai = AI()
lock = asyncio.Lock()
subscribers = defaultdict(set)
tasks = set()

def password_hash(password):
    salt=secrets.token_bytes(16)
    digest=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,600_000)
    return salt.hex()+":"+digest.hex()

def verify_password(password, encoded):
    try:
        salt,digest=encoded.split(":")
        actual=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),600_000)
        return hmac.compare_digest(actual.hex(),digest)
    except (ValueError, TypeError): return False

def public_user(row):
    return {k:row[k] for k in ("id","email","name","role")}

def issue(row):
    now=int(time.time())
    token=jwt.encode({"sub":row["id"],"iat":now,"exp":now+86400*7},SECRET,algorithm="HS256")
    return {"token":token,"user":public_user(row)}

async def current_user(authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401,"Bearer token required")
    try:
        claims=jwt.decode(authorization[7:],SECRET,algorithms=["HS256"],options={"require":["exp","sub"]})
        row=db.execute("SELECT * FROM users WHERE id=?",(claims["sub"],)).fetchone()
        if not row: raise ValueError()
        return row
    except (jwt.InvalidTokenError,ValueError):
        raise HTTPException(401,"Invalid or expired token")

def valid_match(match_id):
    if match_id!="demo": raise HTTPException(404,"Match not found")

def initial_state(innings=1):
    batting=(innings-1)%2
    return {"innings":innings,"team":TEAMS[batting]["code"],"bowlingTeam":TEAMS[1-batting]["code"],
            "runs":0,"wickets":0,"legalBalls":0,"overs":"0.0","runRate":0.0,
            "striker":TEAMS[batting]["players"][0],"nonStriker":TEAMS[batting]["players"][1],
            "nextBatter":2,"batters":{},"bowlers":{},"complete":False,
            "target":None,"lastOverRuns":0,"overRuns":0}

def last_ball():
    row=db.execute("SELECT body FROM balls WHERE match_id='demo' ORDER BY seq DESC LIMIT 1").fetchone()
    return json.loads(row["body"]) if row else None

def next_state():
    b=last_ball()
    if not b: return initial_state()
    s=b["score"]
    if s["complete"]:
        n=initial_state(s["innings"]+1)
        if n["innings"]%2==0: n["target"]=s["runs"]+1
        return n
    return s

def over_for_prediction(s):
    # A wide/no-ball starts an over too; don't use legal balls alone to detect lock.
    over=s["legalBalls"]//6
    started=db.execute("SELECT 1 FROM balls WHERE match_id='demo' AND innings=? AND over=? LIMIT 1",(s["innings"],over)).fetchone()
    if started: over+=1
    if over>=OVERS:
        return {"innings":s["innings"]+1,"over":0}
    return {"innings":s["innings"],"over":over}

def bucket(runs):
    return "0-5" if runs<=5 else "6-10" if runs<=10 else "11+"

def points(predicted,actual):
    distance=abs(BUCKETS.index(predicted)-BUCKETS.index(actual))
    return 10 if distance==0 else 3 if distance==1 else 0

def leaderboard():
    rows=db.execute("""SELECT u.id AS userId,u.name,SUM(COALESCE(p.points,0)) AS points,COUNT(p.points) AS played,
                         SUM(CASE WHEN p.points=10 THEN 1 ELSE 0 END) AS correct
                         FROM predictions p JOIN users u ON u.id=p.user_id WHERE p.match_id='demo'
                         GROUP BY u.id,u.name ORDER BY points DESC,correct DESC,u.name LIMIT 100""").fetchall()
    return [{"rank":i+1,**dict(row)} for i,row in enumerate(rows)]

def fanout(message):
    # Called with the local lock by the ordered durable event-log reader.
    # Each client's queue decouples network writes from the simulator.
    for q in tuple(subscribers["demo"]):
        try: q.put_nowait(message)
        except asyncio.QueueFull:
            subscribers["demo"].discard(q)
            while not q.empty(): q.get_nowait()
            q.put_nowait(None)  # Close slow consumers; reconnect uses durable replay.

gateway = Gateway(db, lock, fanout)
push = WebPush(db, lock)

@contextmanager
def atomic():
    """Serialize read/check/write across processes with the SQLite writer lock."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise

def candidates(ball):
    batter=ball["batter"]; bowler=ball["bowler"]; runs=ball["runs"]
    if ball["wicket"]: return {"A":f"WICKET! {bowler} removes {batter}.","B":f"A breakthrough for {bowler}: {batter} is out."}
    if ball["extra"]: return {"A":f"{ball['extra'].title()}. {runs} extra run added; the delivery is not legal.","B":f"{bowler} concedes {runs} as a {ball['extra']}."}
    if runs==6: return {"A":f"SIX! {batter} sends it over the boundary.","B":f"{batter} scores six from {bowler}'s delivery."}
    if runs==4: return {"A":f"FOUR! A boundary for {batter}.","B":f"{batter} hits {bowler} for four."}
    if runs==0: return {"A":f"Dot ball. {bowler} keeps {batter} scoreless.","B":f"No run off that delivery from {bowler}."}
    return {"A":f"{batter} takes {runs} {'run' if runs==1 else 'runs'}.","B":f"{runs} {'run' if runs==1 else 'runs'} to {batter} off {bowler}."}

def spawn(coro):
    task=asyncio.create_task(coro)
    tasks.add(task)
    task.add_done_callback(tasks.discard)

async def enrich(seq, lease_token):
    """Process a durable AI job outside the lock; patch only verified commentary."""
    async with lock:
        row=db.execute("SELECT body FROM balls WHERE seq=?",(seq,)).fetchone()
    if not row:
        return
    ball=json.loads(row["body"])
    text,model_used=await ai.commentary(ball,candidates(ball))
    highlights,summary_used=(None,False)
    if ball["score"]["complete"]:
        highlights,summary_used=await ai.innings_summary(ball["score"], summary_options(ball["score"]))
    async with lock:
        with atomic():
            claim=db.execute("SELECT lease_token,done FROM ai_jobs WHERE seq=?",(seq,)).fetchone()
            if not claim or claim["done"] or claim["lease_token"]!=lease_token:
                return
            row=db.execute("SELECT body FROM balls WHERE seq=?",(seq,)).fetchone()
            stored=json.loads(row["body"])
            stored["commentary"]=text
            stored["commentarySource"]="llm" if model_used else "rules"
            gateway.append({"type":"commentary","seq":seq,"commentary":text,"source":stored["commentarySource"]})
            if highlights:
                stored["summary"]=highlights
                stored["summarySource"]="llm" if summary_used else "rules"
                gateway.append({"type":"summary","seq":seq,"innings":stored["innings"],"summary":highlights,"source":stored["summarySource"]})
            db.execute("UPDATE balls SET body=? WHERE seq=?",(json.dumps(stored),seq))
            db.execute("UPDATE ai_jobs SET done=1 WHERE seq=?",(seq,))
        gateway.committed()

async def ai_worker():
    while True:
        if not ai.available:
            await asyncio.sleep(1)
            continue
        claimed=None
        async with lock:
            with atomic():
                row=db.execute("SELECT seq FROM ai_jobs WHERE done=0 AND lease_until<=? AND attempts<3 ORDER BY seq LIMIT 1",(time.time(),)).fetchone()
                if row:
                    token=secrets.token_hex(16)
                    db.execute("UPDATE ai_jobs SET lease_until=?,lease_token=?,attempts=attempts+1 WHERE seq=?",(time.time()+30,token,row["seq"]))
                    claimed=(row["seq"],token)
        if not claimed:
            await asyncio.sleep(.25)
            continue
        try:
            await enrich(*claimed)
        except asyncio.CancelledError:
            raise
        except Exception:
            import logging;logging.exception("AI enrichment failed; lease will expire for retry")
            await asyncio.sleep(.5)

def make_ball(s, forced=None):
    forced=forced or {}
    inning=s["innings"]; batting=(inning-1)%2
    over=s["legalBalls"]//6
    bowler=TEAMS[1-batting]["players"][-1-(over%5)]
    batter=s["striker"]; non=s["nonStriker"]
    event=random.choices(["0","1","2","3","4","6","W","WD","NB"],[25,28,11,2,13,8,6,4,3])[0]
    if forced.get("extra"): event="WD" if forced["extra"]=="wide" else "NB"
    elif forced.get("wicket"): event="W"
    elif forced.get("runs") is not None: event=str(forced["runs"])
    extra={"WD":"wide","NB":"no-ball"}.get(event)
    wicket=event=="W"; legal=extra is None
    runs=1 if extra else 0 if wicket else int(event)
    s["runs"]+=runs; s["overRuns"]+=runs
    stats=s["batters"]
    bat=stats.setdefault(batter,{"runs":0,"balls":0,"fours":0,"sixes":0,"out":False})
    bowling=s["bowlers"].setdefault(bowler,{"balls":0,"runs":0,"wickets":0})
    bowling["runs"]+=runs
    if legal:
        s["legalBalls"]+=1; bat["balls"]+=1; bowling["balls"]+=1
        bat["runs"]+=runs; bat["fours"]+=int(runs==4);bat["sixes"]+=int(runs==6)
    if wicket:
        bat["out"]=True;bowling["wickets"]+=1;s["wickets"]+=1
        if s["nextBatter"]<11: s["striker"]=TEAMS[batting]["players"][s["nextBatter"]];s["nextBatter"]+=1
    elif legal and runs%2: s["striker"],s["nonStriker"]=non,batter
    if legal and s["legalBalls"]%6==0:
        s["striker"],s["nonStriker"]=s["nonStriker"],s["striker"]
    completed_over=legal and s["legalBalls"]%6==0
    s["complete"]=s["legalBalls"]>=OVERS*6 or s["wickets"]>=10 or (s["target"] is not None and s["runs"]>=s["target"])
    s["overs"]=f"{s['legalBalls']//6}.{s['legalBalls']%6}"
    s["runRate"]=round(s["runs"]*6/s["legalBalls"],2) if s["legalBalls"] else 0
    over_total=s["overRuns"]
    if completed_over or s["complete"]:
        s["lastOverRuns"]=over_total;s["overRuns"]=0
    ball={"type":"ball","matchId":"demo","innings":inning,"over":over,"ball":s["legalBalls"]%6 or (6 if completed_over else 0),
          "runs":runs,"legal":legal,"wicket":wicket,"extra":extra,"batter":batter,"bowler":bowler,
          "outcome":event,"score":s,"timestamp":int(time.time()*1000),"commentarySource":"rules"}
    ball["commentary"]=candidates(ball)["A"]
    return ball,completed_over or s["complete"],over_total

def summary(s):
    top=max(s["batters"].items(),key=lambda p:p[1]["runs"],default=("No batter",{"runs":0}))
    bowler=max(s["bowlers"].items(),key=lambda p:p[1]["wickets"],default=("No bowler",{"wickets":0}))
    return [f"{s['team']} finished on {s['runs']}/{s['wickets']} in {s['overs']} overs.",f"{top[0]} led the batting with {top[1]['runs']} runs.",f"{bowler[0]} took {bowler[1]['wickets']} wickets."]

def summary_options(s):
    base=summary(s)
    boundaries=sum(b["fours"] for b in s["batters"].values())
    sixes=sum(b["sixes"] for b in s["batters"].values())
    return {"A":base, "B":[base[0],base[1],f"The innings included {boundaries} fours and {sixes} sixes."],
            "C":[base[0],f"The final run rate was {s['runRate']:.2f} runs per over.",base[2]]}

def style_key(ball, kind):
    if kind=="commentary":
        # Same outcome facts, different player names: render the current ball.
        return "v1:ball:"+json.dumps([ball["runs"],ball["wicket"],ball["extra"],ball["legal"]],separators=(",",":"))
    score=ball["score"]
    boundaries=sum(x["fours"]+x["sixes"] for x in score["batters"].values())
    return "v1:summary:"+str(int(score["wickets"]>0))+str(int(boundaries>0))+str(int(score["runRate"]>=8))

def style_options(ball,kind):
    return candidates(ball) if kind=="commentary" else summary_options(ball["score"])

def cached_styles():
    return {row["style_key"]:row["choice"] for row in db.execute("SELECT style_key,choice FROM ai_style_cache")}

def use_cached_style(ball,kind,styles,source="llm-cache"):
    options=style_options(ball,kind)
    choice=styles.get(style_key(ball,kind))
    if choice not in options:
        return False
    ball[kind]=options[choice]
    ball[kind+"Source"]=source
    return True

async def free_ai_tick():
    """One quota-aware batch for missing, reusable styles.
    Always select from actual stored ball/innings facts, outside the feed lock.
    The cache and a cross-process warming lease survive process restarts.
    """
    representatives={}
    lease=None
    async with lock:
        styles=cached_styles()
        recent=[json.loads(row["body"]) for row in db.execute("SELECT body FROM balls WHERE match_id='demo' ORDER BY seq DESC LIMIT 160")]
        for ball in recent:
            for kind in (("commentary","summary") if ball["score"]["complete"] else ("commentary",)):
                key=style_key(ball,kind)
                if key not in styles and key not in representatives:
                    representatives[key]=(ball,kind)
        if representatives and ai.available:
            with atomic():
                row=db.execute("SELECT value FROM settings WHERE key='ai_cache_lease'").fetchone()
                if not row or float(row["value"].split(":")[0])<=time.time():
                    lease=str(time.time()+45)+":"+secrets.token_hex(8)
                    db.execute("INSERT OR REPLACE INTO settings VALUES('ai_cache_lease',?)",(lease,))
    choices={}
    if lease:
        entries=[{"id":key,"facts":ball["score"] if kind=="summary" else
                  {k:ball[k] for k in ("runs","wicket","extra","legal","batter","bowler","outcome")},
                  "choices":style_options(ball,kind)} for key,(ball,kind) in representatives.items()]
        choices=await ai.choose_many(entries)
        if not choices and ai.available:
            ai.cooldown("invalid_batch",60)
    async with lock:
        with atomic():
            if lease:
                row=db.execute("SELECT value FROM settings WHERE key='ai_cache_lease'").fetchone()
                if row and row["value"]==lease:
                    for key,choice in choices.items():
                        db.execute("INSERT OR IGNORE INTO ai_style_cache VALUES(?,?)",(key,choice))
                    db.execute("DELETE FROM settings WHERE key='ai_cache_lease'")
                else:
                    choices={}
            styles=cached_styles()
            if styles:
                # Upgrade only recent deterministic fallbacks. Existing AI
                # provenance is preserved; no unbounded historical rewrite.
                for row in db.execute("SELECT seq,body FROM balls WHERE match_id='demo' ORDER BY seq DESC LIMIT 160").fetchall():
                    ball=json.loads(row["body"])
                    changed=False
                    for kind in (("commentary","summary") if ball["score"]["complete"] else ("commentary",)):
                        if ball.get(kind+"Source")!="rules":
                            continue
                        key=style_key(ball,kind)
                        fresh=key in choices and representatives[key][0]["seq"]==ball["seq"]
                        if use_cached_style(ball,kind,styles,"llm" if fresh else "llm-cache"):
                            changed=True
                            event={"type":kind,"seq":ball["seq"],kind:ball[kind],"source":ball[kind+"Source"]}
                            if kind=="summary":
                                event["innings"]=ball["innings"]
                            gateway.append(event)
                    if changed:
                        db.execute("UPDATE balls SET body=? WHERE seq=?",(json.dumps(ball),ball["seq"]))
        gateway.committed()

async def free_ai_worker():
    while True:
        try:
            await free_ai_tick()
        except asyncio.CancelledError:
            raise
        except Exception:
            import logging;logging.exception("Quota-aware AI cache refresh failed")
        await asyncio.sleep(8)

async def delivery(forced=None,automatic=False,seed=False):
    async with lock:
        with atomic():
            previous=last_ball()
            # Both replicas may tick, but only the process that wins this
            # transactional check can create the next automatic delivery.
            if seed and previous:
                return None
            if automatic and previous and time.time()*1000-previous["timestamp"] < INTERVAL*1000:
                return None
            s=next_state()
            ball,closed,total=make_ball(s,forced)
            cursor=db.execute("INSERT INTO balls(match_id,innings,over,legal,runs,body) VALUES('demo',?,?,?,?,?)",(ball["innings"],ball["over"],int(ball["legal"]),ball["runs"],"{}"))
            ball["seq"]=cursor.lastrowid
            if closed:
                actual=bucket(total)
                for predicted in BUCKETS:
                    db.execute("UPDATE predictions SET points=?,actual=? WHERE match_id='demo' AND innings=? AND over=? AND bucket=? AND points IS NULL",(points(predicted,actual),actual,ball["innings"],ball["over"],predicted))
            if s["complete"]:
                db.execute("DELETE FROM predictions WHERE match_id='demo' AND innings=? AND over>? AND points IS NULL",(ball["innings"],ball["over"]))
                ball["summary"]=summary(s)
                ball["summarySource"]="rules"
            if ai.enabled and ai.free_mode:
                styles=cached_styles()
                use_cached_style(ball,"commentary",styles)
                if s["complete"]:
                    use_cached_style(ball,"summary",styles)
            db.execute("UPDATE balls SET body=? WHERE seq=?",(json.dumps(ball),ball["seq"]))
            gateway.append(ball)
            if closed:
                gateway.append({"type":"leaderboard","leaderboard":leaderboard()})
            if ai.enabled and not ai.free_mode:
                db.execute("INSERT OR IGNORE INTO ai_jobs(seq) VALUES(?)",(ball["seq"],))
        gateway.committed()
        if ball["wicket"] and push.enabled:
            spawn(push.wicket(ball))
        return ball

async def simulator():
    while True:
        await asyncio.sleep(.07)
        try:
            # Avoid taking a write lock on each idle timer tick.
            previous=last_ball()
            if not previous or time.time()*1000-previous["timestamp"] >= INTERVAL*1000:
                await delivery(automatic=True)
        except Exception:
            import logging;logging.exception("Simulator delivery failed")

@asynccontextmanager
async def lifespan(app):
    admin_email=os.getenv("ADMIN_EMAIL","").strip().lower();admin_password=os.getenv("ADMIN_PASSWORD","")
    if admin_email and admin_password:
        if len(admin_password)<8: raise RuntimeError("ADMIN_PASSWORD must have at least 8 characters")
        hashed=await asyncio.to_thread(password_hash,admin_password)
        with atomic():
            existing=db.execute("SELECT id,role FROM users WHERE email=?",(admin_email,)).fetchone()
            if existing and existing["role"]!="admin":
                raise RuntimeError("ADMIN_EMAIL already belongs to a fan; choose a reserved admin email.")
            if not existing:
                db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(secrets.token_hex(16),admin_email,"Match Admin",hashed,"admin"))
    await gateway.start()
    await delivery({"runs":0},seed=True)
    workers=[asyncio.create_task(simulator())]
    if ai.enabled:
        workers += [asyncio.create_task(free_ai_worker())] if ai.free_mode else [asyncio.create_task(ai_worker()) for _ in range(3)]
    try:
        yield
    finally:
        for task in workers+list(tasks): task.cancel()
        await asyncio.gather(*workers,*list(tasks),return_exceptions=True)
        await gateway.close()
        await ai.close()

app=FastAPI(title="Krikbuzz Live API",version="1.0.0",lifespan=lifespan)

class Signup(BaseModel):
    email: str=Field(min_length=3,max_length=254)
    password: str=Field(min_length=8,max_length=128)
    name: str=Field(min_length=1,max_length=60)
class Login(BaseModel):
    email: str=Field(min_length=3,max_length=254)
    password: str=Field(min_length=1,max_length=128)
class Prediction(BaseModel):
    innings:int=Field(ge=1)
    over:int=Field(ge=0)
    bucket:Literal["0-5","6-10","11+"]
class Chat(BaseModel):
    text:str=Field(min_length=1,max_length=500)
class Question(BaseModel):
    question:str=Field(min_length=1,max_length=500)
class PushKeys(BaseModel):
    p256dh: str=Field(min_length=20,max_length=180)
    auth: str=Field(min_length=10,max_length=80)
class PushSubscription(BaseModel):
    endpoint: str=Field(min_length=15,max_length=2000)
    keys: PushKeys
class PushRemove(BaseModel):
    endpoint: str=Field(min_length=15,max_length=2000)
class Simulate(BaseModel):
    runs:int|None=Field(default=None,ge=0,le=6)
    wicket:bool=False
    extra:Literal["wide","no-ball"]|None=None

@app.get("/api/health")
async def health(): return {"status":"ok"}

@app.post("/api/auth/signup")
async def signup(body:Signup):
    email=body.email.strip().lower();name=body.name.strip()
    if "@" not in email or "." not in email.split("@")[-1] or not name: raise HTTPException(422,"Valid name and email required")
    if email==os.getenv("ADMIN_EMAIL","").strip().lower(): raise HTTPException(409,"Email is reserved")
    hashed=await asyncio.to_thread(password_hash,body.password)
    async with lock:
        try:
            uid=secrets.token_hex(16)
            db.execute("INSERT INTO users VALUES(?,?,?,?,?)",(uid,email,name,hashed,"fan"))
        except sqlite3.IntegrityError: raise HTTPException(409,"Email already registered")
        return issue(db.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone())

@app.post("/api/auth/login")
async def login(body:Login):
    row=db.execute("SELECT * FROM users WHERE email=?",(body.email.strip().lower(),)).fetchone()
    if not row or not await asyncio.to_thread(verify_password,body.password,row["password"]): raise HTTPException(401,"Invalid email or password")
    return issue(row)

@app.get("/api/matches")
async def matches():
    last=last_ball();s=next_state()
    return {"matches":[{"id":"demo","title":"India vs Australia","format":f"T{OVERS} demo","status":"live","teams":[{k:t[k] for k in ("code","name","flag")} for t in TEAMS],
                        "score":last["score"] if last else s,"lastSeq":last["seq"] if last else 0,"prediction":over_for_prediction(s),
                        "oversPerInnings":OVERS,"aiMode":"llm" if ai.enabled else "rules","aiStatus":{**ai.status,"cachedStyles":len(cached_styles())},"viewers":len(subscribers["demo"]),"pushEnabled":push.enabled}]}

def ball_rows(since):
    return [json.loads(r["body"]) for r in db.execute("SELECT body FROM balls WHERE match_id='demo' AND seq>? ORDER BY seq",(since,))]

@app.get("/api/matches/{match_id}/balls")
async def balls(match_id:str,since:int=0):
    valid_match(match_id)
    return {"balls":ball_rows(max(0,since))}

@app.websocket("/ws")
async def ws(websocket:WebSocket,matchId:str="demo",since:int=0):
    if matchId!="demo":
        await websocket.close(code=1008);return
    await websocket.accept()
    q=asyncio.Queue(maxsize=512)
    # Snapshot and register atomically relative to live delivery. Any ball committed
    # before the lock appears in replay; any committed after appears in the queue.
    async with lock:
        replay=ball_rows(max(0,since))
        subscribers["demo"].add(q)
    async def sender():
        last_sent=max(0,since)
        for b in replay:
            await websocket.send_json(b)
            last_sent=b["seq"]
        while True:
            event=await q.get()
            if event is None:
                await websocket.close(code=1013);return
            if event.get("type")=="ball":
                # Snapshot may include a ball not yet dispatched from the outbox.
                if event["seq"]<=last_sent:
                    continue
                if event["seq"]>last_sent+1:
                    # Repair any unexpected gap from the durable ball table.
                    for b in ball_rows(last_sent):
                        if b["seq"]>=event["seq"]: break
                        await websocket.send_json(b)
                        last_sent=b["seq"]
                last_sent=event["seq"]
            await websocket.send_json(event)
    async def receiver():
        while True:
            msg=await websocket.receive()
            if msg["type"]=="websocket.disconnect": return
    send_task=asyncio.create_task(sender());receive_task=asyncio.create_task(receiver())
    try:
        done,pending=await asyncio.wait([send_task,receive_task],return_when=asyncio.FIRST_COMPLETED)
        for task in pending: task.cancel()
        await asyncio.gather(*done,*pending,return_exceptions=True)
    finally:
        subscribers["demo"].discard(q)
        send_task.cancel();receive_task.cancel()

@app.post("/api/matches/{match_id}/predictions")
async def prediction(match_id:str,body:Prediction,user=Depends(current_user)):
    valid_match(match_id)
    async with lock:
        with atomic():
            target=over_for_prediction(next_state())
            if db.execute("SELECT 1 FROM balls WHERE match_id=? AND innings=? AND over=? LIMIT 1",(match_id,body.innings,body.over)).fetchone():
                raise HTTPException(409,"Prediction locked: over has started")
            if (body.innings,body.over)!=(target["innings"],target["over"]): raise HTTPException(409,"Predict the next available over")
            try: db.execute("INSERT INTO predictions VALUES(?,?,?,?,?,NULL,NULL)",(match_id,body.innings,body.over,user["id"],body.bucket))
            except sqlite3.IntegrityError: raise HTTPException(409,"Already predicted this over")
            gateway.append({"type":"leaderboard","leaderboard":leaderboard()})
        gateway.committed()
        return {"status":"accepted",**body.model_dump()}

@app.get("/api/matches/{match_id}/summary")
async def latest_summary(match_id:str):
    valid_match(match_id)
    row=db.execute("SELECT body FROM balls WHERE match_id=? AND json_extract(body,'$.score.complete')=1 ORDER BY seq DESC LIMIT 1",(match_id,)).fetchone()
    if not row:
        return {"summary":None}
    b=json.loads(row["body"])
    return {"seq":b["seq"],"innings":b["innings"],"summary":b.get("summary"),"source":b.get("summarySource","rules")}

@app.get("/api/matches/{match_id}/leaderboard")
async def get_leaderboard(match_id:str):
    valid_match(match_id)
    return {"leaderboard":leaderboard()}

@app.get("/api/matches/{match_id}/chat")
async def get_chat(match_id:str):
    valid_match(match_id)
    rows=db.execute("SELECT id,name,text,created FROM chat WHERE match_id=? ORDER BY id DESC LIMIT 50",(match_id,)).fetchall()
    return {"messages":[dict(r) for r in reversed(rows)]}

@app.post("/api/matches/{match_id}/chat")
async def chat(match_id:str,body:Chat,user=Depends(current_user)):
    valid_match(match_id);message=body.text.strip()
    if not message: raise HTTPException(422,"Empty message")
    now=time.time()
    async with lock:
        with atomic():
            db.execute("DELETE FROM chat_attempts WHERE created<=?",(now-10,))
            count=db.execute("SELECT COUNT(*) FROM chat_attempts WHERE user_id=?",(user["id"],)).fetchone()[0]
            if count>=5: raise HTTPException(429,"Maximum 5 messages per 10 seconds")
            db.execute("INSERT INTO chat_attempts VALUES(?,?)",(user["id"],now))
    allowed,source=await ai.moderation_decision(message)
    if not allowed:
        if source=="unavailable":
            raise HTTPException(503,"AI moderation temporarily unavailable; try a short, friendly cricket message")
        raise HTTPException(422,"Message blocked by moderation")
    async with lock:
        with atomic():
            cursor=db.execute("INSERT INTO chat(match_id,user_id,name,text,created) VALUES(?,?,?,?,?)",(match_id,user["id"],user["name"],message,now))
            result={"type":"chat","id":cursor.lastrowid,"name":user["name"],"text":message,"created":now,"moderationSource":source}
            gateway.append(result)
        gateway.committed()
        return result

@app.get("/api/push/key")
async def push_key():
    return {"enabled":push.enabled,"publicKey":push.public}

@app.post("/api/push/subscribe")
async def subscribe_push(body:PushSubscription,user=Depends(current_user)):
    if not push.enabled: raise HTTPException(503,"Web Push is not configured")
    if not valid_subscription(body.endpoint,body.keys.p256dh,body.keys.auth):
        raise HTTPException(422,"Invalid browser push subscription")
    async with lock:
        with atomic():
            # An endpoint identifies one browser, and may be re-associated on login.
            db.execute("""INSERT INTO push_subscriptions(endpoint,user_id,p256dh,auth,created)
                        VALUES(?,?,?,?,?) ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id,
                        p256dh=excluded.p256dh,auth=excluded.auth,created=excluded.created""",
                        (body.endpoint,user["id"],body.keys.p256dh,body.keys.auth,time.time()))
    return {"status":"subscribed"}

@app.post("/api/push/test")
async def test_push(body:PushRemove,user=Depends(current_user)):
    """One explicitly labeled test notification, only to the caller's registered browser."""
    if not push.enabled:
        raise HTTPException(503,"Web Push is not configured")
    now=time.time()
    async with lock:
        with atomic():
            subscription=db.execute("SELECT endpoint,p256dh,auth FROM push_subscriptions WHERE endpoint=? AND user_id=?",(body.endpoint,user["id"])).fetchone()
            if not subscription:
                raise HTTPException(404,"Enable alerts for this browser first")
            last=db.execute("SELECT created FROM push_test_attempts WHERE user_id=?",(user["id"],)).fetchone()
            if last and now-last["created"]<30:
                raise HTTPException(429,"Wait 30 seconds before testing again")
            db.execute("INSERT OR REPLACE INTO push_test_attempts VALUES(?,?)",(user["id"],now))
    accepted=await push.send(dict(subscription),{"title":"Krikbuzz Live: test alert","body":"Wicket alerts are enabled for this browser. This is a test, not a match event.","tag":"krikbuzz-test","url":"/#match"})
    if not accepted:
        raise HTTPException(503,"Push service did not accept the test. Try re-enabling alerts.")
    return {"status":"accepted"}

@app.post("/api/push/unsubscribe")
async def unsubscribe_push(body:PushRemove,user=Depends(current_user)):
    async with lock:
        db.execute("DELETE FROM push_subscriptions WHERE endpoint=? AND user_id=?",(body.endpoint,user["id"]))
    return {"status":"unsubscribed"}

@app.get("/api/diagnostics")
async def diagnostics(user=Depends(current_user)):
    if user["role"]!="admin": raise HTTPException(403,"Admin only")
    return {"instance":os.getenv("INSTANCE_ID","local"),"redisConfigured":bool(gateway.url),"redisConnected":gateway.connected,
            "llmConfigured":ai.enabled,"aiStatus":{**ai.status,"cachedStyles":len(cached_styles())},"pushEnabled":push.enabled,"eventCursor":gateway.cursor,"connectedClients":len(subscribers["demo"])}

def verified_facts():
    b=last_ball()
    if not b: return {}
    s=b["score"];bat=s["batters"]
    top=max(bat.items(),key=lambda p:p[1]["runs"],default=None)
    bowler=max(s["bowlers"].items(),key=lambda p:p[1]["wickets"],default=None)
    return {
        "TOP":f"{top[0]} is the current innings top scorer with {top[1]['runs']} runs." if top else "No batter has scored yet.",
        "SCORE":f"{s['team']} are {s['runs']}/{s['wickets']} in {s['overs']} overs.",
        "WICKETS":f"{s['team']} have lost {s['wickets']} wickets in this innings."+(f" {bowler[0]} has {bowler[1]['wickets']} wickets." if bowler else ""),
        "RATE":f"The current run rate is {s['runRate']:.2f} runs per over.",
        "LAST":f"Last ball: {b['commentary']}",
        "BOUNDARIES":f"This innings has {sum(x['fours'] for x in bat.values())} fours and {sum(x['sixes'] for x in bat.values())} sixes.",
        "OVER":f"{s['overs']} overs have been bowled; {s['legalBalls']} legal deliveries.",
        "TARGET":f"The target is {s['target']} runs." if s["target"] else "There is no chase target in this innings."
    }

@app.post("/api/matches/{match_id}/ask")
async def ask(match_id:str,body:Question):
    valid_match(match_id)
    category=question_category(body.question)
    facts=verified_facts()
    matched=[category] if category in facts else []
    return {"answer":await ai.answer(body.question,facts,matched)}

@app.post("/api/matches/{match_id}/simulate")
async def simulate(match_id:str,body:Simulate|None=None,user=Depends(current_user)):
    valid_match(match_id)
    if user["role"]!="admin": raise HTTPException(403,"Admin only")
    return {"ball":await delivery(body.model_dump() if body else {})}

@app.get("/")
async def root():return FileResponse(BASE/"frontend"/"index.html")

app.mount("/", StaticFiles(directory=BASE/"frontend",html=True), name="frontend")
