# SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
#
# SPDX-License-Identifier: Apache-2.0

"""Stage an exact tag and transfer its selected Maven publications."""

import argparse
from base64 import b64decode, b64encode
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile


VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){3}-(?:alpha|beta)")
CENTRAL = "https://repo.maven.apache.org/maven2"
PUBLISHER = "https://central.sonatype.com/api/v1/publisher"
BUNDLE = Path("build/central-bundle.zip")
QUALITY_GATES_VERSION = Path("build/java-quality-gates-version.txt")
CENTRAL_WAIT_SECONDS = 60 * 60
CENTRAL_POLL_SECONDS = 15


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def git(*arguments, cwd=None):
    return subprocess.check_output(["git", *arguments], cwd=cwd, text=True).strip()


def tag_environment():
    tag = os.environ["GITHUB_REF_NAME"]
    if not tag.startswith("v") or VERSION.fullmatch(tag[1:]) is None:
        raise ValueError("The tag must name an exact build identity version.")
    if git("rev-parse", "HEAD") != git("rev-parse", f"refs/tags/{tag}^{{commit}}"):
        raise ValueError("The checkout differs from the tagged commit.")
    ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", "HEAD", "refs/remotes/origin/main"])
    if ancestry.returncode == 1:
        raise ValueError("The tagged commit is not on the main line.")
    ancestry.check_returncode()
    if git("status", "--porcelain"):
        raise ValueError("The tagged checkout must be clean.")
    return os.environ | {
        "TWOPI_BUILD_AUTHORITY": "official",
        "TWOPI_BUILD_TRIGGER": "on-demand",
        "TWOPI_SOURCE_BRANCH": "main",
        "TWOPI_BUILD_ID": tag[1:].split(".")[3].split("-", 1)[0],
    }


def publishing_enabled():
    return os.environ.get("RELEASE_PUBLISH") == "true"


def submission_enabled():
    return os.environ.get("RELEASE_PUBLISH") in ("validate", "true")


def require_hosted_submission():
    expected = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REF": f"refs/tags/{os.environ['GITHUB_REF_NAME']}",
    }
    if not submission_enabled() or any(os.environ.get(k) != v for k, v in expected.items()):
        raise ValueError("Submission requires an enabled GitHub tag push.")


def request(url, *, method="GET", data=None, headers=None, timeout=45):
    open_request = build_opener(RejectRedirects()).open if headers and "Authorization" in headers else urlopen
    with open_request(Request(url, data=data, headers=headers or {}, method=method), timeout=timeout) as response:
        return response.read()


def central_file(path):
    try:
        return request(f"{CENTRAL}/{path}")
    except HTTPError as failure:
        if failure.code != 404:
            raise
        return None


def quality_gates_version():
    pin = git("rev-parse", "HEAD", cwd="../java-quality-gates")
    tags = git("ls-remote", "--tags", "https://github.com/2pi-expressions/java-quality-gates.git", "v*")
    versions = {
        ref.removeprefix("refs/tags/v").removesuffix("^{}")
        for line in tags.splitlines()
        for sha, ref in [line.split()]
        if sha == pin and ref.startswith("refs/tags/v")
    }

    def version_parts(version):
        core, completeness = version.split("-")
        return (*map(int, core.split(".")), completeness)

    group = "com/2pi-expressions/quality/gates/twopi-java-quality-gates"
    for version in sorted(filter(VERSION.fullmatch, versions), key=version_parts, reverse=True):
        if not publishing_enabled() or central_file(f"{group}/{version}/twopi-java-quality-gates-{version}.pom"):
            return version
    raise ValueError("Tag the pinned Java Quality Gates revision and publish it to Central before releasing Conventions.")


