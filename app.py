from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import json
import mimetypes
import os
import secrets
import smtplib
import sqlite3
import time
from io import StringIO
from calendar import monthrange
from datetime import datetime, timedelta
from email.message import EmailMessage
from html import escape
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
RAILWAY_PUBLIC_DOMAIN = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
DEFAULT_PUBLIC_BASE_URL = "https://agenda1-production-3f32.up.railway.app"
IS_RAILWAY = bool(os.getenv("RAILWAY_DEPLOYMENT_ID") or os.getenv("RAILWAY_ENVIRONMENT_ID"))
DATA_DIR = Path(
    os.getenv("DATA_DIR")
    or os.getenv("RAILWAY_VOLUME_MOUNT_PATH")
    or ROOT / "data"
).expanduser()
DB_PATH = Path(os.getenv("DATABASE_PATH") or DATA_DIR / "agenda.sqlite3").expanduser()
HOST = os.getenv("HOST", "0.0.0.0" if IS_RAILWAY else "127.0.0.1")
PORT = int(os.getenv("PORT", "5001"))
APP_USER = os.getenv("APP_USER", "Michel")
APP_PASSWORD = os.getenv("APP_PASSWORD", "admin")
SESSION_SECRET = os.getenv("SESSION_SECRET", "agenda-dubbeleboeking-local-secret")
SESSION_SECONDS = int(os.getenv("SESSION_SECONDS", str(12 * 60 * 60)))


def now_iso() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def cookie_flags() -> str:
    secure_cookie = os.getenv("COOKIE_SECURE", "1" if RAILWAY_PUBLIC_DOMAIN else "0") == "1"
    secure = "; Secure" if secure_cookie else ""
    return f"Path=/; HttpOnly; SameSite=Lax{secure}"


def sign_session_payload(payload: str) -> str:
    return hmac.new(
        SESSION_SECRET.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_session_token(username: str) -> str:
    expires_at = int(time.time()) + SESSION_SECONDS
    payload = f"{username}|{expires_at}"
    signature = sign_session_payload(payload)
    token = f"{payload}|{signature}".encode("utf-8")
    return base64.urlsafe_b64encode(token).decode("ascii")


def valid_session_token(token: str) -> bool:
    try:
        decoded = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        username, expires_at, signature = decoded.split("|", 2)
    except (ValueError, UnicodeDecodeError):
        return False

    payload = f"{username}|{expires_at}"
    if not hmac.compare_digest(signature, sign_session_payload(payload)):
        return False
    if username != APP_USER:
        return False
    try:
        return int(expires_at) >= int(time.time())
    except ValueError:
        return False


def parse_cookies(cookie_header: str | None) -> dict[str, str]:
    cookies: dict[str, str] = {}
    if not cookie_header:
        return cookies

    for part in cookie_header.split(";"):
        if "=" not in part:
            continue
        key, value = part.strip().split("=", 1)
        cookies[key] = value
    return cookies


def login_page(error: str = "") -> str:
    error_html = f'<p class="error">{escape(error)}</p>' if error else ""
    username = escape(APP_USER)
    return f"""<!doctype html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Login agenda</title>
  <style>
    * {{
      box-sizing: border-box;
    }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: #f7f8fa;
      color: #17212b;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    main {{
      width: min(420px, calc(100vw - 32px));
      border: 1px solid #d8dde5;
      border-radius: 8px;
      background: #ffffff;
      padding: 24px;
      box-shadow: 0 18px 45px rgba(15, 23, 42, 0.08);
    }}
    h1 {{
      margin: 0 0 4px;
      font-size: 26px;
      letter-spacing: 0;
    }}
    p {{
      margin: 0 0 18px;
      color: #627084;
    }}
    form {{
      display: grid;
      gap: 12px;
    }}
    label {{
      display: grid;
      gap: 6px;
      color: #627084;
      font-size: 13px;
      font-weight: 750;
    }}
    input {{
      width: 100%;
      min-height: 42px;
      border: 1px solid #b9c1cc;
      border-radius: 8px;
      padding: 9px 10px;
      font: inherit;
    }}
    input:focus {{
      border-color: #0f766e;
      outline: 3px solid rgba(15, 118, 110, 0.16);
    }}
    button {{
      min-height: 42px;
      border: 0;
      border-radius: 8px;
      background: #0f766e;
      color: #ffffff;
      cursor: pointer;
      font: inherit;
      font-weight: 800;
    }}
    .error {{
      margin: 0;
      border: 1px solid #fecaca;
      border-radius: 8px;
      background: #fee2e2;
      color: #b91c1c;
      padding: 10px 12px;
      font-weight: 750;
    }}
  </style>
</head>
<body>
  <main>
    <h1>Agenda login</h1>
    <p>Log in om de dubbele boekingen te beheren.</p>
    <form method="post" action="/login">
      {error_html}
      <label>
        Naam
        <input name="username" autocomplete="username" value="{username}" required>
      </label>
      <label>
        Paswoord
        <input name="password" type="password" autocomplete="current-password" required>
      </label>
      <button type="submit">Inloggen</button>
    </form>
  </main>
</body>
</html>"""


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS contacts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS bookings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                start_time TEXT DEFAULT '',
                end_time TEXT DEFAULT '',
                project TEXT NOT NULL,
                location TEXT NOT NULL,
                description TEXT DEFAULT '',
                contact_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                token TEXT NOT NULL UNIQUE,
                sent_at TEXT DEFAULT '',
                responded_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (contact_id) REFERENCES contacts(id)
            );

            CREATE TABLE IF NOT EXISTS booking_candidates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                booking_id INTEGER NOT NULL,
                contact_id INTEGER NOT NULL,
                priority INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'waiting',
                token TEXT NOT NULL UNIQUE,
                sent_at TEXT DEFAULT '',
                responded_at TEXT DEFAULT '',
                UNIQUE (booking_id, contact_id),
                UNIQUE (booking_id, priority),
                FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
                FOREIGN KEY (contact_id) REFERENCES contacts(id)
            );

            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS external_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL DEFAULT 'google',
                event_key TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL,
                start_date TEXT NOT NULL,
                start_time TEXT DEFAULT '',
                end_date TEXT NOT NULL,
                end_time TEXT DEFAULT '',
                location TEXT DEFAULT '',
                description TEXT DEFAULT '',
                all_day INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        # Existing databases had one contact directly on each booking. Preserve it
        # as the first candidate so old exports and data remain usable.
        conn.execute(
            """
            INSERT OR IGNORE INTO booking_candidates (
                booking_id, contact_id, priority, status, token, sent_at, responded_at
            )
            SELECT id, contact_id, 1, status, token, sent_at, responded_at
            FROM bookings
            """
        )


def row_to_dict(row: sqlite3.Row) -> dict:
    return {key: row[key] for key in row.keys()}


