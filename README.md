# NEWLINE.GENT on Pixelpings

Help paint **NEWLINE.GENT** on the [Pixelpings](https://pixelpings.ffmuc.net/) board at 40C3, and keep it there.
One IPv6 ping paints one pixel, and other people paint over it all the time. The more of us repair it, the better it holds.

[NewLine](https://newline.gent/) is the free hacker event at Hackerspace Gent, 21-23 May 2027.

## Join in

You need macOS or Linux, Python 3.9 or newer, and a network with IPv6 (the congress network has it). There is nothing to install.

```bash
curl -O https://raw.githubusercontent.com/halael/pixelpings/main/team.py
```

```bash
python3 team.py
```

`team.py` downloads `paint_newline.py` next to itself and runs it in team mode. Every minute or two it checks the repo for a newer version and restarts the painter with it, so you never have to download it again. If the painter crashes, it starts again.

This means your computer runs whatever is in this repo's `main` branch, also later changes. Only use it if you trust the people who can push here. To run a fixed version instead, download `paint_newline.py` and run `python3 paint_newline.py --team`.

Leave it running and keep your laptop awake. Closing the lid stops it. Press Ctrl+C to stop.

On a Mac, this keeps it from falling asleep while the lid is open:

```bash
caffeinate -i -s python3 team.py
```

If Linux says "Operation not permitted", run it with `sudo`.

No IPv6? Test with `ping6 pixelpings.ffmuc.net` (or `ping -6` on Linux).

## How team mode works

Everyone paints the same badge in the same place. The place is in [`target.json`](target.json), and every copy of the script checks that file every minute or two. When it changes, everyone moves within about 5 minutes, without restarting. Changes to `paint_newline.py` reach everyone running `team.py` within about 2 minutes.

Each copy looks at the live board, finds the broken pixels and repaints only those, letters first. You don't have to divide the work: the order is random, so several people fill the gaps together.

By default it sends at most 300 pings per second. The site allows 48,000, but Wi-Fi loses most of them if you go much faster.

On a server or VM with a wired IPv6 connection, 10,000 per second is fine:

```bash
python3 team.py --rate 10000
```

The site's limit counts per /64 network, so all copies on one network share those 48,000.

Normally the script sleeps between checks of the board: up to a minute while the badge is intact. On a server or VM you can add `--nonstop`. It never sleeps and keeps repainting the whole badge between checks, broken pixels first, so damage is gone within a fraction of a second:

```bash
python3 team.py --rate 10000 --nonstop
```

At 10,000 per second that is about 5 Mbit/s, or roughly 55 GB a day. Check what your host charges for outgoing traffic. Don't use it on a laptop or on Wi-Fi.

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