@contextmanager
def signing_environment(env):
    if submission_enabled():
        if not all(env.get(name) for name in ("SIGNING_KEY", "SIGNING_PASSWORD")):
            raise ValueError("Set SIGNING_KEY and SIGNING_PASSWORD for this repository's publishing job.")
        yield env
        return
    with TemporaryDirectory(prefix="release-rehearsal-") as home:
        gpg = ["gpg", "--homedir", home, "--batch", "--pinentry-mode", "loopback", "--passphrase", ""]
        subprocess.run(gpg + ["--quick-generate-key", "Release rehearsal <release@example.invalid>",
                              "rsa2048", "sign", "1d"], check=True, stdout=subprocess.DEVNULL)
        key = subprocess.check_output(gpg + ["--armor", "--export-secret-keys"], text=True)
        BUNDLE.parent.mkdir(exist_ok=True)
        public_key = subprocess.check_output(gpg + ["--armor", "--export"])
        BUNDLE.with_name("central-rehearsal-public-key.asc").write_bytes(public_key)
        yield env | {"SIGNING_KEY": key, "SIGNING_PASSWORD": ""}


def create_bundle(repository, libraries, version):
    with ZipFile(BUNDLE, "w", compression=ZIP_DEFLATED) as bundle:
        for coordinate in libraries:
            group, artifact = coordinate.split(":")
            directory = repository.joinpath(*group.split("."), artifact, version)
            stem = f"{artifact}-{version}"
            for extension in (".pom", ".jar", "-sources.jar", "-javadoc.jar", ".module"):
                payload = directory / (stem + extension)
                for suffix in ("", ".asc", ".md5", ".sha1"):
                    member = payload.with_name(payload.name + suffix)
                    if not member.is_file() or member.stat().st_size == 0:
                        raise ValueError(f"Missing release file: {member}")
                    bundle.write(member, member.relative_to(repository).as_posix())
        members = bundle.infolist()
    print(f"Central bundle: {len(libraries)} libraries, {len(members)} files, "
          f"{sum(member.file_size for member in members):,} bytes before ZIP compression, "
          f"{BUNDLE.stat().st_size:,} bytes to upload.", flush=True)


def stage(args):
    env = tag_environment()
    if submission_enabled():
        require_hosted_submission()
    gradle = ["./gradlew", "--no-configuration-cache"]
    gates_version = None
    if args.quality_gates:
        gates_version = quality_gates_version()
        gradle += [f"-Ptwopi.javaQualityGatesVersion={gates_version}"]
    expected = env["GITHUB_REF_NAME"][1:]
    unsigned = {name: value for name, value in env.items() if name not in ("SIGNING_KEY", "SIGNING_PASSWORD")}
    properties = subprocess.check_output(gradle + ["-q", "properties"], env=unsigned, text=True)
    if f"version: {expected}" not in properties.splitlines():
        raise ValueError("Gradle's official version differs from the tag.")
    command = gradle + ["stageMavenPublications", *args.task]
    if args.library:
        with signing_environment(env) as signed:
            subprocess.run(command, env=signed, check=True)
        create_bundle(args.repository, args.library, expected)
    else:
        subprocess.run(command, env=unsigned, check=True)
    for pom in args.repository.rglob("*.pom"):
        if "<version>0.0.0-local</version>" in pom.read_text():
            raise ValueError(f"A source-build version escaped into {pom}.")
    if gates_version:
        QUALITY_GATES_VERSION.write_text(gates_version + "\n")


def central_token(env):
    token = env.get("SONATYPE_MAVEN_CENTRAL_USERNAME_PASSWORD_BASE64")
    if token:
        try:
            decoded_user, _, decoded_password = b64decode(token, validate=True).partition(b":")
        except ValueError:
            pass
        else:
            if decoded_user and decoded_password:
                return token
    username = env.get("SONATYPE_MAVEN_CENTRAL_USERNAME")
    password = env.get("SONATYPE_MAVEN_CENTRAL_PASSWORD")
    if username and password:
        return b64encode(f"{username}:{password}".encode()).decode("ascii")
    raise ValueError("Set the Central token username and password together or provide "
                     "SONATYPE_MAVEN_CENTRAL_USERNAME_PASSWORD_BASE64 as a Base64 value.")


def upload_central():
    require_hosted_submission()
    env = tag_environment()
    name = f"{env['GITHUB_REPOSITORY'].split('/')[-1]}-{env['GITHUB_REF_NAME'][1:]}"
    transfer_bundle(central_token(env), name=name, validate=not publishing_enabled())


