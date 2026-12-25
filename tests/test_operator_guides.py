"""Offline checks that operator guides and platform templates stay safe and consistent.

These read repository text only: no Docker daemon, network or extra dependency.
The MOS package has deeper checks that need Docker Compose in
platforms/mos/check_package.py.
"""

import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
PLATFORMS = ROOT / "platforms"
GUIDES = [
    ROOT / "README.md",
    *(DOCS / f"{name}.md" for name in ("USAGE", "CONFIGURATION", "TROUBLESHOOTING")),
    *(DOCS / f"{name}.md" for name in ("RELEASING", "FAQ", "MIGRATION")),
    *sorted(PLATFORMS.rglob("*.md")),
]
COMPOSE_FILES = [
    ROOT / "docker-compose.yml",
    *sorted(p for p in PLATFORMS.rglob("*") if p.suffix in (".yml", ".yaml")),
]
MOS_DOCKER = PLATFORMS / "mos" / "docker" / "BIND.json"
MOS_COMPOSE = PLATFORMS / "mos" / "compose" / "bind" / "compose.yaml"
GENERIC_COMPOSE = PLATFORMS / "generic" / "compose.yaml"
PAGES = ROOT / "frontend" / "src" / "pages"
SWITCH_TITLE = "Switching between the source build and the published-image Compose file"
SWITCH_ANCHOR = "#switching-between-the-source-build-and-the-published-image-compose-file"
RECOVERY_STEPS = ("docker tag", "docker image save", "docker image load", "never to an older one")
ID_CHECK = 'test "$(docker image inspect -f \'{{.Id}}\' "$image")" = "$image"'

FENCE = re.compile(r"^[ \t]*```[^\n]*\n(.*?)^[ \t]*```[ \t]*$", re.MULTILINE | re.DOTALL)
FENCE_LINE = re.compile(r"^\s*```")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def read(path):
    return path.read_text(encoding="utf-8")


def rel(path):
    return path.relative_to(ROOT).as_posix()


def code_blocks(markdown):
    return [m.group(1) for m in FENCE.finditer(markdown)]


def prose(markdown):
    return FENCE.sub("", markdown)


def sentences(markdown):
    """Split prose into sentences, keeping list items and paragraphs apart."""
    for paragraph in re.split(r"\n\s*\n", prose(markdown)):
        for item in re.split(r"\n\s*(?:[-*]|\d+\.|\|)\s", paragraph):
            yield from re.split(r"(?<=[.!?])\s+", " ".join(item.split()))


