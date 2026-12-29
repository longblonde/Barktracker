"""Local animal-noise ordinance: settings, evaluation of logged barking against it, and
complaint-report assembly (by dog or by neighbor/household).

Most codes define the offence qualitatively ("habitually or
frequently"), so the numeric thresholds here are *documentation criteria* the user sets
to decide which incidents to highlight. They are not a legal determination.
"""
from __future__ import annotations

import copy
from collections import Counter, defaultdict
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

from .holidays import is_rest_day
from .i18n import language, note as _note, t
from .storage import NOT_BARK, Store


def N_(text: str) -> str:
    """Marks a text for translation without translating it yet (constants; translate with t() when shown)."""
    return text

THRESHOLDS = {
    "sustained_minutes": 10,     # incident at least this long counts as sustained barking
    "max_pause_seconds": 60,     # pauses up to this long don't break an incident
    "daily_minutes": 30,         # a day with at least this much barking counts as frequent
    "quiet_start": "22:00",
    "quiet_end": "07:00",
    "weekend_quiet": False,      # different quiet hours on Friday and Saturday nights
    "quiet_start_weekend": "23:00",
    "quiet_end_weekend": "09:00",
    "quiet_minutes": 5,          # incident overlapping quiet hours by this much is flagged
    "habitual_days": 3,          # this many qualifying days...
    "habitual_window_days": 7,   # ...within this many days marks a habitual pattern
}
GLOBAL_KEYS = ("quiet_start", "quiet_end", "max_pause_seconds", "weekend_quiet",
               "quiet_start_weekend", "quiet_end_weekend")                # shared by every rule
TIME_KEYS = ("quiet_start", "quiet_end", "quiet_start_weekend", "quiet_end_weekend")

# Rule types you can add on the Report page. "scope" says what a rule flags: one incident, or a day.
RULE_TYPES = {
    "sustained": {"label": N_("Sustained"), "scope": "incident", "params": {"minutes": 10},
                  "help": N_("One stretch of barking lasting this long")},
    "quiet_hours": {"label": N_("Quiet hours"), "scope": "incident", "params": {"minutes": 5},
                    "help": N_("This much barking during quiet hours")},
    "intermittent": {"label": N_("Intermittent"), "scope": "incident", "params": {"minutes": 30, "window_hours": 3},
                     "help": N_("This much barking in total, on and off, within a time window")},
    "frequent": {"label": N_("Frequent day"), "scope": "day", "params": {"minutes": 30},
                 "help": N_("This much barking in one day")},
    "habitual": {"label": N_("Habitual pattern"), "scope": "day", "params": {"days": 3, "window_days": 7},
                 "help": N_("Days that meet any other rule, this many times within a window")},
    "time_window": {"label": N_("Time window"), "scope": "incident",
                    "params": {"minutes": 1, "from_hour": 13, "to_hour": 15, "week_days": 7},
                    "help": N_("This much barking within certain hours of the day, such as a midday rest")},
    "rest_days": {"label": N_("Sundays and holidays"), "scope": "incident", "params": {"minutes": 1},
                  "help": N_("This much barking on a Sunday or a public holiday (Lower Saxony), all day")},
    "disturbed_night": {"label": N_("Disturbed night"), "scope": "day", "params": {"minutes": 1},
                        "help": N_("This much barking in total during one night's quiet hours")},
}
# limits for rule parameters that aren't just "zero or more": (type, key) -> (lowest, highest)
PARAM_LIMITS = {("time_window", "from_hour"): (0, 24), ("time_window", "to_hour"): (0, 24),
                ("time_window", "week_days"): (1, 7)}
# legacy threshold names <-> the default rule they belong to
_LEGACY = {"sustained_minutes": ("sustained", "minutes"), "quiet_minutes": ("quiet_hours", "minutes"),
           "daily_minutes": ("frequent", "minutes"), "habitual_days": ("habitual", "days"),
           "habitual_window_days": ("habitual", "window_days")}


def rules_from_thresholds(th: dict) -> list[dict]:
    out = []
    for rid in ("sustained", "quiet_hours", "frequent", "habitual"):
        rt = RULE_TYPES[rid]
        params = dict(rt["params"])
        for legacy, (r, k) in _LEGACY.items():
            if r == rid and legacy in th:
                params[k] = th[legacy]
        out.append({"id": rid, "type": rid, "label": rt["label"], "enabled": True, "params": params})
    return out


def thresholds_from(rules: list[dict], base: dict) -> dict:
    """The flat thresholds view (older API, dashboard quiet hours) of a rule list."""
    th = {k: base.get(k, THRESHOLDS[k]) for k in THRESHOLDS}
    for legacy, (rid, key) in _LEGACY.items():
        r = next((x for x in rules if x["type"] == rid and x.get("enabled", True)), None)
        if r is not None:
            th[legacy] = r["params"].get(key, th[legacy])
    return th


