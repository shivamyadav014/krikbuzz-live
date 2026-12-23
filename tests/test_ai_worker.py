"""End-to-end AI enrichment with a mock HTTP provider: no key or charges."""
import json, os, pathlib, socket, subprocess, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx

ROOT=pathlib.Path(__file__).resolve().parents[1]

class Provider(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        prompt=payload["messages"][0]["content"]
        # Choose only known candidates; slow the AI provider deliberately.
        time.sleep(.3)
        choice="ALLOW" if "Classify fan chat" in prompt else "A" if "verified answer" in prompt else "B"
        response=json.dumps({"choices":[{"message":{"content":choice}}]}).encode()
        self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(response)));self.end_headers()
        try:self.wfile.write(response)
        except BrokenPipeError:pass

class Worker(unittest.TestCase):
    def test_live_delivery_and_async_ai_summary(self):
        provider=ThreadingHTTPServer(("127.0.0.1",0),Provider)
        thread=threading.Thread(target=provider.serve_forever,daemon=True);thread.start()
        with tempfile.TemporaryDirectory() as tmp:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
            env={k:v for k,v in os.environ.items() if k.lower() not in ("http_proxy","https_proxy","all_proxy")}
            env.update({"DB_PATH":tmp+"/ai.sqlite","JWT_SECRET":"test-ai-key-"+'x'*35,
                        "ADMIN_EMAIL":"admin@example.test","ADMIN_PASSWORD":"TestAdmin123!",
                        "BALL_INTERVAL":"2.7","OVERS_PER_INNINGS":"1","LLM_API_KEY":"mock-key",
                        "LLM_BASE_URL":f"http://127.0.0.1:{provider.server_port}/v1",
                        "LLM_MODEL":"mock","LLM_QUOTA_MODE":"per_ball","REDIS_URL":"","VAPID_SUBJECT":""})
            proc=subprocess.Popen([sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}",timeout=5,trust_env=False) as c:
                    for _ in range(100):
                        try:
                            if c.get("/api/health").status_code==200:break
                        except httpx.HTTPError:pass
                        time.sleep(.1)
                    else:self.fail("Server unavailable")
                    admin=c.post("/api/auth/login",json={"email":"admin@example.test","password":"TestAdmin123!"}).json()["token"]
                    headers={"Authorization":"Bearer "+admin}
                    completed=None
                    for _ in range(7):
                        start=time.monotonic()
                        r=c.post("/api/matches/demo/simulate",json={"runs":4},headers=headers)
                        self.assertEqual(r.status_code,200,r.text)
                        self.assertLess(time.monotonic()-start,1.0)
                        b=r.json()["ball"]
                        if b["score"]["complete"]:
                            completed=b;break
                    self.assertIsNotNone(completed)
                    for _ in range(50):
                        res=c.get("/api/matches/demo/summary").json()
                        if res.get("source")=="llm":break
                        time.sleep(.15)
                    self.assertEqual(res.get("source"),"llm",res)
                    self.assertEqual(len(res["summary"]),3)
                    recorded=c.get(f"/api/matches/demo/balls?since={completed['seq']-1}").json()["balls"][0]
                    self.assertEqual(recorded["commentarySource"],"llm")
                    self.assertEqual(recorded["score"],completed["score"])
                    self.assertEqual(recorded["summary"],res["summary"])
            finally:
                proc.terminate()
                try:proc.wait(timeout=5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
                if proc.stderr:proc.stderr.close()
                provider.shutdown();provider.server_close();thread.join(timeout=2)
