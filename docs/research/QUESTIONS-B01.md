# B01 — exact command to apply on the laptop

Run from the checkout of this branch (`auto/r2-bugs`), as the desktop user, with a
sudo timestamp already available:

```bash
cd ~/projects/sunbeam && git switch auto/r2-bugs && sudo ./packaging/apply-b01.sh
```

What it does, in order:

1. backs up `/etc/sudoers.d/sunbeam-display`, `/usr/local/lib/sunbeam/display-priv`,
   `~/.config/sunshine/sunshine.conf` and `~/.config/sunshine/apps.json` under
   `/var/backups/sunbeam/b01-<UTC timestamp>/` with a `manifest`;
2. installs `packaging/display-priv` at `/usr/local/lib/sunbeam/display-priv` (0755);
3. enumerates the real `card-*` connectors under `/sys/class/drm`, writes an exact-argv
   drop-in (`user ALL=(root) NOPASSWD: … connector <NAME> on|off` and `backlight 0|4`)
   and validates it with `visudo -cf` before installing it at mode 0440;
4. rewrites every `vdisplay` command in `sunshine.conf`/`apps.json` to the single
   installed path and turns the string `"elevated": "false"` into a boolean.

If any step fails it restores every file it touched and exits non-zero.

Verify (read-only):

```bash
sudo visudo -c
grep -n 'display-priv' /etc/sudoers.d/sunbeam-display
sudo -n /usr/local/lib/sunbeam/display-priv backlight 0 && echo "grant works"
grep -n 'global_prep_cmd' ~/.config/sunshine/sunshine.conf
python3 -c 'import json,os;print(json.load(open(os.path.expanduser("~/.config/sunshine/apps.json")))[0]["elevated"])'
```

Revert:

```bash
sudo ./packaging/revert-b01.sh
```

The scripts were exercised only in a temporary fake root (`DESTDIR`, `SUDO_BIN=`),
including the validation-failure rollback. `visudo` is not installed on this build
host, so the installer's structural fallback validator ran here; on the laptop the
real `visudo -cf` path runs. No laptop or remote host was contacted.