RULE_LABEL_MAX = 120          # longest rule title; the Report page limits the input field to the same number


def clean_rule(r: dict, taken: set[str]) -> dict:
    typ = r.get("type")
    if typ not in RULE_TYPES:
        raise ValueError(t("Unknown rule type: {typ}", typ=typ))
    rt = RULE_TYPES[typ]
    params = {}
    for k, dflt in rt["params"].items():
        v = float((r.get("params") or {}).get(k, dflt))
        if v < 0:
            raise ValueError(t("{k} must be zero or more", k=k))
        lo, hi = PARAM_LIMITS.get((typ, k), (0, None))
        if v < lo or hi is not None and v > hi:
            raise ValueError(t("{k} must be between {lo} and {hi}", k=k, lo=lo, hi=hi))
        params[k] = int(v) if v.is_integer() else v
    rid = str(r.get("id") or "").strip()
    if not rid or rid in taken:
        rid = typ if typ not in taken else next(f"{typ}_{n}" for n in range(2, 99) if f"{typ}_{n}" not in taken)
    taken.add(rid)
    label = str(r.get("label") or rt["label"]).strip()[:RULE_LABEL_MAX] or rt["label"]
    return {"id": rid, "type": typ, "label": label, "enabled": bool(r.get("enabled", True)), "params": params}

PRESETS: dict[str, dict] = {
    # Placeholder wording for a new install: pick a city preset or enter your own.
    "example": {
        "preset": "example",
        "jurisdiction": N_("City of Anytown, USA (example)"),
        "code_section": N_("Anytown Municipal Code § 0-0-0, Animal Noise (replace with your ordinance)"),
        "rule_text": N_("No person may keep an animal that habitually or frequently barks, howls or makes other "
                        "noise that disturbs the peace and quiet of the neighborhood."),
        "rule_note": N_("Example wording. Pick a city preset, or enter your local code section, the rule in "
                        "plain words, a link to the source and where to report. Many cities phrase it as "
                        "barking that is continuous for 10 minutes, or on and off for 30 minutes within "
                        "3 hours; add rules below to match yours."),
        "source_url": "",
        "penalty": N_("See your city code."),
        "contacts": [
            {"name": N_("Anytown Police non-emergency line (example)"), "phone": "555-555-0100"},
            {"name": N_("Anytown Animal Control (example)"), "phone": "555-555-0101"},
            {"name": N_("Anytown City Hall, code enforcement (example)"), "phone": "555-555-0102"},
        ],
        "thresholds": dict(THRESHOLDS),
    },
    "burnsville_mn": {
        "preset": "burnsville_mn",
        "jurisdiction": N_("City of Burnsville, Minnesota"),
        "code_section": N_("Burnsville City Code § 6-2-7, Obligation To Prevent Nuisances"),
        "rule_text": N_("No person may allow an animal they own or control to disturb the peace and quiet "
                        "of the City or become a public or private nuisance. It is a nuisance for an animal "
                        "to habitually or frequently make animal noises, including barking, crying, howling "
                        "or whimpering."),
        "rule_note": N_("Burnsville sets no minimum number of minutes and no animal-specific quiet hours. "
                        "The city also weighs factors such as noise and the nature of the neighborhood "
                        "(§ 6-2-20). The 10 PM to 7 AM window below mirrors the city's quiet hours for "
                        "construction and power equipment (§ 7-1-3)."),
        "source_url": "https://burnsville.municipalcodeonline.com/book?type=ordinances#name=6-2-7_Obligation_To_Prevent_Nuisances",
        "penalty": N_("See Burnsville City Code Chapter 1-4 (Penalty)."),
        "contacts": [
            {"name": N_("Burnsville Police non-emergency dispatch (noise complaints, 24/7)"), "phone": "952-322-2323"},
            {"name": N_("Burnsville Animal Control (American Boarding Kennels)"), "phone": "952-894-3647"},
            {"name": N_("Burnsville City Hall"), "phone": "952-895-4400"},
        ],
        "thresholds": dict(THRESHOLDS),
    },
}
PRESET_LABELS = {"example": N_("Generic placeholder"), "burnsville_mn": "Burnsville, MN"}   # show with t()
DEFAULT_PRESET = "example"
REPORTER_FIELDS = ("name", "address", "phone", "email", "recording")


PROVISION_LIMITS = {"title": 200, "text": 6000, "source_url": 500}     # more provisions: longest text per field
MAX_PROVISIONS = 20


def clean_provisions(items) -> list[dict]:
    """The extra provisions printed after the main one: [{title, text, source_url}], empty ones dropped."""
    if not isinstance(items, list):
        raise ValueError(t("The provisions must be a list"))
    out = []
    for p in items[:MAX_PROVISIONS]:
        c = {k: str((p or {}).get(k) or "").strip()[:n] for k, n in PROVISION_LIMITS.items()}
        if any(c.values()):
            out.append(c)
    return out


