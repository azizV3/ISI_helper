import asyncio, json, websockets

async def main():
    async with websockets.connect("ws://localhost:8000/ws/agent/2") as ws:
        await ws.send(json.dumps({"message": "say hi in one sentence"}))
        while True:
            msg = json.loads(await ws.recv())
            if msg["type"] == "token":
                print(msg["data"], end="", flush=True)
            elif msg["type"] == "turn_complete":
                print("\n[done]")
                break
            else:
                print("\n", msg)

asyncio.run(main())