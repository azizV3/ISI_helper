from dotenv import load_dotenv
load_dotenv()

from openai import AsyncOpenAI
import json
import os
import asyncio
import re
import logging
import traceback
from pathlib import Path
from random import randint

import db
from tools import basetools, tools_map

log = logging.getLogger("agent")


def env_flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


MAX_CONTEXT_TOKENS = int(os.environ.get("MAX_CONTEXT_TOKENS", "32000"))

LLM_BASE_URL = os.environ.get("LLM_BASE_URL") or "http://localhost:11434/v1/"
LLM_API_KEY = os.environ.get("LLM_API_KEY", "ollama")
LLM_MODEL = os.environ.get("LLM_MODEL", "qwen2.5-coder:7b")
CONCURRENT_AI_CONV = int(os.environ.get("CONCURRENT_AI_CONV", "1"))

# to keep track with how many conversations are running in parrallel with the llm, ollama already has it but this is better
curr_slots = asyncio.Semaphore(CONCURRENT_AI_CONV)

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent

SAVE_DIR = PROJECT_ROOT / "saves"
HISTORY_FILE = PROJECT_ROOT / "chat_history.json"
SCRATCHPAD_FILE = PROJECT_ROOT / "scratchpad.txt"

ALLOW_PARALLEL_TOOLS = True
# AUTONOMOUS_MODE = after a plain text answer the agent is forced to run another
# step until it calls finish_conversation. That is great for long agent jobs but
# in a chat app it produces a useless extra LLM call (and often a second bubble)
# after every answer, so it is OFF by default. Set AUTONOMOUS_MODE=true in .env
# to get the old behaviour back.
AUTONOMOUS_MODE = env_flag("AUTONOMOUS_MODE", "false")
ENABLE_LOOP_DETECTOR = True
VAR_CURRENT_TEMP = 0.2

QWEN27B_COMPATIBILITY = False

system_directive_role = "user" if QWEN27B_COMPATIBILITY else "system"
if QWEN27B_COMPATIBILITY:
    AUTONOMOUS_MODE = False

client = AsyncOpenAI(
    base_url=LLM_BASE_URL,
    api_key=LLM_API_KEY
)


# ---------------------------------------------------------------------------
# Tool-call JSON helpers
# The model announces tool calls as JSON written inside its text:
#   {"name": "read_scratchpad", "arguments": {}}
# Clients must never see that JSON, so it is stripped from the stream and from
# the history that is sent to them.
# ---------------------------------------------------------------------------
def _find_json_end(text: str, start: int) -> int:
    """Index just after the '}' matching the '{' at `start` (string-aware), or -1."""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return i + 1
    return -1


def split_tool_calls(text: str):
    """Returns (text_without_tool_json, [{"name":..., "arguments": {...}}, ...])."""
    found = []
    kept = []
    last = 0
    idx = 0
    while idx < len(text):
        if text[idx] == "{":
            end = _find_json_end(text, idx)
            if end != -1:
                try:
                    obj = json.loads(text[idx:end])
                except ValueError:
                    obj = None
                if isinstance(obj, dict) and isinstance(obj.get("name"), str) and "arguments" in obj:
                    args = obj["arguments"]
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except ValueError:
                            args = {}
                    if not isinstance(args, dict):
                        args = {}
                    found.append({"name": obj["name"], "arguments": args})
                    kept.append(text[last:idx])
                    last = end
                idx = end
                continue
        idx += 1
    kept.append(text[last:])
    clean = "".join(kept)
    clean = re.sub(r"```(?:json)?\s*```", "", clean)      # empty code fences left behind
    clean = re.sub(r"\n{3,}", "\n\n", clean).strip()
    return clean, found


class ToolJsonStreamFilter:
    """
    Sits between the LLM token stream and the client. Passes normal text through
    immediately and swallows anything that starts like {"name": ... } until the
    JSON object is closed. Ordinary braces (code, etc.) are released as soon as
    it is clear they are not a tool call.
    """
    TARGET = '{"name"'

    def __init__(self):
        self.mode = "text"      # text | probe | json
        self.buf = ""
        self.depth = 0
        self.in_str = False
        self.esc = False

    def feed(self, chunk: str) -> str:
        out = []
        for ch in chunk:
            if self.mode == "text":
                if ch == "{":
                    self.mode = "probe"
                    self.buf = ch
                else:
                    out.append(ch)
            elif self.mode == "probe":
                self.buf += ch
                compact = re.sub(r"\s+", "", self.buf)
                if compact == self.TARGET:
                    self.mode = "json"
                    self.depth, self.in_str, self.esc, self.buf = 1, False, False, ""
                elif not self.TARGET.startswith(compact):
                    held, self.buf, self.mode = self.buf, "", "text"
                    if ch == "{":                      # the new '{' may start a tool call itself
                        out.append(held[:-1])
                        self.mode, self.buf = "probe", "{"
                    else:
                        out.append(held)
            else:  # json
                if self.in_str:
                    if self.esc:
                        self.esc = False
                    elif ch == "\\":
                        self.esc = True
                    elif ch == '"':
                        self.in_str = False
                else:
                    if ch == '"':
                        self.in_str = True
                    elif ch == "{":
                        self.depth += 1
                    elif ch == "}":
                        self.depth -= 1
                        if self.depth == 0:
                            self.mode = "text"
        return "".join(out)

    def flush(self) -> str:
        held = self.buf if self.mode == "probe" else ""
        self.mode, self.buf = "text", ""
        return held


