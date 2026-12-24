"""Offline checks for the MOS package sources. Requires Docker Compose, no daemon.

The checks read the working tree so they cover uncommitted edits. Artifacts are
built from HEAD only (see package.py).
"""

import json
import unittest

import package as hub

IMAGE = "starlightdaemon/bind@sha256:" + "a" * 64
FOLDER = "/mnt/main/appdata/bind"


def build(compose):
    return hub.build("example/bind", "main", IMAGE, compose, hub.working_tree)[1]


class PackageChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = build(True)
        cls.yaml = cls.files[hub.STACK + "compose.yaml"]

    def test_inventory(self):
        docker = build(False)
        self.assertEqual(len(docker), 5)
        self.assertEqual(
            docker, {k: v for k, v in self.files.items() if not k.startswith(hub.STACK)}
        )
        self.assertEqual(
            self.files[hub.STACK + ".env"],
            b"APP_DATA=\nPORT=5050\nPUID=500\nPGID=500\nTZ=Etc/UTC\n",
        )

    def test_requires_storage(self):
        for env in ({}, {"APP_DATA": ""}):
            with self.assertRaisesRegex(ValueError, "Set APP_DATA"):
                hub.render(self.yaml, PUID="500", PGID="500", **env)

    def test_requires_explicit_ids(self):
        # A blank ID must not reach the image, which would fall back to 1001
        # and could give the whole folder to that user.
        for name, other in (("PUID", "PGID"), ("PGID", "PUID")):
            for env in ({}, {name: ""}):
                with self.assertRaisesRegex(ValueError, "Set " + name):
                    hub.render(self.yaml, APP_DATA=FOLDER, **{other: "500"}, **env)

    def test_explicit_ids_reach_the_container(self):
        service = hub.render(self.yaml, APP_DATA=FOLDER, PUID="1201", PGID="1301")
        self.assertEqual(service["environment"], {"PUID": "1201", "PGID": "1301", "TZ": "Etc/UTC"})
        self.assertEqual(service["image"], IMAGE)
        self.assertIn(service["stop_grace_period"], ("2m0s", "2m"))

    def test_docker_form_explains_blank_ids(self):
        variables = {v["key"]: v for v in json.loads(self.files[hub.DOCKER])["variables"]}
        for key in ("PUID", "PGID"):
            self.assertEqual(variables[key]["value"], "500")
            self.assertIn("blank", variables[key]["description"])
            self.assertIn("1001", variables[key]["description"])
        (path,) = json.loads(self.files[hub.DOCKER])["paths"]
        self.assertIn("dedicated", path["description"])

    def test_reject_unsafe_examples(self):
        for path in (
            "",
            "/",
            "/mnt/cache",
            "/mnt/cache/appdata",
            "/mnt/cache/dir/../other",
            "/mnt/main/dir/AppData",
        ):
            with self.assertRaises(ValueError):
                hub.fields(path, 5050, 500, 500)
        for args in ((0, 500, 500), (65536, 500, 500), (5050, "00", 500), (5050, 500, "a")):
            with self.assertRaises(ValueError):
                hub.fields(FOLDER, *args)

    def test_corruption(self):
        docker = self.files[hub.DOCKER]
        env = self.files[hub.STACK + ".env"]
        for change in (
            {"extra": b"x"},
            {"images/bind.png": b"invalid"},
            {hub.DOCKER: b"{"},
            {hub.DOCKER: docker.replace(IMAGE.encode(), b"other")},
            {hub.DOCKER: docker.replace(b"example/", b"OWNER/")},
            {hub.DOCKER: docker.replace(b'"privileged": false', b'"privileged": true')},
            {hub.DOCKER: docker.replace(b"--stop-timeout=120", b"--stop-timeout=10")},
            {hub.DOCKER: docker.replace(b"Never leave blank", b"Leave as is")},
            {hub.DOCKER: docker.replace(b'"value": "500"', b'"value": ""', 1)},
            {hub.STACK + ".env": env.replace(b"PUID=500", b"PUID=501")},
            {hub.STACK + ".env": env.replace(b"PGID=500\n", b"")},
            {hub.STACK + "compose.yaml": self.yaml.replace(b"${PUID:?", b"${PUID:-")},
            {hub.STACK + "compose.yaml": self.yaml.replace(b"${PGID:?", b"${PGID:-")},
            {hub.STACK + "compose.yaml": self.yaml.replace(b"PORT:-5050", b"PORT:-5051")},
            {hub.STACK + "compose.yaml": self.yaml.replace(b"stop_grace_period: 2m", b"")},
            {hub.STACK + "compose.yaml": self.yaml.replace(b"create_host_path: false", b"")},
        ):
            (name,) = change
            self.assertNotEqual(change[name], self.files.get(name), name)
            with self.assertRaises(ValueError):
                hub.validate(self.files | change, IMAGE, True)
        with self.assertRaises(ValueError):
            hub.validate(
                {k: v for k, v in self.files.items() if k != "images/bind.png"}, IMAGE, True
            )
        with self.assertRaises(ValueError):
            hub.parse(b'{"name":"one","name":"two"}')

    def test_no_floating_or_candidate_tags(self):
        for tag in ("edge", "latest", "3.0.0-rc.3"):
            with self.assertRaises(ValueError):
                hub.build("example/bind", "main", "starlightdaemon/bind:" + tag, False)

    def test_guide_safety(self):
        guide = self.files["README.md"].decode()
        for phrase in (
            "disposable MOS virtual machine",
            "realpath",
            "ls -ldn",
            "docker top",
            "PUID and PGID are **required**",
            "fall back to 1001:1001",
            "Compose stack refuses blank values",
            "--stop-timeout=120",
            "bind-rollback",
            "docker image load",
            "never to an older one",
            "separate empty folder",
            "Never run two containers against the same database",
        ):
            self.assertIn(phrase, guide)
        # The guide must not send trial users to a moving tag or to main.
        self.assertNotIn("tree/main", guide)
        self.assertNotIn("Use `starlightdaemon/bind:latest`", guide)

    def test_committed_sources_match(self):
        if not hub.unchanged():
            self.skipTest("MOS sources differ from HEAD; rerun after committing")
        committed = hub.build("example/bind", "main", IMAGE, True)[1]
        self.assertEqual(committed, self.files)


if __name__ == "__main__":
    unittest.main()
