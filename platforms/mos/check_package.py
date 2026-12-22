"""Offline checks for committed MOS sources. Requires Docker Compose, no daemon."""

import unittest

import package as hub

IMAGE = "starlightdaemon/bind@sha256:" + "a" * 64


class PackageChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = hub.build("example/bind", "main", IMAGE, True)[1]

    def test_inventory(self):
        docker = hub.build("example/bind", "main", IMAGE, False)[1]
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
                hub.render(self.files[hub.STACK + "compose.yaml"], **env)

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
                hub.fields("/mnt/main/appdata/bind", *args)

    def test_corruption(self):
        docker = self.files[hub.DOCKER]
        for change in (
            {"extra": b"x"},
            {"images/bind.png": b"invalid"},
            {hub.DOCKER: b"{"},
            {hub.DOCKER: docker.replace(IMAGE.encode(), b"other")},
            {hub.DOCKER: docker.replace(b"example/", b"OWNER/")},
            {hub.DOCKER: docker.replace(b'"privileged": false', b'"privileged": true')},
            {
                hub.STACK + "compose.yaml": self.files[hub.STACK + "compose.yaml"].replace(
                    b"500", b"501"
                )
            },
        ):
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


if __name__ == "__main__":
    unittest.main()
