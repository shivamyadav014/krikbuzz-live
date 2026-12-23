"""RFC Web Push through pywebpush. Subscriptions persist in the same database."""
import asyncio
import base64
import json
import logging
import os
from urllib.parse import urlparse

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization

logger = logging.getLogger(__name__)

def b64url(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")

def decode_b64(text):
    return base64.b64decode(text+"="*(-len(text)%4),altchars=b"-_",validate=True)

def valid_subscription(endpoint, p256dh, auth):
    """Avoid server-side requests to arbitrary/private hosts."""
    try:
        u = urlparse(endpoint)
        host = (u.hostname or "").lower()
        suffixes = ("push.services.mozilla.com", "push.apple.com", "notify.windows.com")
        allowed = host in {"fcm.googleapis.com", "android.googleapis.com", "web.push.apple.com"} or any(host == s or host.endswith("."+s) for s in suffixes)
        key = decode_b64(p256dh)
        return (u.scheme=="https" and allowed and not u.username and not u.password
                and u.port in (None,443) and not u.fragment and len(key)==65
                and key[0]==4 and len(decode_b64(auth))==16)
    except (ValueError, TypeError):
        return False

class WebPush:
    def __init__(self, db, lock):
        self.db, self.lock = db, lock
        self.subject = os.getenv("VAPID_SUBJECT","").strip()
        self.sender = None
        self.error_type = None
        self.private = None
        self.public = None
        self.semaphore = asyncio.Semaphore(8)
        if self.subject.startswith(("mailto:","https://")):
            try:
                from pywebpush import webpush, WebPushException
                self.sender, self.error_type = webpush, WebPushException
                self._key()
            except ImportError:
                logger.warning("pywebpush not installed; background wicket notifications unavailable")

    def _key(self):
        # A single stable private scalar stored in the persistent database.
        key=ec.generate_private_key(ec.SECP256R1())
        generated=b64url(key.private_numbers().private_value.to_bytes(32, "big"))
        self.db.execute("INSERT OR IGNORE INTO settings VALUES('vapid_private',?)",(generated,))
        scalar=self.db.execute("SELECT value FROM settings WHERE key='vapid_private'").fetchone()[0]
        key=ec.derive_private_key(int.from_bytes(decode_b64(scalar),"big"),ec.SECP256R1())
        self.private=b64url(key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
        self.public=b64url(key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint))

    @property
    def enabled(self):
        return self.sender is not None and self.public is not None

    async def send(self, subscription, payload):
        """Return whether the push service accepted a notification, not whether it was displayed."""
        if not self.enabled or not valid_subscription(subscription["endpoint"],subscription["p256dh"],subscription["auth"]):
            return False
        s=subscription
        async with self.semaphore:
            try:
                await asyncio.to_thread(self.sender,
                    subscription_info={"endpoint":s["endpoint"],"keys":{"p256dh":s["p256dh"],"auth":s["auth"]}},
                    data=json.dumps(payload), vapid_private_key=self.private,
                    vapid_claims={"sub":self.subject},ttl=60,timeout=5)
                return True
            except self.error_type as exc:
                status=getattr(getattr(exc,"response",None),"status_code",None)
                if status in (404,410):
                    async with self.lock:
                        self.db.execute("DELETE FROM push_subscriptions WHERE endpoint=?",(s["endpoint"],))
                else:
                    logger.warning("Push delivery rejected (status %s)", status)
            except Exception:
                logger.warning("Push delivery failed")
        return False

    async def wicket(self, ball):
        if not self.enabled:
            return
        async with self.lock:
            subscriptions=[dict(r) for r in self.db.execute("SELECT endpoint,p256dh,auth FROM push_subscriptions").fetchall()]
        payload={"title":"Wicket! "+ball["batter"]+" is out","body":ball["commentary"],"seq":ball["seq"],"url":"/#match"}
        await asyncio.gather(*(self.send(s,payload) for s in subscriptions))
