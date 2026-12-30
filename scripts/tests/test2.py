import asyncio, json, sys, time, urllib.request, websockets

API = "http://localhost:8000"
T0 = time.time()

def create_conversation(title):
    req = urllib.request.Request(
        f"{API}/conversations",
        data=json.dumps({"title": title}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req) as r:
        return json.load(r)["id"]

async def chat(label, cid, message):
    async with websockets.connect(f"ws://localhost:8000/ws/agent/{cid}") as ws:
        await ws.send(json.dumps({"message": message}))
        first_token, chars = True, 0
        while True:
            msg = json.loads(await ws.recv())
            t = time.time() - T0
            if msg["type"] == "status":
                print(f"[{t:5.1f}s] {label}: {msg['data']}")
            elif msg["type"] == "token":
                if first_token:
                    print(f"[{t:5.1f}s] {label}: first token")
                    first_token = False
                chars += len(msg["data"])
            elif msg["type"] == "turn_complete":
                print(f"[{t:5.1f}s] {label}: DONE ({chars} chars)")
                return

async def parallel():
    ids = [create_conversation(f"parallel-{i}") for i in range(3)]
    print("conversations:", ids)
    await asyncio.gather(*(
        chat(f"conv {cid}", cid, f"Reply with one short sentence that includes the number {cid}.")
        for cid in ids))

async def same_conversation():
    cid = create_conversation("same-conv")
    print("conversation:", cid)
    await asyncio.gather(
        chat("tab A", cid, "Reply with one short sentence about cats."),
        chat("tab B", cid, "Reply with one short sentence about dogs."))

asyncio.run(same_conversation() if "same" in sys.argv else parallel())