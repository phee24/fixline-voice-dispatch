"""FixLine voice dispatch hotline on Twilio Conversation Relay.

A caller dials the Twilio number, Twilio answers and opens a
WebSocket to /ws. Twilio streams transcribed caller speech as
`prompt` messages; this server answers with `text` messages that
Twilio speaks back. The brain is Gemini (free tier) via the
registered connector helper; the hands are local dispatch tools.

Run:
    python main.py

Environment:
    PORT            local port, default 8080
    PUBLIC_WS_URL   public wss URL of /ws, for example
                    wss://fixline.example.com/ws (required for /twiml)
    GEMINI_HELPER   path to gemini-call.py (has a default)
    GEMINI_MODEL    default gemini-3.5-flash-lite
    GEMINI_TIMEOUT  seconds per Gemini call, default 30
    BOOKING_LOG_DIR where call transcripts are saved, default ./transcripts
"""

import json
import os
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import Response

from llm import respond
from tools import TOOL_FUNCTIONS

load_dotenv()

PORT = int(os.getenv("PORT", "8080"))
PUBLIC_WS_URL = os.getenv("PUBLIC_WS_URL", "")
LOG_DIR = os.getenv("BOOKING_LOG_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "transcripts"))

WELCOME_GREETING = (
    "Hello, this is FixLine home repair dispatch. "
    "Tell me what needs fixing and I will book a technician for you."
)

app = FastAPI(title="FixLine Voice Dispatch")

sessions = {}


def _log(line):
    print(line, flush=True)


def _save_transcript(call_sid, session):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        path = os.path.join(LOG_DIR, "%s.json" % call_sid)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "callSid": call_sid,
                    "from": session.get("from"),
                    "to": session.get("to"),
                    "started": session.get("started"),
                    "ended": datetime.now(timezone.utc).isoformat(),
                    "history": session.get("history", []),
                },
                f,
                indent=2,
            )
    except Exception as exc:  # noqa: BLE001 - logging must never break calls
        _log("Transcript save failed for %s: %s" % (call_sid, exc))


def _run_tool(name, arguments):
    func = TOOL_FUNCTIONS.get(name)
    if func is None:
        return {"error": "Unknown tool %s." % name}
    if not isinstance(arguments, dict):
        return {"error": "Tool arguments must be an object."}
    return func(**{k: v for k, v in arguments.items()})


@app.get("/")
async def index():
    return {"service": "FixLine Voice Dispatch", "status": "ok"}


@app.get("/health")
async def health():
    return {"status": "ok", "sessions": len(sessions)}


@app.post("/twiml")
async def twiml_endpoint():
    """Return TwiML that connects the call to Conversation Relay."""
    if not PUBLIC_WS_URL:
        return Response(
            content="PUBLIC_WS_URL is not set on the server.",
            media_type="text/plain",
            status_code=500,
        )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        "<Connect>\n"
        '<ConversationRelay url="%s" welcomeGreeting="%s" '
        'ttsProvider="Google" voice="en-US-Chirp3-HD-Aoede" '
        'transcriptionProvider="Deepgram" language="en-US" '
        'turnDetection="true" '
        'hints="plumbing,electrical,appliance,heater,leak,booking,cancel" />\n'
        "</Connect>\n"
        "</Response>"
        % (PUBLIC_WS_URL, WELCOME_GREETING)
    )
    return Response(content=xml, media_type="text/xml")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Conversation Relay WebSocket: setup, prompt, interrupt, dtmf, error."""
    await websocket.accept()
    call_sid = None
    try:
        while True:
            data = await websocket.receive_text()
            try:
                message = json.loads(data)
            except json.JSONDecodeError:
                _log("Ignoring non-JSON WebSocket message")
                continue
            mtype = message.get("type")

            if mtype == "setup":
                call_sid = message.get("callSid") or message.get("sessionId") or "unknown"
                sessions[call_sid] = {
                    "from": message.get("from"),
                    "to": message.get("to"),
                    "started": datetime.now(timezone.utc).isoformat(),
                    "history": [],
                }
                _log("Setup for call: %s from %s" % (call_sid, message.get("from")))

            elif mtype == "prompt":
                if not call_sid or call_sid not in sessions:
                    _log("Prompt for unknown call, ignoring")
                    continue
                if not message.get("last"):
                    continue
                user_text = (message.get("voicePrompt") or "").strip()
                if not user_text:
                    continue
                session = sessions[call_sid]
                session["history"].append({"role": "caller", "text": user_text})
                _log("Caller %s: %s" % (call_sid, user_text))
                try:
                    reply = respond(session["history"], _run_tool)
                except Exception as exc:  # noqa: BLE001 - never drop a live call
                    _log("LLM error for %s: %s" % (call_sid, exc))
                    reply = (
                        "Sorry, I had trouble with that. "
                        "Could you repeat what you need, please?"
                    )
                if not reply:
                    reply = "Sorry, I did not catch that. Could you say it again?"
                session["history"].append({"role": "agent", "text": reply})
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "text",
                            "token": reply,
                            "last": True,
                            "interruptible": True,
                        }
                    )
                )
                _log("Agent %s: %s" % (call_sid, reply))

            elif mtype == "interrupt":
                _log("Interrupt on call %s" % call_sid)

            elif mtype == "dtmf":
                _log("DTMF %s on call %s" % (message.get("digit"), call_sid))

            elif mtype == "error":
                _log("Conversation Relay error on %s: %s" % (call_sid, message.get("description")))

            else:
                _log("Unknown message type: %s" % mtype)

    except WebSocketDisconnect:
        _log("WebSocket closed for call %s" % call_sid)
        if call_sid and call_sid in sessions:
            _save_transcript(call_sid, sessions.pop(call_sid))


if __name__ == "__main__":
    import uvicorn

    _log("FixLine starting on port %d" % PORT)
    _log("WebSocket URL for Twilio: %s" % (PUBLIC_WS_URL or "(set PUBLIC_WS_URL)"))
    uvicorn.run(app, host="0.0.0.0", port=PORT)
