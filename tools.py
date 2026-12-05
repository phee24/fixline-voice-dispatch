"""FixLine dispatch tools: availability, booking, cancellation, lookup.

All data is local and fictional. Bookings persist in bookings.json
next to this module. No network calls, no payments, no real
technicians. Dates are parsed from spoken English.
"""

import json
import os
import random
import re
from datetime import date, timedelta

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bookings.json")

SERVICES = {
    "plumbing": ["leak", "pipe", "tap", "toilet", "drain", "sink", "shower", "faucet"],
    "electrical": ["power", "outlet", "socket", "light", "wiring", "breaker", "fuse", "switch"],
    "appliance": ["fridge", "washer", "dryer", "oven", "dishwasher", "washing machine"],
    "heating": ["heater", "boiler", "radiator", "aircon", "air conditioner", "furnace"],
    "general": [],
}

TECHNICIANS = [
    {"name": "Rudi Santoso", "skills": ["plumbing", "general"], "base": "Central"},
    {"name": "Dewi Lestari", "skills": ["electrical", "general"], "base": "North"},
    {"name": "Budi Hartono", "skills": ["plumbing", "heating"], "base": "South"},
    {"name": "Sari Wulandari", "skills": ["appliance", "electrical"], "base": "East"},
    {"name": "Agus Prasetyo", "skills": ["heating", "general"], "base": "West"},
    {"name": "Maya Chen", "skills": ["appliance", "plumbing"], "base": "Central"},
]

WINDOWS = {
    "morning": ("08:00", "12:00"),
    "afternoon": ("12:00", "17:00"),
    "evening": ("17:00", "20:00"),
}

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _load():
    if not os.path.exists(DATA_FILE):
        return []
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, list) else []


def _save(bookings):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(bookings, f, indent=2)
    os.replace(tmp, DATA_FILE)


def parse_date(text, today=None):
    """Parse a spoken date into ISO YYYY-MM-DD. Returns None if unknown."""
    today = today or date.today()
    t = (text or "").strip().lower()
    if t == "today":
        return today.isoformat()
    if t == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    if t == "day after tomorrow":
        return (today + timedelta(days=2)).isoformat()
    for i, name in enumerate(WEEKDAYS):
        if t == name or t.startswith(name + " "):
            delta = (i - today.weekday()) % 7
            if delta == 0:
                delta = 7
            return (today + timedelta(days=delta)).isoformat()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return None
    m = re.match(r"^([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?$", t)
    if m and m.group(1) in MONTHS:
        try:
            d = date(today.year, MONTHS[m.group(1)], int(m.group(2)))
        except ValueError:
            return None
        if d < today:
            d = date(today.year + 1, MONTHS[m.group(1)], int(m.group(2)))
        return d.isoformat()
    m = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)$", t)
    if m and m.group(2) in MONTHS:
        try:
            d = date(today.year, MONTHS[m.group(2)], int(m.group(1)))
        except ValueError:
            return None
        if d < today:
            d = date(today.year + 1, MONTHS[m.group(2)], int(m.group(1)))
        return d.isoformat()
    return None


def match_service(text):
    """Guess the service from the caller's words. Defaults to general."""
    t = (text or "").lower()
    for service, keywords in SERVICES.items():
        if service in t:
            return service
        for kw in keywords:
            if kw in t:
                return service
    return "general"


def _slot_taken(bookings, tech_name, day, window):
    for b in bookings:
        if b.get("status") == "cancelled":
            continue
        if b["technician"] == tech_name and b["date"] == day and b["window"] == window:
            return True
    return False


def check_availability(service, day, window):
    """Check whether a technician is free for a service on a date in a window."""
    service = (service or "general").lower()
    if service not in SERVICES:
        service = "general"
    window = (window or "morning").lower()
    if window not in WINDOWS:
        window = "morning"
    bookings = _load()
    candidates = [t for t in TECHNICIANS if service in t["skills"]]
    if not candidates:
        candidates = [t for t in TECHNICIANS if "general" in t["skills"]]
    rng = random.Random("%s|%s|%s" % (day, service, window))
    rng.shuffle(candidates)
    for tech in candidates:
        if not _slot_taken(bookings, tech["name"], day, window):
            start, end = WINDOWS[window]
            return {
                "available": True,
                "technician": tech["name"],
                "service": service,
                "date": day,
                "window": window,
                "start": start,
                "end": end,
            }
    return {
        "available": False,
        "technician": None,
        "service": service,
        "date": day,
        "window": window,
        "message": "No technician is free on %s in the %s. Try another window or day." % (day, window),
    }