def parse_json(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    if length == 0:
        return {}
    raw = handler.rfile.read(length).decode("utf-8")
    if not raw:
        return {}
    return json.loads(raw)


def parse_form(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    raw = handler.rfile.read(length).decode("utf-8") if length else ""
    values = parse_qs(raw)
    return {key: value[-1] if value else "" for key, value in values.items()}


def validate_date(value: str) -> str:
    datetime.strptime(value, "%Y-%m-%d")
    return value


def validate_time(value: str) -> str:
    if value:
        datetime.strptime(value, "%H:%M")
    return value


def normalize_text(value: object) -> str:
    return str(value or "").strip()


def fetch_state() -> dict:
    with connect() as conn:
        contacts = [
            row_to_dict(row)
            for row in conn.execute(
                "SELECT * FROM contacts ORDER BY lower(name), id"
            )
        ]
        bookings = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT
                    b.*,
                    c.name AS contact_name,
                    c.email AS contact_email,
                    c.phone AS contact_phone
                FROM bookings b
                JOIN contacts c ON c.id = b.contact_id
                ORDER BY b.date, b.start_time, b.id
                """
            )
        ]
        candidates = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT bc.*, c.name AS contact_name, c.email AS contact_email,
                       c.phone AS contact_phone
                FROM booking_candidates bc
                JOIN contacts c ON c.id = bc.contact_id
                ORDER BY bc.booking_id, bc.priority
                """
            )
        ]
        external_events = [
            row_to_dict(row)
            for row in conn.execute(
                """
                SELECT * FROM external_events
                ORDER BY start_date, start_time, title
                """
            )
        ]
        calendar_url = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'google_calendar_url'"
        ).fetchone()
        last_sync = conn.execute(
            "SELECT value FROM app_settings WHERE key = 'google_calendar_last_sync'"
        ).fetchone()

    mark_conflicts(bookings)
    candidates_by_booking: dict[int, list[dict]] = {}
    for candidate in candidates:
        candidates_by_booking.setdefault(candidate["booking_id"], []).append(candidate)
    for booking in bookings:
        booking["candidates"] = candidates_by_booking.get(booking["id"], [])
    return {
        "contacts": contacts,
        "bookings": bookings,
        "external_events": external_events,
        "google_calendar": {
            "connected": calendar_url is not None,
            "last_sync": last_sync["value"] if last_sync else "",
        },
    }


def export_database() -> dict:
    with connect() as conn:
        contacts = [
            row_to_dict(row)
            for row in conn.execute("SELECT * FROM contacts ORDER BY id")
        ]
        bookings = [
            row_to_dict(row)
            for row in conn.execute("SELECT * FROM bookings ORDER BY id")
        ]
        candidates = [
            row_to_dict(row)
            for row in conn.execute(
                "SELECT * FROM booking_candidates ORDER BY booking_id, priority"
            )
        ]

    return {
        "schema_version": 2,
        "exported_at": now_iso(),
        "contacts": contacts,
        "bookings": bookings,
        "booking_candidates": candidates,
    }


def time_range(booking: dict) -> tuple[int, int] | None:
    start = booking.get("start_time") or ""
    end = booking.get("end_time") or ""
    if not start or not end:
        return None
    start_minutes = int(start[:2]) * 60 + int(start[3:])
    end_minutes = int(end[:2]) * 60 + int(end[3:])
    if end_minutes <= start_minutes:
        return None
    return start_minutes, end_minutes


def bookings_overlap(left: dict, right: dict) -> bool:
    if left["date"] != right["date"]:
        return False

    left_range = time_range(left)
    right_range = time_range(right)
    if left_range is None or right_range is None:
        return True

    return left_range[0] < right_range[1] and right_range[0] < left_range[1]


def mark_conflicts(bookings: list[dict]) -> None:
    for booking in bookings:
        booking["has_conflict"] = False

    for index, booking in enumerate(bookings):
        for other in bookings[index + 1 :]:
            if bookings_overlap(booking, other):
                booking["has_conflict"] = True
                other["has_conflict"] = True


