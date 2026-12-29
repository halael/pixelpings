# NEWLINE.GENT on Pixelpings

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
   python3 team.py --rate 300 --daily-mb 2000
   ```

   Start here for a small cloud VM. The optional `--daily-mb 2000` caps estimated **painting** traffic
   at 2,000 decimal MB per UTC day (roughly 62 GB over a 31-day month).
   It does not cap HTTPS requests, other VM traffic, or actual cloud-provider billing.
   Check your cloud provider's usage and set cost alerts separately.

   The allowance is shared by budget-enabled processes for the same user using the same limit,
   persisted in `~/.local/state/pixelpings/traffic.json`, and survives updater restarts.
   Unused reservations from a crash count conservatively against the budget. The painter pauses
   until midnight UTC if it runs out, and will not paint if the budget state is invalid.
   `--daily-mb 0` (the default) disables the estimate-based cap.

If Linux says "Operation not permitted", allow unprivileged ICMP echo sockets for your group
instead of running the auto-updater as root. On a dedicated VM:

```bash
sudo sysctl -w "net.ipv4.ping_group_range=$(id -g) $(id -g)"
echo "net.ipv4.ping_group_range = $(id -g) $(id -g)" | sudo tee /etc/sysctl.d/99-pixelpings.conf
```

This replaces the existing ping group range; check with the administrator on shared machines.

No IPv6? Test with `ping6 pixelpings.ffmuc.net` (or `ping -6` on Linux).

`team.py` checks the current main commit every 15–25 seconds and downloads/restarts `paint_newline.py` when it changes. It does not update `team.py` itself. So your computer runs whatever is in `main`, also later changes. Only use it if you trust the people who can push here. To run a fixed version instead, download `paint_newline.py` and run `python3 paint_newline.py --team`.

## How team mode works

Everyone paints the same badge in the same place. The place is in [`target.json`](target.json), and every copy of the script checks that file every minute or two. When it changes, everyone moves within about 5 minutes, without restarting. Changes to `paint_newline.py` reach everyone running `team.py` after the next successful update check.

Each copy downloads the board once and then follows the site's live stream of changes. It repaints only the pixels that broke, letters first. If the stream doesn't work on your network, it checks the board every few seconds instead. Without a fresh canvas or a valid shared target, it pauses painting rather than guessing. You don't have to divide the work: the order is random, so several people fill the gaps together.

By default it sends at most 300 pings per second. The site allows 48,000, but Wi-Fi loses most of them if you go much faster. A server or VM on a wired connection can do 10,000. The site's limit counts per /64 network, so all copies on one network share those 48,000.

With `--nonstop`, spare speed is used while someone is painting over the badge: for the pixels that keep getting hit, and for passes over the whole badge. When it is calm, almost nothing is sent. Snapshot fallback only repairs observed damage. Use nonstop only on a server or VM, within the site rules and your traffic allowance.

## Unattended Linux server (optional)

On a Linux host with systemd, clone the repository into `~/pixelpings` and install the
included service template. Stop any existing tmux painter first so that you run only one copy.

```bash
cd ~/pixelpings
sudo install -m 0644 deploy/pixelpings@.service /etc/systemd/system/pixelpings@.service
sudo systemctl daemon-reload
sudo systemctl enable --now "pixelpings@$(id -un).service"
journalctl -u "pixelpings@$(id -un).service" -f
```

The example service expects the checkout in `/home/<user>/pixelpings`, runs as that user
(with no root privileges), starts after reboot and uses the 300/s, 2,000 MB/day defaults above.
Adjust the unit if the home or script path differs. See logs with `journalctl`;
stop with `sudo systemctl disable --now "pixelpings@$(id -un).service"`.

## Offline tests

```bash
python3 -m unittest discover -s tests -v
```

These tests mock network access and do not send real pings.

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
| `look` | `plain`, or pixel art: `arcade` (pink to purple), `sunset` (orange to purple) or `classic` (pink with a shadow). Only for white letters in one line that don't scroll |
| `decorate` | `true`: adds a `>` and a cursor beside the pixel art badge, and sparkles. Needs `size` × 2 free pixels on the left and `size` × 2 + 2 on the right. `x`, `y` stay the corner of the badge itself |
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
