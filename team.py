#!/usr/bin/env python3
"""Run paint_newline.py --team and keep it up to date.

Every 20 seconds or so this asks GitHub which commit the repo's main branch is on. When
that changed, it downloads paint_newline.py from exactly that commit and, if the file is
different, restarts the painter with it. When the painter crashes, it starts again.
Any options are passed on, for example:

  python3 team.py                          laptops
  python3 team.py --rate 10000 --nonstop   servers and VMs

This runs whatever is in the repo's main branch, so only use it if you trust the people
who can push there. Ctrl+C stops it.
"""
import os, random, re, signal, subprocess, sys, time, urllib.request
from pathlib import Path

# The same small request "git fetch" starts with: always current, and not rate limited like the API.
REFS = "https://github.com/halael/pixelpings.git/info/refs?service=git-upload-pack"
# raw.githubusercontent.com/.../main/ can lag behind main by minutes; a commit's own address can't.
SOURCE = "https://raw.githubusercontent.com/halael/pixelpings/{}/paint_newline.py"
PAINTER = Path(__file__).resolve().with_name("paint_newline.py")
CHECK = (15, 25)                                     # seconds between checks


def latest_commit():
    """The commit main is on now, or None if GitHub can't be asked."""
    try:
        req = urllib.request.Request(REFS, headers={"User-Agent": "newline-team"})
        with urllib.request.urlopen(req, timeout=15) as res:
            found = re.search(rb"([0-9a-f]{40}) refs/heads/main", res.read(200_000))
        return found.group(1).decode() if found else None
    except Exception:
        return None


def download(ref="main"):
    """Return the painter at `ref` as bytes, or None if it can't be read or doesn't look right."""
    try:
        url = SOURCE.format(ref) + (f"?{int(time.time())}" if ref == "main" else "")
        req = urllib.request.Request(url, headers={"User-Agent": "newline-team"})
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


def terminate(signum, frame):
    # A service manager normally sends SIGTERM, not a terminal Ctrl+C.
    raise KeyboardInterrupt


def main():
    signal.signal(signal.SIGTERM, terminate)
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

    child, known, fallback_at, failures = None, None, 0, 0
    try:
        while True:
            changed, commit = False, latest_commit()
            if commit and commit != known:           # main moved: fetch that exact version
                code = download(commit)
                if code:
                    changed, known = save(code), commit
            elif not commit and time.monotonic() >= fallback_at:
                fallback_at = time.monotonic() + 120  # GitHub's git side is down: use the slow way
                code = download()
                changed = save(code) if code else False
            if not PAINTER.exists():
                print("[team] No painter yet. Trying again in 30s ...", flush=True)
                time.sleep(30)
                continue
            if child and changed:
                print(f"\n[team] New version of paint_newline.py ({(known or 'main')[:7]}), restarting ...",
                      flush=True)
                stop(child)
                child = None
            if child is None:
                started = time.monotonic()
                child = subprocess.Popen([sys.executable, str(PAINTER), "--team", *args])
            try:                                     # wait for the next check, or for a crash
                rc = child.wait(random.uniform(*CHECK))
            except subprocess.TimeoutExpired:
                if time.monotonic() - started >= 120:
                    failures = 0
                continue
            child = None
            if rc == 2 and time.monotonic() - started < 10:
                sys.exit(2)                          # wrong options: the painter already said why
            failures = failures + 1 if time.monotonic() - started < 120 else 1
            delay = min(300, 30 * 2 ** min(failures - 1, 4))
            print(f"\n[team] The painter stopped (exit code {rc}). Starting again in {delay}s ...", flush=True)
            time.sleep(delay)
    except KeyboardInterrupt:
        print("\n[team] Stopping.", flush=True)
    finally:
        if child:
            stop(child)


if __name__ == "__main__":
    main()
