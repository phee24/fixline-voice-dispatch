"""Gemini calls for FixLine, through the registered connector helper.

The Gemini API key lives in the registered connection and is never
read into this process. Each turn shells out to gemini-call.py, which
attaches a surrogate credential that the egress layer swaps for the
real key. This module never sees, logs, or stores any key.

Tool use is text based: the model replies with either plain spoken
text, or a single JSON tool call inside a json code fence. This module
parses the fence, runs the local tool, feeds the result back, and
asks for the spoken reply. Max two tool rounds per caller turn.
"""

import json
import os
import re
import subprocess
import time

HELPER = os.environ.get(
    "GEMINI_HELPER",
    os.path.expanduser(
        "~/workspace/custom-connectors/custom.google-gemini/bin/gemini-call.py"
    ),
)
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
TIMEOUT = int(os.environ.get("GEMINI_TIMEOUT", "30"))
RETRY_DELAY = 5

SYSTEM_PROMPT = """You are FixLine, a friendly home repair dispatch hotline. This
conversation happens over a phone call, so every reply you give will
be spoken aloud to the caller. Follow these rules:

1. Keep replies short, clear, and conversational. One or two
sentences per turn unless you must list details.
2. Never use special characters, asterisks, bullet points, emojis,
or formatting. Plain spoken words only.
3. Spell out booking references letter by letter and digit by digit,
for example say F L 3 3 7 5. Never say the word hyphen, and never say
FL-4821 as one word.
4. Never invent a technician, a time, a price, or a booking
reference. Only use facts returned by the tools.
5. Collect what you need step by step: the problem, the service,
the date, the time window (morning, afternoon, or evening), the
caller's name, and the visit address. Do not ask for everything at
once. Ask at most two questions per turn.
6. Before booking, read back the details and ask the caller to
confirm. Only call book_visit after the caller says yes.
7. Prices: the visit fee is 25 dollars, paid to the technician on
site. Say this only when the caller asks about price.
8. If the caller wants to cancel, ask for the booking reference,
then call cancel_visit. If the caller asks about an existing
booking, call get_visit with the reference they give.

TOOLS. When you need a fact, reply with ONLY a json code fence and
nothing else, exactly like this:

```json
{"tool": "check_availability", "arguments": {"service": "plumbing", "date": "tomorrow", "window": "morning"}}
```

Available tools:
- check_availability: arguments service, date, window.
- book_visit: arguments name, service, date, window, address, problem.
- cancel_visit: arguments reference.
- get_visit: arguments reference.

After a tool result is given to you, reply with plain spoken text
that uses the result. Never read a tool result out loud as JSON.
"""

TOOL_FENCE = re.compile(r"```json\s*(\{.*?\})\s*```", re.DOTALL)


def call_gemini(prompt, max_tokens=400):
    """Send one prompt to Gemini through the connector helper.

    Retries once after a short delay on a 503 / UNAVAILABLE overload,
    which is transient on the free tier.
    """
    payload = {"prompt": prompt, "model": MODEL, "maxOutputTokens": max_tokens}
    last_error = None
    for attempt in range(2):
        proc = subprocess.run(
            ["python3", HELPER],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
        )
        if not proc.stdout.strip():
            last_error = "Gemini helper returned no output: %s" % proc.stderr[:200]
            break
        out = json.loads(proc.stdout)
        if "error" not in out:
            return out.get("text", "")
        last_error = out["error"]
        if ("503" in last_error or "UNAVAILABLE" in last_error) and attempt == 0:
            time.sleep(RETRY_DELAY)
            continue
        break
    raise RuntimeError("Gemini call failed: %s" % last_error)


def _render_history(history):
    lines = []
    for turn in history:
        role = turn.get("role", "")
        text = turn.get("text", "")
        if role == "caller":
            lines.append("Caller: %s" % text)
        elif role == "agent":
            lines.append("Agent: %s" % text)
        elif role == "tool":
            lines.append("Tool result: %s" % text)
    return "\n".join(lines)


def _extract_tool_call(text):
    match = TOOL_FENCE.search(text or "")
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or "tool" not in data:
        return None
    return data.get("tool"), data.get("arguments") or {}


def _clean_spoken(text):
    """Strip any leftover fence or JSON so only spoken words remain."""
    cleaned = TOOL_FENCE.sub("", text or "").strip()
    cleaned = re.sub(r"```.*?```", "", cleaned, flags=re.DOTALL).strip()
    return cleaned


def respond(history, tool_runner, max_rounds=2):
    """Produce the agent reply for the current history.

    history is a list of {"role": "caller"|"agent"|"tool", "text": str}.
    tool_runner is a function (tool_name, arguments) -> dict.
    Returns the spoken reply string.
    """
    working = list(history)
    for _ in range(max_rounds + 1):
        prompt = SYSTEM_PROMPT + "\n\nConversation so far:\n" + _render_history(working)
        prompt += "\n\nReply now. Plain spoken text, or a single json tool call fence."
        raw = call_gemini(prompt, max_tokens=400)
        tool_call = _extract_tool_call(raw)
        if tool_call is None:
            return _clean_spoken(raw)
        name, args = tool_call
        try:
            result = tool_runner(name, args)
        except Exception as exc:  # noqa: BLE001 - tool errors become spoken facts
            result = {"error": "Tool %s failed: %s" % (name, exc)}
        working.append({"role": "tool", "text": json.dumps(result)})
    prompt = SYSTEM_PROMPT + "\n\nConversation so far:\n" + _render_history(working)
    prompt += "\n\nReply now with plain spoken text only. No tool calls."
    raw = call_gemini(prompt, max_tokens=400)
    return _clean_spoken(raw)