def slug(title):
    """GitHub's heading anchor: lower case, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", title.strip().lower()).replace(" ", "-")


def anchors(markdown):
    seen = {}
    result = set()
    for line in prose(markdown).splitlines():
        match = HEADING.match(line)
        if match:
            base = slug(match.group(2))
            count = seen.get(base, 0)
            seen[base] = count + 1
            result.add(base if count == 0 else f"{base}-{count}")
    return result


def section(markdown, title):
    """The text under one heading, up to the next heading of the same or higher level."""
    lines = markdown.splitlines()
    in_fence = False
    start = level = None
    for i, line in enumerate(lines):
        if FENCE_LINE.match(line):
            in_fence = not in_fence
            continue
        match = None if in_fence else HEADING.match(line)
        if not match:
            continue
        if start is None and match.group(2) == title:
            start, level = i + 1, len(match.group(1))
        elif start is not None and len(match.group(1)) <= level:
            return "\n".join(lines[start:i])
    assert start is not None, f"missing heading: {title}"
    return "\n".join(lines[start:])


def shell_commands(block):
    """Commands in a shell block with backslash continuations joined."""
    for line in re.sub(r"\\\n", " ", block).splitlines():
        yield line.strip()


def top_level_volumes(path):
    lines = read(path).splitlines()
    names = []
    for line in lines[lines.index("volumes:") + 1 :]:
        if line and not line.startswith(" "):
            break
        match = re.match(r"^  ([\w.-]+):", line)
        if match:
            names.append(match.group(1))
    return names


def image_fallback_ids():
    script = read(ROOT / "docker" / "entrypoint.sh")
    uid = re.search(r"puid=\$\{PUID:-(\d+)\}", script)
    gid = re.search(r"pgid=\$\{PGID:-(\d+)\}", script)
    assert uid and gid, "entrypoint no longer shows its PUID/PGID fallback"
    return uid.group(1), gid.group(1)


def test_guides_exist():
    for path in GUIDES:
        assert path.is_file(), rel(path)
    assert len(COMPOSE_FILES) >= 9


@pytest.mark.parametrize("path", GUIDES, ids=rel)
def test_local_links_and_anchors_resolve(path):
    text = read(path)
    for target in LINK.findall(prose(text)):
        if re.match(r"^[a-z][a-z0-9+.-]*:", target):
            continue
        file_part, _, anchor = target.partition("#")
        linked = (path.parent / file_part).resolve() if file_part else path
        assert linked.exists(), f"{rel(path)}: broken link {target}"
        if anchor and linked.suffix == ".md":
            assert anchor in anchors(read(linked)), f"{rel(path)}: missing anchor {target}"


def test_detached_docker_run_examples_keep_stop_allowance():
    # Docker's default stop wait is 10 seconds; BIND needs up to two minutes
    # to let a running scrape finish.
    found = []
    for path in GUIDES:
        for block in code_blocks(read(path)):
            for command in shell_commands(block):
                tokens = command.split()
                if tokens[:2] == ["docker", "run"] and ("-d" in tokens or "--detach" in tokens):
                    message = f"{rel(path)}: {command}"
                    assert re.search(r"--stop-timeout[ =]120\b", " ".join(tokens)), message
                    found.append(rel(path))
    assert {"README.md", "docs/MIGRATION.md", "docs/CONFIGURATION.md"} <= set(found)


@pytest.mark.parametrize("path", COMPOSE_FILES, ids=rel)
def test_compose_templates_keep_stop_allowance(path):
    assert re.search(r"^\s+stop_grace_period:\s*2m\b", read(path), re.MULTILINE), rel(path)


def test_docker_templates_keep_stop_allowance():
    unraid = ET.parse(PLATFORMS / "unraid" / "bind.xml").getroot()
    assert "--stop-timeout=120" in unraid.findtext("ExtraParams").split()
    mos = json.loads(read(MOS_DOCKER))
    assert "--stop-timeout=120" in mos["extra_parameters"].split()


def test_blank_id_fallback_is_documented():
    uid, gid = image_fallback_ids()
    assert (uid, gid) == ("1001", "1001"), "update the guides below with the new fallback"
    configuration = read(DOCS / "CONFIGURATION.md")
    assert f"| `PUID` | `{uid}` |" in configuration
    assert f"| `PGID` | `{gid}` |" in configuration
    assert f"For `PUID` and `PGID` that means {uid}" in configuration
    assert f"counts as not set and selects {uid}" in read(DOCS / "TROUBLESHOOTING.md")
    assert f"runs as {uid}" in read(PLATFORMS / "unraid" / "README.md")
    install = read(PLATFORMS / "mos" / "INSTALL.md")
    assert f"fall back to {uid}:{gid}" in install


def test_mos_templates_require_explicit_ids():
    compose = read(MOS_COMPOSE)
    for key in ("APP_DATA", "PUID", "PGID"):
        # ':?' rejects both a missing and an empty value.
        assert compose.count("${" + key + ":?Set " + key + " ") == 1, key
        assert "${" + key + ":-" not in compose, key
        assert "${" + key + "}" not in compose, key
    template = json.loads(read(MOS_DOCKER))
    uid, _ = image_fallback_ids()
    variables = {v["key"]: v for v in template["variables"]}
    for key in ("PUID", "PGID"):
        assert variables[key]["value"] == "500"
        description = variables[key]["description"]
        assert description.startswith("Required.") and "blank" in description
        assert uid in description
    (path,) = template["paths"]
    host = Path(path["host"])
    assert path["required"] is True and host.name == "bind" and host.parent.name == "appdata"
    assert "dedicated" in path["description"] and "Replace" in path["description"]


def test_mos_install_guide_is_pinned_and_gated():
    install = read(PLATFORMS / "mos" / "INSTALL.md")
    readme = read(PLATFORMS / "mos" / "README.md")
    # The VM gate stays until an owner-approved MOS trial.
    assert "disposable MOS virtual machine" in install
    assert "owner-approved disposable MOS VM" in section(readme, "Pending MOS verification")
    assert "MOS Hub installation is unverified" in install
    # Trial users get the pinned image from their package, not main or a moving tag.
    assert "tree/main" not in install and "blob/main" not in install
    image = section(install, "Choose the image")
    assert "exact image named by your trial package" in image
    assert "`latest` moves" in image and "`edge` changes" in image
    # Path and ownership are checked before and after the first start.
    assert "realpath" in section(install, "Before starting")
    after = section(install, "Verify after the first start")
    assert "ls -ldn" in after and "docker top" in after and "1001" in after
    recovery = section(install, "Update and recovery")
    for phrase in RECOVERY_STEPS:
        assert phrase in recovery


def test_volume_names_and_switch_guide():
    source = top_level_volumes(ROOT / "docker-compose.yml")
    published = top_level_volumes(GENERIC_COMPOSE)
    assert source and published and source != published
    switch = section(read(DOCS / "MIGRATION.md"), SWITCH_TITLE)
    for name in source + published:
        assert f"`<project>_{name}`" in switch
        assert f"`{name}:`" in switch
    assert "{{range .Mounts}}" in switch and "external: true" in switch
    assert "docker compose config" in switch
    for block in code_blocks(switch):
        assert "down -v" not in block and "volume rm" not in block
        for command in shell_commands(block):
            if command.startswith("docker run"):
                assert "--pull=never" in command and "--network none" in command
                assert ":ro" in command
    for path in (ROOT / "README.md", PLATFORMS / "generic" / "README.md"):
        assert SWITCH_ANCHOR in read(path), rel(path)
    assert "<project>_bind_data" in read(GENERIC_COMPOSE)


def test_backup_keeps_matching_image_offline():
    faq = read(DOCS / "FAQ.md")
    (backup,) = code_blocks(section(faq, "How do I back up BIND?"))
    (restore,) = code_blocks(section(faq, "How do I restore a backup safely?"))
    for phrase in ("RepoDigests", "docker tag", "docker image save", "rollback-tag.txt"):
        assert phrase in backup
    # The image is kept before BIND stops, so a failure leaves it running.
    assert backup.index("docker image save") < backup.index("docker stop -t 120 bind")
    assert "trap 'docker start bind" in backup
    assert "docker image load" in restore and ID_CHECK in restore
    assert restore.index("docker image load") < restore.index(ID_CHECK)
    assert restore.index(ID_CHECK) < restore.index("docker volume create")
    for block in (backup, restore):
        assert "docker pull" not in block and ":latest" not in block
        for command in shell_commands(block):
            if command.startswith("docker run"):
                assert "--pull=never" in command and "--network none" in command, command


def test_image_check_before_switching():
    assert (ROOT / "src" / "admin.py").is_file()
    check = section(read(DOCS / "MIGRATION.md"), "Check an image before switching")
    (block,) = code_blocks(check)
    runs = [c for c in shell_commands(block) if c.startswith("docker run")]
    assert runs and all("--pull=never" in c and "--network none" in c for c in runs)
    assert "-v " not in block and "--volumes-from" not in block
    assert 'find_spec("src.admin")' in block and "src.__version__" in block
    assert "lower version" in check and "pre-3.0 build" in check
    for path in (
        ROOT / "README.md",
        PLATFORMS / "README.md",
        PLATFORMS / "generic" / "README.md",
    ):
        text = read(path)
        assert "MIGRATION.md#check-an-image-before-switching" in text, rel(path)
        assert "pre-3.0 `latest`" in text, rel(path)
    rollback = section(
        read(DOCS / "MIGRATION.md"), "Going back to 3.0.0-rc.2 or older after upgrading"
    )
    assert "bind-rollback:" in rollback and "image.tar" in rollback


def test_admin_command_is_version_scoped():
    for path in GUIDES:
        text = read(path)
        if "src.admin" in text:
            assert "rc.3" in text, f"{rel(path)} names src.admin without its first version"
    forgot = section(
        read(DOCS / "TROUBLESHOOTING.md"), "Forgot the password or locked out: the admin command"
    )
    assert "No module named src.admin" in forgot and "back up first" in forgot


def test_settings_page_instructions_match_ui():
    settings = read(PAGES / "SettingsPage.tsx")
    lists = re.findall(r"handleConfig\(e, \[([^\]]*)\]", settings)
    ui_keys = set(re.findall(r"'([A-Z_]+)'", " ".join(lists)))
    assert "BASE_URL" in ui_keys and "RSS Base URL Override" in settings
    # Premise: neither key has a control on the Settings page.
    assert "BIND_TRUSTED_PROXIES" not in settings
    assert "SCRAPING_ENABLED" not in ui_keys and "isOn('SCRAPING_ENABLED')" not in settings
    assert "Begin Archiving" in read(PAGES / "DashboardPage.tsx")

    trusted = re.compile(r"trusted[ _-]prox", re.IGNORECASE)
    switch = re.compile(
        r"scraping (?:on/off|switch\b|toggle)|turn scraping (?:on|off)", re.IGNORECASE
    )
    negation = re.compile(r"\b(?:not|never|no)\b", re.IGNORECASE)
    for path in GUIDES:
        for sentence in sentences(read(path)):
            if "settings" in sentence.lower() and (
                trusted.search(sentence) or switch.search(sentence)
            ):
                assert negation.search(sentence), f"{rel(path)}: {sentence}"

    configuration = read(DOCS / "CONFIGURATION.md")
    assert "Scraping on/off" not in configuration
    assert "**Begin Archiving**" in section(configuration, "What applies without a restart")
    synology = section(read(PLATFORMS / "synology-dsm" / "README.md"), "Reverse proxy")
    assert "RSS Base URL Override" in synology
    assert "config.env" in synology and "BIND_TRUSTED_PROXIES" in synology
    assert "/16" not in synology


INSTALL_GUIDES = [
    ROOT / "README.md",
    *sorted(p for p in PLATFORMS.glob("*/README.md") if p.parent.name != "mos"),
    PLATFORMS / "mos" / "INSTALL.md",
]


@pytest.mark.parametrize("path", INSTALL_GUIDES, ids=rel)
def test_install_guides_say_where_the_setup_code_is(path):
    text = read(path)
    assert re.search(r"setup code", text, re.IGNORECASE), "no setup code"
    assert "docker logs" in text, "does not say how to read the container log"
    assert "newest" in text, "does not say that a restart replaces the code"


def test_no_guide_promises_setup_without_the_code():
    for path in GUIDES:
        for paragraph in read(path).split("\n"):
            if re.search(r"first person", paragraph):
                # Still true of older images, and only of those.
                assert "3.0.0-rc.3" in paragraph, f"{rel(path)}: {paragraph}"


PROXY_TRUTH = (
    "BIND contacts the source directly first and uses this proxy only if that fails. "
    "It does not hide your address."
)


@pytest.mark.parametrize(
    "path",
    [PAGES / "SettingsPage.tsx", ROOT / "README.md", DOCS / "CONFIGURATION.md"],
    ids=rel,
)
def test_the_proxy_is_not_presented_as_privacy(path):
    assert PROXY_TRUTH in " ".join(read(path).split()), rel(path)


def test_guides_advise_one_trusted_proxy_address():
    """A range would let every other machine in it claim any address."""
    for path in [*GUIDES, ROOT / "config.env.example"]:
        for value in re.findall(r"BIND_TRUSTED_PROXIES=(\S+)", read(path)):
            for entry in value.strip("`.,").split(","):
                assert "/" not in entry or entry.endswith(("/32", "/128")), f"{rel(path)}: {entry}"
    advice = section(read(DOCS / "CONFIGURATION.md"), "Trusted Proxies (`BIND_TRUSTED_PROXIES`)")
    assert "one address" in advice and "not a whole range" in advice


UNTESTED = "untested on this platform"
EMULATED = "tested by emulation only"
PLATFORM_GUIDES = [p for p in INSTALL_GUIDES if p.parent not in (ROOT, PLATFORMS / "generic")]


def test_every_platform_restarts_bind_after_a_failure():
    """BIND stops when one of its two processes fails and relies on Docker to start it again."""
    unraid = ET.parse(PLATFORMS / "unraid" / "bind.xml").getroot()
    assert "--restart=unless-stopped" in unraid.findtext("ExtraParams").split()
    assert "--restart=unless-stopped" in read(PLATFORMS / "unraid" / "README.md")
    mos = json.loads(read(MOS_DOCKER))
    assert "--restart=unless-stopped" in mos["extra_parameters"].split()
    for path in COMPOSE_FILES:
        assert re.search(r"^\s+restart: unless-stopped$", read(path), re.MULTILINE), rel(path)


@pytest.mark.parametrize(
    "path", [*INSTALL_GUIDES, DOCS / "CONFIGURATION.md", DOCS / "MIGRATION.md"], ids=rel
)
def test_guides_ask_for_a_local_disk(path):
    text = " ".join(read(path).split())
    assert re.search(r"local disk only", text, re.IGNORECASE), rel(path)
    assert re.search(r"network (?:folder|share)", text, re.IGNORECASE), rel(path)


@pytest.mark.parametrize("path", PLATFORM_GUIDES, ids=rel)
def test_platform_guides_open_with_their_label(path):
    opening = "\n".join(read(path).splitlines()[:6]).lower()
    # Changes to "tested on <version>" only after a trial on the real platform.
    assert UNTESTED in opening, rel(path)
    assert EMULATED in read(path).lower(), rel(path)


@pytest.mark.parametrize("path", [ROOT / "README.md", PLATFORMS / "README.md"], ids=rel)
def test_status_tables_use_the_same_labels(path):
    text = read(path)
    for name in ("Unraid", "TrueNAS", "OpenMediaVault", "Synology", "MOS", "CasaOS", "QNAP"):
        (row,) = re.findall(rf"^\| {name}[^\n]*", text, re.MULTILINE)
        assert UNTESTED in row.lower(), row
    (row,) = re.findall(r"^\| UGREEN[^\n]*", text, re.MULTILINE)
    assert UNTESTED in row.lower()
    assert EMULATED in text.lower()
    assert "preliminary" not in text.lower()
