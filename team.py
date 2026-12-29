#!/usr/bin/env python3
"""Run paint_newline.py --team and keep it up to date.

Every minute or two this downloads paint_newline.py from the repo. When it changed,
the painter restarts with the new version. When the painter crashes, it starts again.
Any options are passed on, for example:

  python3 team.py                          laptops
  python3 team.py --rate 10000 --nonstop   servers and VMs

This runs whatever is in the repo's main branch, so only use it if you trust the people
who can push there. Ctrl+C stops it.
"""
import os, random, signal, subprocess, sys, time, urllib.request
from pathlib import Path

SOURCE = "https://raw.githubusercontent.com/halael/pixelpings/main/paint_newline.py"
PAINTER = Path(__file__).resolve().with_name("paint_newline.py")


def download():
    """Return the newest painter as bytes, or None if it can't be read or doesn't look right."""
    try:
        req = urllib.request.Request(f"{SOURCE}?{int(time.time())}", headers={"User-Agent": "newline-team"})
        with urllib.request.urlopen(req, timeout=20) as res:
            code = res.read(1_000_000)
        if not code.startswith(b"#!/usr/bin/env python3"):
            raise ValueError("not the painter script")
        compile(code, "paint_newline.py", "exec")
        return code
    except Exception as e:                           # anything goes wrong: keep the copy we have
        print(f"\n[team] Can't download the newest painter ({e}).", flush=True)
        return None


def save(code):
    """Write the painter next to this file. True if it changed."""
    if PAINTER.exists() and PAINTER.read_bytes() == code:
        return False
    tmp = PAINTER.with_suffix(".tmp")
    tmp.write_bytes(code)
    os.replace(tmp, PAINTER)                         # all at once, never half a file
    return True


def stop(child):
    if child.poll() is None:
        child.send_signal(signal.SIGINT)             # lets it print "Stopped." and exit cleanly
        try:
            child.wait(10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main():
    args = [a for a in sys.argv[1:] if a != "--team"]
    if "-h" in args or "--help" in args:
        print(__doc__)
        print("[team] Options for the painter:\n")
        code = download()
        if code:
            save(code)
        if PAINTER.exists():
            subprocess.run([sys.executable, str(PAINTER), "--help"])
        return

    child, ran_long = None, False
    try:
        while True:
            code = download()
            changed = save(code) if code else False
            if not PAINTER.exists():
                print("[team] No painter yet. Trying again in 30s ...", flush=True)
                time.sleep(30)
                continue
            if child and changed:
                print("\n[team] New version of paint_newline.py, restarting ...", flush=True)
                stop(child)
                child = None
            if child is None:
                started = time.monotonic()
                child = subprocess.Popen([sys.executable, str(PAINTER), "--team", *args])
            try:                                     # wait for the next check, or for a crash
                rc = child.wait(random.uniform(60, 120))
            except subprocess.TimeoutExpired:
                ran_long = True
                continue
            child = None
            if rc == 2 and not ran_long and time.monotonic() - started < 10:
                sys.exit(2)                          # wrong options: the painter already said why
            print(f"\n[team] The painter stopped (exit code {rc}). Starting again in 30s ...", flush=True)
            time.sleep(30)
    except KeyboardInterrupt:
        if child:                                    # it got Ctrl+C from the terminal too
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == "__main__":
    main()
