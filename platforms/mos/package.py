"""Build a local MOS Hub trial directory from committed BIND sources."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STACK = "compose/bind/"
DOCKER = "docker/BIND.json"
DEFAULTS = {"PUID": "500", "PGID": "500", "TZ": "Etc/UTC"}
FLAGS = "--restart=unless-stopped --stop-timeout=120"
# Stack variables offered with the Compose route. APP_DATA stays blank on purpose.
STACK_ENV = b"APP_DATA=\nPORT=5050\nPUID=500\nPGID=500\nTZ=Etc/UTC\n"
# The image treats a blank PUID or PGID as unset and falls back to 1001.
IMAGE_FALLBACK_ID = "1001"
# Tracked files an artifact is built from.
SOURCES = ("platforms/mos", "platforms/unraid/icon.png", "LICENSE")


def require(condition, field):
    if not condition:
        raise ValueError(field)


def unique(pairs):
    require(len(dict(pairs)) == len(pairs), "duplicate JSON field")
    return dict(pairs)


def parse(data):
    return json.loads(data, object_pairs_hook=unique)


def fields(folder, port, uid, gid):
    path = Path(folder)
    require(
        path.is_absolute()
        and ".." not in path.parts
        and len(path.parts) >= 5
        and path.parts[1] == "mnt"
        and path.name.lower() != "appdata",
        "dedicated pool subdirectory",
    )
    for value, limit in ((port, 65535), (uid, 4294967294), (gid, 4294967294)):
        require(re.fullmatch("[0-9]+", str(value)) and 0 < int(value) <= limit, "port or ID")


def render(yaml, **values):
    with tempfile.TemporaryDirectory() as cwd:
        p = subprocess.run(
            [
                "docker",
                "compose",
                "--env-file",
                "/dev/null",
                "-p",
                "moscheck",
                "-f",
                "-",
                "config",
                "--format",
                "json",
            ],
            input=yaml,
            cwd=cwd,
            env={"PATH": os.environ["PATH"], "HOME": cwd, **values},
            capture_output=True,
        )
    if p.returncode:
        raise ValueError(p.stderr.decode())
    config = parse(p.stdout)
    require(set(config["services"]) == {"bind"}, "unexpected service")
    return config["services"]["bind"]


def validate(files, image, compose):
    expected = {DOCKER, "README.md", "images/bind.png", "LICENSE", "maintainer.json"}
    if compose:
        expected.update(STACK + x for x in ("compose.yaml", "template.json", ".env"))
    require(set(files) == expected, "inventory")
    require(files["images/bind.png"].startswith(b"\x89PNG\r\n\x1a\n"), "PNG")
    for name, data in files.items():
        if name.endswith(".png"):
            continue
        require(
            not re.search(
                rb"OWNER/|/REPO/|/BRANCH/|/home/|FLASK_SECRET_KEY|credentials.json|BEGIN PRIVATE KEY",
                data,
            ),
            name,
        )
    require(parse(files["maintainer.json"])["maintainer"] == "StarlightDaemon", "maintainer")
    d = parse(files[DOCKER])
    (path,) = d["paths"]
    (port,) = d["ports"]
    fields(path["host"], port["host"], 500, 500)
    require(
        d["repo"] == image
        and d["network"] == "bridge"
        and d["icon"].startswith("https://raw.githubusercontent.com/")
        and d["icon"].endswith("/images/bind.png")
        and d["readme_url"].startswith("https://github.com/")
        and d["readme_url"].endswith("/README.md")
        and d["privileged"] is False
        and not d["devices"]
        and d["extra_parameters"] == FLAGS
        and not d["post_parameters"],
        "Docker runtime",
    )
    require(
        d["name"] == "BIND"
        and d["category"] == "Utilities"
        and d["web_ui_url"] == "http://[IP]:[PORT:5050]/",
        "Docker metadata",
    )
    require(
        path["container"] == "/app/data"
        and path["required"] is True
        and path["mode"] in ("", "rw")
        and port["host"] == port["container"] == "5050"
        and port["protocol"] == "tcp",
        "mount or port",
    )
    require(
        unique([(v["key"], v["value"]) for v in d["variables"]]) == DEFAULTS, "Docker variables"
    )
    # The Docker form cannot be made to refuse a cleared field, so it must say
    # what a blank ID does.
    for v in d["variables"]:
        if v["key"] in ("PUID", "PGID"):
            require(
                v["description"].startswith("Required.")
                and "blank" in v["description"]
                and IMAGE_FALLBACK_ID in v["description"],
                "blank ID warning",
            )
    if not compose:
        return
    t = parse(files[STACK + "template.json"])
    require(
        t["architecture"] == ["amd64"]
        and t["category"] == ["Utilities"]
        and t["web_ui_url"] == "http://[ADDRESS]:[PORT:5050]/"
        and t["icon"] == d["icon"]
        and t["readme_url"] == d["readme_url"],
        "Compose metadata",
    )
    lines = files[STACK + ".env"].decode().splitlines()
    require(
        len(lines) == 5
        and dict(x.split("=", 1) for x in lines) == {"APP_DATA": "", "PORT": "5050"} | DEFAULTS,
        "Compose stack defaults",
    )
    yaml = files[STACK + "compose.yaml"]
    folder = "/mnt/other pool/appdata/bind"
    ids = {"PUID": "500", "PGID": "500"}
    # Storage and both IDs must be explicit. A blank ID would otherwise reach
    # the image as unset and select a different owner than the Docker template.
    for name, env in (
        ("APP_DATA", ids),
        ("APP_DATA", ids | {"APP_DATA": ""}),
        ("PUID", {"APP_DATA": folder, "PGID": "500"}),
        ("PUID", {"APP_DATA": folder, "PGID": "500", "PUID": ""}),
        ("PGID", {"APP_DATA": folder, "PUID": "500"}),
        ("PGID", {"APP_DATA": folder, "PUID": "500", "PGID": ""}),
    ):
        try:
            render(yaml, **env)
        except ValueError as error:
            require("Set " + name in str(error), "unexpected Compose error")
        else:
            raise ValueError("missing " + name + " guard")
    for overrides in (
        ids,
        ids | {"TZ": ""},
        {"PUID": "1201", "PGID": "500"},
        {"PORT": "15050", "PUID": "1201", "PGID": "1301", "TZ": "Europe/London"},
    ):
        s = render(yaml, APP_DATA=folder, **overrides)
        (v,) = s["volumes"]
        (p,) = s["ports"]
        require(
            s["image"] == image
            and s["restart"] == "unless-stopped"
            and s.get("stop_grace_period") in ("2m0s", "2m")
            and not s.get("privileged")
            and not s.get("devices")
            and not s.get("cap_add")
            and not s.get("network_mode"),
            "Compose runtime",
        )
        require(
            v["source"] == folder
            and v["target"] == "/app/data"
            and v["type"] == "bind"
            and not v.get("read_only")
            and (v.get("bind") or {}).get("create_host_path") is False,
            "Compose mount",
        )
        require(
            p["target"] == 5050
            and p["protocol"] == "tcp"
            and str(p["published"]) == overrides.get("PORT", "5050"),
            "Compose port",
        )
        require(
            s["environment"]
            == {
                "PUID": overrides["PUID"],
                "PGID": overrides["PGID"],
                "TZ": overrides.get("TZ") or DEFAULTS["TZ"],
            },
            "Compose variables",
        )


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def committed():
    """Read package sources from HEAD. Used for artifacts."""
    rev = git("rev-parse", "HEAD").decode().strip()

    def source(name):
        require(git("ls-tree", rev, "--", name).startswith((b"100644 ", b"100755 ")), name)
        return git("show", rev + ":" + name)

    return rev, source


def working_tree():
    """Read package sources from the checkout. Used by the checks before a commit."""

    def source(name):
        path = ROOT / name
        require(path.is_file() and not path.is_symlink(), name)
        return path.read_bytes()

    return "working-tree", source


def unchanged():
    """True when the tracked package sources match HEAD (the builder's own code included)."""
    diff = subprocess.run(["git", "diff", "--quiet", "HEAD", "--", *SOURCES], cwd=ROOT)
    return diff.returncode == 0


def build(repo, branch, image, compose, reader=committed):
    require(
        re.fullmatch(r"[\w-]+/[\w.-]+", repo)
        and repo.split("/")[1] not in (".", "..")
        and re.fullmatch(r"[\w-][\w.-]*", branch),
        "repository or branch",
    )
    require(
        re.fullmatch(r"starlightdaemon/bind(?:@sha256:[0-9a-f]{64}|:\d+\.\d+\.\d+)", image),
        "use a digest or fixed version",
    )
    rev, source = reader()

    def mos(name):
        return source("platforms/mos/" + name)

    files = {
        "images/bind.png": source("platforms/unraid/icon.png"),
        "LICENSE": source("LICENSE"),
        "README.md": mos("INSTALL.md"),
        "maintainer.json": mos("maintainer.json"),
    }
    for key in [DOCKER] + ([STACK + "template.json"] if compose else []):
        t = parse(mos(key))
        if key == DOCKER:
            t["repo"] = image
        t["icon"] = f"https://raw.githubusercontent.com/{repo}/{branch}/images/bind.png"
        t["readme_url"] = f"https://github.com/{repo}/blob/{branch}/README.md"
        files[key] = (json.dumps(t, indent=2) + "\n").encode()
    if compose:
        files[STACK + "compose.yaml"] = mos(STACK + "compose.yaml").replace(
            b"starlightdaemon/bind:latest", image.encode()
        )
        files[STACK + ".env"] = STACK_ENV
    validate(files, image, compose)
    return rev, files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--branch", default="main")
    parser.add_argument("--image", required=True)
    parser.add_argument("--compose", action="store_true")
    args = parser.parse_args()
    dest = args.destination.absolute()
    require(
        not dest.resolve().is_relative_to(ROOT) and not any(p.is_symlink() for p in dest.parents),
        "unsafe destination",
    )
    # An artifact must come from one commit, including this script.
    require(unchanged(), "commit or discard local changes to the MOS package sources first")
    rev, files = build(args.repo, args.branch, args.image, args.compose)
    dest.mkdir()
    print(rev, args.repo, args.branch, args.image, "compose", args.compose)
    for name, data in sorted(files.items()):
        target = dest / name
        target.parent.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as out:
            out.write(data)
        print(hashlib.sha256(data).hexdigest(), name)
