"""Alerts to other apps when barking ends: a list of destinations, each with its own conditions.

Stored in the database (meta "alerts"). The single webhook of older versions (notify.webhook_url
in config.yaml or the dashboard) becomes the first destination the first time this runs.

Kinds and what they receive:
  webhook   POST of the full JSON (Home Assistant webhooks, Node-RED, your own script)
  ntfy      POST of the message as plain text, with Title/Tags headers (ntfy.sh or self-hosted)
  discord   POST {"content": message} to a Discord channel webhook
  slack     POST {"text": message} to a Slack incoming webhook
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
import urllib.request

from .i18n import language, t

log = logging.getLogger(__name__)


def N_(text: str) -> str:
    """Marks a text for translation without translating it yet (constants; translate with t() when shown)."""
    return text

META = "alerts"
KINDS = {"webhook": "Webhook (JSON)", "ntfy": "ntfy", "discord": "Discord", "slack": "Slack"}
WHEN = {"episode": N_("When a clip ends"), "criteria": N_("When a clip ends and meets a report rule"),
        "ongoing": N_("While barking, after a while"), "daily": N_("Daily summary"), "weekly": N_("Weekly summary")}
WEEKDAYS = [N_("Monday"), N_("Tuesday"), N_("Wednesday"), N_("Thursday"), N_("Friday"), N_("Saturday"), N_("Sunday")]
# WHEN and WEEKDAYS hold the English keys: show them through t() (or when_labels() / weekday_names()).


def when_labels() -> dict[str, str]:
    return {k: t(v) for k, v in WHEN.items()}


def weekday_names() -> list[str]:
    return [t(v) for v in WEEKDAYS]


def _num(x: float, digits: int = 0) -> str:
    s = f"{x:.{digits}f}"
    return s.replace(".", ",") if language() == "de" else s


def _unknown(k: str) -> str:
    return t("Unidentified") if k in ("u", "None") else t("unknown")


def _blank(**kw) -> dict:
    d = {"id": secrets.token_hex(4), "name": "", "kind": "webhook", "url": "", "enabled": True,
         "when": "episode", "min_seconds": 30.0, "quiet_hours_only": False, "dogs": [],
         "minutes": 5.0, "at": "08:00", "weekday": 0}
    d.update(kw)
    return d


def load(store, cfg=None) -> list[dict]:
    items = store.get_meta(META)
    if items is None:                   # first run: carry over the old single webhook
        items = []
        url = None
        saved = store.get_meta("app_settings") or {}
        url = saved.get("notify.webhook_url") or (cfg.notify.webhook_url if cfg else None)
        if url:
            mins = saved.get("notify.min_duration", cfg.notify.min_duration if cfg else 30.0)
            items.append(_blank(name="Webhook", kind="ntfy" if "ntfy" in url else "webhook", url=url,
                                min_seconds=float(mins)))
        store.set_meta(META, items)
    return [{**_blank(), **i} for i in items]


def clean(item: dict) -> dict:
    d = _blank(**{k: v for k, v in item.items() if k in _blank()})
    d["name"] = str(d["name"] or "").strip()[:60] or KINDS.get(d["kind"], t("Alert"))
    if d["kind"] not in KINDS:
        raise ValueError(t("Unknown alert type"))
    d["url"] = str(d["url"] or "").strip()
    if not d["url"].startswith(("http://", "https://")):
        raise ValueError(t("The address must start with http:// or https://"))
    if d["when"] not in WHEN:
        raise ValueError(t("Unknown alert condition"))
    d["min_seconds"] = max(0.0, float(d["min_seconds"] or 0))
    d["minutes"] = max(0.5, float(d["minutes"] or 5))
    try:
        hh, mm = str(d["at"]).split(":")
        d["at"] = f"{int(hh):02d}:{int(mm):02d}"
        if not (0 <= int(hh) < 24 and 0 <= int(mm) < 60):
            raise ValueError
    except ValueError:
        raise ValueError(t("The time looks like 08:00")) from None
    d["weekday"] = int(d["weekday"]) % 7
    d["enabled"] = bool(d["enabled"])
    d["quiet_hours_only"] = bool(d["quiet_hours_only"])
    d["dogs"] = [int(x) for x in (d["dogs"] or [])]
    return d


def save(store, items: list[dict]) -> list[dict]:
    out = [clean(i) for i in items]
    store.set_meta(META, out)
    return out


def message(ep: dict, dog_names: dict[str, str]) -> tuple[str, dict]:
    dogs = {dog_names.get(k, _unknown(k)): v
            for k, v in (ep.get("dogs") or {}).items() if k != "0"}
    mins = ep["duration"] / 60
    length = t("{n} s", n=_num(ep["duration"])) if ep["duration"] < 90 else t("{n} min", n=_num(mins, 1))
    text = t("Barking for {length} ({barks} barks)", length=length, barks=ep["barks"]) + \
        (f": {', '.join(dogs)}" if dogs else "")
    return text, dogs


def matches(item: dict, ep: dict, ctx: dict) -> bool:
    if not item.get("enabled", True) or item.get("when", "episode") not in ("episode", "criteria"):
        return False
    if ep["duration"] < item.get("min_seconds", 0):
        return False
    if item.get("quiet_hours_only") and not ctx.get("quiet"):
        return False
    if item.get("when") == "criteria" and not ctx.get("flags"):
        return False
    want = {str(x) for x in item.get("dogs") or []}
    if want and not want & set((ep.get("dogs") or {}).keys()):
        return False
    return True


def send(item: dict, payload: dict, text: str, title: str = "BarkTracker") -> None:
    kind = item["kind"]
    headers = {"Content-Type": "application/json"}
    if kind == "ntfy":
        data = text.encode()
        headers = {"Content-Type": "text/plain; charset=utf-8", "Title": title, "Tags": "dog"}
    elif kind == "discord":
        data = json.dumps({"content": f"**{title}**: {text}"}).encode()
    elif kind == "slack":
        data = json.dumps({"text": f"*{title}*: {text}"}).encode()
    else:
        data = json.dumps({**payload, "message": text, "title": title}).encode()
    req = urllib.request.Request(item["url"], data=data, headers=headers, method="POST")
    urllib.request.urlopen(req, timeout=10).read()


def dispatch(store, cfg, ep: dict, ctx: dict) -> int:
    """Send this finished episode to every destination whose conditions it meets (in the background)."""
    items = [i for i in load(store, cfg) if matches(i, ep, ctx)]
    if not items:
        return 0
    names = {str(d["id"]): d["name"] for d in store.dogs()}
    text, dogs = message(ep, names)
    payload = {**ep, "dogs": dogs, "flags": ctx.get("flags", []), "quiet_hours": bool(ctx.get("quiet"))}

    def go():
        for i in items:
            try:
                send(i, payload, text)
                _record(store, i["id"], None)
            except Exception as e:  # noqa: BLE001
                log.warning("Alert %s failed: %s", i.get("name"), e)
                _record(store, i["id"], f"{type(e).__name__}: {e}")
    threading.Thread(target=go, name="alerts", daemon=True).start()
    return len(items)


def _record(store, aid: str, error: str | None) -> None:
    st = store.get_meta("alerts_status") or {}
    st[aid] = {**(st.get(aid) or {}), "ts": time.time(), "error": error}
    store.set_meta("alerts_status", st)


def status(store) -> dict:
    return store.get_meta("alerts_status") or {}


def test(item: dict) -> None:
    """Send a sample alert right away (raises if it fails)."""
    item = clean(item)
    send(item, {"test": True, "duration": 42, "barks": 17, "dogs": {"Rex": 17}},
         t("Test from BarkTracker: barking for 42 s (17 barks): Rex"))


# ---- alerts that aren't about a finished clip -------------------------------------------------------
def _dogs_ok(item: dict, dogs: dict) -> bool:
    want = {str(x) for x in item.get("dogs") or []}
    return not want or bool(want & set(dogs.keys()))


def _fire(store, items: list[dict], payload: dict, text: str, title: str) -> None:
    def go():
        for i in items:
            try:
                send(i, payload, text, title)
                _record(store, i["id"], None)
            except Exception as e:  # noqa: BLE001
                log.warning("Alert %s failed: %s", i.get("name"), e)
                _record(store, i["id"], f"{type(e).__name__}: {e}")
    threading.Thread(target=go, name="alerts", daemon=True).start()


def check_ongoing(store, cfg, ep, sent: set, now: float | None = None) -> int:
    """"Still barking after N minutes": once per clip and destination, while the clip is open."""
    if ep is None:
        return 0
    now = now or time.time()
    mins = (now - ep.start_ts) / 60
    dogs = {str(k): v for k, v in (ep.dogs or {}).items() if k not in (0, "0")}
    items = [i for i in load(store, cfg) if i.get("enabled") and i.get("when") == "ongoing"
             and mins >= i["minutes"] and (i["id"], ep.id) not in sent and _dogs_ok(i, dogs)]
    if items:
        from . import ordinance as O
        if any(i.get("quiet_hours_only") for i in items):
            quiet = O.in_quiet_hours(now, O.get_ordinance(store)["thresholds"], O.Clock(cfg.timezone))
            items = [i for i in items if quiet or not i.get("quiet_hours_only")]
    for i in items:
        sent.add((i["id"], ep.id))
    if not items:
        return 0
    names = {str(d["id"]): d["name"] for d in store.dogs()}
    who = [names.get(k, _unknown(k)) for k in dogs]
    text = t("Still barking: {minutes} min so far ({barks} barks)", minutes=_num(mins), barks=ep.barks) + \
        (f": {', '.join(who)}" if who else "")
    _fire(store, items, {"episode_id": ep.id, "start_ts": ep.start_ts, "minutes": round(mins, 1),
                         "barks": ep.barks, "dogs": who, "ongoing": True}, text, t("BarkTracker: still barking"))
    return len(items)


def summary(store, cfg, t0: float, t1: float, dogs: list[int] | None = None) -> tuple[str, dict]:
    """Plain-language summary of barking between t0 and t1 (optionally only some dogs)."""
    from . import ordinance as O
    want = {int(x) for x in dogs or []}
    names = {d["id"]: d["name"] for d in store.dogs()}
    eps = store.episodes_between(t0, t1)
    per: dict = {}
    for r in store.bark_dogs_between(t0, t1):
        if r["dog_id"] == 0:
            continue
        per.setdefault(r["episode_id"], {})[r["dog_id"]] = per.get(r["episode_id"], {}).get(r["dog_id"], 0) + r["n"]
    total, longest, by_dog, n = 0.0, 0.0, {}, 0
    keep = []
    for e in eps:
        split = per.get(e["id"], {})
        tot = sum(split.values()) or 1
        share = sum(v for k, v in split.items() if k in want) / tot if want else 1.0
        if share <= 0:
            continue
        dur = max(0.0, e["end_ts"] - e["start_ts"]) * share
        n += 1
        total += dur
        longest = max(longest, dur)
        keep.append({**e, "subject_barks": e["bark_count"]})
        for k, v in split.items():
            if not want or k in want:
                nm = names.get(k, t("Unidentified"))
                by_dog[nm] = by_dog.get(nm, 0.0) + dur * v / tot
    o = O.get_ordinance(store)
    incs = O.build_incidents(keep, o["thresholds"], O.Clock(cfg.timezone), o["rules"])
    hits = sum(1 for i in incs if i["flags"])
    fmt = O.fmt_dur
    if not n:
        text = t("No barking.")
    else:
        head = (t("{total} of barking in {n} clip, longest {longest}.", total=fmt(total), n=n, longest=fmt(longest))
                if n == 1 else
                t("{total} of barking in {n} clips, longest {longest}.", total=fmt(total), n=n, longest=fmt(longest)))
        met = ""
        if hits:
            met = " " + (t("{n} incident met your report rules.", n=hits) if hits == 1
                         else t("{n} incidents met your report rules.", n=hits))
        text = (head + met
                + (" " + ", ".join(f"{k} {fmt(v)}" for k, v in sorted(by_dog.items(), key=lambda x: -x[1])[:5]) + "."
                   if by_dog else ""))
    return text, {"clips": n, "seconds": round(total), "longest": round(longest), "incidents_meeting_rules": hits,
                  "by_dog": {k: round(v) for k, v in by_dog.items()}, "from": t0, "to": t1}


def check_scheduled(store, cfg, now: float | None = None) -> int:
    """Daily and weekly summaries, sent once each at their time (in the Pi's time zone)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = now or time.time()
    tz = ZoneInfo(cfg.timezone) if cfg.timezone else None
    dt = datetime.fromtimestamp(now, tz) if tz else datetime.fromtimestamp(now)
    st = status(store)
    fired = 0
    for i in load(store, cfg):
        if not i.get("enabled") or i.get("when") not in ("daily", "weekly"):
            continue
        hh, mm = (int(x) for x in i["at"].split(":"))
        if (dt.hour, dt.minute) < (hh, mm) or dt.hour * 60 + dt.minute - (hh * 60 + mm) > 120:
            continue                     # only in the two hours after the set time (a Pi that was off skips it)
        weekly = i["when"] == "weekly"
        if weekly and dt.weekday() != i["weekday"]:
            continue
        period = dt.date().isoformat()
        if (st.get(i["id"]) or {}).get("period") == period:
            continue
        days = 7 if weekly else 1
        text, data = summary(store, cfg, now - days * 86400, now, i.get("dogs"))
        title = t("BarkTracker: last 7 days") if weekly else t("BarkTracker: last 24 hours")
        store.set_meta("alerts_status", {**status(store), i["id"]: {**(status(store).get(i["id"]) or {}), "period": period}})
        _fire(store, [i], {**data, "summary": True, "period": "week" if weekly else "day"}, text, title)
        fired += 1
    return fired
