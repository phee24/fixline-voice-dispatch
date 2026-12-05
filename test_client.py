"""End to end test for FixLine without a Twilio account.

Connects to the local WebSocket as Conversation Relay would: sends a
setup message, then drives a scripted booking conversation and
asserts that a real booking is created in bookings.json and that the
agent reads back its reference.

Run with the server up:
    python main.py
    python test_client.py

Facts the test caller gives when asked:
  name: Alex Morgan, address: 12 Maple Street,
  phone: +1 555 010 0199, problem: leaking kitchen sink,
  date: tomorrow, window: morning.
"""

import asyncio
import json
import os
import re
import sys

import websockets

WS_URL = os.environ.get("TEST_WS_URL", "ws://127.0.0.1:8080/ws")
REPO_DIR = os.path.dirname(os.path.abspath(__file__))
BOOKINGS_FILE = os.path.join(REPO_DIR, "bookings.json")


def load_bookings():
    if not os.path.exists(BOOKINGS_FILE):
        return []
    with open(BOOKINGS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def pick_reply(agent_text):
    low = agent_text.lower()
    if "reference" in low:
        return "I do not have a reference yet, I want to make a new booking."
    if "phone" in low or "number" in low:
        return "My phone number is plus one five five five zero one zero zero one nine nine."
    if "address" in low:
        return "The address is 12 Maple Street."
    if "name" in low:
        return "My name is Alex Morgan."
    if (
        "confirm" in low
        or "correct" in low
        or "shall i book" in low
        or "book that" in low
        or "book it" in low
        or "go ahead and book" in low
        or "would you like me to" in low
    ):
        return "Yes, please book it."
    if (
        "when" in low
        or "date" in low
        or "day" in low
        or "time" in low
        or "morning" in low
        or "afternoon" in low
        or "evening" in low
    ):
        return "Tomorrow morning works for me."
    if "what" in low and ("problem" in low or "wrong" in low or "happening" in low):
        return "The kitchen sink is leaking badly, I need a plumber."
    return "Yes, please go ahead."


NUMWORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}


def spoken_digits(text):
    """Normalize spoken digits (words or numerals) into a digit string."""
    words = re.findall(r"[a-z]+|\d+", text.lower())
    out = []
    for w in words:
        if w in NUMWORDS:
            out.append(NUMWORDS[w])
        elif w.isdigit():
            out.append(w)
    return "".join(out)


async def run_conversation():
    before = load_bookings()
    async with websockets.connect(WS_URL, max_size=2 * 1024 * 1024) as ws:
        await ws.send(json.dumps({
            "type": "setup",
            "sessionId": "VXtest00000000000000000000000001",
            "callSid": "CAtest00000000000000000000000001",
            "from": "+15550100199",
            "to": "+15550100100",
            "direction": "inbound",
        }))
        print("setup sent")
        spoken = []
        user_text = "Hi, my kitchen sink is leaking badly. I need a plumber."
        for turn in range(10):
            await ws.send(json.dumps({
                "type": "prompt",
                "voicePrompt": user_text,
                "lang": "en-US",
                "last": True,
            }))
            raw = await asyncio.wait_for(ws.recv(), timeout=120)
            msg = json.loads(raw)
            assert msg.get("type") == "text", "expected text message, got %s" % msg
            reply = msg.get("token", "")
            spoken.append(reply)
            print("AGENT: %s" % reply)
            after = load_bookings()
            new = [b for b in after if b not in before]
            if new and new[0].get("status") == "confirmed":
                ref = new[0]["reference"]
                print("BOOKING CREATED: %s" % json.dumps(new[0]))
                digits = re.sub(r"\D", "", ref)
                joined = " ".join(spoken)
                if digits not in spoken_digits(joined):
                    await ws.send(json.dumps({
                        "type": "prompt",
                        "voicePrompt": "What is my booking reference?",
                        "lang": "en-US",
                        "last": True,
                    }))
                    raw2 = await asyncio.wait_for(ws.recv(), timeout=120)
                    reply2 = json.loads(raw2).get("token", "")
                    print("AGENT: %s" % reply2)
                    joined += " " + reply2
                    assert digits in spoken_digits(joined), (
                        "agent never spoke the booking reference %s" % ref
                    )
                print("PASS: booking %s created and reference spoken" % ref)
                return ref
            user_text = pick_reply(reply)
            print("CALLER: %s" % user_text)
    raise AssertionError("no confirmed booking was created after the conversation")


def main():
    try:
        ref = asyncio.run(run_conversation())
    except AssertionError as exc:
        print("FAIL: %s" % exc)
        sys.exit(1)
    print("OK, reference %s" % ref)


if __name__ == "__main__":
    main()