def transfer_bundle(token, *, name, validate=False):
    headers = {"Authorization": f"Bearer {token}"}
    with ZipFile(BUNDLE) as bundle:
        digests = {
            path: hashlib.sha1(bundle.read(path)).hexdigest()
            for path in bundle.namelist() if path.endswith((".pom", ".jar", ".module"))
        }
    if not digests:
        raise ValueError("The Central bundle has no publication payloads.")

    def visible_count():
        found = 0
        for path, digest in digests.items():
            checksum = central_file(path + ".sha1")
            if checksum is not None:
                if checksum.decode().split()[0].lower() != digest:
                    raise ValueError(f"Maven Central already has different bytes for {path}.")
                found += 1
        return found

    if not validate:
        found = visible_count()
        if found == len(digests):
            print("The staged artifacts already match Maven Central.")
            return
        if found:
            raise ValueError("Some staged artifacts are already visible on Central. Check the previous deployment before retrying.")
    deployment_type = "USER_MANAGED" if validate else "AUTOMATIC"
    query = urlencode({"publishingType": deployment_type, "name": name})
    boundary = uuid4().hex
    data = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="bundle"; filename="central-bundle.zip"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + BUNDLE.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    deployment = request(f"{PUBLISHER}/upload?{query}", method="POST", data=data, headers={
        **headers, "Content-Type": f"multipart/form-data; boundary={boundary}",
    }, timeout=180).decode().strip()
    if not re.fullmatch(r"[a-fA-F0-9-]{36}", deployment):
        raise ValueError("Central did not return a deployment ID.")
    print(f"Central deployment {deployment}", flush=True)
    deadline = time.monotonic() + CENTRAL_WAIT_SECONDS
    while time.monotonic() < deadline:
        status = json.loads(request(f"{PUBLISHER}/status?id={deployment}", method="POST", headers=headers))
        if status["deploymentState"] == "FAILED":
            raise ValueError(f"Central validation failed for {deployment}: {status.get('errors', {})}")
        if validate and status["deploymentState"] == "VALIDATED":
            request(f"{PUBLISHER}/deployment/{deployment}", method="DELETE", headers=headers)
            print(f"Validated and dropped Central deployment {deployment}.")
            return
        if not validate and status["deploymentState"] == "PUBLISHED" and visible_count() == len(digests):
            return
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(CENTRAL_POLL_SECONDS, remaining))
    raise ValueError(f"Timed out waiting for Central deployment {deployment}. "
                     "Check its status in the Central Portal and let it finish before retrying.")


def publish_plugin(args):
    require_hosted_submission()
    env = tag_environment()
    if not all(env.get(name) for name in ("GRADLE_PUBLISH_KEY", "GRADLE_PUBLISH_SECRET")):
        raise ValueError("Set GRADLE_PUBLISH_KEY and GRADLE_PUBLISH_SECRET for this publishing job.")
    command = ["./gradlew", "--no-configuration-cache"]
    if args.quality_gates:
        version = QUALITY_GATES_VERSION.read_text().strip()
        if not VERSION.fullmatch(version):
            raise ValueError("The staged Java Quality Gates version is invalid.")
        command += [f"-Ptwopi.javaQualityGatesVersion={version}"]
    command.append(args.task)
    if args.validate_only or not publishing_enabled():
        command.append("--validate-only")
    subprocess.run(command, env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    staging = commands.add_parser("stage")
    staging.add_argument("--repository", required=True, type=Path)
    staging.add_argument("--library", action="append", default=[])
    staging.add_argument("--task", action="append", default=[])
    staging.add_argument("--quality-gates", action="store_true")
    commands.add_parser("central")
    portal = commands.add_parser("portal")
    portal.add_argument("--task", default="publishPlugins")
    portal.add_argument("--quality-gates", action="store_true")
    portal.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()
    if args.operation == "stage":
        stage(args)
    elif args.operation == "central":
        upload_central()
    else:
        publish_plugin(args)


if __name__ == "__main__":
    try:
        main()
    except (HTTPError, KeyError, OSError, ValueError, subprocess.CalledProcessError) as failure:
        raise SystemExit(str(failure)) from None