def _new_reference(bookings):
    existing = {b["reference"] for b in bookings}
    while True:
        ref = "FL-%04d" % random.randint(1000, 9999)
        if ref not in existing:
            return ref


def book_visit(name, service, day, window, address, problem):
    """Create a visit booking. Returns the booking dict or an error dict."""
    if not name or not str(name).strip():
        return {"error": "I need the caller's name to make a booking."}
    if not address or not str(address).strip():
        return {"error": "I need the visit address to make a booking."}
    if not problem or not str(problem).strip():
        return {"error": "I need a short description of the problem."}
    iso = parse_date(day)
    if not iso:
        return {"error": "I could not understand the date %s." % day}
    if iso < date.today().isoformat():
        return {"error": "That date is in the past. Please pick today or a future day."}
    service = match_service(service) if service else "general"
    window = (window or "morning").lower()
    if window not in WINDOWS:
        window = "morning"
    slot = check_availability(service, iso, window)
    if not slot.get("available"):
        return {"error": slot.get("message", "No technician is free at that time.")}
    bookings = _load()
    ref = _new_reference(bookings)
    booking = {
        "reference": ref,
        "name": str(name).strip(),
        "service": service,
        "date": iso,
        "window": window,
        "start": slot["start"],
        "end": slot["end"],
        "technician": slot["technician"],
        "address": str(address).strip(),
        "problem": str(problem).strip(),
        "status": "confirmed",
    }
    bookings.append(booking)
    _save(bookings)
    return booking


def cancel_visit(reference):
    """Cancel a booking by reference. Returns a result dict."""
    ref = (reference or "").strip().upper()
    bookings = _load()
    for b in bookings:
        if b["reference"] == ref:
            if b.get("status") == "cancelled":
                return {"cancelled": False, "message": "Booking %s is already cancelled." % ref}
            b["status"] = "cancelled"
            _save(bookings)
            return {"cancelled": True, "reference": ref, "technician": b["technician"], "date": b["date"]}
    return {"cancelled": False, "message": "I could not find a booking with reference %s." % ref}


def get_visit(reference):
    """Look up a booking by reference. Returns the booking or an error dict."""
    ref = (reference or "").strip().upper()
    for b in _load():
        if b["reference"] == ref:
            return b
    return {"error": "I could not find a booking with reference %s." % ref}


TOOL_SCHEMAS = {
    "check_availability": {
        "description": "Check whether a technician is free for a service on a date in a time window.",
        "arguments": {
            "service": "one of plumbing, electrical, appliance, heating, general",
            "date": "spoken date, for example tomorrow, Friday, December 12, or 2026-12-12",
            "window": "one of morning (08:00-12:00), afternoon (12:00-17:00), evening (17:00-20:00)",
        },
    },
    "book_visit": {
        "description": "Book a technician visit. Only call after the caller confirmed name, address, date, window, and problem.",
        "arguments": {
            "name": "caller full name",
            "service": "one of plumbing, electrical, appliance, heating, general",
            "date": "spoken date, for example tomorrow, Friday, December 12, or 2026-12-12",
            "window": "one of morning, afternoon, evening",
            "address": "visit address",
            "problem": "short description of the problem",
        },
    },
    "cancel_visit": {
        "description": "Cancel a booking by its reference code.",
        "arguments": {"reference": "booking reference, for example FL-4821"},
    },
    "get_visit": {
        "description": "Look up a booking by its reference code.",
        "arguments": {"reference": "booking reference, for example FL-4821"},
    },
}

TOOL_FUNCTIONS = {
    "check_availability": check_availability,
    "book_visit": book_visit,
    "cancel_visit": cancel_visit,
    "get_visit": get_visit,
}
