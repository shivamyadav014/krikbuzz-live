"""Provider boundary tests with deterministic fake LLM and Web Push sender."""
import asyncio, json, os, sqlite3, unittest
from unittest.mock import AsyncMock, patch
import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from ai import AI
from notifications import WebPush, b64url, decode_b64, valid_subscription

class AIAndPush(unittest.IsolatedAsyncioTestCase):
    async def test_llm_summary_and_commentary_are_grounded(self):
        with patch.dict(os.environ,{"LLM_API_KEY":"mock-provider-key"}):
            ai=AI()
        responses=iter(["B","9999 imaginary runs","BLOCK","A"])
        def provider(request):
            payload=json.loads(request.content)
            self.assertIn("Return exactly one key",payload["messages"][0]["content"])
            return httpx.Response(200,json={"choices":[{"message":{"content":next(responses)}}]})
        ai.client=httpx.AsyncClient(transport=httpx.MockTransport(provider))
        try:
            variants={"A":["Score 12/1","Batter 8","Bowler 1"],"B":["Score 12/1","One six","One wicket"]}
            summary,source=await ai.innings_summary({"runs":12,"wickets":1},variants)
            self.assertEqual(summary,variants["B"]);self.assertTrue(source)
            text,source=await ai.commentary({"runs":4},{"A":"Four.","B":"Boundary."})
            self.assertEqual(text,"Four.");self.assertFalse(source)
            self.assertFalse(await ai.moderate("ordinary text"))  # Provider blocks it
            answer=await ai.answer("Current score?",{"A":"12/1"},["A"])
            self.assertEqual(answer,"12/1")
            self.assertIn("can't answer",await ai.answer("Who wins tomorrow?",{},[]))
        finally:
            await ai.close()
    async def test_push_keys_and_endpoint_protection(self):
        db=sqlite3.connect(":memory:")
        db.row_factory=sqlite3.Row
        db.executescript("CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);CREATE TABLE push_subscriptions(endpoint TEXT PRIMARY KEY,p256dh TEXT,auth TEXT);")
        lock=asyncio.Lock()
        with patch.dict(os.environ,{"VAPID_SUBJECT":""}):
            push=WebPush(db,lock)
        push._key()
        public=push.public
        push._key()
        self.assertEqual(public,push.public)
        self.assertEqual(len(decode_b64(public)),65)
        user=ec.generate_private_key(ec.SECP256R1())
        pub=b64url(user.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint))
        auth=b64url(b"1234567890123456")
        good="https://fcm.googleapis.com/fcm/send/test"
        self.assertTrue(valid_subscription(good,pub,auth))
        self.assertFalse(valid_subscription("https://fcm.googleapis.com.attacker.test/x",pub,auth))
        self.assertFalse(valid_subscription("http://127.0.0.1/",pub,auth))
        self.assertFalse(valid_subscription(good,"malformed",auth))
        db.execute("INSERT INTO push_subscriptions VALUES(?,?,?)",(good,pub,auth))
        calls=[]
        def fake_sender(**kwargs):calls.append(kwargs)
        push.sender=fake_sender;push.error_type=RuntimeError;push.subject="mailto:admin@example.test"
        await push.wicket({"batter":"Test batter","seq":4,"commentary":"Wicket!"})
        self.assertEqual(len(calls),1)
        self.assertEqual(json.loads(calls[0]["data"])["seq"],4)
        self.assertEqual(calls[0]["subscription_info"]["endpoint"],good)
        db.close()
