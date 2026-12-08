"""Command line.

  python -m iss                      start the app (opens your browser)
  python -m iss import <folder>      import a card or folder of footage
  python -m iss index <folder>       index a drive in place (no copying) and build stories
  python -m iss music <folder>       import and analyze a music folder
"""
from __future__ import annotations

import argparse
import threading
import webbrowser


def _print_progress(done: int, total: int, msg: str) -> None:
    print(f"  [{done}/{total}] {msg}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(prog="intelscraperstudio")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="start the app (default)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")
    sub.add_parser("import", help="import footage").add_argument("folder")
    ix = sub.add_parser("index", help="index a drive in place and build stories")
    ix.add_argument("folder")
    ix.add_argument("--no-stories", action="store_true", help="index and score only")
    sub.add_parser("music", help="import a music folder").add_argument("folder")
    args = ap.parse_args()

    from . import analyze, db, ingest, music
    db.init()
    if args.cmd == "import":
        res = ingest.import_source(args.folder, _print_progress)
        analyze.analyze_many(res["clip_ids"], _print_progress)
        print(f"Imported {res['imported']} files, skipped {res['skipped']} already in the library.")
        return
    if args.cmd == "index":
        from . import story
        res = story.drive_pipeline(args.folder, _print_progress, stories=not args.no_stories)
        print(f"Indexed {res['indexed']} files in place, skipped {res['skipped']} already known.")
        for s_ in res["stories"]:
            print(f"Story: {s_['path']}")
        for note in res["story_notes"]:
            print(f"Note: {note}")
        return
    if args.cmd == "music":
        print(music.import_folder(args.folder, _print_progress))
        return

    from . import lifecycle
    port = getattr(args, "port", 8765)
    url = f"http://127.0.0.1:{port}"
    way = lifecycle.make_way(port)
    if way == "busy":
        if not getattr(args, "no_browser", False):
            webbrowser.open(url)
        return
    if way == "other":
        print(f"Another program is using port {port}, and it is not this app. Close it, or restart the computer, "
              "and start again.")
        try:
            input("Press Enter to close this window. ")
        except EOFError:
            pass
        raise SystemExit(4)
    # The browser is opened only once the app can answer it (see server._lifespan): opened sooner, on a computer
    # that takes a while to load the app, it found nothing there and showed a page that never filled in.
    lifecycle.open_url = None if getattr(args, "no_browser", False) else url
    print(f"intelscraperstudio is running at {url}  (to stop it: Quit in the app, or close this window)")
    import faulthandler
    import sys
    # Until the app answers the page: every 15 seconds, say where start-up is waiting. Stopped once it is ready.
    faulthandler.dump_traceback_later(15, repeat=True, file=sys.stderr)
    print("  starting... (if this takes over 15 seconds, the lines that appear show where it is waiting: send them)", flush=True)
    lifecycle.serve(port)


if __name__ == "__main__":
    main()
