"""Two independent gateway processes on the same durable store.

Set TEST_REDIS_URL (and install redis-py) to exercise a real Redis broker as
well. The default test intentionally exercises the durable polling fallback.
"""
import asyncio, json, os, pathlib, secrets, socket, subprocess, sys, tempfile, time, unittest
import httpx
import websockets

ROOT=pathlib.Path(__file__).resolve().parents[1]

class Distributed(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.procs=[]
        cls.urls=[]
        cls.redis=os.getenv("TEST_REDIS_URL","")
        channel="krikbuzz:test:"+secrets.token_hex(8)
        env={**os.environ,"DB_PATH":str(pathlib.Path(cls.tmp.name)/"shared.sqlite"),
             "JWT_SECRET":"distributed-test-secret-"+'x'*32,"ADMIN_EMAIL":"admin@example.test",
             "ADMIN_PASSWORD":"TestAdmin123!","BALL_INTERVAL":"2.7","OVERS_PER_INNINGS":"5",
             "REDIS_URL":cls.redis,"REDIS_CHANNEL":channel,"LLM_API_KEY":"","VAPID_SUBJECT":""}
        for index in range(2):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            url=f"http://127.0.0.1:{port}"
            cls.urls.append(url)
            proc=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env={**env,"INSTANCE_ID":str(index)},stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            cls.procs.append(proc)
            for _ in range(100):
                try:
                    if httpx.get(url+"/api/health",timeout=.5,trust_env=False).status_code==200:break
                except httpx.HTTPError:pass
                if proc.poll() is not None:
                    raise RuntimeError(proc.stderr.read().decode())
                time.sleep(.1)
            else:
                cls.tearDownClass()
                raise RuntimeError("Gateway did not start")
    @classmethod
    def tearDownClass(cls):
        for proc in cls.procs:
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait()
            if proc.stderr:proc.stderr.close()
        cls.tmp.cleanup()
    async def asyncSetUp(self):
        self.cs=[httpx.AsyncClient(base_url=url,timeout=8,trust_env=False) for url in self.urls]
        self.admin=(await self.cs[0].post("/api/auth/login",json={"email":"admin@example.test","password":"TestAdmin123!"})).json()["token"]
        self.ah={"Authorization":"Bearer "+self.admin}
    async def asyncTearDown(self):
        await asyncio.gather(*(c.aclose() for c in self.cs))
    async def meta(self,c=0):
        return (await self.cs[c].get("/api/matches")).json()["matches"][0]
    async def socket(self,c,since):
        return await websockets.connect(self.urls[c].replace("http","ws")+"/ws?matchId=demo&since="+str(since),proxy=None)
    async def ball(self,w,expected=None):
        while True:
            msg=json.loads(await asyncio.wait_for(w.recv(),5))
            if msg["type"]=="ball" and (expected is None or msg["seq"]==expected):return msg
    async def fan(self):
        response=await self.cs[0].post("/api/auth/signup",json={"name":"Distributed Fan","email":f"fan{time.time_ns()}@example.test","password":"TestFan123!"})
        self.assertEqual(response.status_code,200,response.text)
        return {"Authorization":"Bearer "+response.json()["token"]}
    async def test_50_clients_two_instances(self):
        if self.redis:
            for _ in range(30):
                d=[(await c.get("/api/diagnostics",headers=self.ah)).json() for c in self.cs]
                if all(x["redisConnected"] for x in d):break
                await asyncio.sleep(.1)
            self.assertTrue(all(x["redisConnected"] for x in d),d)
        seq=(await self.meta())["lastSeq"]
        clients=await asyncio.gather(*(self.socket(i%2,seq) for i in range(50)))
        try:
            start=time.monotonic()
            result=await self.cs[0].post("/api/matches/demo/simulate",json={"runs":6},headers=self.ah)
            self.assertEqual(result.status_code,200,result.text)
            wanted=result.json()["ball"]["seq"]
            async def measure(w):
                b=await self.ball(w,wanted)
                self.assertEqual(b["runs"],6)
                return time.monotonic()-start
            timings=await asyncio.gather(*(measure(w) for w in clients))
            print(f"Two-instance 50-client fan-out ({'Redis' if self.redis else 'durable fallback'}): max {max(timings)*1000:.1f} ms")
            self.assertLess(max(timings),1)
        finally:
            await asyncio.gather(*(w.close() for w in clients))
    async def test_replay_across_instances(self):
        seq=(await self.meta())["lastSeq"]
        async with await self.socket(0,seq) as a:
            first=(await self.cs[0].post("/api/matches/demo/simulate",json={"runs":2},headers=self.ah)).json()["ball"]
            self.assertEqual((await self.ball(a,first["seq"]))["seq"],first["seq"])
        for i in range(3):
            r=await self.cs[i%2].post("/api/matches/demo/simulate",json={"runs":0},headers=self.ah)
            self.assertEqual(r.status_code,200)
        missed=(await self.cs[1].get(f"/api/matches/demo/balls?since={first['seq']}")).json()["balls"]
        async with await self.socket(1,first["seq"]) as b:
            replay=[await self.ball(b) for _ in missed]
            self.assertEqual([x["seq"] for x in replay], [x["seq"] for x in missed])
            self.assertEqual([x["seq"] for x in replay],list(range(first["seq"]+1,first["seq"]+1+len(replay))))
    async def test_cross_node_prediction_and_rate_limit(self):
        h=await self.fan();target=(await self.meta())["prediction"]
        a,b=await asyncio.gather(*(c.post("/api/matches/demo/predictions",json={**target,"bucket":"6-10"},headers=h) for c in self.cs))
        self.assertEqual(sorted([a.status_code,b.status_code]),[200,409])
        seq=(await self.meta())["lastSeq"]
        async with await self.socket(1,seq) as w:
            r=await self.cs[0].post("/api/matches/demo/chat",json={"text":"Good luck to both teams!"},headers=h)
            self.assertEqual(r.status_code,200)
            while True:
                m=json.loads(await asyncio.wait_for(w.recv(),5))
                if m["type"]=="chat":break
            self.assertEqual(m["text"],"Good luck to both teams!")
        result=await asyncio.gather(*(self.cs[i%2].post("/api/matches/demo/chat",json={"text":"Great game!"},headers=h) for i in range(5)))
        self.assertEqual(sorted(x.status_code for x in result),[200,200,200,200,429])
    async def test_single_simulation_cadence(self):
        # Let two automatic timers race for almost three intervals.
        seq=(await self.meta())["lastSeq"]
        await asyncio.sleep(8.3)
        balls=(await self.cs[1].get(f"/api/matches/demo/balls?since={seq}")).json()["balls"]
        self.assertGreaterEqual(len(balls),2)
        self.assertLessEqual(len(balls),4)
        self.assertTrue(all(b["timestamp"]-a["timestamp"]>=2680 for a,b in zip(balls,balls[1:])))

if __name__=="__main__":unittest.main()
