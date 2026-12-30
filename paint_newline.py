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
  python3 paint_newline.py --team --rate 10000 --nonstop
                                            on a server or VM: never sleep, keep repainting
  python3 paint_newline.py --scroll 2 --size 3
                                            preview a scrolling banner (add --send --loop to paint it)
  options: --x 1416 --y 353 --size 2 --rate 300 --stack
"""
import argparse, base64, collections, errno, http.client, io, json, random, re, shutil, socket, struct, sys, threading, time, urllib.request, zlib

STREAM = "https://pixelpings.ffmuc.net/api/stream?display=1"
TARGET = "https://raw.githubusercontent.com/halael/pixelpings/main/target.json"
# .../main/ above can lag behind main by minutes. So ask which commit main is on (the small request
# "git fetch" starts with: always current, not rate limited) and read target.json from that commit.
REFS = "https://github.com/halael/pixelpings.git/info/refs?service=git-upload-pack"
TARGET_AT = "https://raw.githubusercontent.com/halael/pixelpings/{}/target.json"
PREFIX = "2001:678:ed0:1225"
W, H = 2560, 1440
MAX_RATE = 48000            # the site's limit per /64, from /api/config
TIGHT = False                # stacked size 4 squeezed to 168x57
LETTERS_ONLY = False         # leave the background alone
STACKED = False              # True: NEWLINE over .GENT, 3: NEW over LINE over .GENT
SLICES = 8                   # nonstop: the cool part of the badge is spread over this many rounds
HOT, HEAT_FADE = 0.5, 0.7    # nonstop: hot from this heat on; heat left after each check
OFFLINE = (errno.EHOSTUNREACH, errno.ENETUNREACH, errno.ENETDOWN, errno.EHOSTDOWN, errno.EADDRNOTAVAIL)
PINK, WHITE = (0xFF, 0x2E, 0x6E), (255, 255, 255)
INK, PAPER = WHITE, PINK      # letters and background, swapped by --invert
LIVE = True                  # --team: follow the site's live stream instead of downloading the board again and again
LOOK = "plain"               # or one of LOOKS, for white on pink in one line
LOOKS = {                    # pixel art: background from top to bottom, shadow, lower edge of the letters
    "arcade": (((0xFF, 0x2E, 0x6E), (0xE0, 0x1F, 0x7C), (0xB0, 0x18, 0x8A)), (0x5C, 0x0A, 0x4E), (0xFF, 0xC4, 0xDC)),
    "sunset": (((0xFF, 0x8A, 0x3D), (0xFF, 0x2E, 0x6E), (0x8A, 0x1C, 0x8C)), (0x4A, 0x0D, 0x52), (0xFF, 0xE3, 0xA8)),
    "wine": (((0x60, 0x04, 0x34), (0x60, 0x04, 0x34)), (0xFF, 0x2E, 0x6E), (0xFF, 0xC4, 0xDC)),      # the colour of the block below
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
    "-": "..... ..... ..... .###. ..... ..... .....",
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


GOLD, CYAN, SHINE = (0xFF, 0xD2, 0x3F), (0x5F, 0xE8, 0xFF), (0xFF, 0xE6, 0x80)

HEART = (".##...##.", "####.####", "#########", "#########", ".#######.", "..#####..", "...###...", "....#....")


def motion(img, size):
    """Movement for a decorated badge: a beating heart at the end, and a shine over the letters every 30 seconds.

    Returns (the badge without the heart's pixels, frame), where frame(seconds) gives a key that
    changes with every new frame, and the colours that differ from img at that moment. It only
    depends on the clock, so every copy shows the same frame.
    """
    edge = LOOKS[LOOK][2]
    h, w = len(img), len(img[0])
    off = {(x, y): INK for y in range(h) for x in range(w - 31, w) if img[y][x] == GOLD}      # the heart beats: gold, white
    letters = {}
    for y in range(h):
        for x in range(w):
            if img[y][x] in (INK, edge):
                letters.setdefault(x + y // 2, []).append((x, y))
    still = [[None if (x, y) in off else c for x, c in enumerate(line)] for y, line in enumerate(img)]
    step = 2 * size

    def frame(t):
        lit, at = int(t) % 2 == 0, int(t % 30 * 10)
        if at * step > w + h:
            at = -1
        colours = {} if lit else dict(off)
        if at >= 0:
            for d in range(at * step - step, at * step):
                for q in letters.get(d, ()):
                    colours[q] = SHINE
        return (lit, at), colours

    return still, frame


def decorate(img, size, date="", extra=0):
    """Add a > prompt on the left, a heart on the right and some sparkles. Letters stay where they are.

    With date, that text goes between the letters and the heart: same height and colours, but narrower.
    extra adds that many columns of background on the right.
    Returns (wider image, how many pixels were added on the left).
    """
    if LOOK not in LOOKS or STACKED or INK != WHITE or size < 3:
        return img, 0
    cols, shadow, edge = LOOKS[LOOK]
    ds = max(2, round(size * 0.6))                   # how wide the date's dots are
    pad = 2 * ds + 2
    dw = (sum(4 if ch == " " else 6 for ch in date) - 1) * ds + 2 * pad if date else 0
    h, w, left, right = len(img), len(img[0]), 2 * size, 2 * size + 2 + dw + extra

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
    if date:                                         # the same style as the letters
        text, x = set(), left + w + pad + ds + 1       # a bit more room after the domain name than before the heart
        for ch in date:
            for n, row in enumerate(FONT[ch].split() if ch != " " else ()):
                for c, v in enumerate(row):
                    if v == "#":
                        text.update((x + c * ds + a, 1 + n * size + b) for a in range(ds) for b in range(size))
            x += (4 if ch == " " else 6) * ds
        for x, y in text:
            for k in range(1, max(1, size // 2) + 1):
                if (x + k, y + k) not in text:
                    dot(x + k, y + k, 1, shadow)
        for x, y in text:
            out[y][x] = INK if (x, y + 1) in text else edge
    if size > 3:                                     # a small heart at the end, with the same shadow as the >
        heart = [(total - 11 - extra // 2 + c, h // 2 - 4 + n) for n, row in enumerate(HEART) for c, v in enumerate(row) if v == "#"]
        for rgb, off in ((shadow, 1), (GOLD, 0)):
            for x, y in heart:
                dot(x + off, y + off, 1, rgb)
    free = set(cols)
    for letter, col, row, rgb in ((7, 1, 1, CYAN), (7, 3, 2.6, GOLD), (7, 4.4, 0.8, WHITE)):
        x, y = left + 2 + int((6 * letter + col) * size), 1 + int(row * size)
        arm = 1 if rgb == WHITE else 2               # a small four-pointed star
        for k in range(-arm, arm + 1):
            dot(x + k, y, 1, rgb, free)
            dot(x, y + k, 1, rgb, free)
    return out, left


def pad_rows(img, size, pad, top):
    """Add `top` rows above and `pad` rows below a pixel art badge. The letters' shadow runs on below."""
    cols, shadow, edge = LOOKS[LOOK]
    h, w = len(img), len(img[0])
    ink = {(x, y) for y in range(h - 3, h) for x in range(w) if img[y][x] in (INK, edge)}
    below = [[shadow if any((x - k, y - k) in ink for k in range(1, max(1, size // 2) + 1)) else cols[-1]
              for x in range(w)] for y in range(h, h + pad)]
    return [[cols[0]] * w for _ in range(top)] + img + below


def light_line(img, still, frame, rows):
    """Add a dark line of `rows` pixels under the badge, with a flash of light running along it from left to right.

    Takes and returns what motion() returns, plus img. The line is left to copies fast enough to move the light.
    """
    dark, w, h = LOOKS[LOOK][0][-1] if LOOK == "wine" else LOOKS[LOOK][1], len(img[0]), len(img)
    tail = (INK, INK, SHINE, GOLD, (0xFF, 0x2E, 0x6E))       # from the front to the back
    run, rest = 4.5, 1.0                             # seconds for one pass, and between two passes
    img = img + [[dark] * w for _ in range(rows)]
    still = still + [[None] * w for _ in range(rows)]

    def lit(t):
        key, colours = frame(t) if frame else (None, {})
        n = int(t % (run + rest) * 10)               # 10 steps per second
        part = min(1.0, n / 10 / run)                # how much of this pass is done
        length = 8 + int(24 * part)                  # each colour of the tail gets longer with the speed
        front = int(part * part * (w + 5 * 32))      # it starts slowly and gets faster and faster
        colours = dict(colours)
        for k, c in enumerate(tail if part < 1 else ()):
            for x in range(max(0, front - (k + 1) * length), min(w, front - k * length)):
                for y in range(h, h + rows):
                    colours[x, y] = c
        return (key, min(n, int(run * 10))), colours

    return img, still, lit


# Around the pink ring right of the letters: 1 bit per pixel of this box, set where only wallpaper was.
# The ring and its arrows are not in it, so we never paint on them.
RING_BOX = (1893, 957, 2077, 1108)
RING_FREE = (
    'c-rljJ#yPH5QP_p$M9r4LXpOW#=JsG7aH>_If6<RP6*88KDh#pkQ)SLx}ao16WKqIl<X5^gn|-3QQ+Hs3t(%#j#>=>gm<(98sjCljMD|}LB{ma'
    '9027UJH`3E4j%8Op6YNpxtIIlViu>;+_^-HfmjT(KMNH9JbBWAU*_!_LuDPa-NxTRmUxQa2IOE;;luWwCJZenX7f&yTB=67i4&4<sdB579?FuF'
    'Zk6I;Y7|~pDIRaym{x29O<f`fY8QnzkqcuaIms;wO?Ffak<18gQD_Rg7}?RTDeU3Il@qxv4$YvRgk;9}_}GMZ&~ZIQ_OzJNuvi(z%!Ylk>{Vp<'
    'l2w;oHf(t0%m=6O*epdBrRa7Vk2y+}L^1nCG0C14R}!xHRZ36sD`=7IrD&oQ(ow?fQFdCehb&<d&Rc8*2Q8&2At%8d201Nwz<7$pZY0HuK`_N$'
    '7mNyh77Wm9zFFapu{}cQNn#`&h@V)leTCGiX;^9w4ji04K<-!U6`MVjfwB^5dEz`rP&`&jtsxm0k6?I0Z0IM7g)xNzJ9-lR0bW|DRj?FnuE14Q'
    'F;^2s>+tz4PIjUMI&i%40B;|&QEVCGg5{lQHbJmqjQ{3cMR6BQU_3*W^&Q+uE*M@6xN0tNZkQ)=jD3a+3?A+AWyPeVF1R!$v;y%$uKA<jBvA&$'
    '4~X4q#cb({z2szO+`%5rbk9`tmJ`b+EqH90Ov9NT7mV%<n0?FmdBGUQfF{x2vtZtIE8z~vmj!d3(39Z|cZ#KEPb*HB_zO?+XM?{sT<crIf9uUL'
    'Rk)7pxQ_pLBst@F@jG~--2${D?G?-6^#R^B3>z#5qu_a+d&M_;FTe7kD|nPHRC+)=3f^&N(eqVLZo!%HxE}w4B_7dN=##MY5P}W%AM$=}L<ZG!'
    'Xjs~oK`yWliVHV6j9Zh#Z8Wz;jPdZ`mWcDp4HRQ+pj=i=C!k`ZeHCLoVBQ!HcX*N&#qb?|6*&Yx!FV?|Ji&d?vjLu4I;q!vfN8j&q)n_1m(RDi'
    '({LPrK0@e1!#AnBefm*P<L_^G$#FyU4-xpRdH'
)


def around_ring(img, still, frame, x, y):
    """Put the badge's background around the ring, with some stars. The ring itself is left alone.

    Takes the badge at x, y and returns the bigger (img, still, frame, x, y); None marks pixels that aren't ours.
    """
    x0, y0, x1, y1 = RING_BOX
    raw, wide, ground = zlib.decompress(base64.b85decode("".join(RING_FREE))), x1 - x0, LOOKS[LOOK][0][-1]
    left, top, w = min(x, x0), min(y, y0), max(x + len(img[0]), x1) - min(x, x0)
    back = [[None] * w for _ in range(max(y + len(img), y1) - top)]

    def ours(i, j):
        n = (j - y0) * wide + i - x0
        return x0 <= i < x1 and y0 <= j < y1 and raw[n >> 3] >> (n & 7) & 1

    for j in range(y0, y1):
        for i in range(x0, x1):
            if ours(i, j):
                back[j - top][i - left] = ground
    for i, j, arm, rgb in ((1903, 972, 3, GOLD), (2061, 966, 3, INK), (2066, 1000, 2, CYAN), (1900, 1012, 2, INK), (1960, 1000, 2, CYAN),
                           (2002, 1003, 2, INK), (2068, 1030, 2, GOLD), (2020, 1095, 2, CYAN), (2070, 1097, 2, GOLD)):
        for k in range(-arm, arm + 1):
            for a, b in ((i + k, j), (i, j + k)):
                if ours(a, b):
                    back[b - top][a - left] = rgb
    out = []
    for part in (img, still):
        rows = [list(row) for row in back]
        for j, row in enumerate(part):
            rows[y - top + j][x - left:x - left + len(row)] = row
        out.append(rows)
    dx, dy = x - left, y - top

    def shifted(t):
        key, colours = frame(t)
        return key, {(i + dx, j + dy): c for (i, j), c in colours.items()}

    return out[0], out[1], shifted if frame else None, left, top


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


def paint(sock, targets, rate):
    """Send one echo request per pixel. The kernel fills in the ICMPv6 checksum."""
    random.shuffle(targets)                          # lost pings show as specks, not missing rows
    start, down = time.monotonic(), False
    for i, addr in enumerate(targets):
        packet = struct.pack("!BBHHH", 128, 0, 0, 0x4E4C, i & 0xFFFF)
        while True:
            try:
                sock.sendto(packet, (addr, 0, 0, 0))
                break
            except OSError as e:
                if e.errno in (errno.ENOBUFS, errno.EAGAIN):
                    time.sleep(0.002)                # send queue full, try again
                elif e.errno in OFFLINE:             # Wi-Fi dropped or the Mac just woke up
                    if not down:
                        print("\nNetwork is down, waiting for it to come back ...", flush=True)
                        down = True
                    time.sleep(2)
                    start = time.monotonic() - i / rate      # no catch-up burst afterwards
                else:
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
            if img[y][x] is not None:                # None: not ours to paint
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
    With nonstop, never sleep: between checks, keep repainting at `rate`. Pixels that keep
    getting painted over are "hot" and go into every round; the rest of the badge is spread
    over `SLICES` rounds, so it is still all repainted every second or two.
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

    heat = {}                                        # nonstop: (x, y) -> how often it was broken lately

    def warm(broken_now):
        """nonstop: after a check, cool every pixel down and heat up the broken ones."""
        for p in list(heat):
            heat[p] *= HEAT_FADE
            if heat[p] < 0.05:
                del heat[p]
        for p in broken_now:
            heat[p] = heat.get(p, 0) + 1

    def keep_painting(seconds):
        """nonstop: for `seconds`, paint rounds of all hot pixels plus a slice of the rest."""
        addr = {(x, y): address(bx + x, by + y, img[y][x]) for g in groups for x, y in g}
        letters = set(groups[0])
        hot = sorted((p for p, v in heat.items() if v >= HOT and p in addr),
                     key=lambda p: (p not in letters, -heat[p]))[:max(1, rate // 4)]
        hot_set = set(hot)
        rest = [a for p, a in addr.items() if p not in hot_set]
        random.shuffle(rest)
        hot = [addr[p] for p in hot]
        end, k = time.monotonic() + seconds, 0
        while time.monotonic() < end:
            paint(sock, hot + rest[k::SLICES], rate)
            k = (k + 1) % SLICES
        return len(hot)

    while True:
        if moved and moved():
            return
        try:
            more = size < max_size                   # also read the ground we could grow into
            rows = fetch_rows(min(W, bx + w + 72 * more), min(H, by + h + 16 * more))
            fails = 0
        except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
            fails += 1
            delay = min(60, 5 * 2 ** (fails - 1))
            if nonstop:
                print(f"\nCan't read the canvas ({e}). Painting blind, next check in {delay}s.", flush=True)
                keep_painting(delay)
                continue
            print(f"\nCan't read the canvas ({e}). Painting one pass blind, next check in {delay}s.", flush=True)
            paint(sock, [address(bx + x, by + y, img[y][x]) for g in groups for x, y in g], rate)
            time.sleep(delay)
            continue

        now = time.monotonic()
        broken = [[(x, y) for x, y in g
                   if tuple(rows[by + y][(bx + x) * 3:(bx + x) * 3 + 3]) != img[y][x]] for g in groups]
        flat = {p for g in broken for p in g}
        intact = 1 - len(flat) / total
        fixed = len(broken_before - flat) / (now - last_check) if broken_before is not None else 0
        broken_before, last_check = flat, now
        if nonstop:
            warm(flat)

        settled = settled or intact >= 0.7 or now - begun > 300
        low_since = None if intact >= 0.7 or not settled else (low_since or now)
        calm = intact >= 0.99
        pause = fast if nonstop else min(slow, pause * 2) if calm else fast
        hot_now = sum(v >= HOT for v in heat.values())
        doing = ("nonstop at %d/s, %d hot" % (rate, hot_now) if nonstop
                 else "calm, next check in %ds" % pause if calm else "repairing at %d/s" % rate)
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
                heat.clear()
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
            heat.clear()
            continue

        if nonstop:                                  # hot pixels every round, the rest in slices
            keep_painting(pause)
            continue

        # Pings get lost on Wi-Fi, so repeat the broken pixels for a while, letters first.
        start, sent = time.monotonic(), 0
        for _ in range(8):
            for g in broken:
                if g and (not sent or time.monotonic() - start < fast):
                    paint(sock, [address(bx + x, by + y, img[y][x]) for x, y in g], rate)
                    sent += len(g)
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
    seen = {"rows": None, "t": 0, "error": None, "stop": False}

    def checker():                                   # downloads the board in the background
        while not seen["stop"]:
            t = time.time()
            try:
                seen["rows"], seen["t"], seen["error"] = fetch_rows(min(W, bx + w), min(H, by + h)), t, None
            except (OSError, ValueError, zlib.error, http.client.HTTPException) as e:
                seen["error"] = e
            time.sleep(fast)

    threading.Thread(target=checker, daemon=True).start()
    heat, handled, tty = {}, 0, sys.stdout.isatty()
    last, pending, pos = None, [], 0
    chunk = max(1, int(rate * 0.05))                 # about 50 ms of pings at a time
    try:
        while True:
            if moved and moved():
                return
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
            elif seen["error"] is not None:
                print(f"\nCan't read the canvas ({seen['error']}). Painting on.", flush=True)
                seen["error"] = None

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


def live_watch(sock, img, bx, by, rate, moved, nonstop=False, frame=None):
    """Hear about every change and repaint only what really broke, letters first.

    With nonstop, spare speed is used while someone is painting over us: it goes to pixels that
    keep getting hit, then to a pass over the whole badge. When it is calm, almost nothing is sent.
    With frame, from motion(), it also paints the moving parts.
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
    base, real, key, over, moving = dict(goal), {}, None, {}, {}
    hot, hot_at, next_hot, at, busy = [], 0, 0.0, 0, 0.0
    credit = 0.0
    start = last = shown = connected = time.monotonic()
    sent, tty, board = 0, sys.stdout.isatty(), Follower(goal).start()
    try:
        while True:
            if moved():
                return True
            now = time.monotonic()
            if board.heard and now - board.heard < 45:
                connected = now
            elif now - connected > (60 if board.epoch is None else 30):
                return False
            if frame:
                new_key, colours = frame(time.time())
                if new_key != key:
                    new = {(by + y) * W + bx + x: c for (x, y), c in colours.items()}
                    for i in over.keys() | new.keys():
                        c = new.get(i, base[i])
                        if c != goal[i]:
                            goal[i], addr[i], moving[i] = c, address(i % W, i // W, c), now + 4
                            due.pop(i, None)
                            bad.add(i)
                            queues[0].appendleft(i)
                    key, over = new_key, new
            while board.news:
                broke = 0
                for i, c in board.news.popleft():
                    real[i] = c
                    if c == goal[i]:
                        bad.discard(i)
                        due.pop(i, None)
                    elif i not in bad:
                        bad.add(i)
                        queues[rank[i]].append(i)
                        if moving.get(i, 0) > now:   # just another copy that is a moment behind
                            continue
                        broke += 1
                        n, t = hits.get(i, (0.0, now))
                        hits[i] = (n * 0.5 ** ((now - t) / 6) + 1, now)
                if broke > len(goal) * 0.002:
                    busy = now + 8 + 2 * board.gap
            while waiting and waiting[0][0] <= now:  # painted, but it never showed up: the ping got lost
                t, i = waiting.popleft()
                if due.get(i) == t:
                    del due[i]
                    if real.get(i) == goal[i]:       # changed and changed back: that is never reported
                        bad.discard(i)
                    elif i in bad:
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
            if batch:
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
           "scroll": t.get("scroll", 0), "look": t.get("look", "plain"), "decorate": t.get("decorate") is True,
           "date": t.get("date", ""), "pad": t.get("pad", 0)}
    if (not isinstance(out["date"], str) or len(out["date"]) > 20
            or any(ch not in FONT and ch != " " for ch in out["date"].upper())):
        raise ValueError(f"date must be at most 20 of these characters: {''.join(sorted(FONT))} and space")
    out["date"] = out["date"].upper().strip()
    if type(out["pad"]) is not int or not 0 <= out["pad"] <= 8:
        out["pad"] = 0
    out["around_ring"] = t.get("around_ring") is True
    out["right"] = t.get("right", 0)
    if type(out["right"]) is not int or not 0 <= out["right"] <= 40:
        out["right"] = 0
    out["line"] = t.get("line", 0)
    if type(out["line"]) is not int or not 0 <= out["line"] <= 8:
        out["line"] = 0
    out["pad_top"] = t.get("pad_top", out["pad"])
    if type(out["pad_top"]) is not int or not 0 <= out["pad_top"] <= 8:
        out["pad_top"] = 0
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


GAME_OVER = True                                     # the event ended: never send again


def main_commit():
    """The commit the repo's main branch is on now, or None if GitHub can't be asked."""
    try:
        req = urllib.request.Request(REFS, headers={"User-Agent": "newline-painter"})
        with urllib.request.urlopen(req, timeout=10) as res:
            found = re.search(rb"([0-9a-f]{40}) refs/heads/main", res.read(200_000))
        return found.group(1).decode() if found else None
    except (OSError, ValueError, http.client.HTTPException):
        return None


def team(sock, rate, nonstop=False):
    """Paint the shared target and follow it whenever it changes."""
    state = {"target": None, "next": 0, "live_again": 0, "commit": None}

    def refresh_or_live():
        """Also stop the ordinary watching now and then, to try the live stream again."""
        return refresh() or LIVE and time.monotonic() >= state["live_again"]

    def refresh():
        """True if the target changed. Keeps the old one if the new one can't be read."""
        if time.monotonic() < state["next"]:
            return False
        state["next"] = time.monotonic() + random.uniform(15, 25)
        commit = main_commit()
        if commit and commit == state["commit"] and state["target"]:
            return False                             # main hasn't moved, so neither has the target
        if not commit:                               # GitHub's git side is down: the slow way, less often
            state["next"] = time.monotonic() + random.uniform(60, 120)
        try:
            new = read_target(TARGET_AT.format(commit) if commit else TARGET)
            state["commit"] = commit
            set_look(new["stack"], new["tight"], new["ground"], new["look"])
            img = badge(new["size"])
            if not (0 <= new["x"] <= W - len(img[0]) and 0 <= new["y"] <= H - len(img)):
                raise ValueError("target is outside the board")
        except (OSError, ValueError, http.client.HTTPException) as e:
            old = state["target"]
            if old:
                set_look(old["stack"], old["tight"], old["ground"], old["look"])
            print(f"\nCan't read the shared target ({e}). "
                  + ("Staying where we are." if old else "Trying again in a minute."), flush=True)
            return False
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
        still, frame = img, None
        if t["decorate"] and not t["scroll"]:
            more, left = decorate(img, t["size"], t["date"], t["right"])
            if x >= left and x - left + len(more[0]) <= W:
                img, x = more, x - left
                if left:                             # the heart is left to copies fast enough to let it beat
                    still, frame = motion(img, t["size"])
        pad, top = t["pad"], t["pad_top"]
        if (pad or top) and LOOK in LOOKS and not t["scroll"] and not STACKED and INK == WHITE and top <= y <= H - len(img) - pad:
            img, still, y = pad_rows(img, t["size"], pad, top), pad_rows(still, t["size"], pad, top), y - top
            if frame:
                frame = lambda now, inner=frame: (lambda key, c: (key, {(i, j + top): v for (i, j), v in c.items()}))(*inner(now))
        if t["line"] and LOOK in LOOKS and not t["scroll"] and not STACKED and INK == WHITE and y + len(img) + t["line"] <= H:
            img, still, frame = light_line(img, still, frame, t["line"])
        if t["around_ring"] and LOOK in LOOKS and (x + len(img[0]), y) == (RING_BOX[2], 1042) and len(img) == 43:
            img, still, frame, x, y = around_ring(img, still, frame, x, y)      # only fits this one place
        print(f"\nTeam target: {len(img[0])}x{len(img)} at {x},{y}. Ctrl+C stops.", flush=True)
        if t["scroll"] and t["stack"] is False:
            scroll_watch(sock, t["x"], t["y"], rate, t["size"], t["scroll"], moved=refresh)
            continue
        if LIVE and time.monotonic() >= state["live_again"]:
            if live_watch(sock, img if nonstop else still, x, y, rate, refresh, nonstop, frame if nonstop else None):
                continue
            state["live_again"] = time.monotonic() + random.uniform(600, 900)
            print("\nCan't follow the live stream here. Checking the board the old way for a while.", flush=True)
        watch(sock, still, x, y, rate, t["size"], moved=refresh_or_live, nonstop=nonstop)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--team", action="store_true", help="paint the shared target from the repo and follow it")
    p.add_argument("--x", type=int, default=1416, help="left edge")
    p.add_argument("--y", type=int, default=353, help="top edge")
    p.add_argument("--rate", type=int, default=300, help="pings per second (site limit 48000)")
    p.add_argument("--size", type=int, default=2, choices=range(1, 9), help="pixels per letter dot")
    p.add_argument("--send", action="store_true", help="really paint")
    p.add_argument("--loop", action="store_true", help="watch and repair until Ctrl+C")
    p.add_argument("--nonstop", action="store_true",
                   help="with --team or --loop: never sleep, keep repainting the whole badge (servers and VMs only)")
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

    if GAME_OVER:
        print("The game is over, thanks for painting! Nothing is sent anymore.", flush=True)
        sys.exit(3)                                  # team.py stops for good on this code
    sock = open_socket()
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
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
