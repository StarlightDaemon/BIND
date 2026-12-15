# Removing BIND

## Docker

1. Stop and remove the container:
   ```bash
   docker stop bind
   docker rm bind
   ```
   With Compose, run `docker compose down` in the folder that holds your Compose file.

2. Remove the image (optional):
   ```bash
   docker rmi starlightdaemon/bind
   ```

3. Remove your data (optional). **This deletes the database, your settings and your login. It cannot be undone.** Copy the data somewhere first if you might want it back.
   ```bash
   docker volume rm bind_data
   ```
   If you mounted a host folder instead of a named volume, delete that folder with your usual tools.

With Compose, `docker compose down -v` removes the container and its named volumes in one step.

## Old native or LXC installs

Proxmox LXC, shell-installer and systemd installs were retired in December 2026 (decision D-006). If you still have one, stop its services and remove it with your platform's tools (delete the container, or remove the service files and the install folder). Copy its `data/` folder out first if you want to keep anything. See [Moving from a native install to Docker](MIGRATION.md).