def _with_rules(o: dict) -> dict:
    o.setdefault("provisions", [])
    if not o.get("rules"):
        o["rules"] = rules_from_thresholds(o["thresholds"])
    o["thresholds"] = thresholds_from(o["rules"], o["thresholds"])
    return o


def default_ordinance() -> dict:
    return _with_rules(copy.deepcopy(PRESETS[DEFAULT_PRESET]))


def _raw_ordinance(store: Store) -> dict:
    saved = store.get_meta("ordinance") or {}
    base = copy.deepcopy(PRESETS[DEFAULT_PRESET])
    th = {**base["thresholds"], **(saved.get("thresholds") or {})}
    out = {**base, **saved, "thresholds": th}
    return _with_rules(out)


def localize_ordinance(o: dict) -> dict:
    """A copy with the preset wording and the default rule names in the active language. Text the user
    typed themselves is left alone (only exact preset texts have a translation)."""
    o = copy.deepcopy(o)
    for k in ("jurisdiction", "code_section", "rule_text", "rule_note", "penalty"):
        if isinstance(o.get(k), str):
            o[k] = t(o[k])
    for c in o.get("contacts") or []:
        if isinstance(c.get("name"), str):
            c["name"] = t(c["name"])
    for r in o.get("rules") or []:
        if isinstance(r.get("label"), str):
            r["label"] = t(r["label"])
    return o


def get_ordinance(store: Store) -> dict:
    """The saved rules, with preset wording shown in the active language."""
    return localize_ordinance(_raw_ordinance(store))


def save_ordinance(store: Store, data: dict) -> dict:
    if data.get("reset"):
        cur = _with_rules(copy.deepcopy(PRESETS[data.get("preset") or DEFAULT_PRESET]))
        store.set_meta("ordinance", cur)
        return cur
    cur = _raw_ordinance(store)
    allowed = {"preset", "jurisdiction", "code_section", "rule_text", "rule_note", "source_url",
               "penalty", "contacts"}
    for k in allowed & data.keys():
        cur[k] = data[k]
    if "provisions" in data:
        cur["provisions"] = clean_provisions(data["provisions"])
    if "rules" in data:
        taken: set[str] = set()
        cur["rules"] = [clean_rule(r, taken) for r in data["rules"]]
    if "thresholds" in data:
        th = cur["thresholds"]
        for k, v in data["thresholds"].items():
            if k not in th:
                continue
            if k in TIME_KEYS:
                _parse_hhmm(v)   # validates
                th[k] = v
                continue
            if k == "weekend_quiet":
                th[k] = bool(v)
                continue
            v = float(v)
            if v < 0:
                raise ValueError(t("{k} must be zero or more", k=k))
            v = int(v) if float(v).is_integer() else v
            th[k] = v
            if k in _LEGACY:                     # the old names edit the matching default rule
                rid, key = _LEGACY[k]
                for r in cur["rules"]:
                    if r["type"] == rid:
                        r["params"][key] = v
                        break
    cur["thresholds"] = thresholds_from(cur["rules"], cur["thresholds"])
    store.set_meta("ordinance", cur)
    return cur


def get_reporter(store: Store) -> dict:
    r = store.get_meta("reporter") or {}
    return {k: r.get(k, "") for k in REPORTER_FIELDS}


def save_reporter(store: Store, data: dict) -> dict:
    r = {k: str(data.get(k, "") or "").strip() for k in REPORTER_FIELDS}
    store.set_meta("reporter", r)
    return r


def _parse_hhmm(s: str) -> dtime:
    hh, mm = str(s).split(":")
    return dtime(int(hh), int(mm))


# --------------------------------------------------------------------------- evaluation
class Clock:
    def __init__(self, tz: str | None):
        self.tz = ZoneInfo(tz) if tz else None

    def dt(self, ts: float) -> datetime:
        return datetime.fromtimestamp(ts, self.tz) if self.tz else datetime.fromtimestamp(ts)

    def day_start(self, d: date) -> float:
        dt = datetime(d.year, d.month, d.day, tzinfo=self.tz) if self.tz else datetime(d.year, d.month, d.day)
        return dt.timestamp()

    def at(self, d: date, t: dtime) -> float:
        """The timestamp of a wall-clock time on a day (right across daylight-saving changes)."""
        dt = datetime(d.year, d.month, d.day, t.hour, t.minute, tzinfo=self.tz) if self.tz else \
            datetime(d.year, d.month, d.day, t.hour, t.minute)
        return dt.timestamp()

    def tzname(self) -> str:
        return str(self.tz) if self.tz else (datetime.now().astimezone().tzname() or t("local time"))


def is_weekend_night(d: date, overnight: bool) -> bool:
    """Which windows use the weekend times: Friday and Saturday nights for a window that runs past
    midnight (it's named by the evening it starts), Saturday and Sunday for one within a day."""
    return d.weekday() in ((4, 5) if overnight else (5, 6))


