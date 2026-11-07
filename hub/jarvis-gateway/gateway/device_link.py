"""Request/reply with the device over the voice session socket.

The device announces what it can do with the header X-Jarvis-Features when it connects (today: "alarm").
Requests go out as JSON text; the bridge hands replies to resolve(). One request at a time.
"""
import asyncio
import json

FEATURES_HEADER = "X-Jarvis-Features"


def device_features(request):
    headers = getattr(request, "headers", None)
    raw = headers.get(FEATURES_HEADER, "") if headers is not None else ""
    return {f.strip() for f in raw.split(",") if f.strip()}


class DeviceLink:
    def __init__(self, client, timeout=3.0):
        self.client = client
        self.timeout = timeout
        self.lock = asyncio.Lock()
        self.waiting = None

    async def request(self, message):
        async with self.lock:
            self.waiting = asyncio.get_running_loop().create_future()
            try:
                await self.client.send(json.dumps(message, ensure_ascii=False))
                return await asyncio.wait_for(self.waiting, self.timeout)
            finally:
                self.waiting = None

    def resolve(self, data):
        if self.waiting is not None and not self.waiting.done():
            self.waiting.set_result(data)
