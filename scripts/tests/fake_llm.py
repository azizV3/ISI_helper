import json, asyncio, time
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
app = FastAPI()
CALLS = []

def sse(delta=None, finish=None):
    ch = {"index": 0, "delta": delta or {}, "finish_reason": finish}
    return "data: " + json.dumps({"id":"x","object":"chat.completion.chunk","model":"fake","choices":[ch]}) + "\n\n"

@app.post("/v1/chat/completions")
async def completions(req: Request):
    body = await req.json()
    msgs = body["messages"]
    CALLS.append(msgs)
    last_user = max(i for i,m in enumerate(msgs) if m["role"]=="user" and not m["content"].startswith("CRITICAL"))
    prompt = msgs[last_user]["content"].lower()
    after_user = msgs[last_user+1:]
    tool_done = any(m["role"]=="tool" for m in after_user)

    async def gen():
        def words(text, delay=0.0):
            return [(text[i:i+3], delay) for i in range(0, len(text), 3)]
        pieces = []
        native = None
        if "scratch" in prompt:
            pieces = words("Sure, saved the note.") if tool_done else \
                     words('Let me note that. {"name": "update_scratchpad", "arguments": {"content": "buy {milk} \\"now\\""}} ')
        elif "native" in prompt:
            if tool_done: pieces = words("Native tool finished.")
            else: native = {"name":"read_scratchpad","arguments":"{}"}
        elif "braces" in prompt:
            pieces = words('Use {x} and function(){ return {"a": 1}; } ok')
        elif "slow" in prompt:
            pieces = [(f"word{i} ", 0.4) for i in range(30)]
        elif "json" in prompt:
            pieces = words('Here: {"name": "Bob", "age": 3} done')
        elif "same" in prompt:
            pieces = words("This is exactly the same long answer every time.")
        else:
            pieces = words("Hello there, friend! How can I help you today?")
        if native:
            yield sse({"tool_calls":[{"index":0,"id":"c1","type":"function","function":{"name":native["name"],"arguments":native["arguments"]}}]})
        for text, d in pieces:
            if d: await asyncio.sleep(d)
            yield sse({"content": text})
        yield sse({}, "stop")
        yield "data: [DONE]\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")

@app.get("/calls")
async def calls(): return CALLS
