"""Passive public-server test. Does not require or log any credentials.

Usage: python scripts/check_live.py https://your-host.example
Connects 50 fans, verifies each receives the next shared ball within 1s
of its persisted server timestamp, then verifies ordered reconnect replay.
Server/client clocks should be synchronized for absolute latency.
"""
import argparse, asyncio, json, time
from urllib.parse import urlsplit
import httpx
import websockets

async def check(url,count):
    origin=url.rstrip("/")
    u=urlsplit(origin)
    if u.scheme not in ("http","https") or not u.netloc or u.path:
        raise ValueError("Pass the origin, e.g. https://example.com")
    ws_origin=("wss" if u.scheme=="https" else "ws")+"://"+u.netloc
    def socket(since):
        return websockets.connect(f"{ws_origin}/ws?matchId=demo&since={since}",open_timeout=10)
    async with httpx.AsyncClient(base_url=origin,timeout=15) as client:
        assert (await client.get("/api/health")).json()=={"status":"ok"}
        meta=(await client.get("/api/matches")).json()["matches"]
        current=next(m for m in meta if m["id"]=="demo")
        since=current["lastSeq"]
        sockets=await asyncio.gather(*(socket(since) for _ in range(count)))
        try:
            async def next_ball(w,minimum=since+1):
                while True:
                    m=json.loads(await asyncio.wait_for(w.recv(),10))
                    if m.get("type")=="ball" and m["seq"]>=minimum:
                        return m,time.time()*1000
            # Read every socket until all have seen the same sequence, including
            # clients connecting while an event commits.
            received=await asyncio.gather(*(next_ball(w) for w in sockets))
            target=max(m["seq"] for m,t in received)
            received=await asyncio.gather(*(next_ball(w,target) if m["seq"]<target else asyncio.sleep(0,result=(m,t)) for w,(m,t) in zip(sockets,received)))
            assert len({m["seq"] for m,t in received})==1,"Clients did not see the same ball"
            times=[t for m,t in received]
            absolute=max(t-m["timestamp"] for m,t in received)
            print(f"{count} fans received ball #{target}. Max timestamp-to-receipt: {absolute:.1f} ms; receipt spread: {max(times)-min(times):.1f} ms.")
            assert absolute<=1000,"Ball latency exceeded 1 second (check server/client clocks)"
            last=target
        finally:
            await asyncio.gather(*(w.close() for w in sockets))
        await asyncio.sleep(7)
        missed=(await client.get(f"/api/matches/demo/balls?since={last}")).json()["balls"]
        assert missed,"Simulator stopped"
        async with await socket(last) as w:
            output=[(await next_ball(w,last+1))[0]["seq"] for _ in missed]
        assert output==[m["seq"] for m in missed],"Replay order mismatch"
        print(f"Reconnect verified: {len(missed)} missed balls in order.")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("url");p.add_argument("--clients",type=int,default=50)
    a=p.parse_args();asyncio.run(check(a.url,a.clients))
