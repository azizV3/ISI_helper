"""
Tests of the HTTP API used by the Android app (NDJSON streaming, tools, stop, rename, delete...).
Needs the server running against fake_llm.py instead of the real model:

    terminal 1:  python -m uvicorn fake_llm:app --port 11500        (in this tests/ folder)
    terminal 2:  LLM_BASE_URL=http://127.0.0.1:11500/v1/ PORT=8001 python server.py   (in scripts/)
    terminal 3:  python tests/test_mobile_api.py                    (API=http://localhost:8001 by default)
"""
import json, time, threading, httpx
import os
API=os.environ.get("API","http://localhost:8001")
c=httpx.Client(base_url=API, timeout=60)

def chat(cid, msg, show=False):
    ev=[]
    with c.stream("POST", f"/conversations/{cid}/chat", json={"message":msg}) as r:
        assert r.status_code==200, (r.status_code, r.read())
        for line in r.iter_lines():
            if line.strip():
                e=json.loads(line); ev.append(e)
                if show: print("   ", e)
    return ev

def bubbles(events):
    """Re-implements what the Android client does."""
    out=[]; cur=None
    for e in events:
        if e["type"]=="token":
            if cur is None: cur=""; 
            cur+=e["data"]
        elif e["type"]=="message_end":
            if e["data"]: out.append(e["data"])
            cur=None
    return out

def ok(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ")+name, extra if not cond else ""); 
    if not cond: ok.failed=True
ok.failed=False

# 1 create with EMPTY body (original would 422)
r=c.post("/conversations"); ok("create conversation without body", r.status_code==200, r.text); cid=r.json()["id"]

# 2 plain chat
ev=chat(cid,"hello"); 
ok("plain chat streams tokens", sum(e["type"]=="token" for e in ev)>3)
ok("plain chat ends with turn_complete", ev[-1]["type"]=="turn_complete", ev[-1])
ok("single bubble, no extra autonomous step", bubbles(ev)==["Hello there, friend! How can I help you today?"], bubbles(ev))

# 3 text-JSON tool call (split across chunks, braces + escaped quotes inside args)
cid2=c.post("/conversations").json()["id"]
ev=chat(cid2,"please scratch this")
streamed="".join(e["data"] for e in ev if e["type"]=="token")
ok("tool JSON never streamed to client", '"name"' not in streamed and "update_scratchpad" not in streamed, streamed)
ok("tool executed", any(e["type"]=="tool_result" and e["data"]["tool"]=="update_scratchpad" for e in ev))
ok("bubbles = text before + final answer", bubbles(ev)==["Let me note that.","Sure, saved the note."], bubbles(ev))

# 4 native tool_calls
cid3=c.post("/conversations").json()["id"]
ev=chat(cid3,"use native tool")
ok("native tool_calls executed", any(e["type"]=="tool_result" and e["data"]["tool"]=="read_scratchpad" for e in ev) and bubbles(ev)==["Native tool finished."], (bubbles(ev)))

# 5 braces / non-tool JSON are not eaten
cid4=c.post("/conversations").json()["id"]
ev=chat(cid4,"braces please"); ok("code braces kept", bubbles(ev)==['Use {x} and function(){ return {"a": 1}; } ok'], bubbles(ev))
ev=chat(cid4,"json please"); ok('non-tool {"name":..} JSON restored', bubbles(ev)==['Here: {"name": "Bob", "age": 3} done'], bubbles(ev))

# 6 history endpoint
h=c.get(f"/conversations/{cid2}/messages").json()
ok("history hides system/tool + JSON", [m["role"] for m in h]==["user","assistant","assistant"] and h[1]["content"]=="Let me note that.", h)
h=c.get(f"/conversations/{cid}/messages").json()
ok("history of plain chat saved (original lost it in non-autonomous mode)", [m["role"] for m in h]==["user","assistant"], h)

# 7 repeated identical answers across turns are not 'loops'
cid5=c.post("/conversations").json()["id"]
a=chat(cid5,"say same"); b=chat(cid5,"say same again")
ok("repeat answer not flagged as loop", bubbles(a)==bubbles(b) and len(bubbles(b))==1 and not any("loop" in str(e).lower() for e in b), bubbles(b))

# 8 title / list
l=c.get("/conversations").json()
t={x["id"]:x["title"] for x in l}
ok("auto title from first message", t[cid]=="hello" and t[cid2]=="please scratch this", t)
ok("list newest first", l[0]["id"]>l[-1]["id"])

# 9 rename / 404 / empty
ok("rename", c.put(f"/conversations/{cid}", json={"title":"  My chat "}).json()["title"]=="My chat")
ok("rename empty -> 400", c.put(f"/conversations/{cid}", json={"title":" "}).status_code==400)
ok("messages of unknown id -> 404", c.get("/conversations/999999/messages").status_code==404)
ok("chat empty -> 400", c.post(f"/conversations/{cid}/chat", json={"message":"  "}).status_code==400)

# 10 stop + partial saved + 409 while busy
cid6=c.post("/conversations").json()["id"]
res={}
def go(): res["ev"]=chat(cid6,"be slow")
th=threading.Thread(target=go); th.start(); time.sleep(2.0)
r=c.post(f"/conversations/{cid6}/chat", json={"message":"second"}); ok("409 while generating", r.status_code==409, r.status_code)
ok("stop endpoint", c.post(f"/conversations/{cid6}/stop").json()["stopped"] is True)
th.join(10)
ok("stream ends with 'stopped'", res["ev"][-1]["type"]=="stopped", res["ev"][-1])
h=c.get(f"/conversations/{cid6}/messages").json()
ok("partial answer kept after stop", len(h)==2 and h[1]["content"].startswith("word0 word1"), h)
ev=chat(cid6,"hello after stop"); ok("conversation usable after stop", ev[-1]["type"]=="turn_complete")

# 11 client drops connection -> answer still finished + saved
cid7=c.post("/conversations").json()["id"]
with c.stream("POST", f"/conversations/{cid7}/chat", json={"message":"be slow"}) as r:
    it=r.iter_lines(); next(it); 
time.sleep(14)   # fake llm needs 12s
h=c.get(f"/conversations/{cid7}/messages").json()
ok("answer survives client disconnect", len(h)==2 and h[1]["content"].rstrip().endswith("word29"), h[-1] if h else h)

# 12 delete
ok("delete", c.delete(f"/conversations/{cid7}").status_code==200 and c.get(f"/conversations/{cid7}/messages").status_code==404)
ok("delete unknown -> 404", c.delete("/conversations/999999").status_code==404)
print("\nALL PASSED" if not ok.failed else "\nSOME FAILED")
