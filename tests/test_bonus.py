"""Push test endpoint integration, using an isolated SQLite DB and mocked sender."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class BonusContract(unittest.TestCase):
    def test_owned_push_test_rate_limit_and_no_fake_ball(self):
        program=r"""
import asyncio,json,httpx
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from notifications import b64url
import main
calls=[]
def sender(**kwargs):
    calls.append(kwargs)
async def go():
    main.push._key()
    main.push.sender=sender
    main.push.error_type=RuntimeError
    main.push.subject="mailto:admin@example.test"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url="http://test") as c:
        async def fan(mail):
            response=await c.post("/api/auth/signup",json={"email":mail,"name":"Fan","password":"TestPassword123!"})
            assert response.status_code==200,response.text
            return {"Authorization":"Bearer "+response.json()["token"]}
        first=await fan("first@example.test");second=await fan("second@example.test")
        endpoint="https://fcm.googleapis.com/fcm/send/fake"
        key=ec.generate_private_key(ec.SECP256R1())
        public=b64url(key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint))
        sub={"endpoint":endpoint,"keys":{"p256dh":public,"auth":b64url(b"1234567890123456")}}
        assert (await c.post("/api/push/subscribe",json=sub,headers=first)).status_code==200
        assert (await c.post("/api/push/test",json={"endpoint":endpoint})).status_code==401
        assert (await c.post("/api/push/test",json={"endpoint":endpoint},headers=second)).status_code==404
        before=main.db.execute("SELECT COUNT(*) FROM balls").fetchone()[0]
        result=await c.post("/api/push/test",json={"endpoint":endpoint},headers=first)
        assert result.status_code==200,result.text
        assert result.json()["status"]=="accepted"
        assert len(calls)==1
        payload=json.loads(calls[0]["data"])
        assert payload["tag"]=="krikbuzz-test" and "not a match event" in payload["body"]
        assert main.db.execute("SELECT COUNT(*) FROM balls").fetchone()[0]==before
        assert (await c.post("/api/push/test",json={"endpoint":endpoint},headers=first)).status_code==429
        await main.push.wicket({"batter":"Rohit Sharma","commentary":"Wicket!","seq":99})
        assert json.loads(calls[1]["data"])["seq"]==99
        assert (await c.post("/api/push/unsubscribe",json={"endpoint":endpoint},headers=first)).status_code==200
        assert (await c.post("/api/push/test",json={"endpoint":endpoint},headers=first)).status_code==404
asyncio.run(go())
"""
        with tempfile.TemporaryDirectory() as tmp:
            env={**os.environ,"DB_PATH":tmp+"/bonus.sqlite","JWT_SECRET":"test-secret-"+"x"*40,"LLM_API_KEY":"","REDIS_URL":"","VAPID_SUBJECT":""}
            proc=subprocess.run([sys.executable,"-c",program],cwd=Path(__file__).resolve().parents[1],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
