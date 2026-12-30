# NEWLINE.GENT on Pixelpings

> **The game is over.** The painter no longer sends anything, and `team.py` stops by itself. Thanks for painting!

Help paint **NEWLINE.GENT** on the [Pixelpings](https://pixelpings.ffmuc.net/) board at 40C3, and keep it there.
One IPv6 ping paints one pixel, and other people paint over it all the time. The more of us repair it, the better it holds.

[NewLine](https://newline.gent/) is the free hacker event at Hackerspace Gent, 21-23 May 2027.

## Join in

You need macOS or Linux, Python 3.9 or newer, and a network with IPv6 (the congress network has it). There is nothing to install.

### On a laptop

1. Download the script:

   ```bash
   curl -O https://raw.githubusercontent.com/halael/pixelpings/main/team.py
   ```

2. Start it:

   ```bash
   python3 team.py
   ```

   On a Mac, use `caffeinate -i -s python3 team.py` so it doesn't fall asleep while the lid is open.

3. Leave it running and keep your laptop awake. Closing the lid stops it. Press Ctrl+C to stop.

### On a server or VM

1. Download the script:

   ```bash
   curl -O https://raw.githubusercontent.com/halael/pixelpings/main/team.py
   ```

2. Start it, in `tmux` or `screen` so it keeps running when you log out:

   ```bash
   python3 team.py --rate 10000 --nonstop
   ```

   This sends up to 10,000 pings per second while the badge is under attack: at most about 55 GB of traffic a day. Only on a wired connection, not on Wi-Fi.

If Linux says "Operation not permitted", run it with `sudo`.

No IPv6? Test with `ping6 pixelpings.ffmuc.net` (or `ping -6` on Linux).

`team.py` keeps itself up to date: every minute or two it downloads the newest `paint_newline.py` from this repo and restarts with it. So your computer runs whatever is in `main`, also later changes. Only use it if you trust the people who can push here. To run a fixed version instead, download `paint_newline.py` and run `python3 paint_newline.py --team`.

## How team mode works

Everyone paints the same badge in the same place. The place is in [`target.json`](target.json), and every copy of the script checks that file every minute or two. When it changes, everyone moves within about 5 minutes, without restarting. Changes to `paint_newline.py` reach everyone running `team.py` within about 2 minutes.

Each copy downloads the board once and then follows the site's live stream of changes. It repaints only the pixels that broke, letters first. If the stream doesn't work on your network, it checks the board every few seconds instead. You don't have to divide the work: the order is random, so several people fill the gaps together.

By default it sends at most 300 pings per second. The site allows 48,000, but Wi-Fi loses most of them if you go much faster. A server or VM on a wired connection can do 10,000. The site's limit counts per /64 network, so all copies on one network share those 48,000.

With `--nonstop`, spare speed is used while someone is painting over the badge: for the pixels that keep getting hit, and for passes over the whole badge. When it is calm, almost nothing is sent. Use that only on a server or VM.

## Moving the badge

This is for people who can push to this repo. Edit `target.json`:

| Key | Meaning |
| --- | --- |
| `x`, `y` | Top left corner on the 2560x1440 board |
| `size` | 1 to 8, pixels per letter dot |
| `stack` | `true`: NEWLINE above .GENT. `false`: one line. `3`: NEW, LINE and .GENT on three lines |
| `tight` | `true`: size 4 stacked becomes 168x57 instead of 168x62 |
| `ground` | `pink` (white letters), `white` or `black` (pink letters). Use the colour the empty board has right now |
| `active` | `false` pauses everyone |
| `look` | `plain`, or pixel art: `arcade` (pink to purple), `sunset` (orange to purple) `wine` (dark, with a pink shadow) or `classic` (pink with a shadow). Only for white letters in one line that don't scroll |
| `decorate` | `true`: adds a `>`, a cursor and sparkles to the pixel art badge. Copies with `--nonstop` also let the heart beat and run a shine over the letters every 30 seconds. Needs `size` × 2 free pixels on the left and `size` × 2 + 2 on the right. `x`, `y` stay the corner of the badge itself |
| `pad` | 0 to 8: extra rows of background above and below the pixel art badge |
| `date` | With `decorate`: text between the letters and the heart, in the same style and height but narrower, for example `"21-23 MAY"`. At size 5 that makes the badge 550 wide instead of 381. Leave it out for no date |
| `pad_top` | Rows above only, if they should differ from `pad` |
| `line` | 0 to 8: a dark line that many pixels high under the badge, with a light running along it (moved by copies with `--nonstop`) |
| `right` | 0 to 40: extra columns of background on the right, with `decorate` |
| `around_ring` | `true`: our background around the pink ring at 1530,1042, without touching the ring. Does nothing anywhere else |
| `scroll` | `0`: still. A number: the text scrolls like a banner, that many dots per second (one line only). Each frame changes thousands of pixels, so keep it slow: `1` at size 5, `2` at size 3 |

Stacked sizes: 3 = 127x47, 4 = 168x62, 5 = 209x77, 6 = 250x92. Three lines: 3 = 91x71, 4 = 120x94, 5 = 149x117, 6 = 178x140.

To find a free spot, save the live board as a picture and look at it. This sends no pings:

```bash
python3 paint_newline.py --snapshot board.png
```

## Play nice

- Don't put the badge on top of other people's art, flags or text. Use empty space or leftover noise.
- If someone paints a real picture over us, move instead of fighting it.
- Keep the default rate on Wi-Fi. On a server or VM, stay at 10,000 or below.

## Paint on your own

Without `--team` you choose the place yourself. Without `--send` it only writes a preview and sends nothing.

```bash
python3 paint_newline.py --stack --size 3 --x 1222 --y 58
```

Run `python3 paint_newline.py --help` for all options.
