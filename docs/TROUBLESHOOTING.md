# Troubleshooting Guide

The commands below assume the container is named `bind`. Change the name if yours differs.

## Container Issues

### Container exits or restarts in a loop
```bash
docker ps -a --filter name=bind
docker logs --tail 100 bind
```
One container runs two processes (the daemon and the web server). If either one stops, the container exits so Docker can restart it. The log shows which one failed.

### "Permission denied" or database errors on start
By default the container gives `/app/data` to `PUID:PGID` (default `1001:1001`) and runs as that user. If the folder is not writable by that user, the container exits with:
```
BIND: the data folder /app/data is not writable by user 1001:1001.
      Fix it on the host, for example:  chown -R 1001:1001 <your data folder>
      or set PUID and PGID to the owner of that folder.
```
Two fixes:

- Set `PUID` and `PGID` to the owner of the host folder (`ls -ln /path/to/bind-data` shows the numbers), for example `-e PUID=1000 -e PGID=1000`.
- Or change the folder's owner: `sudo chown -R 1001:1001 /path/to/bind-data`.

A blank `PUID` or `PGID` counts as not set and selects 1001. Platform templates that fill in other numbers (Unraid 99:100, TrueNAS 568, MOS 500) therefore run as 1001:1001, and can give the whole folder to that user, if a field is cleared. Keep both filled in, and check the owner with `ls -ln` after the first start.

On shares that use ACLs (Synology-style shares) or some network mounts, the container cannot change the owner and prints "could not change the owner". That is fine if the folder is writable. If it is not, set `PUID` and `PGID` to the folder's owner, or start with `--user UID:GID`. With `--user`, the folder must already be writable by that user.

Named volumes need no change.

### Starting with all capabilities dropped or a read-only file system

- `--cap-drop ALL` (or a platform that drops all capabilities) needs `--user UID:GID` as well. Without it the container stops with "setpriv: setresuid failed: Operation not permitted", because changing user needs a capability. With `--user`, the data folder must already be writable by that user.
- `--read-only` needs a writable `/tmp`: add `--tmpfs /tmp`. Without it the web server stops with "No usable temporary directory".

### "exec format error"
`latest` is amd64 (Intel/AMD) only until 3.0.0 is released. The `edge` tag and the 3.0.0 release candidates are also built for arm64; the arm64 build is tested by emulation only and has not yet run on real ARM hardware.

### Container shows "unhealthy"
```bash
docker inspect --format '{{json .State.Health}}' bind
docker exec bind python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:5050/health').read())"
```

---

## Runtime Issues

### RSS feed or web UI not accessible
```bash
docker ps --filter name=bind          # is it running, and is 5050 published?
curl http://localhost:5050/health     # run on the Docker host
curl http://localhost:5050/feed.xml
```
If these work on the host but not from another machine, check the port mapping (`-p 5050:5050`), your firewall and the IP allowlist (`BIND_ALLOWED_IPS`, see [Configuration](CONFIGURATION.md)). A request from an address outside the allowlist is refused.

