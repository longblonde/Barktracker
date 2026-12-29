"""Command line entry point:  python -m barktracker <command>"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, timedelta

from .config import load_config


def _setup_logging(verbose: bool):
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


SHUTDOWN_WATCHDOG = 15   # seconds after SIGTERM before we dump every thread's stack and exit


def _arm_shutdown_watchdog() -> None:
    """Some restarts hang at exit (seen only with the real mic). If we're still here after
    SHUTDOWN_WATCHDOG seconds, write all thread stacks to stderr (the journal) and exit, so the
    hang shows where it is instead of systemd killing us silently after 90 s."""
    import faulthandler
    faulthandler.dump_traceback_later(SHUTDOWN_WATCHDOG, exit=True)


def cmd_run(args, cfg):
    import uvicorn

    from .app import BarkApp
    from .audio import FileSource, MicSource
    from .web import create_app

    if args.file:
        source = FileSource(args.file, speed=args.speed, loop=args.loop)
    elif args.no_audio:
        source = None
    else:
        a = cfg.audio
        source = MicSource(a.device, a.samplerate, a.channels, a.block_seconds, a.gain_db)
    bark = BarkApp(cfg, source)
    app = create_app(bark)

    def bye(*_):
        _arm_shutdown_watchdog()
        bark.shutdown()
        sys.exit(0)
    signal.signal(signal.SIGTERM, bye)
    logging.getLogger("barktracker").info("Dashboard on http://%s:%d", cfg.web.host, cfg.web.port)
    try:
        # timeout: a browser that never lets go of a request can't hold up a restart
        class Server(uvicorn.Server):
            def handle_exit(self, sig, frame):   # uvicorn holds SIGTERM while serving, so arm here
                _arm_shutdown_watchdog()
                super().handle_exit(sig, frame)

        server = Server(uvicorn.Config(app, host=cfg.web.host, port=cfg.web.port, log_level="warning",
                                       timeout_graceful_shutdown=3))
        app.state.server = server     # lets the live stream end as soon as shutdown starts
        server.run()
    finally:
        bark.shutdown()


def cmd_devices(args, cfg):
    from .audio import list_devices
    print(list_devices())


def cmd_ingest(args, cfg):
    """Process a WAV file into the log (offline), e.g. a recording made while you were out."""
    from .app import BarkApp
    from .audio import FileSource
    from .classifier import make_classifier
    from .detector import BarkDetector, run_source

    start = datetime.fromisoformat(args.start).timestamp() if args.start else time.time()
    bark = BarkApp(cfg, None, start_detector=False)
    det = BarkDetector(cfg, make_classifier(cfg.detection.mode, cfg.detection.model_path),
                       bark.store, bark.identifier)
    run_source(det, FileSource(args.file, start_ts=start))
    print(f"{args.file}: {dict(det.stats)}")


def cmd_refine(args, cfg):
    """Re-scan saved clips so bark marks line up exactly (runs automatically for new episodes)."""
    from .app import BarkApp
    from .classifier import make_classifier
    from .refine import refine_episode
    bark = BarkApp(cfg, None, start_detector=False)
    where = "" if args.all else " AND refined=0"
    rows = bark.store.q(f"SELECT id FROM episodes WHERE clip_seconds IS NOT NULL{where} ORDER BY start_ts")
    clf = make_classifier(cfg.detection.mode, cfg.detection.model_path)
    for i, r in enumerate(rows, 1):
        info = refine_episode(bark.store, r["id"], clf, bark.identifier, cfg.detection.threshold_for(clf.id))
        print(f"[{i}/{len(rows)}] episode {r['id']}: {info}")
    print(f"Refined {len(rows)} episodes")


def cmd_retrain(args, cfg):
    from .app import BarkApp
    print(BarkApp(cfg, None, start_detector=False).retrain())


def cmd_level(args, cfg):
    """Live input meter for setting up mic placement and gain."""
    import math

    import numpy as np

    from . import features as F
    from .audio import MicSource
    a = cfg.audio
    src = MicSource(a.device, a.samplerate, a.channels, a.block_seconds, a.gain_db)
    acc = []
    for x, _ in src:
        acc.append(x)
        if sum(len(c) for c in acc) >= F.SR // 5:
            buf = np.concatenate(acc)
            db = F.dbfs(buf)
            pk = 20 * math.log10(float(np.abs(buf).max()) + 1e-9)
            bar = "#" * int(max(0, db + 80) / 1.5)
            print(f"\r{db:6.1f} dBFS  peak {pk:6.1f}  {bar:<54}", end="", flush=True)
            acc = []


def cmd_backup(args, cfg):
    """Back up now to backup.path (or --to)."""
    from .app import BarkApp
    from .backup import BackupError
    bark = BarkApp(cfg, None, start_detector=False)
    if args.to:
        cfg.backup.path = args.to
    try:
        print(bark.backup.run("command line"))
    except BackupError as e:
        sys.exit(f"Backup failed: {e}")


def cmd_restore(args, cfg):
    """Restore a backup (e.g. from the USB drive) onto this install."""
    from .app import BarkApp
    from .backup import BackupError, inspect
    try:
        info = inspect(args.path)
    except BackupError as e:
        sys.exit(str(e))
    print(f"Backup in {info['root']} from {info.get('hostname') or 'unknown Pi'}: "
          f"{info['clip_files']} recordings ({info['clips_mb']:.0f} MB)")
    for s_ in info["snapshots"]:
        when = datetime.fromtimestamp(s_["ts"]).strftime("%Y-%m-%d %H:%M")
        print(f"  {s_['name']}  {when}  " + (s_["error"] if "error" in s_ else
              f"{s_['episodes']} episodes, {s_['labelled_barks']} labelled barks, {s_['dogs']} dogs"))
    snap = args.snapshot or info["snapshots"][0]["name"]
    if not args.yes:
        ans = input(f"Replace this install's log with {snap}? The current database is kept in "
                    f"{cfg.data_path}/pre-restore-*/  [type yes] ")
        if ans.strip().lower() != "yes":
            sys.exit("Nothing changed")
    bark = BarkApp(cfg, None, start_detector=False)
    try:
        out = bark.backup.stage_restore(info["root"], snap, include_clips=not args.no_clips)
    except BackupError as e:
        sys.exit(f"Restore failed: {e}")
    print(f"Staged {snap} ({out['clips_copied']} recordings copied).")
    print("Start (or restart) the service to finish:  sudo systemctl restart barktracker")


def cmd_demo(args, cfg):
    """Fill the database with ~2 weeks of synthetic barking from two dogs, run through the real
    detector, so you can try the dashboard before the Pi has heard anything."""
    import numpy as np

    from . import features as F
    from . import synth
    from .app import BarkApp
    from .classifier import HeuristicClassifier
    from .detector import BarkDetector

    bark = BarkApp(cfg, None, start_detector=False)
    store = bark.store
    names = list(synth.DOG_VOICES)
    existing = {d["name"]: d["id"] for d in store.dogs()}
    homes = {"Big dog": ("J. Smith", "123 Elm St", "Black lab", "large"),
             "Small dog": ("R. Lee", "9 Oak Ave", "White terrier mix", "small")}
    ids = {}
    for n in names:
        o, addr, desc, size = homes.get(n, ("", "", "", ""))
        ids[n] = existing.get(n) or store.add_dog(n, owner=o, address=addr, description=desc, size=size)["id"]
    det = BarkDetector(cfg, HeuristicClassifier(), store, None)
    rng = np.random.default_rng(args.seed)
    now = datetime.now().replace(second=0, microsecond=0)
    truth: list[tuple[int, str]] = []
    hours = [6, 7, 7, 8, 11, 11, 12, 15, 16, 17, 17, 18, 19, 20, 22]
    for day in range(args.days, -1, -1):
        for _ in range(int(rng.integers(2, 7))):
            t = (now - timedelta(days=day)).replace(hour=int(rng.choice(hours)),
                                                     minute=int(rng.integers(0, 60)))
            if t > now:
                continue
            who = rng.choice(["Big dog", "Small dog", "both"], p=[0.45, 0.35, 0.2])
            events, cursor = [], 1.0
            for dog in (names if who == "both" else [who]):
                n = int(rng.integers(3, 25))
                events += synth.bout(cursor + rng.uniform(0, 3), dog, n, rng=rng)
            events.sort()
            total = events[-1][0] + 4
            audio = synth.scene(events, total, seed=int(rng.integers(1e9)))
            before = store.q1("SELECT COALESCE(MAX(id),0) m FROM episodes")["m"]
            det.base_ts = t.timestamp() - det.received / F.SR   # jump the detector's clock
            det.feed(audio, t.timestamp())
            det.flush()
            new = store.q("SELECT id FROM episodes WHERE id>?", (before,))
            for e in new:
                truth.append((e["id"], who))
    # a few long sessions (bursts with short pauses), some late at night
    for day, hour, minute, mins in ((9, 22, 40, 14), (6, 13, 10, 12), (4, 23, 5, 11), (2, 21, 50, 25), (1, 6, 20, 9)):
        t = (now - timedelta(days=day)).replace(hour=hour, minute=minute)
        events, cur = [], 1.0
        while cur < mins * 60:
            events += synth.bout(cur, "Big dog", int(rng.integers(8, 25)), rng=rng)
            cur = events[-1][0] + rng.uniform(10, 45)
        total = events[-1][0] + 4
        audio = synth.scene(events, total, seed=int(rng.integers(1e9)))
        before = store.q1("SELECT COALESCE(MAX(id),0) m FROM episodes")["m"]
        det.base_ts = t.timestamp() - det.received / F.SR
        det.feed(audio, t.timestamp())
        det.flush()
        for e in store.q("SELECT id FROM episodes WHERE id>?", (before,)):
            truth.append((e["id"], "Big dog"))
    # label about a third of the single-dog episodes so the identifier has something to learn from
    labelled = 0
    for eid, who in truth:
        if who != "both" and rng.random() < 0.35:
            store.label_episode(eid, ids[who])
            labelled += 1
    info = bark.retrain()
    print(f"Created {len(truth)} episodes ({labelled} labelled). Identifier: {info}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="barktracker", description="Raspberry Pi bark logger")
    p.add_argument("-c", "--config", help="path to config.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    from . import __version__
    p.add_argument("--version", action="version", version=f"barktracker {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="listen and serve the dashboard (default service command)")
    r.add_argument("--file", help="replay a WAV file instead of the microphone")
    r.add_argument("--speed", type=float, default=1.0, help="replay speed for --file (0 = max)")
    r.add_argument("--loop", action="store_true", help="loop --file forever")
    r.add_argument("--no-audio", action="store_true", help="dashboard only")
    r.set_defaults(fn=cmd_run)

    sub.add_parser("devices", help="list audio input devices").set_defaults(fn=cmd_devices)
    sub.add_parser("level", help="live mic level meter for setup").set_defaults(fn=cmd_level)
    sub.add_parser("retrain", help="retrain dog identification from labels").set_defaults(fn=cmd_retrain)
    rf = sub.add_parser("refine", help="re-scan saved clips so bark marks line up exactly")
    rf.add_argument("--all", action="store_true", help="also redo episodes already refined")
    rf.set_defaults(fn=cmd_refine)

    i = sub.add_parser("ingest", help="process a WAV recording into the log")
    i.add_argument("file")
    i.add_argument("--start", help="recording start time, e.g. 2026-10-24T08:00")
    i.set_defaults(fn=cmd_ingest)

    b = sub.add_parser("backup", help="back up the log and recordings to the USB drive now")
    b.add_argument("--to", help="backup folder (default: backup.path from settings)")
    b.set_defaults(fn=cmd_backup)
    rs = sub.add_parser("restore", help="restore a backup onto this install (e.g. a new Pi)")
    rs.add_argument("path", help="the USB drive's folder, e.g. /mnt/barktracker-backup")
    rs.add_argument("--snapshot", help="which database snapshot (default: newest)")
    rs.add_argument("--no-clips", action="store_true", help="restore the log only, not the recordings")
    rs.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    rs.set_defaults(fn=cmd_restore)

    d = sub.add_parser("demo", help="generate synthetic demo data")
    d.add_argument("--days", type=int, default=14)
    d.add_argument("--seed", type=int, default=7)
    d.set_defaults(fn=cmd_demo)

    args = p.parse_args(argv)
    _setup_logging(args.verbose)
    cfg = load_config(args.config)
    args.fn(args, cfg)


if __name__ == "__main__":
    main()
