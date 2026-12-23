"""Quota-aware cache and fallback integration; no external API or payment."""
import asyncio
import json
import os
import unittest
import tempfile
from unittest.mock import patch
import httpx
from ai import AI, safe_cricket_chat


class FreeProvider(unittest.IsolatedAsyncioTestCase):
    async def test_batch_validates_keys_and_outage_chat_does_not_fail_open(self):
        with patch.dict(os.environ,{"LLM_API_KEY":"test-key","LLM_QUOTA_MODE":"free"}):
            ai=AI()
        calls=[]
        def handler(request):
            calls.append(json.loads(request.content))
            if len(calls)==1:
                return httpx.Response(200,json={"choices":[{"message":{"content":'{"x":"B","y":"MADE-UP-999","extra":"A"}'}}]})
            return httpx.Response(429,headers={"Retry-After":"120"})
        ai.client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            entries=[{"id":"x","facts":{"runs":4},"choices":{"A":"Four","B":"Boundary"}},
                     {"id":"y","facts":{"runs":0},"choices":{"A":"Dot","B":"No run"}}]
            self.assertEqual(await ai.choose_many(entries),{"x":"B"})
            self.assertEqual(await ai.moderation_decision("Great cricket!"),(True,"safe-cricket-fallback"))
            self.assertEqual(ai.status["providerStatus"],"rate_limited")
            self.assertGreater(ai.status["retryInSeconds"],100)
            self.assertEqual(await ai.moderation_decision("You idiot"),(False,"rules-block"))
            self.assertEqual(await ai.moderation_decision("unrecognized provocative phrase"),(False,"unavailable"))
            self.assertEqual(await ai.moderation_decision("Great cover drive!"),(True,"safe-cricket-fallback"))
            self.assertEqual(len(calls),2)
            self.assertFalse(safe_cricket_chat("great shot but hurt someone"))
        finally:
            await ai.close()

    async def test_free_cache_reuses_only_verified_style_and_persists(self):
        # Import the actual app against a new temporary database.
        import subprocess, sys
        from pathlib import Path
        program=r"""
import asyncio,json,os,httpx
import main
from ai import AI
calls=[]
def provider(request):
    payload=json.loads(request.content)
    calls.append(payload)
    entries=json.loads(payload["messages"][1]["content"])
    assert len(entries)>=2,entries
    return httpx.Response(200,json={"choices":[{"message":{"content":json.dumps({x["id"]:"B" for x in entries})}}]})
async def go():
    main.ai.client=httpx.AsyncClient(transport=httpx.MockTransport(provider))
    a=await main.delivery({"runs":4})
    b=await main.delivery({"runs":6})
    assert a["commentarySource"]==b["commentarySource"]=="rules"
    await main.free_ai_tick()
    assert len(calls)==1,calls
    assert len(main.cached_styles())==2
    assert main.ball_rows(a["seq"]-1)[0]["commentarySource"]=="llm"
    # Simulated process restart: read the persistent SQLite cache from a fresh connection.
    import sqlite3
    with sqlite3.connect(main.DB_PATH) as db:
        assert db.execute("SELECT COUNT(*) FROM ai_style_cache").fetchone()[0]==2
    await main.ai.close()
    main.ai=AI()
    main.ai.cooldown("rate_limited",600)
    c=await main.delivery({"runs":4})
    assert c["commentarySource"]=="llm-cache",c
    assert c["commentary"]==main.candidates(c)["B"]
    assert c["score"]["runs"]==14
    assert c["seq"]==b["seq"]+1
    assert len(calls)==1
    await main.ai.close()
asyncio.run(go())
"""
        with tempfile.TemporaryDirectory() as directory:
            env={**os.environ,"DB_PATH":directory+"/free.sqlite","JWT_SECRET":"test-secret-"+"x"*40,
                 "LLM_API_KEY":"fake","LLM_QUOTA_MODE":"free","REDIS_URL":"","VAPID_SUBJECT":"","OVERS_PER_INNINGS":"5"}
            proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-c",program],
                                         cwd=Path(__file__).resolve().parents[1],env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
