#!/usr/bin/env python3
"""Paint NEWLINE.GENT on https://pixelpings.ffmuc.net/ and keep it repaired.
One IPv6 ping paints one pixel.

  python3 paint_newline.py --team           join in: paint where target.json in the repo says,
                                            and follow it when it moves, until Ctrl+C
  python3 paint_newline.py                  preview only: writes preview.png, sends nothing
  python3 paint_newline.py --send           paint it once
  python3 paint_newline.py --send --loop    paint, then watch and repair until Ctrl+C
  python3 paint_newline.py --send --loop --grow
                                            also grow one size at a time into free noise
  python3 paint_newline.py --snapshot board.png
                                            save a picture of the live board (sends nothing)
  python3 paint_newline.py --suggest        list calm, noisy spots (sends nothing)
  python3 paint_newline.py --team --rate 300 --daily-mb 2000
                                            on a cloud VM: cap estimated painting traffic
  python3 paint_newline.py --scroll 2 --size 3
                                            preview a scrolling banner (add --send --loop to paint it)
  options: --x 1416 --y 353 --size 2 --rate 300 --stack
"""
import argparse, collections, errno, fcntl, http.client, io, json, os, random, shutil, socket, struct, sys, tempfile, threading, time, urllib.request, zlib
from pathlib import Path

STREAM = "https://pixelpings.ffmuc.net/api/stream?display=1"
TARGET = "https://raw.githubusercontent.com/halael/pixelpings/main/target.json"
PREFIX = "2001:678:ed0:1225"
W, H = 2560, 1440
MAX_RATE = 48000            # the site's limit per /64, from /api/config
TIGHT = False                # stacked size 4 squeezed to 168x57
LETTERS_ONLY = False         # leave the background alone
STACKED = False              # True: NEWLINE over .GENT, 3: NEW over LINE over .GENT
HOT, HEAT_FADE = 0.5, 0.7    # nonstop: hot from this heat on; heat left after each check
PINK, WHITE = (0xFF, 0x2E, 0x6E), (255, 255, 255)
INK, PAPER = WHITE, PINK      # letters and background, swapped by --invert
LIVE = True                  # --team: follow the site's live stream instead of downloading the board again and again
LOOK = "plain"               # or one of LOOKS, for white on pink in one line
LOOKS = {                    # pixel art: background from top to bottom, shadow, lower edge of the letters
    "arcade": (((0xFF, 0x2E, 0x6E), (0xE0, 0x1F, 0x7C), (0xB0, 0x18, 0x8A)), (0x5C, 0x0A, 0x4E), (0xFF, 0xC4, 0xDC)),
    "sunset": (((0xFF, 0x8A, 0x3D), (0xFF, 0x2E, 0x6E), (0x8A, 0x1C, 0x8C)), (0x4A, 0x0D, 0x52), (0xFF, 0xE3, 0xA8)),
    "classic": (((0xFF, 0x2E, 0x6E), (0xFF, 0x2E, 0x6E)), (0xA8, 0x0F, 0x4A), (0xFF, 0xC4, 0xDC)),
}
BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))      # the classic dither pattern

# 5x7 letters, copied from newline.gent's own blockfont.js
FONT = {
    "A": ".###. #...# #...# ##### #...# #...# #...#",
    "C": ".#### #.... #.... #.... #.... #.... .####",
    "E": "##### #.... #.... ####. #.... #.... #####",
    "G": ".#### #.... #.... #.### #...# #...# .####",
    "H": "#...# #...# #...# ##### #...# #...# #...#",
    "I": "##### ..#.. ..#.. ..#.. ..#.. ..#.. #####",
    "K": "#...# #..#. #.#.. ##... #.#.. #..#. #...#",
    "L": "#.... #.... #.... #.... #.... #.... #####",
    "M": "#...# ##.## #.#.# #.#.# #...# #...# #...#",
    "N": "#...# ##..# ##..# #.#.# #..## #..## #...#",
    "P": "####. #...# #...# ####. #.... #.... #....",
    "R": "####. #...# #...# ####. #.#.. #..#. #...#",
    "S": ".#### #.... #.... ##### ....# ....# ####.",
    "T": "##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..",
    "W": "#...# #...# #...# #.#.# #.#.# ##.## #...#",
    "Y": "#...# #...# .#.#. ..#.. ..#.. ..#.. ..#..",
    "0": "##### #...# #..## #.#.# ##..# #...# #####",
    "1": "..#.. .##.. ..#.. ..#.. ..#.. ..#.. #####",
    "2": "##### ....# ....# ##### #.... #.... #####",
    "3": "##### ....# ....# .#### ....# ....# #####",
    "7": "##### ....# ....# ...#. ..#.. ..#.. ..#..",
    ".": "..... ..... ..... ..... ..... .##.. .##..",
}


def badge(size=2):
    """Return the badge as rows of (r, g, b): just the URL, white on pink."""
    lines = ["NEW", "LINE", ".GENT"] if STACKED == 3 else ["NEWLINE", ".GENT"] if STACKED else ["NEWLINE.GENT"]
    w = (6 * max(map(len, lines)) - 1) * size + 4
    h = (8 * len(lines) - 1) * size + 2
    img = [[PAPER] * w for _ in range(h)]

    def text(s, y, size):
        width = sum((3 if ch == " " else 5) + 1 for ch in s) * size - size
        x = (w - width) // 2
        for ch in s:
            if ch == " ":
                x += 4 * size
                continue
            for r, row in enumerate(FONT[ch].split()):
                for c, v in enumerate(row):
                    if v == "#":
                        for yy in range(y + r * size, y + (r + 1) * size):
                            for xx in range(x + c * size, x + (c + 1) * size):
                                img[yy][xx] = INK
            x += 6 * size

    for n, s in enumerate(lines):
        text(s, 1 + 8 * size * n, size)
    if TIGHT and STACKED is True and size == 4:
        # drop one row from the 4th and 7th dot row of each line, and one from the gap
        drop = {1 + 32 * n + k for n in (0, 1) for k in (12, 24)} | {29}
        img = [row for y, row in enumerate(img) if y not in drop]
    return dress(img, size) if LOOK in LOOKS and not STACKED and INK == WHITE else img