def visible_history(messages: list) -> list:
    """What a chat client should display: user + assistant text, tool JSON removed."""
    shown = []
    for m in messages:
        role = m.get("role")
        if role == "user":
            shown.append({"role": "user", "content": m.get("content") or ""})
        elif role == "assistant":
            clean, _ = split_tool_calls(m.get("content") or "")
            if clean:
                shown.append({"role": "assistant", "content": clean})
    return shown


class AsyncAgentManager:
    def __init__(self, conversation_id: int, messages: list):
        self.conversation_id = conversation_id
        self.messages = messages
        self.msaved = len(messages)  # rows in the db
        self.consecutive_loops = 0
        self.var_current_temp = 0.2

    # binds the method/func to the class
    # needed because now the methods depend on the db that runs async
    @classmethod
    async def load(cls, conversation_id: int):
        rows = await db.pool.fetch("SELECT data FROM messages WHERE conversation_id=$1 ORDER BY seq", conversation_id)
        msgs = [json.loads(r["data"]) for r in rows]
        return cls(conversation_id, msgs)  # returns the instance of the class itself

    async def save_history(self):
        new = self.messages[self.msaved:]
        if not new:
            return
        rows = [(self.conversation_id, i, m["role"], json.dumps(m)) for i, m in enumerate(new, start=self.msaved)]
        # for every new message, after the already saved ones get i = seq/number m= data
        async with db.pool.acquire() as conn, conn.transaction():
            await conn.executemany(
                "INSERT INTO messages (conversation_id, seq, role, data) "
                "VALUES ($1, $2, $3, $4::jsonb)", rows)
        self.msaved = len(self.messages)

    def estimate_tokens(self, messages):
        """Approximates total payload tokens based on character count (1 token ≈ 4 characters)."""
        total_chars = 0
        for msg in messages:
            if "content" in msg and msg["content"]:
                total_chars += len(msg["content"])
            if "tool_calls" in msg and msg["tool_calls"]:
                total_chars += len(json.dumps(msg["tool_calls"]))
        return total_chars // 4

    def trim_context(self, messages, max_tokens=MAX_CONTEXT_TOKENS):
        if self.estimate_tokens(messages) <= max_tokens:
            return messages

        system_message = messages[0] if messages[0]["role"] == "system" else None
        tempp = messages[1:] if system_message else messages

        while self.estimate_tokens(messages) > max_tokens and len(tempp) > 1:
            # Instead of pop(0), remove items until we clear a full logical turn
            # Ensure we don't leave an orphaned 'tool' or 'assistant' tool_call message
            tempp.pop(0)

            # EXTRA GUARDRAIL: Checks for broken assistant text or tool execution layouts
            while tempp and tempp[0].get("role") in ["tool", "assistant"] and "tool_calls" not in tempp[0]:
                tempp.pop(0)

            # Checks for tool blocks whose matching assistant calls were just deleted
            while tempp and tempp[0].get("role") == "tool":
                tempp.pop(0)

            messages = [system_message] + tempp if system_message else tempp

        return messages

    def check_for_loops(self, text_content, tool_detected, current_func, current_args, messages):
        # Returns a label if the agent is stuck in a text loop or repeating the same tool call.
        # Only the CURRENT turn (everything after the last real user message) is looked at,
        # otherwise a legitimate repeated answer to a repeated question counts as a loop.
        turn_start = 0
        for i in range(len(messages) - 1, -1, -1):
            if messages[i].get("role") == "user" and messages[i].get("content", "").strip() \
                    and not messages[i].get("content", "").startswith("CRITICAL NOTICE"):
                turn_start = i + 1
                break
        turn = messages[turn_start:]

        cleaned_text = text_content.strip()
        if len(cleaned_text) > 20 and cleaned_text in [m.get("content", "") for m in turn if m.get("role") == "assistant"]:
            return "Text-Phrase"

        if tool_detected:
            for m in reversed(turn):
                if m.get("role") == "assistant" and m.get("tool_calls"):
                    last_call = m["tool_calls"][0]["function"]
                    if last_call["name"] == current_func and last_call["arguments"] == json.dumps(current_args):
                        return "Tool-Spam"
                    break
        return None

    async def _run_tool(self, t_name: str, t_args: dict):
        """Executes one tool. Scratchpad tools need the conversation id so they live here."""
        if t_name == "read_scratchpad":
            text = await db.pool.fetchval(
                "SELECT scratchpad FROM conversations WHERE id = $1", self.conversation_id)
            return text or "Scratchpad is empty."
        if t_name == "update_scratchpad":
            await db.pool.execute(
                "UPDATE conversations SET scratchpad = $1 WHERE id = $2",
                str(t_args.get("content", "")), self.conversation_id)
            return "Scratchpad updated successfully."
        loop = asyncio.get_running_loop()
        selected_func = tools_map[t_name]
        if not t_args:
            return await loop.run_in_executor(None, selected_func)
        return await loop.run_in_executor(None, lambda: selected_func(**t_args))

    # + on_edit/delete to implement
    async def run_turn(self, user_input: str, on_token, on_status, on_tool, on_message_end=None):
        """
        on_token(text)         streamed visible text (tool JSON already removed)
        on_status(text)        progress / info line
        on_tool(dict)          result of an executed tool
        on_message_end(text)   one LLM step finished; `text` is its final visible text
                               ('' if it only called tools) so a client can replace
                               what it streamed
        """
        max_iterations = 30
        iteration = 0
        self.messages.append({"role": "user", "content": user_input})
        await self.save_history()
        ran = randint(1, 5)

        streaming_now = False
        collected = ""

        try:
            while iteration < max_iterations:
                iteration += 1
                await on_status(f"Turn {iteration}: Thinking Process ")
                prompt_messages = self.trim_context(list(self.messages))

                if curr_slots.locked():
                    if ran == 1:
                        await on_status("load too big for my gpu please wait >.<")
                    else:
                        await on_status("too many concurrent users please wait...")

                collected = ""
                native_calls = {}
                token_filter = ToolJsonStreamFilter()

                async with curr_slots:
                    stream = await client.chat.completions.create(
                        model=LLM_MODEL,
                        messages=prompt_messages,
                        #tools=basetools,
                        parallel_tool_calls=ALLOW_PARALLEL_TOOLS,
                        temperature=self.var_current_temp,
                        stream=True
                    )

                    streaming_now = True
                    async for chunk in stream:
                        if not chunk.choices:          # some servers send an empty final chunk
                            continue
                        delta = chunk.choices[0].delta
                        if delta.content:
                            collected += delta.content
                            visible = token_filter.feed(delta.content)
                            if visible:
                                await on_token(visible)
                        # tool calls sent in the structured API format (instead of as text)
                        for tc in (getattr(delta, "tool_calls", None) or []):
                            slot = native_calls.setdefault(
                                tc.index if tc.index is not None else len(native_calls),
                                {"name": "", "args": ""})
                            if tc.function and tc.function.name:
                                slot["name"] = tc.function.name
                            if tc.function and tc.function.arguments:
                                slot["args"] += tc.function.arguments
                    tail = token_filter.flush()
                    if tail:
                        await on_token(tail)
                    streaming_now = False
                # (the GPU slot is released here, tools do not need it)

                self.var_current_temp = 0.2
                log.info("Current stream = %s", collected)
                text_content = collected.strip()

                clean_text, detected_tools = split_tool_calls(text_content)
                for _, slot in sorted(native_calls.items()):
                    if not slot["name"]:
                        continue
                    try:
                        args = json.loads(slot["args"]) if slot["args"] else {}
                    except ValueError:
                        args = {}
                    detected_tools.append({"name": slot["name"], "arguments": args if isinstance(args, dict) else {}})

                tool_call_detected = len(detected_tools) > 0
                if tool_call_detected and not ALLOW_PARALLEL_TOOLS:
                    detected_tools = [detected_tools[0]]

                if on_message_end:
                    await on_message_end(clean_text)

                if ENABLE_LOOP_DETECTOR:
                    if tool_call_detected:
                        function_name = detected_tools[0]["name"]
                        arguments = detected_tools[0]["arguments"]
                    else:
                        function_name = ""
                        arguments = ""

                    loop_type = self.check_for_loops(text_content, tool_call_detected, function_name, arguments, self.messages)

                    if loop_type:
                        self.consecutive_loops += 1
                        self.var_current_temp = 1.5
                        if self.consecutive_loops >= 3:
                            self.consecutive_loops = 0
                            await on_status("Loop exception: max consecutive threshold reached.")
                            break

                        await on_status(f"Security Warning: {loop_type} loop detected--> recalibrating context temperature...")

                        if tool_call_detected:
                            tool_call_id = f"call_local_{iteration}"
                            self.messages.append({
                                "role": "assistant",
                                "content": text_content,
                                "tool_calls": [{"id": tool_call_id, "type": "function", "function": {"name": function_name, "arguments": json.dumps(arguments)}}]
                            })
                            self.messages.append({"role": "tool", "tool_call_id": tool_call_id, "content": '{"error": "Loop detected by runtime security guard."}'})
                        else:
                            self.messages.append({"role": "assistant", "content": text_content})

                        self.messages.append({
                            "role": system_directive_role,
                            "content": "CRITICAL NOTICE: You are repeating your previous actions or statements. Break this pattern, change your approach, and try a completely new strategy now."
                        })
                        await self.save_history()
                        continue
                    else:
                        self.consecutive_loops = 0

                # EXECUTION LAYER
                if tool_call_detected:
                    primary_func = detected_tools[0]["name"]
                    if primary_func == "finish_conversation":
                        self.messages.append({"role": "assistant", "content": collected})
                        self.messages.append({"role": system_directive_role, "content": "you finish the task"})
                        await self.save_history()
                        await on_status("Conversation concluded by MineAgent.")
                        break
                    elif primary_func == "let_user_decide":
                        self.messages.append({"role": "assistant", "content": collected})
                        self.messages.append({"role": system_directive_role, "content": "you let the user decide"})
                        await self.save_history()
                        await on_status("waiting for user decision.")
                        break

                    api_tool_calls = []
                    for t_idx, tool in enumerate(detected_tools):
                        api_tool_calls.append({
                            "id": f"call_local_{iteration}_{t_idx}",
                            "type": "function",
                            "function": {
                                "name": tool["name"],
                                "arguments": json.dumps(tool["arguments"])
                            }
                        })

                    self.messages.append({
                        "role": "assistant",
                        "content": collected,
                        "tool_calls": api_tool_calls
                    })

                    for t_idx, tool in enumerate(detected_tools):
                        t_name = tool["name"]
                        t_args = tool["arguments"]
                        t_id = f"call_local_{iteration}_{t_idx}"

                        await on_status(f"Executing Tool Call: {t_name}")
                        if t_name in tools_map:
                            try:
                                result = await self._run_tool(t_name, t_args)
                            except Exception as execution_error:
                                result = {
                                    "error": f"Tool '{t_name}' crashed during execution.",
                                    "details": str(execution_error),
                                    "traceback": traceback.format_exc()
                                }
                                print(f"\n[Runtime Guard] Intercepted crash in tool '{t_name}':\n{traceback.format_exc()}", flush=True)

                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": t_id,
                                "content": json.dumps(result)
                            })
                            await on_tool({"tool": t_name, "result": result})
                        else:
                            err = {"error": f"The tool '{t_name}' is missing from tools_map."}
                            self.messages.append({
                                "role": "tool",
                                "tool_call_id": t_id,
                                "content": json.dumps(err)
                            })
                            await on_tool({"tool": t_name, "result": err})

                else:
                    self.messages.append({"role": "assistant", "content": collected})

                    if not AUTONOMOUS_MODE:
                        # plain chat: the answer is complete. (The original code left the
                        # loop here WITHOUT saving, so the answer was lost from the db.)
                        await self.save_history()
                        break

                    elif not QWEN27B_COMPATIBILITY:
                        self.messages.append({
                            "role": system_directive_role,
                            "content": (
                                "[System Routing Directive]: You have presented text but have not called a concluding tool. "
                                " If you are completely finished speaking to the user, you MUST output a JSON call for 'finish_conversation'. "
                                " If you need user input, you MUST call 'let_user_decide'. "
                                " If you have a remaining autonomous step (like saving data), execute that JSON block now."
                            )
                        })
                await self.save_history()
            else:
                await on_status("Reached the maximum number of steps for one turn.")

        except asyncio.CancelledError:
            # The user pressed Stop. Keep what the model had already written.
            if streaming_now:
                partial, _ = split_tool_calls(collected.strip())
                if partial:
                    self.messages.append({"role": "assistant", "content": partial})
            await self.save_history()
            await on_status("Stopped.")
            raise
