"""The image and CI must install the runtime packages tested with uv."""

from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[1]


def test_runtime_requirements_match_lock():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    packages = {p["name"]: p for p in lock["package"]}
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    direct = {
        f"{dep['name']}=={packages[dep['name']]['version']}"
        for dep in packages["bind"]["dependencies"]
    }
    assert direct == {pin.replace("_", "-") for pin in project["dependencies"]}

    # Follow runtime dependencies only. The project's dev extra is separate.
    pending = [packages["bind"]]
    expected = set()
    while pending:
        for dep in pending.pop().get("dependencies", []):
            package = packages[dep["name"]]
            pin = f"{dep['name']}=={package['version']}"
            if "marker" in dep:
                pin += f" ; {dep['marker']}"
            if pin not in expected:
                expected.add(pin)
                pending.append(package)

    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    actual = {line.strip() for line in lines if line.strip() and not line.startswith("#")}
    assert actual == expected, (
        "Regenerate requirements.txt with the uv export command in its header"
    )