### No magnets collected
```bash
docker logs --tail 100 bind
docker exec bind ls -lh /app/data/bind.db
```
Before the administrator account exists BIND collects nothing (see [Setup asks for a code](#setup-asks-for-a-code)). Choose **Begin Archiving** on the dashboard if scraping is off. If the container pins `SCRAPING_ENABLED=false`, remove the override and recreate it with the same data mount first. Check that the target URL is reachable from the container. The log shows each scrape and its result.

If the log says that `BIND_PROXY` or `BIND_PROXIES` "is not a valid proxy URL" or has an entry that is not one, BIND collects without that proxy. This does not stop collection, and a proxy does not hide your address in any case. Correct or remove the setting on the Settings page, in `config.env` in the data folder, or in the container's variables, whichever the message names.

### Setup names settings that are not valid
The account was created. `config.env` in the data folder holds an old value that BIND does not accept, for example a scrape interval below 15 minutes. It was left as it is. Correct the named settings on the Settings page, or in the file; the container log names them too.

### "The settings file ... cannot be read"
`config.env` in the data folder is damaged, or BIND may not read it. The rest of the message in the container log says why and names the line. Until it is repaired BIND collects nothing, saves no settings and does not let more addresses in than before; after a restart that can mean "Access denied" for everyone. Fix the permissions or the line, or restore the file from a backup; no restart is needed. See [If the settings file cannot be read](CONFIGURATION.md#if-the-settings-file-cannot-be-read).

A damaged `trackers.json` stops nothing: BIND uses its default trackers and says so in the log. Save your tracker list again on the Settings page.

### Settings changes do not seem to apply
A variable set on the container (`docker run -e`, Compose `environment:`) beats the Settings page. Remove it from the container definition and recreate the container. See [Configuration](CONFIGURATION.md).

### Port 5050 already in use
Change the host side of the mapping, for example `-p 8080:5050`. The port inside the container stays 5050.

> **Version check** — The session limits, two-step sign-in and `src.admin` commands below require `3.0.0-rc.3` or later. Until 3.0.0 ships, `latest` lacks these features. Back up your data before changing versions and review [the login file rollback procedure](MIGRATION.md#going-back-to-300-rc2-or-older-after-upgrading). To see what the container runs: `docker exec bind python -c 'import src; print(src.__version__)'` (`3.0.0rc3` is 3.0.0-rc.3).

### Logged out after every restart
Sessions are signed with a key saved in `/app/data/.secret_key`. If the data folder is not persistent, the key is lost on each recreate. Mount `/app/data` as a volume or folder.

### "This request came from a page on another address"
BIND refuses a save or sign-in sent by a page on another web address, so another site cannot act in your name. Behind a reverse proxy that changes the host name, BIND may take your own page for another one. Set `BASE_URL` to the address you open BIND at (for example `https://bind.example.com`), or list the proxy in `BIND_TRUSTED_PROXIES` so its `X-Forwarded-Host` header counts. See [Configuration](CONFIGURATION.md#rss-server-base-url-base_url). Refusals are written to the security log as `ORIGIN_REJECTED`, at most one line a minute per address.

### Signed out after a while
A session ends after 30 minutes without anything you do on the page, and 7 days after you signed in at the latest. A page left open does not keep it alive. Sign in again. See [Signing in and sessions](CONFIGURATION.md#signing-in-and-sessions).

### "Too many failed sign-in attempts"
After 5 wrong passwords from one address within 15 minutes, that address must wait 15 minutes before it can try again. After 25 wrong passwords from all addresses together, every address waits 15 minutes. A wrong current password on the Settings page (for example when changing the password) counts the same as a wrong password on the sign-in page. Wait for the time shown in the message, then try again (a lockout never lasts longer than 15 minutes; one written while the system clock was wrong no longer counts once the clock is right). The security log on the Logs page shows the failed attempts and their addresses. To clear every lockout at once, run `docker exec -it bind python -m src.admin unlock` on the Docker host.

A browser that has signed in to BIND before (in the last 90 days, without being signed out everywhere since) is not blocked by these lockouts: it has its own limit of 5 wrong passwords. If someone else's wrong passwords lock you out, sign in from the browser you normally use. See [Signing in and sessions](CONFIGURATION.md#signing-in-and-sessions).

### Locked out again and again (a lasting attack)
If the lockout comes back within seconds of running `unlock`, someone is guessing passwords from many addresses at once and keeps going. Their wrong passwords keep the account-wide limit (25 wrong passwords from all addresses together) tripped, so every address that has never signed in before is refused, yours included.

The way back in: run `docker exec -it bind python -m src.admin unlock` (or `reset-password`, if you also want a new password). For the next 15 minutes the account-wide limit is switched off, so you can sign in from your own address; the command says so. Each address, the attacker's included, still gets only 5 wrong passwords before it waits 15 minutes. Sign in within those 15 minutes: the browser you sign in with is then remembered and keeps working after that, whatever the attacker does. `reset-password` forgets every remembered browser, so after it you must sign in within the 15 minutes too.

This only gets you back in. To stop the attack for good, do not expose BIND to the internet: reach it through a VPN or keep its port closed, and keep the IP filter on (`BIND_IP_FILTER`) with `BIND_ALLOWED_IPS` set to the addresses you use. See [CONFIGURATION.md](CONFIGURATION.md).

### "Busy, try again in a moment" every time you sign in
BIND answers this when two sign-ins are already being checked; it passes within seconds. If it never passes, BIND cannot save `credentials.json` in the data folder (the disk is full, or the folder is read-only or owned by another user). BIND then cannot count failed sign-ins, so it refuses every sign-in, with the right password too, instead of allowing unlimited guessing. The container log says "The account file ... cannot be saved". Free some disk space or fix the folder's owner and permissions (see `PUID`/`PGID` in [CONFIGURATION.md](CONFIGURATION.md)); signing in works again at once, without a restart.

### Lost the authenticator app (two-step sign-in)
Sign in with one of your backup codes instead of the app's code; each works once. Then, on the Settings page, turn two-step sign-in off and on again with your new phone, or get new backup codes.

If you have no backup code left, turn two-step sign-in off with the [admin command](#forgot-the-password-or-locked-out-the-admin-command): `docker exec -it bind python -m src.admin disable-2fa`. Sign in with the password, then set up two-step sign-in again.

### A code from the app is refused
Codes depend on the time. Check that the phone's clock is set automatically. A code is accepted once only; wait for the next one. Wrong codes count toward the sign-in lockout like wrong passwords.

### Setup asks for a code
Until an administrator account exists, BIND prints a setup code in the **container log** at every start, and the setup page asks for it. This way only someone who can read the log can create the account. The code is shown nowhere else: not on a page, not in an error and not in the log files in the data folder.

```bash
docker logs bind
```

On a NAS without a command line, open the log of the BIND container in its container manager; the [platform guides](../platforms/README.md) say where. Look for `Setup code: XXXX-XXXX-XXXX`. Capital letters, dashes and spaces do not matter.

- **The code is wrong:** every start prints a new code, and only the newest one works. Scroll to the end of the log.
- **The code is not in the log any more** (the platform cut the log short): restart the container for a new one.
- **"Too many wrong setup codes":** the limit (5 wrong codes in 15 minutes per address) only concerns wrong codes. The right one is still accepted, so nobody can lock you out by guessing.
- **"BIND has no setup code":** BIND was not started by the image's own start script. Restart the container; outside the image, see the README's Development section.
- **You already had an account:** the setup page means that BIND does not see your data. Stop and check that the same volume or folder is mounted at `/app/data`. After an upgrade from version 2.2.0 or older, see [the migration page](MIGRATION.md#from-a-docker-container-of-version-220-or-older).

If setup was interrupted, open the page again: either it still asks for the code, or the account exists and you can sign in. If two people send the form at the same moment, one account is created and the other person is told that setup is complete.

### Cannot sign in and setup says it is already complete
BIND treats setup as done as soon as `credentials.json` exists in the data folder, even when the file is empty or damaged (for example after a full disk or a bad copy). A damaged file cannot sign anyone in, and the setup page refuses to run, so you are stuck.

If you have a backup of the data folder, restore `credentials.json` from it. The [admin command](#forgot-the-password-or-locked-out-the-admin-command) cannot repair a file it cannot read; it says so.

Deleting the file is the last resort: it loses the account, the two-step sign-in set-up and every signed-in device, and BIND collects nothing until a new account exists. If you must, stop the container, delete `credentials.json` (and `credentials.json.lock`) from the data folder, start the container and create the account with the [setup code](#setup-asks-for-a-code) from its log. On images up to `3.0.0-rc.3` there is no code and the first person who can reach the page creates the account: there, do this on a network you trust, with the port not open to the internet.

### Forgot the password or locked out: the admin command
These need `3.0.0-rc.3` or later. On an older image, including `latest` before 3.0.0, they fail with `No module named src.admin`. There, restore `credentials.json` from a backup, or follow the last resort in [Cannot sign in and setup says it is already complete](#cannot-sign-in-and-setup-says-it-is-already-complete). Upgrading only to get the command converts the login file, and older images cannot read it afterwards: back up first.

Run these on the Docker host (replace `bind` with your container's name). They need no password, because whoever can run `docker exec` already controls the container. Each one prints one sentence and writes a line to the security log with the address `local`.

| Command | What it does |
|---|---|
| `docker exec -it bind python -m src.admin reset-password` | Asks twice for a new password (the usual password rules apply). Clears every lockout, signs out every device and forgets remembered browsers. Two-step sign-in stays as it is. For 15 minutes the account-wide lockout is switched off, so you can sign in during an attack (see [Locked out again and again](#locked-out-again-and-again-a-lasting-attack)). |
| `docker exec -it bind python -m src.admin reset-password --generate` | The same with a random 20-character password, printed once. Write it down. |
| `docker exec -it bind python -m src.admin disable-2fa` | Turns two-step sign-in off, for example when the phone and every backup code are lost. |
| `docker exec -it bind python -m src.admin sign-out-all` | Signs out every device and forgets every remembered browser. |
| `docker exec -it bind python -m src.admin unlock` | Clears every sign-in lockout (all addresses, all browsers, the whole account). For 15 minutes the account-wide lockout is switched off; the limit of 5 wrong passwords per address still applies. |

On a NAS without a command line, open a console or terminal for the container in its container manager (on Unraid: the container's Console), if it offers one, and type the part after `docker exec -it bind`, for example `python -m src.admin unlock`. Files the command writes keep the owner the app needs, also when it runs as root.

### Update went wrong
Stop the new container and read the [rollback notes](MIGRATION.md#going-back-to-300-rc2-or-older-after-upgrading) before starting an older image. Restore the matching [pre-upgrade snapshot](FAQ.md#how-do-i-restore-a-backup-safely) to separate storage and start it with the image kept by that backup (`bind-rollback:…` or its `image.tar`), not with a fresh pull of a moving tag. Keep the new data intact.

### Setup page after switching Compose files
The source checkout's `docker-compose.yml` and `platforms/generic/compose.yaml` use different volume names, so switching between them starts an empty installation. Stop at once, do not create an account, and follow [Switching Compose files](MIGRATION.md#switching-between-the-source-build-and-the-published-image-compose-file).

### BiglyBT XML parsing error
Fixed in recent versions (ampersands are escaped). Update the image.
