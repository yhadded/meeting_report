"""Reading a calendar invitation (.ics)."""
import re




def unfold(text):
    return re.sub(r"\r?\n[ \t]", "", text.replace("\r\n", "\n"))



def split_outside_quotes(text, mark):
    parts, current, quoted = [], "", False
    for char in text:
        if char == '"':
            quoted = not quoted
        if char == mark and not quoted:
            parts.append(current)
            current = ""
        else:
            current += char
    return parts + [current]



def read_property(line):
    head, value = "", ""
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        if char == ":" and not quoted:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return None
    name, *params = split_outside_quotes(head, ";")
    pairs = {}
    for param in params:
        key, _, val = param.partition("=")
        pairs[key.upper()] = val.strip('"')
    return name.upper(), pairs, value



def name_from_email(value):
    local = re.sub(r"^mailto:", "", value.strip(), flags=re.IGNORECASE).split("@")[0]
    return " ".join(word.capitalize() for word in re.split(r"[._\-+]+", local) if word)



def unescape(text):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), text).strip()



def parse_date(value):
    match = re.match(r"(\d{4})(\d{2})(\d{2})", value.strip())
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match else ""



def parse_clock(value):
    """'20261030T100000' -> '10:00 AM'. A time in UTC ('...Z') is not shown: the local time zone is not known."""
    match = re.match(r"\d{8}T(\d{2})(\d{2})\d{0,2}(Z?)\s*$", value.strip(), flags=re.IGNORECASE)
    if not match or match.group(3):
        return ""
    hour, minute = int(match.group(1)), int(match.group(2))
    return f"{(hour - 1) % 12 + 1}:{minute:02d} {'AM' if hour < 12 else 'PM'}"



def parse_ics(text):
    lines = unfold(text).split("\n")
    event, inside = [], False
    for line in lines:
        if line.strip().upper() == "BEGIN:VEVENT":
            inside = True
        elif line.strip().upper() == "END:VEVENT":
            break
        elif inside:
            event.append(line)
    if not event:
        raise ValueError("This file has no calendar event (VEVENT). Export the meeting invitation as an .ics file.")
    title, date, people, extra = "", "", {}, {"location": "", "start": "", "end": "", "organizer": ""}
    for line in event:
        prop = read_property(line)
        if prop is None:
            continue
        name, params, value = prop
        if name == "SUMMARY":
            title = unescape(value)
        elif name == "DTSTART":
            date = parse_date(value)
            extra["start"] = parse_clock(value)
        elif name == "DTEND":
            extra["end"] = parse_clock(value)
        elif name == "LOCATION":
            extra["location"] = unescape(value)
        elif name in ("ATTENDEE", "ORGANIZER"):
            who = unescape(params.get("CN", "")) or name_from_email(value)
            if who and name == "ORGANIZER":
                extra["organizer"] = who
            if who:
                rsvp = "ACCEPTED" if name == "ORGANIZER" else params.get("PARTSTAT", "NEEDS-ACTION").upper()
                email = re.sub(r"^mailto:", "", value.strip(), flags=re.IGNORECASE)
                people.setdefault(who.lower(), {"name": who, "rsvp": rsvp, "email": email if "@" in email else ""})
    if not people:
        raise ValueError("This calendar event has no attendees.")
    return {"title": title, "date": date, "attendees": list(people.values()), **extra}