def get_booking(booking_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT
                b.*,
                c.name AS contact_name,
                c.email AS contact_email,
                c.phone AS contact_phone
            FROM bookings b
            JOIN contacts c ON c.id = b.contact_id
            WHERE b.id = ?
            """,
            (booking_id,),
        ).fetchone()
    return row_to_dict(row) if row else None


def get_booking_by_token(token: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            """
            SELECT
                b.*,
                bc.status AS candidate_status,
                c.name AS contact_name,
                c.email AS contact_email
            FROM booking_candidates bc
            JOIN bookings b ON b.id = bc.booking_id
            JOIN contacts c ON c.id = bc.contact_id
            WHERE bc.token = ?
            """,
            (token,),
        ).fetchone()
    if not row:
        return None
    booking = row_to_dict(row)
    booking["status"] = booking.pop("candidate_status")
    return booking


def create_contact(payload: dict) -> dict:
    name = normalize_text(payload.get("name"))
    email = normalize_text(payload.get("email"))
    phone = normalize_text(payload.get("phone"))
    notes = normalize_text(payload.get("notes"))

    if not name:
        raise ValueError("Naam is verplicht.")
    if email and "@" not in email:
        raise ValueError("Vul een geldig e-mailadres in.")
    if not email and not phone:
        raise ValueError("Vul een e-mailadres of telefoonnummer in.")

    with connect() as conn:
        cursor = conn.execute(
            """
            INSERT INTO contacts (name, email, phone, notes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, email, phone, notes, now_iso()),
        )
        row = conn.execute(
            "SELECT * FROM contacts WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()

    return row_to_dict(row)


def update_contact(contact_id: int, payload: dict) -> dict:
    name = normalize_text(payload.get("name"))
    email = normalize_text(payload.get("email"))
    phone = normalize_text(payload.get("phone"))
    if not name:
        raise ValueError("Naam is verplicht.")
    if email and "@" not in email:
        raise ValueError("Vul een geldig e-mailadres in.")
    if not email and not phone:
        raise ValueError("Vul een e-mailadres of telefoonnummer in.")

    with connect() as conn:
        cursor = conn.execute(
            "UPDATE contacts SET name = ?, email = ?, phone = ? WHERE id = ?",
            (name, email, phone, contact_id),
        )
        if cursor.rowcount == 0:
            raise ValueError("Contact niet gevonden.")
        row = conn.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    return row_to_dict(row)


def export_contacts_csv() -> str:
    output = StringIO()
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(["Naam", "Email", "Telefoon nummer"])
    with connect() as conn:
        for row in conn.execute(
            "SELECT name, email, phone FROM contacts ORDER BY lower(name), id"
        ):
            writer.writerow([row["name"], row["email"], row["phone"]])
    return output.getvalue()


def normalize_phone(value: str) -> str:
    value = normalize_text(value)
    prefix = "+" if value.startswith("+") else ""
    digits = "".join(character for character in value if character.isdigit())
    return f"{prefix}{digits}"


def import_contacts_csv(csv_text: str) -> dict:
    csv_text = csv_text.lstrip("\ufeff").strip()
    if not csv_text:
        raise ValueError("Het CSV-bestand is leeg.")

    try:
        dialect = csv.Sniffer().sniff(csv_text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel

    reader = csv.DictReader(StringIO(csv_text), dialect=dialect)
    aliases = {
        "naam": "name",
        "name": "name",
        "email": "email",
        "e-mail": "email",
        "telefoon nummer": "phone",
        "telefoonnummer": "phone",
        "telefoon": "phone",
        "phone": "phone",
    }
    headers = {
        normalize_text(header).lower(): header for header in (reader.fieldnames or [])
    }
    mapped = {target: headers.get(alias) for alias, target in aliases.items() if alias in headers}
    if not mapped.get("name") or (not mapped.get("email") and not mapped.get("phone")):
        raise ValueError(
            "Gebruik kolommen Naam, Email en Telefoon nummer (komma of puntkomma gescheiden)."
        )

    imported = 0
    skipped = 0
    with connect() as conn:
        for line_number, row in enumerate(reader, start=2):
            name = normalize_text(row.get(mapped["name"]))
            email = normalize_text(row.get(mapped.get("email")))
            phone = normalize_text(row.get(mapped.get("phone")))
            if not name or (not email and not phone):
                skipped += 1
                continue
            if email and "@" not in email:
                raise ValueError(f"Ongeldig e-mailadres op regel {line_number}.")

            existing = conn.execute(
                """
                SELECT id FROM contacts
                WHERE (? != '' AND lower(email) = lower(?))
                   OR (? != '' AND replace(replace(replace(replace(phone, ' ', ''), '-', ''), '/', ''), '+', '') = ?)
                """,
                (email, email, phone, normalize_phone(phone).lstrip("+")),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE contacts SET name = ?, email = ?, phone = ? WHERE id = ?",
                    (name, email, phone, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO contacts (name, email, phone, notes, created_at)
                    VALUES (?, ?, ?, '', ?)
                    """,
                    (name, email, phone, now_iso()),
                )
            imported += 1

    return {"imported": imported, "skipped": skipped}


def ical_unescape(value: str) -> str:
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def parse_ical_value(property_name: str, value: str) -> tuple[datetime, bool]:
    parameters = {}
    parts = property_name.split(";")
    for part in parts[1:]:
        if "=" in part:
            key, parameter_value = part.split("=", 1)
            parameters[key.upper()] = parameter_value.strip('"')

    if parameters.get("VALUE") == "DATE" or (len(value) == 8 and "T" not in value):
        parsed = datetime.strptime(value[:8], "%Y%m%d")
        return parsed.replace(tzinfo=ZoneInfo("Europe/Brussels")), True

    clean_value = value.rstrip("Z")
    parsed = datetime.strptime(clean_value[:15], "%Y%m%dT%H%M%S")
    timezone_name = parameters.get("TZID", "Europe/Brussels")
    try:
        timezone = ZoneInfo("UTC" if value.endswith("Z") else timezone_name)
    except Exception:
        timezone = ZoneInfo("Europe/Brussels")
    return parsed.replace(tzinfo=timezone).astimezone(ZoneInfo("Europe/Brussels")), False


def add_months_to_datetime(value: datetime, months: int) -> datetime:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def recurring_starts(start: datetime, rule_text: str) -> list[datetime]:
    rules = {
        key.upper(): value
        for item in rule_text.split(";")
        if "=" in item
        for key, value in [item.split("=", 1)]
    }
    frequency = rules.get("FREQ", "").upper()
    interval = max(1, int(rules.get("INTERVAL", "1") or 1))
    count = int(rules.get("COUNT", "0") or 0)
    today = datetime.now(ZoneInfo("Europe/Brussels"))
    lower = today.replace(year=today.year - 1)
    upper = today.replace(year=today.year + 2)
    if rules.get("UNTIL"):
        try:
            until, _ = parse_ical_value("UNTIL", rules["UNTIL"])
            upper = min(upper, until)
        except ValueError:
            pass

    results: list[datetime] = []
    generated = 0
    current = start
    weekday_map = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
    wanted_weekdays = {
        weekday_map[day[-2:]] for day in rules.get("BYDAY", "").split(",") if day[-2:] in weekday_map
    }

    while current <= upper and generated < 50000:
        include = True
        if frequency == "WEEKLY" and wanted_weekdays:
            weeks = (current.date() - start.date()).days // 7
            include = current.weekday() in wanted_weekdays and weeks % interval == 0
        if include:
            generated += 1
            if current >= lower:
                results.append(current)
            if count and generated >= count:
                break

        if frequency == "DAILY":
            current += timedelta(days=interval)
        elif frequency == "WEEKLY" and wanted_weekdays:
            current += timedelta(days=1)
        elif frequency == "WEEKLY":
            current += timedelta(weeks=interval)
        elif frequency == "MONTHLY":
            current = add_months_to_datetime(current, interval)
        elif frequency == "YEARLY":
            try:
                current = current.replace(year=current.year + interval)
            except ValueError:
                current = current.replace(year=current.year + interval, day=28)
        else:
            break
    return results


def parse_ical_events(ical_text: str) -> list[dict]:
    unfolded: list[str] = []
    for raw_line in ical_text.replace("\r\n", "\n").split("\n"):
        if raw_line.startswith((" ", "\t")) and unfolded:
            unfolded[-1] += raw_line[1:]
        else:
            unfolded.append(raw_line)

    raw_events: list[dict[str, list[tuple[str, str]]]] = []
    current: dict[str, list[tuple[str, str]]] | None = None
    for line in unfolded:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            raw_events.append(current)
            current = None
        elif current is not None and ":" in line:
            property_name, value = line.split(":", 1)
            key = property_name.split(";", 1)[0].upper()
            current.setdefault(key, []).append((property_name, value))

    events: dict[str, dict] = {}
    for raw in raw_events:
        if "DTSTART" not in raw:
            continue
        start, all_day = parse_ical_value(*raw["DTSTART"][0])
        if "DTEND" in raw:
            end, _ = parse_ical_value(*raw["DTEND"][0])
        else:
            end = start + timedelta(days=1 if all_day else 0, hours=0 if all_day else 1)
        duration = end - start
        uid = raw.get("UID", [("UID", secrets.token_hex(8))])[0][1]
        title = ical_unescape(raw.get("SUMMARY", [("SUMMARY", "Google Agenda")])[0][1])
        location = ical_unescape(raw.get("LOCATION", [("LOCATION", "")])[0][1])
        description = ical_unescape(raw.get("DESCRIPTION", [("DESCRIPTION", "")])[0][1])
        starts = [start]
        if "RRULE" in raw:
            starts = recurring_starts(start, raw["RRULE"][0][1])
        excluded = set()
        for property_name, values in raw.get("EXDATE", []):
            for value in values.split(","):
                try:
                    excluded.add(parse_ical_value(property_name, value)[0].isoformat())
                except ValueError:
                    pass

        for occurrence_start in starts:
            if occurrence_start.isoformat() in excluded:
                continue
            occurrence_end = occurrence_start + duration
            event_key = f"{uid}|{occurrence_start.isoformat()}"
            events[event_key] = {
                "source": "google",
                "event_key": event_key,
                "title": title,
                "start_date": occurrence_start.date().isoformat(),
                "start_time": "" if all_day else occurrence_start.strftime("%H:%M"),
                "end_date": occurrence_end.date().isoformat(),
                "end_time": "" if all_day else occurrence_end.strftime("%H:%M"),
                "location": location,
                "description": description,
                "all_day": int(all_day),
            }
    return list(events.values())


def validate_google_calendar_url(value: str) -> str:
    value = normalize_text(value)
    parsed = urlparse(value)
    hostname = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (hostname == "google.com" or hostname.endswith(".google.com")):
        raise ValueError("Gebruik een geldige HTTPS iCal-link van Google Agenda.")
    if not parsed.path.lower().endswith(".ics"):
        raise ValueError("Gebruik het adres in iCal-indeling; deze link eindigt op .ics.")
    return value


def sync_google_calendar(calendar_url: str | None = None) -> dict:
    with connect() as conn:
        if calendar_url is None:
            row = conn.execute(
                "SELECT value FROM app_settings WHERE key = 'google_calendar_url'"
            ).fetchone()
            if row is None:
                raise ValueError("Koppel eerst een Google Agenda-link.")
            calendar_url = row["value"]
    calendar_url = validate_google_calendar_url(calendar_url)

    request = Request(calendar_url, headers={"User-Agent": "AgendaDubbeleBoeking/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            payload = response.read(5 * 1024 * 1024 + 1)
    except (HTTPError, URLError, TimeoutError) as exc:
        raise ValueError(f"Google Agenda kon niet worden opgehaald: {exc}")
    if len(payload) > 5 * 1024 * 1024:
        raise ValueError("De Google Agenda is groter dan 5 MB.")
    ical_text = payload.decode("utf-8-sig", errors="replace")
    if "BEGIN:VCALENDAR" not in ical_text:
        raise ValueError("De link gaf geen geldig iCal-bestand terug.")
    events = parse_ical_events(ical_text)
    synced_at = now_iso()

    with connect() as conn:
        conn.execute("DELETE FROM external_events WHERE source = 'google'")
        conn.executemany(
            """
            INSERT INTO external_events (
                source, event_key, title, start_date, start_time, end_date,
                end_time, location, description, all_day
            ) VALUES (
                :source, :event_key, :title, :start_date, :start_time, :end_date,
                :end_time, :location, :description, :all_day
            )
            """,
            events,
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('google_calendar_url', ?)",
            (calendar_url,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES ('google_calendar_last_sync', ?)",
            (synced_at,),
        )
    return {"events": len(events), "last_sync": synced_at}


def disconnect_google_calendar() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM external_events WHERE source = 'google'")
        conn.execute("DELETE FROM app_settings WHERE key LIKE 'google_calendar_%'")


def require_int(value: object, field_name: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{field_name} moet een nummer zijn.")
    if number <= 0:
        raise ValueError(f"{field_name} moet groter zijn dan 0.")
    return number


def normalize_import_contacts(contacts: object) -> list[dict]:
    if not isinstance(contacts, list):
        raise ValueError("Importbestand mist een geldige contactenlijst.")

    normalized: list[dict] = []
    seen_ids: set[int] = set()
    for index, contact in enumerate(contacts, start=1):
        if not isinstance(contact, dict):
            raise ValueError(f"Contact {index} is ongeldig.")

        contact_id = require_int(contact.get("id"), f"Contact {index} id")
        if contact_id in seen_ids:
            raise ValueError(f"Contact id {contact_id} komt dubbel voor.")
        seen_ids.add(contact_id)

        name = normalize_text(contact.get("name"))
        email = normalize_text(contact.get("email"))
        phone = normalize_text(contact.get("phone"))
        if not name:
            raise ValueError(f"Contact {contact_id} mist een naam.")
        if email and "@" not in email:
            raise ValueError(f"Contact {contact_id} heeft geen geldig e-mailadres.")
        if not email and not phone:
            raise ValueError(f"Contact {contact_id} mist e-mail en telefoonnummer.")

        normalized.append(
            {
                "id": contact_id,
                "name": name,
                "email": email,
                "phone": phone,
                "notes": normalize_text(contact.get("notes")),
                "created_at": normalize_text(contact.get("created_at")) or now_iso(),
            }
        )

    return normalized


def normalize_import_bookings(bookings: object, contact_ids: set[int]) -> list[dict]:
    if not isinstance(bookings, list):
        raise ValueError("Importbestand mist een geldige boekingenlijst.")

    normalized: list[dict] = []
    seen_ids: set[int] = set()
    seen_tokens: set[str] = set()
    for index, booking in enumerate(bookings, start=1):
        if not isinstance(booking, dict):
            raise ValueError(f"Boeking {index} is ongeldig.")

        booking_id = require_int(booking.get("id"), f"Boeking {index} id")
        if booking_id in seen_ids:
            raise ValueError(f"Boeking id {booking_id} komt dubbel voor.")
        seen_ids.add(booking_id)

        contact_id = require_int(booking.get("contact_id"), f"Boeking {booking_id} contact_id")
        if contact_id not in contact_ids:
            raise ValueError(f"Boeking {booking_id} verwijst naar een onbekend contact.")

        status = normalize_text(booking.get("status")) or "pending"
        if status not in {"pending", "yes", "no", "cancelled"}:
            raise ValueError(f"Boeking {booking_id} heeft een onbekende status.")

        token = normalize_text(booking.get("token")) or secrets.token_urlsafe(24)
        if token in seen_tokens:
            raise ValueError(f"Boeking token voor {booking_id} komt dubbel voor.")
        seen_tokens.add(token)

        project = normalize_text(booking.get("project"))
        location = normalize_text(booking.get("location"))
        if not project:
            raise ValueError(f"Boeking {booking_id} mist een project.")
        if not location:
            raise ValueError(f"Boeking {booking_id} mist een locatie.")

        normalized.append(
            {
                "id": booking_id,
                "date": validate_date(normalize_text(booking.get("date"))),
                "start_time": validate_time(normalize_text(booking.get("start_time"))),
                "end_time": validate_time(normalize_text(booking.get("end_time"))),
                "project": project,
                "location": location,
                "description": normalize_text(booking.get("description")),
                "contact_id": contact_id,
                "status": status,
                "token": token,
                "sent_at": normalize_text(booking.get("sent_at")),
                "responded_at": normalize_text(booking.get("responded_at")),
                "created_at": normalize_text(booking.get("created_at")) or now_iso(),
            }
        )

    return normalized


def normalize_import_candidates(
    candidates: object, bookings: list[dict], contact_ids: set[int]
) -> list[dict]:
    booking_ids = {booking["id"] for booking in bookings}
    if candidates is None:
        return [
            {
                "booking_id": booking["id"],
                "contact_id": booking["contact_id"],
                "priority": 1,
                "status": booking["status"],
                "token": booking["token"],
                "sent_at": booking["sent_at"],
                "responded_at": booking["responded_at"],
            }
            for booking in bookings
        ]
    if not isinstance(candidates, list):
        raise ValueError("Importbestand mist een geldige prioriteitenlijst.")

    normalized: list[dict] = []
    seen_pairs: set[tuple[int, int]] = set()
    seen_priorities: set[tuple[int, int]] = set()
    seen_tokens: set[str] = set()
    for index, candidate in enumerate(candidates, start=1):
        if not isinstance(candidate, dict):
            raise ValueError(f"Kandidaat {index} is ongeldig.")
        booking_id = require_int(candidate.get("booking_id"), f"Kandidaat {index} booking_id")
        contact_id = require_int(candidate.get("contact_id"), f"Kandidaat {index} contact_id")
        priority = require_int(candidate.get("priority"), f"Kandidaat {index} prioriteit")
        status = normalize_text(candidate.get("status")) or "waiting"
        token = normalize_text(candidate.get("token")) or secrets.token_urlsafe(24)
        if booking_id not in booking_ids or contact_id not in contact_ids:
            raise ValueError(f"Kandidaat {index} verwijst naar onbekende gegevens.")
        if status not in {"waiting", "pending", "yes", "no", "cancelled"}:
            raise ValueError(f"Kandidaat {index} heeft een onbekende status.")
        if (booking_id, contact_id) in seen_pairs or (booking_id, priority) in seen_priorities:
            raise ValueError(f"Kandidaat {index} komt dubbel voor in de prioriteitenlijst.")
        if token in seen_tokens:
            raise ValueError(f"Kandidaat-token {index} komt dubbel voor.")
        seen_pairs.add((booking_id, contact_id))
        seen_priorities.add((booking_id, priority))
        seen_tokens.add(token)
        normalized.append(
            {
                "booking_id": booking_id,
                "contact_id": contact_id,
                "priority": priority,
                "status": status,
                "token": token,
                "sent_at": normalize_text(candidate.get("sent_at")),
                "responded_at": normalize_text(candidate.get("responded_at")),
            }
        )
    return normalized


def import_database(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Importbestand is geen geldige database-export.")
    schema_version = int(payload.get("schema_version") or 0)
    if schema_version not in {1, 2}:
        raise ValueError("Deze exportversie wordt niet ondersteund.")

    contacts = normalize_import_contacts(payload.get("contacts"))
    contact_ids = {contact["id"] for contact in contacts}
    bookings = normalize_import_bookings(payload.get("bookings"), contact_ids)
    candidates = normalize_import_candidates(
        payload.get("booking_candidates") if schema_version >= 2 else None,
        bookings,
        contact_ids,
    )

    with connect() as conn:
        conn.execute("DELETE FROM booking_candidates")
        conn.execute("DELETE FROM bookings")
        conn.execute("DELETE FROM contacts")
        conn.executemany(
            """
            INSERT INTO contacts (id, name, email, phone, notes, created_at)
            VALUES (:id, :name, :email, :phone, :notes, :created_at)
            """,
            contacts,
        )
        conn.executemany(
            """
            INSERT INTO bookings (
                id, date, start_time, end_time, project, location, description,
                contact_id, status, token, sent_at, responded_at, created_at
            )
            VALUES (
                :id, :date, :start_time, :end_time, :project, :location, :description,
                :contact_id, :status, :token, :sent_at, :responded_at, :created_at
            )
            """,
            bookings,
        )
        conn.executemany(
            """
            INSERT INTO booking_candidates (
                booking_id, contact_id, priority, status, token, sent_at, responded_at
            ) VALUES (
                :booking_id, :contact_id, :priority, :status, :token, :sent_at, :responded_at
            )
            """,
            candidates,
        )

    return {
        "message": "Database geïmporteerd.",
        "contacts": len(contacts),
        "bookings": len(bookings),
    }


def create_booking(payload: dict) -> dict:
    date = validate_date(normalize_text(payload.get("date")))
    start_time = validate_time(normalize_text(payload.get("start_time")))
    end_time = validate_time(normalize_text(payload.get("end_time")))
    project = normalize_text(payload.get("project"))
    location = normalize_text(payload.get("location"))
    description = normalize_text(payload.get("description"))
    contact_id = int(payload.get("contact_id") or 0)
    raw_contact_ids = payload.get("contact_ids") or []
    if not isinstance(raw_contact_ids, list):
        raw_contact_ids = []
    contact_ids: list[int] = []
    for value in [contact_id, *raw_contact_ids]:
        candidate_id = int(value or 0)
        if candidate_id and candidate_id not in contact_ids:
            contact_ids.append(candidate_id)

    if not project:
        raise ValueError("Project is verplicht.")
    if not location:
        raise ValueError("Locatie is verplicht.")
    if not contact_id:
        raise ValueError("Kies een contact.")

    with connect() as conn:
        existing_ids = {
            row["id"]
            for row in conn.execute(
                f"SELECT id FROM contacts WHERE id IN ({','.join('?' for _ in contact_ids)})",
                contact_ids,
            )
        }
        if existing_ids != set(contact_ids):
            raise ValueError("Het gekozen contact bestaat niet meer.")

        token = secrets.token_urlsafe(24)
        cursor = conn.execute(
            """
            INSERT INTO bookings (
                date, start_time, end_time, project, location, description,
                contact_id, status, token, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                date,
                start_time,
                end_time,
                project,
                location,
                description,
                contact_id,
                token,
                now_iso(),
            ),
        )
        booking_id = cursor.lastrowid
        conn.executemany(
            """
            INSERT INTO booking_candidates (
                booking_id, contact_id, priority, status, token
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    booking_id,
                    candidate_id,
                    priority,
                    "pending" if priority == 1 else "waiting",
                    token if priority == 1 else secrets.token_urlsafe(24),
                )
                for priority, candidate_id in enumerate(contact_ids, start=1)
            ],
        )

    booking = get_booking(booking_id)
    if booking is None:
        raise ValueError("Boeking kon niet worden geladen.")
    return booking


def update_status_by_token(token: str, answer: str) -> dict:
    if answer not in {"yes", "no"}:
        raise ValueError("Ongeldig antwoord.")

    status = "yes" if answer == "yes" else "no"
    with connect() as conn:
        candidate = conn.execute(
            "SELECT booking_id FROM booking_candidates WHERE token = ?", (token,)
        ).fetchone()
        if candidate is None:
            raise ValueError("Deze antwoordlink is niet gevonden.")
        booking_status = conn.execute(
            "SELECT status FROM bookings WHERE id = ?", (candidate["booking_id"],)
        ).fetchone()
        if booking_status and booking_status["status"] == "cancelled":
            raise ValueError("Deze datum is geannuleerd.")
        conn.execute(
            """
            UPDATE booking_candidates
            SET status = ?, responded_at = ?
            WHERE token = ?
            """,
            (status, now_iso(), token),
        )
        conn.execute(
            """
            UPDATE bookings SET status = ?, responded_at = ?
            WHERE id = ? AND token = ?
            """,
            (status, now_iso(), candidate["booking_id"], token),
        )

    booking = get_booking_by_token(token)
    if booking is None:
        raise ValueError("Deze antwoordlink is niet gevonden.")
    return booking


def activate_candidate(booking_id: int, candidate_id: int) -> dict:
    with connect() as conn:
        booking_status = conn.execute(
            "SELECT status FROM bookings WHERE id = ?", (booking_id,)
        ).fetchone()
        if booking_status is None:
            raise ValueError("Boeking niet gevonden.")
        if booking_status["status"] == "cancelled":
            raise ValueError("Deze datum is geannuleerd.")
        candidate = conn.execute(
            """
            SELECT bc.*, c.id AS valid_contact
            FROM booking_candidates bc
            JOIN contacts c ON c.id = bc.contact_id
            WHERE bc.id = ? AND bc.booking_id = ?
            """,
            (candidate_id, booking_id),
        ).fetchone()
        if candidate is None:
            raise ValueError("Kandidaat niet gevonden.")
        if candidate["status"] == "no":
            raise ValueError("Deze kandidaat heeft al nee geantwoord.")

        conn.execute(
            """
            UPDATE booking_candidates
            SET status = CASE WHEN status = 'pending' THEN 'waiting' ELSE status END
            WHERE booking_id = ?
            """,
            (booking_id,),
        )
        conn.execute(
            "UPDATE booking_candidates SET status = 'pending' WHERE id = ?",
            (candidate_id,),
        )
        conn.execute(
            """
            UPDATE bookings
            SET contact_id = ?, status = 'pending', token = ?, sent_at = '', responded_at = ''
            WHERE id = ?
            """,
            (candidate["contact_id"], candidate["token"], booking_id),
        )

    booking = get_booking(booking_id)
    if booking is None:
        raise ValueError("Boeking niet gevonden.")
    return booking


def delete_booking(booking_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))


def cancel_date(date: str) -> int:
    date = validate_date(date)
    with connect() as conn:
        booking_ids = [
            row["id"]
            for row in conn.execute("SELECT id FROM bookings WHERE date = ?", (date,))
        ]
        if not booking_ids:
            raise ValueError("Deze datum heeft geen boekingen.")
        placeholders = ",".join("?" for _ in booking_ids)
        conn.execute(
            f"""
            UPDATE booking_candidates SET status = 'cancelled'
            WHERE booking_id IN ({placeholders}) AND status = 'pending'
            """,
            booking_ids,
        )
        conn.execute(
            "UPDATE bookings SET status = 'cancelled', responded_at = ? WHERE date = ?",
            (now_iso(), date),
        )
    return len(booking_ids)


def delete_date(date: str) -> int:
    date = validate_date(date)
    with connect() as conn:
        cursor = conn.execute("DELETE FROM bookings WHERE date = ?", (date,))
    return cursor.rowcount


def delete_contact(contact_id: int) -> None:
    with connect() as conn:
        booking_count = conn.execute(
            """
            SELECT (
                (SELECT COUNT(*) FROM bookings WHERE contact_id = ?) +
                (SELECT COUNT(*) FROM booking_candidates WHERE contact_id = ?)
            ) AS total
            """,
            (contact_id, contact_id),
        ).fetchone()["total"]
        if booking_count:
            raise ValueError("Contact heeft nog boekingen.")
        conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))


def booking_urls(booking: dict, request_base_url: str = "") -> tuple[str, str]:
    configured_base_url = os.getenv("APP_BASE_URL", "").strip()
    if configured_base_url:
        base_url = configured_base_url
    elif IS_RAILWAY:
        base_url = DEFAULT_PUBLIC_BASE_URL
    elif request_base_url:
        base_url = request_base_url
    elif RAILWAY_PUBLIC_DOMAIN:
        base_url = f"https://{RAILWAY_PUBLIC_DOMAIN}"
    else:
        base_url = f"http://{HOST}:{PORT}"
    base_url = base_url.rstrip("/")
    return (
        f"{base_url}/respond/{booking['token']}/yes",
        f"{base_url}/respond/{booking['token']}/no",
    )


def email_body(booking: dict, request_base_url: str = "") -> str:
    yes_url, no_url = booking_urls(booking, request_base_url)
    time_line = ""
    if booking.get("start_time") or booking.get("end_time"):
        time_line = f"Tijd: {booking.get('start_time') or '?'} - {booking.get('end_time') or '?'}\n"

    return (
        f"Hallo {booking['contact_name']},\n\n"
        "Ik heb mogelijk een dubbele boeking en wil graag jouw beschikbaarheid checken.\n\n"
        f"Project: {booking['project']}\n"
        f"Locatie: {booking['location']}\n"
        f"Datum: {booking['date']}\n"
        f"{time_line}"
        f"Beschrijving: {booking.get('description') or '-'}\n\n"
        "Laat je keuze weten via een van deze links:\n"
        f"Ja, dit lukt: {yes_url}\n"
        f"Nee, dit lukt niet: {no_url}\n\n"
        "Bedankt."
    )


def whatsapp_body(booking: dict, request_base_url: str = "") -> str:
    yes_url, no_url = booking_urls(booking, request_base_url)
    time_line = ""
    if booking.get("start_time") or booking.get("end_time"):
        time_line = f"Tijd: {booking.get('start_time') or '?'} - {booking.get('end_time') or '?'}\n"
    return (
        f"Hallo {booking['contact_name']},\n\n"
        f"Ben je beschikbaar voor *{booking['project']}*?\n"
        f"Datum: {booking['date']}\n"
        f"{time_line}"
        f"Locatie: {booking['location']}\n\n"
        "Kies één van deze links:\n\n"
        f"✅ *JA, dit lukt*\n{yes_url}\n\n"
        f"❌ *NEE, dit lukt niet*\n{no_url}"
    )


def project_confirmation_body(booking: dict) -> str:
    time_line = ""
    if booking.get("start_time") or booking.get("end_time"):
        time_line = f"Tijd: {booking.get('start_time') or '?'} - {booking.get('end_time') or '?'}\n"

    return (
        f"Hallo {booking['contact_name']},\n\n"
        "Hierbij bevestig ik het project.\n\n"
        f"Project: {booking['project']}\n"
        f"Locatie: {booking['location']}\n"
        f"Datum: {booking['date']}\n"
        f"{time_line}"
        f"Beschrijving: {booking.get('description') or '-'}\n\n"
        "Met vriendelijke groeten."
    )


def deliver_email(to_email: str, subject: str, body: str, fallback_message: str) -> dict:
    smtp_host = os.getenv("SMTP_HOST", "").strip()
    smtp_from = os.getenv("SMTP_FROM", "").strip()

    if smtp_host and smtp_from:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = smtp_from
        message["To"] = to_email
        message.set_content(body)

        smtp_port = int(os.getenv("SMTP_PORT", "587"))
        smtp_user = os.getenv("SMTP_USER", "").strip()
        smtp_password = os.getenv("SMTP_PASSWORD", "")
        smtp_tls = os.getenv("SMTP_TLS", "1") != "0"

        with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as smtp:
            if smtp_tls:
                smtp.starttls()
            if smtp_user:
                smtp.login(smtp_user, smtp_password)
            smtp.send_message(message)

        mode = "smtp"
    else:
        mode = "mailto"

    return {
        "mode": mode,
        "message": "Mail verzonden." if mode == "smtp" else fallback_message,
        "mailto": (
            "mailto:"
            f"{quote(to_email)}"
            f"?subject={quote(subject)}"
            f"&body={quote(body)}"
        ),
    }


def send_booking_email(booking_id: int, request_base_url: str = "") -> dict:
    booking = get_booking(booking_id)
    if booking is None:
        raise ValueError("Boeking niet gevonden.")
    if booking["status"] == "cancelled":
        raise ValueError("Deze datum is geannuleerd.")
    if not booking["contact_email"]:
        raise ValueError("Dit contact heeft geen e-mailadres.")

    subject = f"Beschikbaarheid voor {booking['project']} op {booking['date']}"
    body = email_body(booking, request_base_url)
    result = deliver_email(booking["contact_email"], subject, body, "Mail staat klaar.")

    with connect() as conn:
        conn.execute(
            "UPDATE bookings SET sent_at = ? WHERE id = ?",
            (now_iso(), booking_id),
        )
        conn.execute(
            "UPDATE booking_candidates SET sent_at = ? WHERE token = ?",
            (now_iso(), booking["token"]),
        )

    return result


def send_project_confirmation_email(booking_id: int) -> dict:
    booking = get_booking(booking_id)
    if booking is None:
        raise ValueError("Boeking niet gevonden.")
    if booking["status"] == "cancelled":
        raise ValueError("Deze datum is geannuleerd.")
    if not booking["contact_email"]:
        raise ValueError("Dit contact heeft geen e-mailadres.")

    subject = f"Bevestiging project {booking['project']} op {booking['date']}"
    body = project_confirmation_body(booking)
    return deliver_email(
        booking["contact_email"],
        subject,
        body,
        "Projectbevestiging staat klaar.",
    )


def whatsapp_number(phone: str) -> str:
    value = normalize_phone(phone)
    if value.startswith("+"):
        return value[1:]
    digits = value.lstrip("0")
    country_code = "".join(
        character for character in os.getenv("WHATSAPP_COUNTRY_CODE", "32") if character.isdigit()
    )
    return f"{country_code}{digits}"


def send_booking_whatsapp(booking_id: int, request_base_url: str = "") -> dict:
    booking = get_booking(booking_id)
    if booking is None:
        raise ValueError("Boeking niet gevonden.")
    if booking["status"] == "cancelled":
        raise ValueError("Deze datum is geannuleerd.")
    if not booking["contact_phone"]:
        raise ValueError("Dit contact heeft geen telefoonnummer.")

    sent_at = now_iso()
    with connect() as conn:
        conn.execute("UPDATE bookings SET sent_at = ? WHERE id = ?", (sent_at, booking_id))
        conn.execute(
            "UPDATE booking_candidates SET sent_at = ? WHERE token = ?",
            (sent_at, booking["token"]),
        )

    return {
        "mode": "whatsapp",
        "message": "WhatsApp-bericht staat klaar.",
        "url": f"https://wa.me/{whatsapp_number(booking['contact_phone'])}?text={quote(whatsapp_body(booking, request_base_url), safe='')}",
    }


def response_page(booking: dict) -> str:
    accepted = booking["status"] == "yes"
    label = "groen" if accepted else "rood"
    title = "Bedankt, je antwoord is opgeslagen"
    result = "beschikbaar" if accepted else "niet beschikbaar"
    accent = "#15803d" if accepted else "#dc2626"
    project = escape(booking["project"])
    date = escape(booking["date"])
    location = escape(booking["location"])
    return f"""<!doctype html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <style>
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #f7f8fa;
      color: #17212b;
    }}
    main {{
      width: min(520px, calc(100vw - 32px));
      border: 1px solid #d8dde5;
      border-radius: 8px;
      background: #ffffff;
      padding: 28px;
      box-shadow: 0 18px 45px rgba(15, 23, 42, 0.08);
    }}
    .status {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      color: {accent};
      font-weight: 700;
      margin-bottom: 16px;
    }}
    .dot {{
      width: 12px;
      height: 12px;
      border-radius: 99px;
      background: {accent};
    }}
    h1 {{
      margin: 0 0 12px;
      font-size: 24px;
      letter-spacing: 0;
    }}
    p {{
      margin: 8px 0;
      line-height: 1.5;
    }}
  </style>
</head>
<body>
  <main>
    <div class="status"><span class="dot"></span>Datum wordt {label}</div>
    <h1>{title}</h1>
    <p>Je staat genoteerd als <strong>{result}</strong> voor <strong>{project}</strong>.</p>
    <p>Datum: {date}<br>Locatie: {location}</p>
  </main>
</body>
</html>"""


class AgendaHandler(BaseHTTPRequestHandler):
    server_version = "AgendaDubbeleBoeking/1.0"

    def log_message(self, format: str, *args: object) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        print(f"[{timestamp}] {self.address_string()} {format % args}")

    def send_json(
        self,
        payload: object,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_json_download(self, payload: object, filename: str) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_csv_download(self, csv_text: str, filename: str) -> None:
        body = ("\ufeff" + csv_text).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_html(
        self,
        html: str,
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, message: str, status: int = 400) -> None:
        self.send_json({"error": message}, status)

    def redirect(self, location: str, headers: dict[str, str] | None = None) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def request_base_url(self) -> str:
        host = (
            self.headers.get("X-Forwarded-Host")
            or self.headers.get("Host")
            or ""
        ).split(",", 1)[0].strip()
        if not host or any(character in host for character in "\r\n/\\"):
            return ""

        forwarded_proto = self.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip().lower()
        scheme = forwarded_proto if forwarded_proto in {"http", "https"} else "https" if IS_RAILWAY else "http"
        return f"{scheme}://{host}"

    def is_authenticated(self) -> bool:
        cookies = parse_cookies(self.headers.get("Cookie"))
        return valid_session_token(cookies.get("agenda_session", ""))

    def require_authentication(self, path: str) -> bool:
        if self.is_authenticated():
            return True

        if path.startswith("/api/"):
            self.send_error_json("Niet ingelogd.", HTTPStatus.UNAUTHORIZED)
        else:
            self.send_html(login_page(), HTTPStatus.UNAUTHORIZED)
        return False

    def session_cookie(self) -> str:
        return f"agenda_session={create_session_token(APP_USER)}; Max-Age={SESSION_SECONDS}; {cookie_flags()}"

    def expired_session_cookie(self) -> str:
        return f"agenda_session=; Max-Age=0; {cookie_flags()}"

    def handle_login(self, payload: dict, wants_json: bool = False) -> None:
        username = normalize_text(payload.get("username"))
        password = normalize_text(payload.get("password"))
        valid = hmac.compare_digest(username, APP_USER) and hmac.compare_digest(password, APP_PASSWORD)

        if not valid:
            if wants_json:
                self.send_error_json("Naam of paswoord is fout.", HTTPStatus.UNAUTHORIZED)
            else:
                self.send_html(login_page("Naam of paswoord is fout."), HTTPStatus.UNAUTHORIZED)
            return

        headers = {"Set-Cookie": self.session_cookie()}
        if wants_json:
            self.send_json({"ok": True}, headers=headers)
        else:
            self.redirect("/", headers=headers)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path == "/health":
                with connect() as conn:
                    conn.execute("SELECT 1").fetchone()
                self.send_json({"status": "ok"})
            elif path == "/login":
                if self.is_authenticated():
                    self.redirect("/")
                else:
                    self.send_html(login_page())
            elif path.startswith("/static/"):
                self.serve_static(path.removeprefix("/static/"))
            elif path.startswith("/respond/"):
                self.handle_response(path)
            elif not self.require_authentication(path):
                return
            elif path == "/":
                self.serve_static("index.html")
            elif path == "/api/state":
                self.send_json(fetch_state())
            elif path == "/api/database/export":
                self.send_json_download(export_database(), f"agenda-export-{datetime.now():%Y%m%d-%H%M%S}.json")
            elif path == "/api/contacts/export-csv":
                self.send_csv_download(
                    export_contacts_csv(),
                    f"contacten-{datetime.now():%Y%m%d-%H%M%S}.csv",
                )
            else:
                self.send_error_json("Niet gevonden.", HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self.send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if not self.require_authentication(path):
                return
            if path.startswith("/api/contacts/"):
                contact_id = int(path.split("/")[3])
                self.send_json(update_contact(contact_id, parse_json(self)))
            else:
                self.send_error_json("Niet gevonden.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path == "/login":
                self.handle_login(parse_form(self))
            elif path == "/api/login":
                self.handle_login(parse_json(self), wants_json=True)
            elif not self.require_authentication(path):
                return
            elif path == "/api/logout":
                self.send_json(
                    {"ok": True},
                    headers={"Set-Cookie": self.expired_session_cookie()},
                )
            elif path == "/api/contacts":
                self.send_json(create_contact(parse_json(self)), HTTPStatus.CREATED)
            elif path == "/api/contacts/import-csv":
                payload = parse_json(self)
                self.send_json(import_contacts_csv(normalize_text(payload.get("csv"))))
            elif path == "/api/bookings":
                self.send_json(create_booking(parse_json(self)), HTTPStatus.CREATED)
            elif path == "/api/database/import":
                self.send_json(import_database(parse_json(self)))
            elif path == "/api/google-calendar/configure":
                payload = parse_json(self)
                self.send_json(sync_google_calendar(normalize_text(payload.get("url"))))
            elif path == "/api/google-calendar/sync":
                self.send_json(sync_google_calendar())
            elif path.startswith("/api/dates/") and path.endswith("/cancel"):
                date = path.split("/")[3]
                total = cancel_date(date)
                self.send_json({"ok": True, "bookings": total})
            elif path.startswith("/api/bookings/") and path.endswith("/send-email"):
                booking_id = int(path.split("/")[3])
                self.send_json(send_booking_email(booking_id, self.request_base_url()))
            elif path.startswith("/api/bookings/") and path.endswith("/send-whatsapp"):
                booking_id = int(path.split("/")[3])
                self.send_json(send_booking_whatsapp(booking_id, self.request_base_url()))
            elif path.startswith("/api/bookings/") and "/candidates/" in path and path.endswith("/activate"):
                parts = path.split("/")
                booking_id = int(parts[3])
                candidate_id = int(parts[5])
                self.send_json(activate_candidate(booking_id, candidate_id))
            elif path.startswith("/api/bookings/") and path.endswith("/confirm-project"):
                booking_id = int(path.split("/")[3])
                self.send_json(send_project_confirmation_email(booking_id))
            else:
                self.send_error_json("Niet gevonden.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if not self.require_authentication(path):
                return
            if path == "/api/google-calendar":
                disconnect_google_calendar()
                self.send_json({"ok": True})
            elif path.startswith("/api/dates/"):
                date = path.split("/")[3]
                total = delete_date(date)
                self.send_json({"ok": True, "bookings": total})
            elif path.startswith("/api/bookings/"):
                booking_id = int(path.split("/")[3])
                delete_booking(booking_id)
                self.send_json({"ok": True})
            elif path.startswith("/api/contacts/"):
                contact_id = int(path.split("/")[3])
                delete_contact(contact_id)
                self.send_json({"ok": True})
            else:
                self.send_error_json("Niet gevonden.", HTTPStatus.NOT_FOUND)
        except ValueError as exc:
            self.send_error_json(str(exc), HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self.send_error_json(str(exc), HTTPStatus.INTERNAL_SERVER_ERROR)

    def serve_static(self, relative_path: str) -> None:
        requested = (STATIC_DIR / relative_path).resolve()
        if STATIC_DIR not in requested.parents and requested != STATIC_DIR:
            self.send_error_json("Ongeldig pad.", HTTPStatus.BAD_REQUEST)
            return

        if not requested.exists() or not requested.is_file():
            self.send_error_json("Niet gevonden.", HTTPStatus.NOT_FOUND)
            return

        content_type = mimetypes.guess_type(str(requested))[0] or "application/octet-stream"
        body = requested.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_response(self, path: str) -> None:
        parts = path.strip("/").split("/")
        if len(parts) != 3:
            self.send_html("<h1>Ongeldige antwoordlink</h1>", HTTPStatus.BAD_REQUEST)
            return

        _, token, answer = parts
        try:
            booking = update_status_by_token(token, answer)
        except ValueError as exc:
            self.send_html(f"<h1>{escape(str(exc))}</h1>", HTTPStatus.BAD_REQUEST)
            return

        self.send_html(response_page(booking))


def main() -> None:
    init_db()
    httpd = ThreadingHTTPServer((HOST, PORT), AgendaHandler)
    print(f"Agenda draait op http://{HOST}:{PORT}")
    print("Stoppen kan met Ctrl+C.")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
