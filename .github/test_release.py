# SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
#
# SPDX-License-Identifier: Apache-2.0

"""Exercise the release helper without any external service or credential."""

import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from zipfile import ZipFile

import release


class ReleaseTest(unittest.TestCase):
    version = "0.2.1.42-alpha"

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.bundle = Path(self.directory.name) / "central-bundle.zip"
        previous = release.BUNDLE
        release.BUNDLE = self.bundle
        self.addCleanup(setattr, release, "BUNDLE", previous)

    def test_bundles_only_the_selected_libraries(self):
        repository = Path(self.directory.name)
        stems = [
            (repository / f"com/example/{artifact}/{self.version}/{artifact}-{self.version}")
            for artifact in ("library", "plugin")
        ]
        for stem in stems:
            stem.parent.mkdir(parents=True)
            for extension in (".pom", ".jar", "-sources.jar", "-javadoc.jar", ".module"):
                for suffix in ("", ".asc", ".md5", ".sha1"):
                    stem.with_name(stem.name + extension + suffix).write_bytes(b"fixture")
        (stems[0].parent.parent / "maven-metadata.xml").write_text("<metadata/>")
        release.create_bundle(repository, ["com.example:library"], self.version)
        with ZipFile(self.bundle) as bundle:
            self.assertEqual(len(bundle.namelist()), 20)
            self.assertTrue(all(name.startswith("com/example/library/") for name in bundle.namelist()))
        stems[0].with_name(stems[0].name + ".jar.asc").unlink()
        with self.assertRaisesRegex(ValueError, "Missing release file"):
            release.create_bundle(repository, ["com.example:library"], self.version)

    def test_publication_requires_an_enabled_hosted_tag(self):
        env = os.environ | {
            "GITHUB_REF_NAME": "v" + self.version,
            "GITHUB_REF": "refs/tags/v" + self.version,
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_ACTIONS": "true",
            "RELEASE_PUBLISH": "false",
        }
        tool = Path(release.__file__).resolve()
        for operation in ("central", "portal"):
            result = subprocess.run(["python3", tool, operation], env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Submission requires an enabled GitHub tag push.", result.stderr)

    def test_publishes_the_bundle_and_reuses_an_identical_visible_release(self):
        requested = []
        payload = b"fixture"
        deployment = "00000000-0000-0000-0000-000000000001"
        with ZipFile(self.bundle, "w") as bundle:
            bundle.writestr("com/example/artifact.jar", payload)

        class Repository(BaseHTTPRequestHandler):
            def do_GET(self):
                requested.append(("GET", self.path))
                if ("POST", f"/status?id={deployment}") in requested:
                    self.respond(200, hashlib.sha1(payload).hexdigest().encode())
                else:
                    self.respond(404, b"")

            def do_POST(self):
                requested.append(("POST", self.path))
                if self.headers["Authorization"] != "Bearer dGVzdA==":
                    self.respond(401, b"")
                elif self.path == "/upload?publishingType=AUTOMATIC&name=Build+Identity":
                    data = self.rfile.read(int(self.headers["Content-Length"]))
                    if self.server.bundle not in data:
                        self.respond(400, b"")
                    else:
                        self.respond(201, deployment.encode())
                elif self.path == "/upload?publishingType=USER_MANAGED&name=Build+Identity":
                    self.rfile.read(int(self.headers["Content-Length"]))
                    self.server.validation = True
                    self.respond(201, deployment.encode())
                else:
                    state = "VALIDATED" if self.server.validation else "PUBLISHED"
                    self.respond(200, json.dumps({"deploymentState": state}).encode())

            def do_DELETE(self):
                requested.append(("DELETE", self.path))
                self.respond(204, b"")

            def respond(self, status, body):
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, template, *arguments):
                pass

        with HTTPServer(("127.0.0.1", 0), Repository) as server:
            server.bundle = self.bundle.read_bytes()
            server.validation = False
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            central, publisher = release.CENTRAL, release.PUBLISHER
            try:
                release.CENTRAL = release.PUBLISHER = f"http://127.0.0.1:{server.server_port}"
                release.transfer_bundle("dGVzdA==", name="Build Identity")
                release.transfer_bundle("dGVzdA==", name="Build Identity")
                release.transfer_bundle("dGVzdA==", name="Build Identity", validate=True)
            finally:
                release.CENTRAL, release.PUBLISHER = central, publisher
                server.shutdown()
                thread.join()
        checksum = ("GET", "/com/example/artifact.jar.sha1")
        self.assertEqual(requested, [
            checksum, ("POST", "/upload?publishingType=AUTOMATIC&name=Build+Identity"),
            ("POST", f"/status?id={deployment}"), checksum, checksum,
            ("POST", "/upload?publishingType=USER_MANAGED&name=Build+Identity"),
            ("POST", f"/status?id={deployment}"), ("DELETE", f"/deployment/{deployment}"),
        ])

    def test_encodes_central_credentials_when_the_combined_secret_is_unusable(self):
        combined = "SONATYPE_MAVEN_CENTRAL_USERNAME_PASSWORD_BASE64"
        username = "SONATYPE_MAVEN_CENTRAL_USERNAME"
        password = "SONATYPE_MAVEN_CENTRAL_PASSWORD"
        pair = {username: "user", password: "pass"}
        encoded = "dXNlcjpwYXNz"
        self.assertEqual(release.central_token(pair), encoded)
        self.assertEqual(release.central_token(pair | {combined: "user:pass"}), encoded)
        self.assertEqual(release.central_token(pair | {combined: "dGVzdA=="}), encoded)
        self.assertEqual(release.central_token(pair | {combined: "bmV3OnBhc3M="}), "bmV3OnBhc3M=")
        with self.assertRaisesRegex(ValueError, "Set the Central token username and password together"):
            release.central_token({username: "user", combined: "user:pass"})

    def test_times_out_a_pending_deployment_without_resubmitting(self):
        requested = []
        deployment = "00000000-0000-0000-0000-000000000002"
        with ZipFile(self.bundle, "w") as bundle:
            bundle.writestr("com/example/artifact.jar", b"fixture")

        class PendingRepository(BaseHTTPRequestHandler):
            def do_POST(self):
                requested.append(self.path)
                if self.path.startswith("/upload?"):
                    self.rfile.read(int(self.headers["Content-Length"]))
                    self.send_response(201)
                    body = deployment.encode()
                else:
                    self.send_response(200)
                    body = b'{"deploymentState":"VALIDATING"}'
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, template, *arguments):
                pass

        with HTTPServer(("127.0.0.1", 0), PendingRepository) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            publisher, wait = release.PUBLISHER, release.CENTRAL_WAIT_SECONDS
            try:
                release.PUBLISHER = f"http://127.0.0.1:{server.server_port}"
                release.CENTRAL_WAIT_SECONDS = 0.2
                with self.assertRaisesRegex(ValueError, f"{deployment}.*let it finish before retrying"):
                    release.transfer_bundle("dGVzdA==", name="pending", validate=True)
            finally:
                release.PUBLISHER, release.CENTRAL_WAIT_SECONDS = publisher, wait
                server.shutdown()
                thread.join()
        self.assertEqual(requested, ["/upload?publishingType=USER_MANAGED&name=pending", f"/status?id={deployment}"])


if __name__ == "__main__":
    unittest.main()