def quiet_window(th: dict, d: date) -> tuple[dtime, dtime]:
    """Start and end of the quiet hours that begin on day d."""
    qs, qe = _parse_hhmm(th["quiet_start"]), _parse_hhmm(th["quiet_end"])
    if th.get("weekend_quiet"):
        ws, we = _parse_hhmm(th["quiet_start_weekend"]), _parse_hhmm(th["quiet_end_weekend"])
        if is_weekend_night(d, ws > we):
            return ws, we
    return qs, qe


def quiet_spans(t0: float, t1: float, th: dict, clock: Clock) -> list[tuple[float, float]]:
    """Every quiet-hours stretch overlapping [t0, t1], as timestamps (handles midnight and DST)."""
    out = []
    d, last = clock.dt(t0).date() - timedelta(days=1), clock.dt(t1).date()
    while d <= last:
        qs, qe = quiet_window(th, d)
        if qs != qe:
            a = clock.at(d, qs)
            b = clock.at(d if qe > qs else d + timedelta(days=1), qe)
            if b > t0 and a < t1:
                out.append((a, b))
        d += timedelta(days=1)
    return out


def in_quiet_hours(ts: float, th: dict, clock: Clock) -> bool:
    return any(a <= ts < b for a, b in quiet_spans(ts, ts + 1, th, clock))


def quiet_week(th: dict) -> list[tuple[int, int]]:
    """Quiet hours as minutes of a week (Monday 00:00 = 0), for the weekday-by-hour heatmap."""
    ref = date(2024, 1, 1)                      # a Monday
    out = []
    for k in range(7):
        qs, qe = quiet_window(th, ref + timedelta(days=k))
        if qs == qe:
            continue
        a = k * 1440 + qs.hour * 60 + qs.minute
        dur = (qe.hour * 60 + qe.minute - qs.hour * 60 - qs.minute) % 1440
        b = a + dur
        if b <= 10080:
            out.append((a, b))
        else:                                    # Sunday night runs into Monday morning
            out += [(a, 10080), (0, b - 10080)]
    return out


def quiet_overlap(start: float, end: float, th: dict, clock: Clock) -> float:
    """Seconds of [start, end] that fall inside quiet hours (window may cross midnight)."""
    return sum(max(0.0, min(end, b) - max(start, a)) for a, b in quiet_spans(start, end, th, clock))


