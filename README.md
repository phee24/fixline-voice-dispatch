# FixLine Voice Dispatch

A Track 1 entry for the Twilio Voice AI Hackathon: a hands-free
home repair dispatch hotline. A caller dials in, describes the
problem, and the agent checks technician availability, books a
visit, and confirms with a booking reference, all on a live phone
call.

Built with Twilio Conversation Relay (speech recognition,
text-to-speech, turn-taking) and Google Gemini (free tier) for the
conversation. No paid services are needed to run the demo.

## How it works

1. A caller dials the Twilio number. Twilio answers and opens a
   WebSocket to `/ws`.
2. Twilio streams transcribed caller speech as `prompt` messages.
3. The server sends each turn to Gemini. When the model needs a
   fact, it replies with a JSON tool call; the server runs the local
   tool and feeds the result back for the spoken reply.
4. The server answers with `text` messages that Twilio speaks back.
5. Tools: `check_availability`, `book_visit`, `cancel_visit`,
   `get_visit`. Bookings persist in `bookings.json` (local, fictional).

## Run locally

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

For the `/twiml` endpoint set `PUBLIC_WS_URL` to the public `wss`
URL of `/ws` (for example through a tunnel). The Gemini model is
called through the registered connector helper `gemini-call.py`,
so no API key is stored in this repo or in `.env`.

## Test without a Twilio account

```bash
python main.py
python test_client.py
```

The test client pretends to be Conversation Relay: it sends a
`setup` message, drives a booking conversation, and asserts that a
confirmed booking is created and its reference is spoken.

## Twilio setup (needs a Twilio account)

1. Create a Twilio trial account and request the $25 hackathon
   promo code (see the hackathon Resources tab).
2. Upgrade the account with the promo code. Conversation Relay is
   not available on trial accounts.
3. Buy a phone number with voice capabilities.
4. Point the number's voice webhook at `https://<your-host>/twiml`.
5. Call the number and talk to FixLine.

## Demo script (for the video)

1. Call the FixLine number. The greeting plays.
2. Caller: "Hi, my kitchen sink is leaking badly, I need a
   plumber."
3. Agent asks for the address, date, and time window.
4. Caller: "12 Maple Street, tomorrow morning. My name is Alex."
5. Agent checks availability, reads back the details, asks to
   confirm.
6. Caller: "Yes, please book it."
7. Agent confirms: technician name, window, and booking reference
   spelled out letter by letter.

## Costs

- Gemini: free tier through the registered connector.
- Twilio: trial 75 voice minutes, then the $25 promo code.
- Hosting: local machine plus a tunnel for the demo.

## License

MIT. See LICENSE.