def dress(img, size):
    """Pixel art version of the badge: drop shadow, light lower edge, dithered background. Same size and place."""
    cols, shadow, edge = LOOKS[LOOK]
    h, w, out = len(img), len(img[0]), []

    def ink(x, y):
        return 0 <= x < w and 0 <= y < h and img[y][x] == INK

    for y in range(h):
        v = y / (h - 1) * (len(cols) - 1)
        n = min(int(v), len(cols) - 2)
        row = []
        for x in range(w):
            if ink(x, y):
                row.append(edge if size > 2 and not ink(x, y + 1) else INK)
            elif any(ink(x - k, y - k) for k in range(1, max(1, size // 2) + 1)):
                row.append(shadow)
            else:
                row.append(cols[n + 1] if (v - n) * 16 > BAYER[y // 2 % 4][x // 2 % 4] + 0.5 else cols[n])
        out.append(row)
    return out


GOLD, CYAN = (0xFF, 0xD2, 0x3F), (0x5F, 0xE8, 0xFF)


def decorate(img, size):
    """Add a > prompt on the left, a cursor on the right and some sparkles. Letters stay where they are.

    Returns (wider image, how many pixels were added on the left).
    """
    if LOOK not in LOOKS or STACKED or INK != WHITE or size < 3:
        return img, 0
    cols, shadow, edge = LOOKS[LOOK]
    h, w, left, right = len(img), len(img[0]), 2 * size, 2 * size + 2

    def ground(x, y):
        v = y / (h - 1) * (len(cols) - 1)
        n = min(int(v), len(cols) - 2)
        return cols[n + 1] if (v - n) * 16 > BAYER[y // 2 % 4][x // 2 % 4] + 0.5 else cols[n]

    out = [[ground(x, y) for x in range(-left, 0)] + img[y] + [ground(x, y) for x in range(w, w + right)] for y in range(h)]
    total, d = left + w + right, max(1, size // 2)

    def dot(x, y, n, rgb, only=None):
        for yy in range(y, min(h, y + n)):
            for xx in range(max(0, x), min(total, x + n)):
                if only is None or out[yy][xx] in only:
                    out[yy][xx] = rgb

    arrow = [(1 + d * c, h // 2 - (5 * d) // 2 + d * n) for n, c in enumerate((0, 1, 2, 1, 0))]
    for rgb, off in ((shadow, 1), (GOLD, 0)):
        for x, y in arrow:
            dot(x + off, y + off, d + (d > 1), rgb)
    x0, x1 = left + w + 2, total - 3                 # the cursor: a gold block with the same shadow
    for y in range(1 + size, h - size):
        for x in range(x0, x1 + 2):
            if x < x1 and y < h - size - 1:
                out[y][x] = GOLD
            elif x > x0 and y > 1 + size:
                out[y][x] = shadow
    free = set(cols)
    for letter, col, row, rgb in ((3, 3, 1, GOLD), (3, 4.4, 3, CYAN), (7, 1, 1, CYAN), (7, 3, 2.6, GOLD), (7, 4.4, 0.8, WHITE)):
        x, y = left + 2 + int((6 * letter + col) * size), 1 + int(row * size)
        arm = 1 if rgb == WHITE else 2               # a small four-pointed star
        for k in range(-arm, arm + 1):
            dot(x + k, y, 1, rgb, free)
            dot(x, y + k, 1, rgb, free)
    return out, left


def address(x, y, rgb):
    r, g, b = rgb
    # x and y go into the address as decimal digits; the last byte must be 00
    return f"{PREFIX}:{x}:{y}:{r:02x}{g:02x}:{b:02x}00"


def write_png(path, img):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    raw = b"".join(b"\0" + bytes(v for px in row for v in px) for row in img)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", struct.pack(">IIBBBBB", len(img[0]), len(img), 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def open_socket():
    try:                                             # works without sudo on macOS and most Linux
        return socket.socket(socket.AF_INET6, socket.SOCK_DGRAM, socket.IPPROTO_ICMPV6)
    except PermissionError:
        return socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6)


# 48 IPv6 + ICMPv6 bytes for our 8-byte packet, plus 16 bytes of accounting margin.
# This is a conservative estimate of painter traffic, not a cloud provider meter.
ACCOUNTED_PACKET_BYTES = 64
BUDGET_BLOCK = 1024
BOARD_MAX_AGE = 45


class BudgetExhausted(Exception):
    """No more estimated painting traffic for this UTC day."""


class BudgetStateError(RuntimeError):
    """The budget cannot be safely read or saved; do not send packets."""


class DailyBudget:
    """Reserve packet allowance on disk in blocks, before sending any packets.

    A crash or restart may waste a reserved block, but cannot reset the daily allowance.
    Processes using the same state file and limit share it via a separate advisory lock.
    """

    def __init__(self, daily_mb, path=None):
        self.limit = daily_mb * 1_000_000 // ACCOUNTED_PACKET_BYTES
        self.path = Path(path) if path is not None else Path.home() / ".local/state/pixelpings/traffic.json"
        self.day, self.remaining = None, 0

    def charge(self):
        day = int(time.time() // 86400)
        if self.day != day:
            self.day, self.remaining = day, 0
        if not self.remaining:
            self.remaining = self.reserve(day)
        self.remaining -= 1

    def reserve(self, day):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    state = json.loads(self.path.read_text())
                except FileNotFoundError:
                    state = {"utc_day": day, "reserved_packets": 0}
                if (not isinstance(state, dict) or type(state.get("utc_day")) is not int
                        or type(state.get("reserved_packets")) is not int
                        or state["reserved_packets"] < 0 or state["utc_day"] > day):
                    raise ValueError("invalid or future-dated budget state")
                used = state["reserved_packets"] if state["utc_day"] == day else 0
                count = min(BUDGET_BLOCK, self.limit - used)
                if count <= 0:
                    raise BudgetExhausted
                temp = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as out:
                        temp = Path(out.name)
                        json.dump({"utc_day": day, "reserved_packets": used + count}, out)
                        out.flush()
                        os.fsync(out.fileno())
                    os.replace(temp, self.path)
                    # Ensure the reservation also survives an abrupt machine restart.
                    fd = os.open(self.path.parent, os.O_RDONLY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                finally:
                    if temp is not None:
                        temp.unlink(missing_ok=True)
                return count
        except (OSError, ValueError) as e:
            raise BudgetStateError(f"Cannot safely update traffic budget ({self.path}): {e}") from e


class BudgetedSocket:
    """Charge each attempted send; failed attempts count conservatively too."""

    def __init__(self, sock, budget):
        self.sock, self.budget = sock, budget

    def sendto(self, packet, destination):
        self.budget.charge()
        return self.sock.sendto(packet, destination)


def fresh_board(heard, now):
    return bool(heard and 0 <= now - heard < BOARD_MAX_AGE)


def paint(sock, targets, rate):
    """Send one echo request per pixel. The kernel fills in the ICMPv6 checksum."""
    random.shuffle(targets)                          # lost pings show as specks, not missing rows
    start = time.monotonic()
    for i, addr in enumerate(targets):
        packet = struct.pack("!BBHHH", 128, 0, 0, 0x4E4C, i & 0xFFFF)
        retry_until = time.monotonic() + 1
        while True:
            try:
                sock.sendto(packet, (addr, 0, 0, 0))
                break
            except OSError as e:
                if e.errno in (errno.ENOBUFS, errno.EAGAIN) and time.monotonic() < retry_until:
                    time.sleep(0.002)                # briefly retry a busy send queue
                else:
                    # Do not keep an old batch indefinitely during a network outage.
                    # The watching modes restart with fresh canvas/target data.
                    raise
        ahead = start + (i + 1) / rate - time.monotonic()
        if ahead > 0.002:
            time.sleep(ahead)
    return time.monotonic() - start


def unfilter(kind, line, prev):
    """Undo one PNG row filter in place (3 bytes per pixel)."""
    n = len(line)
    if kind == 1:
        for i in range(3, n):
            line[i] = (line[i] + line[i - 3]) & 255
    elif kind == 2:
        for i in range(n):
            line[i] = (line[i] + prev[i]) & 255
    elif kind == 3:
        for i in range(n):
            line[i] = (line[i] + (((line[i - 3] if i > 2 else 0) + prev[i]) >> 1)) & 255
    elif kind == 4:
        for i in range(min(3, n)):
            line[i] = (line[i] + prev[i]) & 255
        for i in range(3, n):
            a, b, c = line[i - 3], prev[i], prev[i - 3]
            pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
            line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
    elif kind != 0:
        raise ValueError("unknown PNG filter")


def read_rows(src, cols, rows, out):
    """Add the first `rows` rows, cut to `cols` columns, of the site's live stream to `out`.

    The stream opens with a PNG of the whole canvas. We stop as soon as we have the rows
    we need, so a check costs a fraction of the full 5 MB.
    """
    def take(n):
        d = src.read(n)
        if len(d) != n:
            raise ValueError("stream ended early")
        return d

    if take(4) != b"PPX1":
        raise ValueError("unexpected stream format")
    take(take(1)[0])                                 # epoch, only needed for following diffs
    while True:
        kind, _, size = struct.unpack(">BQI", take(13))
        if kind == 1:                                # snapshot
            break
        take(size)
    if take(8) != b"\x89PNG\r\n\x1a\n":
        raise ValueError("snapshot is not a PNG")

    z, buf = zlib.decompressobj(), bytearray()
    stride, prev = W * 3 + 1, bytearray(cols * 3)
    while True:
        size, tag = struct.unpack(">I4s", take(8))
        if tag == b"IHDR":
            if struct.unpack(">IIBBBBB", take(size)) != (W, H, 8, 2, 0, 0, 0):
                raise ValueError("canvas size or PNG type changed")
        elif tag == b"IDAT":
            while size:
                part = take(min(size, 65536))
                size -= len(part)
                buf += z.decompress(part)
                pos = 0
                while len(buf) - pos >= stride:
                    line = buf[pos + 1:pos + 1 + cols * 3]
                    unfilter(buf[pos], line, prev)
                    out.append(line)
                    prev = line
                    pos += stride
                    if len(out) == rows:
                        return
                del buf[:pos]
        elif tag == b"IEND":
            raise ValueError("snapshot too short")
        else:
            take(size)
        take(4)                                      # chunk CRC


def fetch_rows(cols, rows, partial=False):
    """partial=True returns the rows that arrived if the connection drops halfway."""
    out = []
    req = urllib.request.Request(STREAM, headers={"User-Agent": "pixel-painter"})
    with urllib.request.urlopen(req, timeout=15) as res:
        try:
            read_rows(res, cols, rows, out)
        except (OSError, http.client.HTTPException):
            if not (partial and len(out) > 100):
                raise
    return out


def repair_order(img):
    """Badge pixels as (x, y), most important first: letters, pink touching them, the rest."""
    h, w = len(img), len(img[0])
    edge = LOOKS[LOOK][2] if LOOK in LOOKS else INK

    def rank(x, y):
        if img[y][x] in (INK, edge):
            return 0
        near = any(img[yy][xx] == INK for yy in range(max(0, y - 1), min(h, y + 2))
                   for xx in range(max(0, x - 1), min(w, x + 2)))
        return 1 if near else 2

    groups = ([], [], [])
    for y in range(h):
        for x in range(w):
            groups[rank(x, y)].append((x, y))
    return (groups[0], [], []) if LETTERS_ONLY else groups


def suggest(w, h, count=3, wait=10):
    """Find spots that are leftover noise and that nobody repainted for `wait` seconds."""
    first = fetch_rows(W, H, partial=True)
    time.sleep(wait)
    now = fetch_rows(W, H, partial=True)
    t = 6                                            # score the canvas in 6x6 tiles
    tw, th = W // t, min(len(first), len(now)) // t
    noise = [[0] * tw for _ in range(th)]
    moved = [[0] * tw for _ in range(th)]
    for y in range(1, th * t - 1):
        r, up, dn, old = now[y], now[y - 1], now[y + 1], first[y]
        nr, mr = noise[y // t], moved[y // t]
        for x in range(1, tw * t - 1):
            i = x * 3
            p, q, s = r[i], r[i + 1], r[i + 2]
            if old[i] != p or old[i + 1] != q or old[i + 2] != s:
                mr[x // t] += 1
            # noise = a pixel unlike its neighbours; the diagonals rule out dithered pixel art
            if (abs(p - r[i - 3]) + abs(q - r[i - 2]) + abs(s - r[i - 1]) > 90
                    and abs(p - r[i + 3]) + abs(q - r[i + 4]) + abs(s - r[i + 5]) > 90
                    and abs(p - up[i]) + abs(q - up[i + 1]) + abs(s - up[i + 2]) > 90
                    and abs(p - dn[i]) + abs(q - dn[i + 1]) + abs(s - dn[i + 2]) > 90
                    and abs(p - up[i - 3]) + abs(q - up[i - 2]) + abs(s - up[i - 1]) > 90
                    and abs(p - dn[i + 3]) + abs(q - dn[i + 4]) + abs(s - dn[i + 5]) > 90):
                nr[x // t] += 1
    bw, bh = -(-w // t), -(-h // t)
    found = []
    for ty in range(th - bh + 1):
        for tx in range(tw - bw + 1):
            tiles = [(yy, xx) for yy in range(ty, ty + bh) for xx in range(tx, tx + bw)]
            quiet = 0
            for yy, xx in tiles:
                if noise[yy][xx] < 2:                # a clean tile is probably someone's art
                    quiet += 1
                    if quiet > len(tiles) * 0.08:
                        break
            else:
                change = sum(moved[yy][xx] for yy, xx in tiles) / (len(tiles) * t * t)
                found.append((change, tx * t, ty * t))
    found.sort()
    picked = []
    for f in found:
        if all(abs(f[1] - p[1]) > w or abs(f[2] - p[2]) > 3 * h for p in picked):
            picked.append(f)
            if len(picked) == count:
                break
    return picked


def show_suggestions(w, h):
    print("Looking for calmer spots, this can take a minute ...", flush=True)
    spots = suggest(w, h)
    if not spots:
        print("No calm noise that size right now. Try a smaller --size.")
    for change, x, y in spots:
        print(f"  --x {x} --y {y}   ({change:.1%} of pixels changed in 10s). Look at it on the site first.")


def find_room(rows, before, bx, by, w, h, w2, h2):
    """Find a w2 x h2 place that covers the current badge and otherwise only leftover noise.

    `before` is an older snapshot: ground that changed a lot since then is being painted.
    Returns (x, y) or None.
    """
    x0, y0 = max(1, bx + w - w2), max(1, by + h - h2)
    x1, y1 = min(W - 1, bx + w2), min(H - 1, by + h2)
    if x1 - x0 < w2 or y1 - y0 < h2:
        return None

    def far(a, i, b, j):
        return abs(a[i] - b[j]) + abs(a[i + 1] - b[j + 1]) + abs(a[i + 2] - b[j + 2]) > 90

    def table(f):                                    # summed-area table, for quick box counts
        t = [[0] * (x1 - x0 + 1)]
        for y in range(y0, y1):
            line, run = [0], 0
            for x in range(x0, x1):
                run += f(x, y)
                line.append(t[-1][x - x0 + 1] + run)
            t.append(line)
        return lambda x, y, a, b: (t[y + b - y0][x + a - x0] - t[y - y0][x + a - x0]
                                   - t[y + b - y0][x - x0] + t[y - y0][x - x0])

    def noisy(x, y):
        a, up, dn, i = rows[y], rows[y - 1], rows[y + 1], x * 3
        return (far(a, i, a, i - 3) and far(a, i, a, i + 3) and far(a, i, up, i) and far(a, i, dn, i)
                and far(a, i, up, i - 3) and far(a, i, dn, i + 3))

    def outside(x, y):
        return not (bx <= x < bx + w and by <= y < by + h)

    noise = table(noisy)
    moved = table(lambda x, y: outside(x, y) and rows[y][x * 3:x * 3 + 3] != before[y][x * 3:x * 3 + 3])
    t = 8
    best = None
    for y in range(y0, min(by, y1 - h2) + 1):
        for x in range(x0, min(bx, x1 - w2) + 1):
            if moved(x, y, w2, h2) > 0.1 * (w2 * h2 - w * h):
                continue
            weakest = 99
            for ty in [*range(y, y + h2 - t, t), y + h2 - t]:
                for tx in [*range(x, x + w2 - t, t), x + w2 - t]:
                    # tiles touching the current badge can't be judged on their own
                    if tx + t > bx and tx < bx + w and ty + t > by and ty < by + h:
                        continue
                    weakest = min(weakest, noise(tx, ty, t, t))
                if weakest < 4:                      # a clean tile is probably someone's art
                    break
            # thin strips above and below the badge, in pieces, so nothing is covered unseen
            for sy, sh in ((y, by - y), (by + h, y + h2 - by - h)):
                for tx in range(bx, bx + w - 15, 16) if sh else ():
                    if noise(tx, sy, 16, sh) < 16 * sh * 0.05:
                        weakest = 0
            for sx, sw in ((x, bx - x), (bx + w, x + w2 - bx - w)):
                for ty in range(by, by + h - 7, 8) if sw else ():
                    if noise(sx, ty, sw, 8) < 8 * sw * 0.05:
                        weakest = 0
            if weakest >= 4 and (best is None or weakest > best[0]):
                best = (weakest, x, y)
    return best and best[1:]


def watch(sock, img, bx, by, rate, size=2, max_size=0, grow_after=180, moved=None, nonstop=False):
    """Check the canvas, repair only broken pixels, and check less often while it is calm.

    With max_size, grow one size after `grow_after` calm seconds if there is free noise
    around the badge, and go back if the bigger badge can't hold.
    With moved, a function, return as soon as it says True.
    Snapshot fallback always repairs only observed damage. It pauses on failed reads,
    including in nonstop mode.
    """
    h, w = len(img), len(img[0])
    history, good_since, older, no_grow_until, penalty = [], None, None, 0, 600
    groups = repair_order(img)
    total = sum(map(len, groups))
    begun, settled = time.monotonic(), False         # don't warn while it first fills in
    # seconds between checks; a team checks less often, spread out, to spare the site and the Wi-Fi
    fast, slow = (random.uniform(8, 14) if moved else 5), 60
    pause, fails = fast, 0
    broken_before, last_check, low_since, last_tip = None, None, None, -1e9
    tty = sys.stdout.isatty()

    while True:
        if moved and moved():
            return
        try:
            more = size < max_size                   # also read the ground we could grow into
            rows = fetch_rows(min(W, bx + w + 72 * more), min(H, by + h + 16 * more))
            fails = 0
        except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
            fails += 1
            delay = min(60, 5 * 2 ** min(fails - 1, 4))
            print(f"\nCan't read the canvas ({e}). Painting paused; next check in {delay}s.", flush=True)
            time.sleep(delay)
            continue

        now = time.monotonic()
        broken = [[(x, y) for x, y in g
                   if tuple(rows[by + y][(bx + x) * 3:(bx + x) * 3 + 3]) != img[y][x]] for g in groups]
        flat = {p for g in broken for p in g}
        intact = 1 - len(flat) / total
        fixed = len(broken_before - flat) / (now - last_check) if broken_before is not None else 0
        broken_before, last_check = flat, now

        settled = settled or intact >= 0.7 or now - begun > 300
        low_since = None if intact >= 0.7 or not settled else (low_since or now)
        calm = intact >= 0.99
        pause = min(slow, pause * 2) if calm else fast
        doing = "calm, next check in %ds" % pause if calm else "repairing at %d/s" % rate
        line = (f"{time.strftime('%H:%M:%S')}  {intact:6.1%} intact | letters broken {len(broken[0])} | "
                f"repaired {fixed:.0f}/s | {doing}")
        if tty:                                      # a wrapped line can't be overwritten in place
            line = line[:shutil.get_terminal_size().columns - 1]
        print(("\r\033[K" if tty else "") + line, end="" if tty else "\n", flush=True)

        # Growing: remember since when it is healthy, and keep a snapshot from back then.
        if intact < 0.97:
            good_since = None
        elif good_since is None:
            good_since, older = now, rows
        if more and good_since is not None and now - good_since >= grow_after and now >= no_grow_until:
            bigger = badge(size + 1)
            spot = find_room(rows, older, bx, by, w, h, len(bigger[0]), len(bigger))
            if spot:
                history.append((size, bx, by))
                size, (bx, by), img = size + 1, spot, bigger
                print(f"\nGROWING to size {size} ({len(img[0])}x{len(img)}) at {bx},{by}", flush=True)
                h, w, total, groups = len(img), len(img[0]), len(img) * len(img[0]), repair_order(img)
                broken_before, low_since, good_since, pause = None, None, None, fast
                grown_at = now
                continue
            print(f"\nHealthy, but no free noise around it for size {size + 1}. Trying again later.", flush=True)
            good_since, older = now, rows
        filling = history and now - grown_at < 300   # a new, bigger badge needs time to fill in
        if history and not filling and low_since and now - low_since > 60:
            size, bx, by = history.pop()
            img = badge(size)
            print(f"\nCan't hold it. Back to size {size} at {bx},{by}, "
                  f"no growing for {penalty // 60} minutes.", flush=True)
            h, w, total, groups = len(img), len(img[0]), len(img) * len(img[0]), repair_order(img)
            broken_before, low_since, good_since, pause = None, None, None, fast
            no_grow_until, penalty = now + penalty, min(7200, penalty * 2)
            continue

        # Repair a bounded set of observed damage, then re-read the canvas.
        # Avoid retrying a stale full batch or repainting pixels that were already correct.
        start, room = time.monotonic(), max(1, int(rate * fast))
        for g in broken:
            if room <= 0:
                break
            random.shuffle(g)
            batch = g[:room]
            if batch:
                paint(sock, [address(bx + x, by + y, img[y][x]) for x, y in batch], rate)
                room -= len(batch)
        time.sleep(max(1, pause - (time.monotonic() - start)))

        if low_since and not history and not moved and time.monotonic() - low_since > 30 and time.monotonic() - last_tip > 300:
            print("\nWARNING: under 70% for 30 seconds. Someone is probably painting this spot.", flush=True)
            try:
                show_suggestions(w, h)
            except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
                print(f"Could not look for spots ({e}).")
            last_tip = time.monotonic()
            broken_before = None


SCROLL_TEXT, SCROLL_GAP = "NEWLINE.GENT", 6   # the banner loops through this text, then this many blank dots


def scroll_period():
    """Number of frames, one dot each, before the banner repeats."""
    return 6 * len(SCROLL_TEXT) + SCROLL_GAP


def scroll_frame(o, size):
    """The one-line badge with the text moved `o` dots to the left, as rows of (r, g, b)."""
    p = scroll_period()
    dots = [[False] * p for _ in range(7)]           # the text as one long strip of dots
    for n, ch in enumerate(SCROLL_TEXT):
        for r, row in enumerate(FONT[ch].split()):
            for c, v in enumerate(row):
                dots[r][6 * n + c] = v == "#"
    w, h = (6 * len(SCROLL_TEXT) - 1) * size + 4, 7 * size + 2
    img = [[PAPER] * w for _ in range(h)]
    for y in range(1, 1 + 7 * size):
        line = dots[(y - 1) // size]
        for x in range(2, w - 2):
            if line[((x - 2) // size + o) % p]:
                img[y][x] = INK
    return img


def scroll_watch(sock, bx, by, rate, size, speed, moved=None):
    """Paint a banner that scrolls `speed` dots per second, until `moved` says True.

    Every copy works out the frame from the clock, so the whole team paints the same one.
    It paints in short chunks: first what changed since the last frame, then pixels that
    were found broken, then a rolling pass over the whole frame. The board is checked in
    the background, so the animation never waits for a download.
    """
    import threading
    p = scroll_period()
    frames = {}

    def frame(o):
        o %= p
        if o not in frames:
            frames[o] = scroll_frame(o, size)
        return frames[o]

    def now_frame(t=None):
        return int((time.time() if t is None else t) * speed) % p

    img = frame(0)
    h, w = len(img), len(img[0])
    every = [(x, y) for y in range(h) for x in range(w)]
    random.shuffle(every)
    fast = random.uniform(8, 14) if moved else 5
    seen = {"rows": None, "t": 0, "heard": 0, "error": None, "stop": False}

    def checker():                                   # downloads the board in the background
        while not seen["stop"]:
            t = time.time()
            try:
                rows = fetch_rows(min(W, bx + w), min(H, by + h))
                seen.update(rows=rows, t=t, heard=time.monotonic(), error=None)
            except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
                seen.update(error=e, heard=0)
            time.sleep(fast)

    threading.Thread(target=checker, daemon=True).start()
    heat, handled, tty = {}, 0, sys.stdout.isatty()
    last, pending, pos = None, [], 0
    paused = False
    chunk = max(1, int(rate * 0.05))                 # about 50 ms of pings at a time
    try:
        while True:
            if moved and moved():
                return
            if not fresh_board(seen["heard"], time.monotonic()):
                if not paused:
                    print(f"\nCanvas unavailable ({seen['error'] or 'waiting for a fresh snapshot'}). Painting paused.", flush=True)
                    paused = True
                last, pending = None, []
                time.sleep(0.25)
                continue
            if paused:
                print("\nFresh canvas received; resuming scroll.", flush=True)
                paused = False
            if seen["t"] != handled and seen["rows"] is not None:
                handled, rows = seen["t"], seen["rows"]
                # the snapshot is a moment old: a pixel is fine if it matches any frame around then
                ok = [frame(now_frame(handled + d)) for d in (-3, -2, -1, 0, 1)]
                broken = {(x, y) for y in range(h) for x in range(w)
                          if all(tuple(rows[by + y][(bx + x) * 3:(bx + x) * 3 + 3]) != f[y][x] for f in ok)}
                for q in list(heat):
                    heat[q] *= HEAT_FADE
                    if heat[q] < 0.05:
                        del heat[q]
                for q in broken:
                    heat[q] = heat.get(q, 0) + 1
                hot_now = sum(v >= HOT for v in heat.values())
                line = (f"{time.strftime('%H:%M:%S')}  {1 - len(broken) / (w * h):6.1%} intact | "
                        f"scrolling {speed} dots/s | {rate}/s, {hot_now} hot")
                if tty:
                    line = line[:shutil.get_terminal_size().columns - 1]
                print(("\r\033[K" if tty else "") + line, end="" if tty else "\n", flush=True)

            o = now_frame()
            cur = frame(o)
            if o != last:                            # a new frame: its changes go first
                old = frame(last) if last is not None else None
                pending = [(x, y) for x, y in every if old is None or old[y][x] != cur[y][x]]
                last = o
            take = pending[:chunk]
            del pending[:chunk]
            if len(take) < chunk:
                hot = [q for q, v in heat.items() if v >= HOT]
                take += random.sample(hot, min(len(hot), (chunk - len(take)) // 2))
            while len(take) < chunk:                 # top up with a rolling pass over everything
                piece = every[pos:pos + chunk - len(take)]
                take += piece
                pos = (pos + len(piece)) % len(every)
            if fresh_board(seen["heard"], time.monotonic()):
                paint(sock, [address(bx + x, by + y, cur[y][x]) for x, y in take], rate)
    finally:
        seen["stop"] = True


class Follower:
    """Follows the site's live stream: the whole board once, then only the changes.

    `news` collects lists of (pixel number, rgb) for our own pixels. `heard` is when the last
    frame came in, 0 while not connected. After a dropped connection it resumes where it was.
    """

    def __init__(self, want):
        self.want, self.last = want, max(want)
        self.news = collections.deque()
        self.epoch, self.seq, self.heard, self.gap, self.quit = None, 0, 0.0, 1.0, False

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
        return self

    def run(self):
        fails = 0
        while not self.quit:
            begun = time.monotonic()
            try:
                self.follow()
            except Exception as e:                   # whatever it is: reconnect, the painter falls back meanwhile
                if self.quit:
                    return
                fails = 1 if self.heard and time.monotonic() - begun > 60 else fails + 1
                self.heard = 0.0
                if fails > 2:                        # don't keep resuming from a point that doesn't work
                    self.epoch = None
                time.sleep(min(30, 2 ** fails) + random.random())

    def follow(self):
        url = STREAM + (f"&since={self.epoch}-{self.seq}" if self.epoch else "")
        req = urllib.request.Request(url, headers={"User-Agent": "pixel-painter"})
        with urllib.request.urlopen(req, timeout=20) as res:
            def take(n):
                d = res.read(n)
                if len(d) != n:
                    raise ConnectionError("stream ended")
                return d

            if take(4) != b"PPX1":
                raise ValueError("unexpected stream format")
            epoch = take(take(1)[0]).decode("ascii")
            while not self.quit:
                kind, seq, size = struct.unpack(">BQI", take(13))
                if size > 32 << 20:
                    raise ValueError("frame too big")
                data = take(size)
                if kind == 1:                        # the whole board as a PNG
                    rows = []
                    read_rows(io.BytesIO(b"PPX1\0" + struct.pack(">BQI", 1, seq, size) + data), W, self.last // W + 1, rows)
                    self.news.append([(i, tuple(rows[i // W][i % W * 3:i % W * 3 + 3])) for i in self.want])
                    self.epoch, self.seq = epoch, seq
                elif kind in (2, 7):                 # changed pixels
                    if epoch != self.epoch or seq != self.seq + 1:
                        self.epoch = None
                        raise ValueError("missed a change")
                    self.news.append(self.changes(data))
                    self.seq = seq
                    if self.heard:
                        self.gap += 0.2 * (min(8, time.monotonic() - self.heard) - self.gap)
                elif kind in (3, 4):                 # every pixel changed: start over with a new picture
                    self.epoch = None
                    raise ValueError("board faded or was reset")
                if self.epoch and kind in (1, 2, 7):
                    self.heard = time.monotonic()

    def changes(self, data):
        """One frame: how many, the gaps between pixel numbers, then all reds, all greens, all blues."""
        if data[0] > 1:
            raise ValueError("unknown change format")
        d = zlib.decompress(data[1:], -15) if data[0] else data[1:]
        pos = shift = count = 0
        while True:
            b = d[pos]
            pos += 1
            count |= (b & 127) << shift
            shift += 7
            if b < 128:
                break
        reds, want, last = len(d) - 3 * count, self.want, self.last
        if reds < pos:
            raise ValueError("broken change frame")
        out, idx, i, val, shift = [], -1, 0, 0, 0
        for b in d[pos:reds]:
            if b >= 128:
                val |= (b & 127) << shift
                shift += 7
                continue
            idx += (val | b << shift) + 1
            val = shift = 0
            if idx > last:
                break
            if idx in want:
                out.append((idx, (d[reds + i], d[reds + count + i], d[reds + 2 * count + i])))
            i += 1
        return out


def live_watch(sock, img, bx, by, rate, moved, nonstop=False):
    """Hear about every change and repaint only what really broke, letters first.

    With nonstop, spare speed is used while someone is painting over us: it goes to pixels that
    keep getting hit, then to a pass over the whole badge. When it is calm, almost nothing is sent.
    Returns True if `moved` said so, False if the live stream can't be followed.
    """
    groups = repair_order(img)
    rank = {(by + y) * W + bx + x: n for n, g in enumerate(groups) for x, y in g}
    goal = {i: img[i // W - by][i % W - bx] for i in rank}
    addr = {i: address(i % W, i // W, c) for i, c in goal.items()}
    everything = list(goal)
    random.shuffle(everything)
    queues = [collections.deque(i for i in everything if rank[i] == n) for n in range(3)]
    bad, due, waiting, hits = set(goal), {}, collections.deque(), {}
    hot, hot_at, next_hot, at, busy = [], 0, 0.0, 0, 0.0
    credit = 0.0
    start = last = shown = connected = time.monotonic()
    sent, tty, board = 0, sys.stdout.isatty(), Follower(goal).start()
    paused = False
    try:
        while True:
            if moved():
                return True
            now = time.monotonic()
            if fresh_board(board.heard, now):
                connected = now
                if paused:
                    print("\nFresh live canvas received; resuming.", flush=True)
                    paused = False
            else:
                if not paused:
                    print("\nWaiting for a fresh live canvas; painting paused.", flush=True)
                    paused = True
                if now - connected > (60 if board.epoch is None else 30):
                    return False
                credit, last = 0.0, now
                time.sleep(0.1)
                continue
            while board.news:
                broke = 0
                for i, c in board.news.popleft():
                    if c == goal[i]:
                        bad.discard(i)
                        due.pop(i, None)
                    elif i not in bad:
                        bad.add(i)
                        broke += 1
                        queues[rank[i]].append(i)
                        n, t = hits.get(i, (0.0, now))
                        hits[i] = (n * 0.5 ** ((now - t) / 6) + 1, now)
                if broke > len(goal) * 0.002:
                    busy = now + 8 + 2 * board.gap
            while waiting and waiting[0][0] <= now:  # painted, but it never showed up: the ping got lost
                t, i = waiting.popleft()
                if due.get(i) == t:
                    del due[i]
                    if i in bad:
                        queues[rank[i]].append(i)
            credit = min(credit + (now - last) * rate, max(1, rate * 0.1))
            last, room, batch = now, int(credit), []
            spare = nonstop and now < busy
            for q in queues:
                while q and len(batch) < room - (room // 4 if spare else 0):
                    i = q.popleft()
                    if i in bad and i not in due:
                        due[i] = now + max(1.5, 1.5 * board.gap)
                        waiting.append((due[i], i))
                        batch.append(i)
            if spare:
                if now >= next_hot:
                    next_hot = now + 1
                    heat = {i: n * 0.5 ** ((now - t) / 6) for i, (n, t) in hits.items()}
                    hits = {i: v for i, v in hits.items() if heat[i] > 0.1}
                    hot = [i for i in hits if heat[i] >= 1.3]
                    random.shuffle(hot)
                    hot.sort(key=rank.get)
                    hot, hot_at = hot[:rate // 2], 0
                for _ in range(min((room - len(batch)) * 3 // 4, len(hot))):
                    batch.append(hot[hot_at % len(hot)])
                    hot_at += 1
                while len(batch) < room:
                    batch.append(everything[at])
                    at = (at + 1) % len(everything)
            if batch and fresh_board(board.heard, time.monotonic()):
                paint(sock, [addr[i] for i in batch], rate * 2)
                credit -= len(batch)
                sent += len(batch)
            if now - shown >= 10:
                what = (f"live | {sent / (now - shown):.0f} pings/s" if board.heard else "waiting for the live board")
                line = (f"{time.strftime('%H:%M:%S')}  {1 - len(bad) / len(goal):6.1%} intact | "
                        f"letters broken {sum(rank[i] == 0 for i in bad)} | {what}")
                if tty:
                    line = line[:shutil.get_terminal_size().columns - 1]
                print(("\r\033[K" if tty else "") + line, end="" if tty else "\n", flush=True)
                shown, sent = now, 0
            time.sleep(max(0.0, 0.02 - (time.monotonic() - now)))
    finally:
        board.quit = True


def read_target(url=TARGET):
    """Fetch and check the shared target. Only a place and a look can be set, nothing else."""
    req = urllib.request.Request(f"{url}?{int(time.time())}", headers={"User-Agent": "newline-painter"})
    with urllib.request.urlopen(req, timeout=15) as res:
        t = json.loads(res.read(4096))
    if not isinstance(t, dict):
        raise ValueError("target is not an object")
    out = {"active": t.get("active", True), "stack": t.get("stack", False), "tight": t.get("tight", False),
           "x": t.get("x"), "y": t.get("y"), "size": t.get("size"), "ground": t.get("ground", "pink"),
           "scroll": t.get("scroll", 0), "look": t.get("look", "plain"), "decorate": t.get("decorate") is True}
    if not isinstance(out["look"], str) or out["look"] not in LOOKS:
        out["look"] = "plain"                        # also for looks a newer version may have
    if type(out["scroll"]) not in (int, float) or not 0 <= out["scroll"] <= 20:
        raise ValueError("scroll must be a number of dots per second, 0 to 20")
    if out["stack"] == 3 and type(out["stack"]) is int:
        pass                                         # three lines
    elif type(out["stack"]) is not bool:
        raise ValueError("stack must be true, false or 3")
    if not all(type(out[k]) is bool for k in ("active", "tight")):
        raise ValueError("active and tight must be true or false")
    if not all(type(out[k]) is int for k in ("x", "y", "size")) or not 1 <= out["size"] <= 8:
        raise ValueError("x, y and size (1-8) must be whole numbers")
    if out["ground"] not in ("pink", "white", "black"):
        raise ValueError("ground must be pink, white or black")
    return out


def set_look(stack, tight, ground, look="plain"):
    global STACKED, TIGHT, INK, PAPER, LOOK
    STACKED, TIGHT, LOOK = stack, tight, look
    INK, PAPER = {"pink": (WHITE, PINK), "white": (PINK, WHITE), "black": (PINK, (0, 0, 0))}[ground]


def team(sock, rate, nonstop=False):
    """Paint the shared target and follow it whenever it changes."""
    state = {"target": None, "next": 0, "live_again": 0}

    def refresh_or_live():
        """Also stop the ordinary watching now and then, to try the live stream again."""
        return refresh() or LIVE and time.monotonic() >= state["live_again"]

    def refresh():
        """True if the target changed or is no longer safe to use."""
        if time.monotonic() < state["next"]:
            return False
        state["next"] = time.monotonic() + random.uniform(60, 120)
        try:
            new = read_target()
            set_look(new["stack"], new["tight"], new["ground"], new["look"])
            img = badge(new["size"])
            if not (0 <= new["x"] <= W - len(img[0]) and 0 <= new["y"] <= H - len(img)):
                raise ValueError("target is outside the board")
        except (OSError, ValueError, http.client.HTTPException) as e:
            old = state["target"]
            state["target"] = None
            print(f"\nCan't read the shared target ({e}). Painting paused until it can be read.", flush=True)
            return old is not None
        changed = new != state["target"]
        state["target"] = new
        return changed

    while True:
        refresh()
        t = state["target"]
        if not t or not t["active"]:
            if t:
                print(f"{time.strftime('%H:%M:%S')}  The team is paused. Waiting ...", flush=True)
            time.sleep(max(1, state["next"] - time.monotonic()))
            continue
        img, x, y = badge(t["size"]), t["x"], t["y"]
        if t["decorate"] and not t["scroll"]:
            more, left = decorate(img, t["size"])
            if x >= left and x - left + len(more[0]) <= W:
                img, x = more, x - left
        print(f"\nTeam target: {len(img[0])}x{len(img)} at {x},{y}. Ctrl+C stops.", flush=True)
        if t["scroll"] and t["stack"] is False:
            scroll_watch(sock, t["x"], t["y"], rate, t["size"], t["scroll"], moved=refresh)
            continue
        if LIVE and time.monotonic() >= state["live_again"]:
            if live_watch(sock, img, x, y, rate, refresh, nonstop):
                continue
            state["live_again"] = time.monotonic() + random.uniform(600, 900)
            print("\nCan't follow the live stream here. Checking the board the old way for a while.", flush=True)
        watch(sock, img, x, y, rate, t["size"], moved=refresh_or_live, nonstop=nonstop)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--team", action="store_true", help="paint the shared target from the repo and follow it")
    p.add_argument("--x", type=int, default=1416, help="left edge")
    p.add_argument("--y", type=int, default=353, help="top edge")
    p.add_argument("--rate", type=int, default=300, help="pings per second (site limit 48000)")
    p.add_argument("--daily-mb", type=int, default=0, metavar="MB",
                   help="estimated painter traffic cap per UTC day (decimal MB, 0 disables)")
    p.add_argument("--size", type=int, default=2, choices=range(1, 9), help="pixels per letter dot")
    p.add_argument("--send", action="store_true", help="really paint")
    p.add_argument("--loop", action="store_true", help="watch and repair until Ctrl+C")
    p.add_argument("--nonstop", action="store_true",
                   help="use spare live-stream capacity during active damage (servers and VMs only)")
    p.add_argument("--scroll", type=float, default=0, metavar="SPEED",
                   help="scroll the text like a banner, SPEED dots per second (one line only)")
    p.add_argument("--look", default="plain", choices=["plain", *LOOKS],
                   help="pixel art look on your own (the team's look is in target.json)")
    p.add_argument("--stack", action="store_true", help="two lines: NEWLINE over .GENT")
    p.add_argument("--three", action="store_true", help="three lines: NEW over LINE over .GENT")
    p.add_argument("--tight", action="store_true", help="with --stack --size 4: 168x57 instead of 168x62")
    p.add_argument("--letters-only", action="store_true", help="paint only the letters, not the background")
    p.add_argument("--black", action="store_true", help="pink letters on black")
    p.add_argument("--invert", action="store_true", help="pink letters on white")
    p.add_argument("--grow", action="store_true", help="with --loop: grow into free noise, step by step")
    p.add_argument("--max-size", type=int, default=6, choices=range(1, 9), help="largest size for --grow")
    p.add_argument("--snapshot", metavar="FILE", help="save the live board as a PNG and exit (sends nothing)")
    p.add_argument("--suggest", action="store_true", help="list calm spots and exit")
    a = p.parse_args()

    global LETTERS_ONLY
    LETTERS_ONLY = a.letters_only
    if a.letters_only and (a.grow or not a.loop):
        p.error("--letters-only needs --loop and does not work with --grow")
    if a.nonstop and not (a.team or (a.send and a.loop)):
        p.error("--nonstop needs --team, or --send --loop")
    if a.scroll and (a.stack or a.three or a.team or a.letters_only or a.grow or not 0 < a.scroll <= 20):
        p.error("--scroll is 0-20 dots per second, one line only, and not with --team "
                "(the team scrolls when target.json says so)")
    if a.scroll and a.send and not a.loop:
        p.error("--scroll needs --loop")
    set_look(3 if a.three else a.stack, a.tight, "black" if a.black else "white" if a.invert else "pink", a.look)
    img = badge(a.size)
    w, h = len(img[0]), len(img)
    if not (0 <= a.x <= W - w and 0 <= a.y <= H - h):
        p.error(f"the badge is {w}x{h}: x must be 0-{W - w} and y 0-{H - h}")
    if not 1 <= a.rate <= MAX_RATE:
        p.error(f"rate must be 1-{MAX_RATE}")
    if a.daily_mb < 0:
        p.error("--daily-mb must be non-negative")
    targets = [address(a.x + x, a.y + y, px) for y, row in enumerate(img) for x, px in enumerate(row)]

    if a.snapshot:
        for attempt in range(3):                     # slow Wi-Fi can cut the 5 MB download short
            try:
                rows = fetch_rows(W, H)
                break
            except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
                print(f"Download failed ({e}), trying again ...", flush=True)
                time.sleep(3)
        else:
            raise SystemExit("Could not read the canvas. Try again.")
        write_png(a.snapshot, [list(zip(row[0::3], row[1::3], row[2::3])) for row in rows])
        print(f"Saved the live board to {a.snapshot} ({W}x{H}).")
        return
    if a.suggest:
        try:
            show_suggestions(w, h)
        except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
            raise SystemExit(f"Could not read the canvas ({e}). Try again.")
        return
    if a.scroll and not a.send:                      # preview: some frames under each other
        step = max(1, scroll_period() // 8)
        sheet = []
        for o in range(0, scroll_period(), step):
            sheet += scroll_frame(o, a.size) + [[(0, 0, 0)] * w] * 2
        write_png("preview.png", sheet)
        print(f"Preview only, nothing sent. Wrote preview.png: every {step}th of {scroll_period()} frames. "
              f"One loop takes {scroll_period() / a.scroll:.0f}s at {a.scroll:g} dots/s.")
        return
    if not (a.send or a.team):
        write_png("preview.png", img)
        print(f"Preview only, nothing sent. Wrote preview.png ({w}x{h}, {len(targets)} pings, "
              f"about {len(targets) / a.rate:.0f}s per pass at {a.rate}/s).")
        print(f"First pixel would be: {targets[0]}")
        return

    try:
        raw = open_socket()
    except PermissionError:
        raise SystemExit("Cannot create ICMPv6 socket. On Linux, check net.ipv4.ping_group_range "
                         "against your user group (id -g). Do not run the auto-updater as root.")
    try:
        budget = DailyBudget(a.daily_mb) if a.daily_mb else None
        sock = BudgetedSocket(raw, budget) if budget else raw
        if budget:
            print(f"Daily traffic allowance: {a.daily_mb} MB estimated paint traffic "
                  f"(UTC; state: {budget.path})", flush=True)
        while True:
            try:
                if a.team:
                    team(sock, a.rate, a.nonstop)
                elif a.scroll:
                    print(f"Scrolling {w}x{h} at {a.x},{a.y}, {a.scroll:g} dots/s. Ctrl+C stops.", flush=True)
                    scroll_watch(sock, a.x, a.y, a.rate, a.size, a.scroll)
                elif a.loop:
                    print(f"Watching {w}x{h} at {a.x},{a.y}. Ctrl+C stops.", flush=True)
                    watch(sock, img, a.x, a.y, a.rate, a.size, a.max_size if a.grow else 0, nonstop=a.nonstop)
                else:
                    print(f"Painted {len(targets)} pixels at {a.x},{a.y} in {paint(sock, targets, a.rate):.1f}s")
                break
            except BudgetExhausted:
                print("\nDaily estimated painting traffic limit reached. Sending paused until midnight UTC.", flush=True)
                if not (a.team or a.loop):
                    raise SystemExit(75)
                day = int(time.time() // 86400)
                while int(time.time() // 86400) == day:
                    time.sleep(min(60, max(0.1, (day + 1) * 86400 - time.time())))
                print("New UTC day; starting with a fresh canvas and allowance.", flush=True)
            except OSError as e:
                if not (a.team or a.loop):
                    raise SystemExit(f"Painting stopped: {e}")
                print(f"\nNetwork/send error ({e}). Painting paused; retrying with fresh data in 5s.", flush=True)
                time.sleep(5)
    except BudgetStateError as e:
        raise SystemExit(str(e))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        raw.close()


if __name__ == "__main__":
    main()