def _hour_ts(clock: Clock, d: date, hour: int) -> float:
    """The timestamp of a whole hour of day d (24 means midnight at the end of the day)."""
    return clock.at(d + timedelta(days=hour // 24), dtime(hour % 24, 0))


def window_overlap(start: float, end: float, p: dict, clock: Clock) -> float:
    """Seconds of [start, end] inside the daily time window of a "Time window" rule (from_hour to to_hour,
    on the first week_days days of the week from Monday; a window like 22 to 6 runs past midnight)."""
    fh, th_, n = int(p["from_hour"]), int(p["to_hour"]), int(p.get("week_days", 7))
    if fh == th_:
        return 0.0
    total = 0.0
    d, last = clock.dt(start).date() - timedelta(days=1), clock.dt(end).date()
    while d <= last:
        if d.weekday() < n:
            a = _hour_ts(clock, d, fh)
            b = _hour_ts(clock, d, th_) if th_ > fh else _hour_ts(clock, d + timedelta(days=1), th_)
            total += max(0.0, min(end, b) - max(start, a))
        d += timedelta(days=1)
    return total


def rest_day_overlap(start: float, end: float, clock: Clock) -> float:
    """Seconds of [start, end] that fall on a Sunday or a public holiday."""
    total = 0.0
    d, last = clock.dt(start).date(), clock.dt(end).date()
    while d <= last:
        if is_rest_day(d):
            total += max(0.0, min(end, clock.day_start(d + timedelta(days=1))) - max(start, clock.day_start(d)))
        d += timedelta(days=1)
    return total


def night_seconds(incidents: list[dict], th: dict, d: date, clock: Clock) -> float:
    """Barking in total during the quiet hours that begin on day d (a night belongs to the evening it starts)."""
    qs, qe = quiet_window(th, d)
    if qs == qe:
        return 0.0
    a = clock.at(d, qs)
    b = clock.at(d if qe > qs else d + timedelta(days=1), qe)
    return sum(max(0.0, min(i["end_ts"], b) - max(i["start_ts"], a)) for i in incidents)


def build_incidents(episodes: list[dict], th: dict, clock: Clock, rules: list[dict] | None = None) -> list[dict]:
    """Merge episodes separated by short pauses into incidents and flag them by the incident rules."""
    rules = [r for r in (rules or rules_from_thresholds(th)) if r.get("enabled", True)]
    pause = float(th["max_pause_seconds"])
    out: list[dict] = []
    for e in sorted(episodes, key=lambda x: x["start_ts"]):
        if out and e["start_ts"] - out[-1]["end_ts"] <= pause:
            inc = out[-1]
            inc["end_ts"] = max(inc["end_ts"], e["end_ts"])
            inc["episodes"].append(e)
        else:
            out.append({"start_ts": e["start_ts"], "end_ts": e["end_ts"], "episodes": [e]})
    for i, inc in enumerate(out, 1):
        eps = inc["episodes"]
        inc["duration"] = max(0.0, inc["end_ts"] - inc["start_ts"])
        inc["barks"] = sum(e["bark_count"] for e in eps)
        inc["subject_barks"] = sum(e.get("subject_barks", e["bark_count"]) for e in eps)
        inc["quiet_seconds"] = quiet_overlap(inc["start_ts"], inc["end_ts"], th, clock)
        inc["date"] = clock.dt(inc["start_ts"]).date().isoformat()
    for inc in out:
        flags = []
        for r in rules:
            p = r["params"]
            if r["type"] == "sustained" and inc["duration"] >= p["minutes"] * 60:
                flags.append(r["id"])
            elif r["type"] == "quiet_hours" and inc["quiet_seconds"] > 0 and inc["quiet_seconds"] >= p["minutes"] * 60:
                flags.append(r["id"])
            elif r["type"] == "time_window" and p["minutes"] > 0:
                if window_overlap(inc["start_ts"], inc["end_ts"], p, clock) >= p["minutes"] * 60:
                    flags.append(r["id"])
            elif r["type"] == "rest_days" and p["minutes"] > 0:
                if rest_day_overlap(inc["start_ts"], inc["end_ts"], clock) >= p["minutes"] * 60:
                    flags.append(r["id"])
            elif r["type"] == "intermittent":
                lo = inc["end_ts"] - p["window_hours"] * 3600
                total = sum(min(o["end_ts"], inc["end_ts"]) - max(o["start_ts"], lo)
                            for o in out if o["end_ts"] > lo and o["start_ts"] <= inc["end_ts"])
                if total >= p["minutes"] * 60 and p["minutes"] > 0:
                    flags.append(r["id"])
        inc["flags"] = flags
    return out


def flag_days(incidents: list[dict], th: dict, d0: date, d1: date,
              rules: list[dict] | None = None, clock: Clock | None = None) -> dict[str, dict]:
    """Per-day totals plus the day rules' flags (frequent days, habitual patterns)."""
    rules = [r for r in (rules or rules_from_thresholds(th)) if r.get("enabled", True)]
    days: dict[str, dict] = {}
    d = d0
    while d <= d1:
        days[d.isoformat()] = {"date": d.isoformat(), "incidents": 0, "seconds": 0.0, "barks": 0,
                               "quiet_seconds": 0.0, "night_seconds": 0.0, "flags": [], "flagged_incidents": 0}
        d += timedelta(days=1)
    for inc in incidents:
        day = days.get(inc["date"])
        if not day:
            continue
        day["incidents"] += 1
        day["seconds"] += inc["duration"]
        day["barks"] += inc["subject_barks"]
        day["quiet_seconds"] += inc["quiet_seconds"]
        if inc["flags"]:
            day["flagged_incidents"] += 1
    for day in days.values():
        day["day_seconds"] = max(0.0, day["seconds"] - day["quiet_seconds"])      # barking outside quiet hours
        if clock is not None:
            day["night_seconds"] = night_seconds(incidents, th, date.fromisoformat(day["date"]), clock)
        for r in rules:
            if r["type"] == "frequent" and day["seconds"] > 0 and day["seconds"] >= r["params"]["minutes"] * 60:
                day["flags"].append(r["id"])
            elif r["type"] == "disturbed_night" and day["night_seconds"] > 0 \
                    and day["night_seconds"] >= r["params"]["minutes"] * 60:
                day["flags"].append(r["id"])
        day["qualifying"] = bool(day["flags"] or day["flagged_incidents"])
    keys = sorted(days)
    for r in rules:
        if r["type"] != "habitual":
            continue
        win, need = int(r["params"]["window_days"]), int(r["params"]["days"])
        hits = []
        for i, k in enumerate(keys):
            if not days[k]["qualifying"] or need <= 0:
                continue
            # habitual if any window containing this day has >= need qualifying days
            for s in range(max(0, i - win + 1), i + 1):
                window = keys[s:s + win]
                if sum(days[w]["qualifying"] for w in window) >= need:
                    hits.append(k)
                    break
        for k in hits:
            days[k]["flags"].append(r["id"])
    return days


FLAG_LABELS = {
    "sustained": N_("Sustained"),
    "quiet_hours": N_("Quiet hours"),
    "frequent": N_("Frequent day"),
    "habitual": N_("Habitual pattern"),
}


def describe_rule(r: dict, th: dict) -> str:
    p = r["params"]
    typ = r["type"]
    if typ == "sustained":
        return t("barking lasting {minutes} min or more, with no break longer than {pause} s",
                 minutes=p["minutes"], pause=th["max_pause_seconds"])
    if typ == "quiet_hours":
        return t("at least {minutes} min of barking during quiet hours, {quiet}",
                 minutes=p["minutes"], quiet=quiet_text(th))
    if typ == "intermittent":
        return t("{minutes} min or more of barking, on and off, within {hours} hours",
                 minutes=p["minutes"], hours=p["window_hours"])
    if typ == "frequent":
        return t("{minutes} min or more of barking in one day", minutes=p["minutes"])
    if typ == "habitual":
        return t("{days} or more days meeting a rule within {window} days",
                 days=p["days"], window=p["window_days"])
    if typ == "time_window":
        days = {7: t("every day"), 6: t("Monday to Saturday"), 5: t("Monday to Friday")}.get(
            int(p["week_days"]), t("the first {n} days of the week", n=int(p["week_days"])))
        return t("at least {minutes} min of barking between {start} and {end}, {days}", minutes=p["minutes"],
                 start=_fmt12(f"{int(p['from_hour']) % 24:02d}:00"), end=_fmt12(f"{int(p['to_hour']) % 24:02d}:00"),
                 days=days)
    if typ == "rest_days":
        return t("at least {minutes} min of barking on a Sunday or public holiday (Lower Saxony), all day",
                 minutes=p["minutes"])
    if typ == "disturbed_night":
        return t("at least {minutes} min of barking in total during one night's quiet hours, {quiet}",
                 minutes=p["minutes"], quiet=quiet_text(th))
    raise KeyError(typ)


def describe_rules(o: dict) -> dict[str, str]:
    return {r["id"]: describe_rule(r, o["thresholds"]) for r in o["rules"] if r.get("enabled", True)}


def rule_labels(o: dict) -> dict[str, str]:
    return {**{k: t(v) for k, v in FLAG_LABELS.items()}, **{r["id"]: t(r["label"]) for r in o["rules"]}}


def describe_thresholds(th: dict) -> dict[str, str]:
    quiet = t("at least {minutes} min of barking between {start} and {end}",
              minutes=th["quiet_minutes"], start=_fmt12(th["quiet_start"]), end=_fmt12(th["quiet_end"]))
    if th.get("weekend_quiet"):
        quiet += " (" + _weekend_text(th) + ")"
    return {
        "sustained": t("barking lasting {minutes} min or more, with no break longer than {pause} s",
                       minutes=th["sustained_minutes"], pause=th["max_pause_seconds"]),
        "quiet_hours": quiet,
        "frequent": t("{minutes} min or more of barking in one day", minutes=th["daily_minutes"]),
        "habitual": t("{days} or more days meeting a criterion within {window} days",
                      days=th["habitual_days"], window=th["habitual_window_days"]),
    }


def _weekend_text(th: dict) -> str:
    """The weekend quiet hours as a sentence part, without the parentheses."""
    ws, we = _parse_hhmm(th["quiet_start_weekend"]), _parse_hhmm(th["quiet_end_weekend"])
    start, end = _fmt12(th["quiet_start_weekend"]), _fmt12(th["quiet_end_weekend"])
    if ws > we:
        return t("{start} to {end} on Friday and Saturday nights", start=start, end=end)
    return t("{start} to {end} on Saturdays and Sundays", start=start, end=end)


def quiet_text(th: dict) -> str:
    base = t("{start} to {end}", start=_fmt12(th["quiet_start"]), end=_fmt12(th["quiet_end"]))
    if not th.get("weekend_quiet"):
        return base
    return f"{base} ({_weekend_text(th)})"


def _fmt12(hhmm: str) -> str:
    """A time of day as the clock reads in the active language (3:05 PM in English, 15:05 in German)."""
    t_ = _parse_hhmm(hhmm)
    if language() == "de":
        return f"{t_.hour:02d}:{t_.minute:02d}"
    h = t_.hour % 12 or 12
    return f"{h}:{t_.minute:02d} {'AM' if t_.hour < 12 else 'PM'}"


clock_text = _fmt12          # public name: "22:00" -> "10:00 PM" / "22:00"

_WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def weekday_short(d: date | datetime) -> str:
    """Short weekday name in the active language, independent of the system locale (Mon / Mo)."""
    if language() == "de":
        return _WEEKDAYS_DE[d.weekday()]
    return d.strftime("%a")


def fmt_clock(dt: datetime, seconds: bool = True) -> str:
    """Time of day of a datetime: "3:05:09 PM" in English, "15:05:09" in German."""
    if language() == "de":
        return dt.strftime("%H:%M:%S" if seconds else "%H:%M")
    return dt.strftime("%I:%M:%S %p" if seconds else "%I:%M %p").lstrip("0")


def fmt_date(d: date | datetime | str) -> str:
    """A date: 2026-10-30 in English (as before), 30.10.2026 in German."""
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    if language() == "de":
        return d.strftime("%d.%m.%Y")
    return d.isoformat() if not isinstance(d, datetime) else d.date().isoformat()


# --------------------------------------------------------------------------- report
def subject_options(store: Store) -> dict:
    dogs = store.dogs()
    households: dict[str, list] = defaultdict(list)
    for d in dogs:
        key = (d.get("address") or "").strip()
        if key:
            households[key].append(d)
    return {"dogs": dogs,
            "neighbors": [{"address": a, "owner": next((d["owner"] for d in ds if d.get("owner")), ""),
                           "dogs": ds} for a, ds in sorted(households.items())]}


def build_report(store: Store, tz: str | None, d0: date, d1: date, dog_id: int | None = None,
                 address: str | None = None, confirmed_only: bool = False,
                 flagged_only: bool = False) -> dict:
    clock = Clock(tz)
    ordn = get_ordinance(store)
    th = ordn["thresholds"]
    t0, t1 = clock.day_start(d0), clock.day_start(d1 + timedelta(days=1))
    dogs = {d["id"]: d for d in store.dogs()}

    if dog_id is not None:
        subject_dogs = [dogs[dog_id]] if dog_id in dogs else []
        subject = {"kind": "dog", "title": subject_dogs[0]["name"] if subject_dogs else t("Unknown dog")}
    elif address:
        subject_dogs = [d for d in dogs.values() if (d.get("address") or "").strip() == address.strip()]
        subject = {"kind": "neighbor", "title": address.strip()}
    else:
        subject_dogs = []
        subject = {"kind": "all", "title": t("All barking")}
    ids = {d["id"] for d in subject_dogs}
    if subject_dogs:
        subject["owner"] = next((d.get("owner") for d in subject_dogs if d.get("owner")), "")
        subject["address"] = next((d.get("address") for d in subject_dogs if d.get("address")), "")
        subject["dogs"] = [{"name": d["name"], "description": d.get("description") or ""} for d in subject_dogs]

    episodes = store.episodes_between(t0, t1)
    rows = store.q(
        "SELECT b.episode_id, b.label_dog_id, b.pred_dog_id FROM barks b JOIN episodes e ON e.id=b.episode_id"
        " WHERE e.start_ts < ? AND e.end_ts >= ? AND e.false_positive=0", (t1, t0))
    per_ep: dict[int, dict] = defaultdict(lambda: {"confirmed": 0, "auto": 0, "dogs": Counter()})
    for r in rows:
        d = r["label_dog_id"] if r["label_dog_id"] is not None else r["pred_dog_id"]
        if d == -1:              # marked "Unknown dog": a bark, credited to nobody
            d = None
        if d == NOT_BARK:
            continue
        info = per_ep[r["episode_id"]]
        info["dogs"][d] += 1
        if ids and d in ids:
            info["confirmed" if r["label_dog_id"] is not None else "auto"] += 1

    selected = []
    for e in episodes:
        info = per_ep.get(e["id"])
        if info is None or not sum(info["dogs"].values()):
            continue
        if ids:
            n = info["confirmed"] + (0 if confirmed_only else info["auto"])
            if n == 0:
                continue
            e = {**e, "subject_barks": n, "confirmed": info["confirmed"], "auto": info["auto"]}
        else:
            e = {**e, "subject_barks": sum(info["dogs"].values())}
        e["dog_names"] = {(dogs[k]["name"] if k in dogs else t("Unidentified")): v
                          for k, v in info["dogs"].most_common()}
        selected.append(e)

    rules = [r for r in ordn["rules"] if r.get("enabled", True)]
    inc_rules = [r["id"] for r in rules if RULE_TYPES[r["type"]]["scope"] == "incident"]
    day_rules = [r["id"] for r in rules if RULE_TYPES[r["type"]]["scope"] == "day"]
    incidents = build_incidents(selected, th, clock, rules)
    days = flag_days(incidents, th, d0, d1, rules, clock)
    for inc in incidents:
        inc["day_flags"] = list(days.get(inc["date"], {}).get("flags", []))
    if flagged_only:   # incidents that themselves meet a criterion (sustained / quiet hours)
        incidents = [i for i in incidents if i["flags"]]
    for n, inc in enumerate(incidents, 1):
        inc["number"] = n

    day_list = [d for d in sorted(days.values(), key=lambda x: x["date"])]
    active = [d for d in day_list if d["incidents"]]
    longest = max(incidents, key=lambda i: i["duration"], default=None)
    summary = {
        "days_in_period": len(day_list),
        "days_with_barking": len(active),
        "incidents": len(incidents),
        "total_seconds": sum(i["duration"] for i in incidents),
        "barks": sum(i["subject_barks"] for i in incidents),
        "flag_counts": {f: sum(1 for i in incidents if f in i["flags"]) for f in inc_rules},
        "flagged_incidents": sum(1 for i in incidents if i["flags"]),
        "days_flagged": {f: sum(1 for d in day_list if f in d["flags"]) for f in day_rules},
        "quiet_incidents": sum(1 for i in incidents if i["quiet_seconds"] > 0),
        "quiet_seconds": sum(d["quiet_seconds"] for d in day_list),
        "day_seconds": sum(d["day_seconds"] for d in day_list),
        "nights": _nights_summary(day_list, [r["id"] for r in rules if r["type"] == "disturbed_night"]),
        "longest": {"start_ts": longest["start_ts"], "duration": longest["duration"]} if longest else None,
    }
    return {
        "generated_ts": datetime.now().timestamp(),
        "timezone": clock.tzname(),
        "period": {"from": d0.isoformat(), "to": d1.isoformat()},
        "subject": subject, "confirmed_only": confirmed_only, "flagged_only": flagged_only,
        "ordinance": ordn, "criteria": describe_rules(ordn), "flag_labels": rule_labels(ordn),
        "rule_scopes": {r["id"]: RULE_TYPES[r["type"]]["scope"] for r in rules},
        "reporter": get_reporter(store),
        "summary": summary, "days": day_list,
        "incidents": [_incident_out(i, clock) for i in incidents],
    }


def _nights_summary(day_list: list[dict], rule_ids: list[str]) -> dict:
    """Nights with barking (a night belongs to the evening it starts), how many met the "Disturbed night"
    rule (None without such a rule), and the same per calendar week."""
    nights = [{"date": d["date"], "seconds": round(d["night_seconds"], 1),
               "disturbed": any(f in d["flags"] for f in rule_ids)} for d in day_list if d["night_seconds"] > 0]
    weeks: dict[str, dict] = {}
    for n in nights:
        d = date.fromisoformat(n["date"])
        monday = (d - timedelta(days=d.weekday())).isoformat()
        w = weeks.setdefault(monday, {"week_start": monday, "nights": 0, "disturbed": 0, "seconds": 0.0})
        w["nights"] += 1
        w["disturbed"] += 1 if n["disturbed"] else 0
        w["seconds"] += n["seconds"]
    return {"list": nights, "with_barking": len(nights), "seconds": round(sum(n["seconds"] for n in nights), 1),
            "disturbed": sum(1 for n in nights if n["disturbed"]) if rule_ids else None,
            "weeks": [weeks[k] for k in sorted(weeks)]}


def _incident_out(inc: dict, clock: Clock) -> dict:
    s, e = clock.dt(inc["start_ts"]), clock.dt(inc["end_ts"])
    eps = inc["episodes"]
    names: Counter = Counter()
    for ep in eps:
        names.update(ep.get("dog_names", {}))
    confirmed = sum(ep.get("confirmed", 0) for ep in eps)
    auto = sum(ep.get("auto", 0) for ep in eps)
    notes = "; ".join(dict.fromkeys(_note(ep["note"]) for ep in eps if ep.get("note")))   # each note once
    return {
        "number": inc["number"], "date": inc["date"], "weekday": weekday_short(s),
        "start_ts": inc["start_ts"], "end_ts": inc["end_ts"],
        "start": fmt_clock(s), "end": fmt_clock(e),
        "duration": round(inc["duration"], 1), "barks": inc["barks"], "subject_barks": inc["subject_barks"],
        "quiet_seconds": round(inc["quiet_seconds"], 1),
        "flags": inc["flags"], "day_flags": inc["day_flags"], "dogs": dict(names.most_common()),
        "identified": ("confirmed" if confirmed and not auto else
                       "automatic" if auto and not confirmed else
                       "mixed" if confirmed and auto else ""),
        "episode_ids": [ep["id"] for ep in eps],
        "clips": [ep["clip_path"].rsplit("/", 1)[-1] for ep in eps if ep.get("clip_path")],
        "notes": notes,
    }


def fmt_dur(s: float) -> str:
    s = int(round(s))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


def episode_flags(store: Store, tz: str | None, start_ts: float, end_ts: float) -> dict:
    """For alerts: does the barking that just ended meet a rule, and did it touch quiet hours?"""
    clock = Clock(tz)
    o = get_ordinance(store)
    th, rules = o["thresholds"], [r for r in o["rules"] if r.get("enabled", True)]
    look = max([r["params"].get("window_hours", 0) * 3600 for r in rules] + [3600])
    eps = [dict(e, subject_barks=e["bark_count"]) for e in store.episodes_between(end_ts - look, end_ts + 1)
           if not e["false_positive"]]
    incs = build_incidents(eps, th, clock, rules)
    mine = next((i for i in incs if i["start_ts"] <= start_ts <= i["end_ts"] + 1), None)
    return {"flags": mine["flags"] if mine else [],
            "quiet": quiet_overlap(start_ts, max(end_ts, start_ts + 0.5), th, clock) > 0}
