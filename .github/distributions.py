# SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
#
# SPDX-License-Identifier: Apache-2.0

"""Build and qualify platform archives and package-manager assets for a release."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from release import VERSION, git, tag_environment


CLI = {"diaglog": ("diaglog", "Inspect and query diagnostic recordings.", "nativeTest"),
       "code-humanizer-java": ("2pih4j", "Check and repair Java source layout.", "nativeProcessTest")}
VIEWER = "diaglog-viewer"
PACKAGERS = {"deb": ".deb", "rpm": ".rpm", "archlinux": ".pkg.tar.zst"}
NFPM_VERSION = "2.49.1"
NFPM_DIGESTS = {
    "x86_64": ("x86_64", "381db5efc5b65219f14b91aae0493577191ac399d1108abd5d1387a6ff900dd6"),
    "arm64": ("arm64", "c28f963b7fca909f4cd26d2b3b0103bd091dcf528850e82bda9beb6ffd610a6d"),
}
OS = {"Linux": "linux", "Darwin": "macos", "Windows": "windows"}
ARCH = {"amd64": "x86_64", "x86_64": "x86_64", "aarch64": "arm64", "arm64": "arm64"}
OUTPUT = Path("build/distributions")


def run(*args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def digest(file):
    result = hashlib.sha256()
    with file.open("rb") as payload:
        for block in iter(lambda: payload.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def check_version(executable, app, version):
    output = subprocess.check_output([executable, "--version"], text=True, timeout=30).strip()
    if output != f"{app} {version}":
        raise ValueError(f"Unexpected version from {executable.name}: {output}")
    print(output, flush=True)


def zip_tree(target, tree, root):
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for item in sorted(tree.rglob("*")):
            if item.is_file():
                archive.write(item, root / item.relative_to(tree))


def archive_tree(target, tree, root, system):
    if system == "macos":
        # Preserve the application bundle's symlinks, modes and macOS metadata.
        run("ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", tree, target)
    elif system == "windows":
        zip_tree(target, tree, Path(root))
    else:
        with tarfile.open(target, "w:gz") as archive:
            archive.add(tree, arcname=root)


def prepare_legal(directory, jars, java_home):
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(name, directory / name)
    legal = directory / "licenses"
    legal.mkdir(exist_ok=True)
    shutil.copyfile(java_home / "release", legal / "java-toolchain-release")
    for notice in java_home.glob("*LICENSE*.txt"):
        shutil.copyfile(notice, legal / notice.name)
    if (java_home / "legal").is_dir():
        shutil.copytree(java_home / "legal", legal / "java", dirs_exist_ok=True)
    for jar in sorted(jars.glob("*.jar")):
        with ZipFile(jar) as archive:
            for entry in archive.infolist():
                filename = Path(entry.filename).name
                if entry.is_dir() or not re.fullmatch(
                    r"(LICENSE|LICENCE|NOTICE|COPYING)([._-].*)?", filename, re.IGNORECASE
                ):
                    continue
                target = legal / "dependencies" / jar.stem / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(entry))


def download_nfpm(directory, arch):
    existing = shutil.which("nfpm")
    if existing:
        return Path(existing)
    asset_arch, expected = NFPM_DIGESTS[arch]
    asset = f"nfpm_{NFPM_VERSION}_Linux_{asset_arch}.tar.gz"
    endpoint = f"https://github.com/goreleaser/nfpm/releases/download/v{NFPM_VERSION}/{asset}"
    bundle = directory / asset
    with urlopen(endpoint, timeout=90) as response, bundle.open("wb") as output:
        shutil.copyfileobj(response, output)
    if digest(bundle) != expected:
        raise ValueError("nFPM did not match its pinned SHA-256.")
    binary = directory / "nfpm"
    with tarfile.open(bundle) as archive, binary.open("wb") as output:
        member = next(item for item in archive.getmembers() if item.isfile() and Path(item.name).name == "nfpm")
        with archive.extractfile(member) as source:
            shutil.copyfileobj(source, output)
    binary.chmod(0o755)
    return binary


def qualify_package(kind, target, app, version, scratch):
    with TemporaryDirectory(dir=scratch) as directory:
        if kind == "deb":
            run("dpkg-deb", "--extract", target, directory)
        elif kind == "rpm":
            # Older cpio releases need the link's parent to exist before reading a symlink entry.
            (Path(directory) / "usr/bin").mkdir(parents=True)
            archive = subprocess.check_output(["rpm2cpio", target])
            run("cpio", "--extract", "--make-directories", "--no-absolute-filenames", "--quiet",
                cwd=directory, input=archive)
        else:
            run("tar", "--zstd", "--extract", "--file", target, "--directory", directory)
        check_version(Path(directory) / "usr/bin" / app, app, version)


def add_windows_runtime(executable):
    # Include only application-local redistributables imported by the launcher.
    dependencies = subprocess.check_output(["dumpbin", "/dependents", executable], text=True, errors="replace")
    libraries = sorted(set(re.findall(r"(?im)^\s*((?:vcruntime|msvcp|concrt)140(?:_[a-z0-9]+)?\.dll)\s*$",
                                      dependencies.lower())))
    if libraries:
        root = Path(os.environ["VCToolsRedistDir"])
        crt, = (root / "x64").glob("Microsoft.VC*.CRT")
        for library in libraries:
            shutil.copy2(crt / library, executable.parent / library)
        notice = executable.parent / "licenses" / "microsoft-runtime.txt"
        notice.parent.mkdir(exist_ok=True)
        notice.write_text(
            f"Microsoft Visual C++ Redistributable {root.name}\n"
            f"Application-local files: {', '.join(libraries)}\n"
            "https://learn.microsoft.com/en-us/cpp/windows/redistributing-visual-cpp-files\n",
            encoding="utf-8",
        )


def linux_packages(app, description, version, arch, tree, scratch, viewer=False):
    nfpm = download_nfpm(scratch, arch)
    docs = f"/usr/share/doc/{app}"
    if viewer:
        prefix = f"/usr/lib/{app}"
        desktop = scratch / f"{app}.desktop"
        desktop.write_text("[Desktop Entry]\nType=Application\nName=DiagLog Viewer\n"
                           "Exec=diaglog-viewer\nCategories=Development;Utility;\n", encoding="utf-8")
        files = [
            {"src": str(tree), "dst": prefix, "type": "tree"},
            {"src": f"../lib/{app}/bin/{app}", "dst": f"/usr/bin/{app}", "type": "symlink"},
            {"src": str(desktop), "dst": f"/usr/share/applications/{desktop.name}"},
        ]
    else:
        files = [
            {"src": str(tree / app), "dst": f"/usr/bin/{app}"},
            {"src": str(tree / "LICENSE"), "dst": f"{docs}/copyright", "type": "license"},
            {"src": str(tree / "NOTICE"), "dst": f"{docs}/NOTICE"},
            {"src": str(tree / "licenses"), "dst": f"{docs}/licenses", "type": "tree"},
        ]
    depends = {
        "deb": ["libc6 (>= 2.35)", "zlib1g"],
        "rpm": ["glibc >= 2.35", "zlib"],
        "archlinux": ["glibc>=2.35", "zlib"],
    }
    if viewer:
        depends["deb"] += ["libgtk-3-0", "libgl1", "libfontconfig1", "libfreetype6"]
        depends["rpm"] += ["gtk3", "libglvnd-glx", "fontconfig", "freetype"]
        depends["archlinux"] += ["gtk3", "libgl", "fontconfig", "freetype2"]
    config = scratch / "nfpm.json"
    for kind, suffix in PACKAGERS.items():
        separator = "." if kind == "archlinux" else "~"
        fields = {
            "name": app, "arch": arch, "version_schema": "none",
            "version": version.replace("-", separator).replace("_", "."), "release": "1",
            "maintainer": "The 2pi Expressions Authors", "description": description,
            "homepage": f"https://github.com/2pi-expressions/{'diaglog' if viewer or app == 'diaglog' else 'code-humanizer-java'}",
            "license": "Apache-2.0 AND GPL-2.0-only WITH Classpath-exception-2.0",
            "depends": depends[kind], "contents": files,
        }
        config.write_text(json.dumps(fields), encoding="utf-8")
        target = OUTPUT / f"{app}-{version}-linux-{arch}{suffix}"
        run(nfpm, "package", "--config", config, "--packager", kind, "--target", target)
        qualify_package(kind, target, app, version, scratch)


def prepare_cli(project, app, description, version, target, system, arch, scratch, java_home):
    tree = scratch / app
    install = Path("cli/build/install") / app
    prepare_legal(tree, install / "lib", java_home)
    executable = app + (".exe" if system == "windows" else "")
    images = Path("cli/build/native/nativeCompile")
    shutil.copy2(images / executable, tree / executable)
    for library in images.glob("*.dll"):
        shutil.copy2(library, tree)
    if system == "windows":
        add_windows_runtime(tree / executable)
    check_version((tree / executable).resolve(), app, version)
    if project == "diaglog":
        report = subprocess.check_output([tree / executable, "query", "--format", "markdown",
                                         "examples/checkout-jsonl/log/checkout.jsonl"], text=True)
        if "gateway timed out" not in report:
            raise ValueError("The packaged DiagLog query did not find the example failure.")
    extension = ".tar.gz" if system == "linux" else ".zip"
    archive_tree(OUTPUT / f"{app}-{version}-native-{target}{extension}", tree, app, system)
    if system == "linux":
        linux_packages(app, description, version, arch, tree, scratch)


def prepare_viewer(version, target, system, arch, scratch):
    suffix = ".exe" if system == "windows" else ""
    jdk = Path(os.environ["JPACKAGE_JAVA_HOME"])
    install = Path("viewer/build/install") / VIEWER
    tools = jdk / "bin"
    input_dir = scratch / "viewer-input"
    fx = input_dir / "fx"
    fx.mkdir(parents=True)
    for jar in (install / "lib").glob("*.jar"):
        shutil.copy2(jar, (fx if jar.name.startswith("javafx-") else input_dir) / jar.name)
    prepare_legal(input_dir, install / "lib", jdk)
    shutil.copytree(install / "licenses", input_dir / "licenses", dirs_exist_ok=True)
    images = scratch / "images"
    bundle_version = ".".join(version.split(".")[:3])
    if system == "macos":
        # jpackage requires a positive major component for macOS application bundles.
        build_id = version.split(".")[3].split("-")[0]
        bundle_version = ".".join(str(int(part)) for part in (build_id[:2], build_id[2:6], build_id[6:]))
    args = [tools / ("jpackage" + suffix), "--type", "app-image", "--name", VIEWER,
            "--input", input_dir, "--dest", images, "--app-version", bundle_version,
            "--main-jar", f"viewer-{version}.jar",
            "--main-class", "com.twopiexpressions.diaglog.viewer.DiagLogViewer",
            "--java-options", "--module-path=$APPDIR/fx", "--java-options", "--add-modules=javafx.controls",
            "--java-options", "--enable-native-access=javafx.graphics",
            "--add-modules", "java.desktop,java.logging,java.management,jdk.unsupported"]
    if system == "windows":
        args.append("--win-console")
    if system == "macos":
        args.extend(("--mac-package-identifier", "com.twopiexpressions.diaglog.viewer"))
    run(*args)
    tree = images / (VIEWER + ".app" if system == "macos" else VIEWER)
    launchers = {"windows": tree, "linux": tree / "bin", "macos": tree / "Contents/MacOS"}
    launcher = launchers[system] / (VIEWER + suffix)
    check_version(launcher, VIEWER, version)
    extension = ".tar.gz" if system == "linux" else ".zip"
    archive_tree(OUTPUT / f"{VIEWER}-{version}-portable-{target}{extension}", tree, VIEWER, system)
    if system == "linux":
        linux_packages(VIEWER, "Browse diagnostic recordings with the DiagLog desktop viewer.",
                       version, arch, tree, scratch, viewer=True)


def build(project, target, build_id=None, offline=False):
    system, arch = OS[platform.system()], ARCH[platform.machine().lower()]
    if target != f"{system}-{arch}":
        raise ValueError(f"Target {target} requires a matching runner, got {system}-{arch}.")
    app, description, native_test = CLI[project]
    gradle = ["gradlew.bat" if system == "windows" else "./gradlew",
              "--no-configuration-cache", "--max-workers=3"]
    if offline:
        gradle.append("--offline")
    if build_id is not None and not re.fullmatch(r"[0-9]{10}", build_id):
        raise ValueError("A candidate build ID must use the UTC minute format.")
    env = tag_environment() if build_id is None else os.environ | {
        "TWOPI_BUILD_AUTHORITY": "official", "TWOPI_BUILD_TRIGGER": "on-demand",
        "TWOPI_SOURCE_BRANCH": git("branch", "--show-current") or os.environ.get("GITHUB_REF_NAME", "main"),
        "TWOPI_BUILD_ID": build_id,
    }
    result = subprocess.check_output(gradle + ["-q", "properties"], env=env, text=True)
    version, = re.findall(r"^version: (.+)$", result, re.MULTILINE)
    core = VERSION.match(version)
    if not core or not re.fullmatch(r"(?:\.[A-Za-z0-9_-]+)*", version[core.end():]) or (
        build_id is None and env["GITHUB_REF_NAME"] != f"v{version}"
    ):
        raise ValueError(f"Unexpected distribution version: {version}.")
    tasks = [":cli:nativeCompile", f":cli:{native_test}", ":cli:installDist"]
    if project == "diaglog":
        tasks.append(":viewer:installDist")
    if system != "linux":
        gradle.append("-Ptwopi.native.compression=none")
    run(*gradle, *tasks, env=env)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="twopi-packages-") as directory:
        scratch = Path(directory)
        prepare_cli(project, app, description, version, target, system, arch, scratch, Path(env["JAVA_HOME"]))
        if project == "diaglog":
            prepare_viewer(version, target, system, arch, scratch)


def collect(project, version, directory):
    """Check the release matrix and assemble checksums and tap-ready casks."""
    app, description, _ = CLI[project]
    apps = {app: (description, "native")}
    if project == "diaglog":
        apps[VIEWER] = ("Browse diagnostic recordings on the desktop.", "portable")
    expected = set()
    for name, (_, form) in apps.items():
        for arch in ("x86_64", "arm64"):
            expected.add(f"{name}-{version}-{form}-linux-{arch}.tar.gz")
            expected.add(f"{name}-{version}-{form}-macos-{arch}.zip")
            expected.update(f"{name}-{version}-linux-{arch}{suffix}" for suffix in PACKAGERS.values())
        expected.add(f"{name}-{version}-{form}-windows-x86_64.zip")
    jvm = f"{app}-{version}-jvm-any.zip"
    expected.add(jvm)
    actual = {item.name for item in directory.iterdir() if item.is_file()}
    if expected != actual:
        raise ValueError(f"Release matrix differs. Missing {sorted(expected - actual)}, extra {sorted(actual - expected)}.")
    for name, (summary, form) in apps.items():
        download = f"https://github.com/2pi-expressions/{project}/releases/download/v{version}"
        arm, intel = (directory / f"{name}-{version}-{form}-macos-{arch}.zip" for arch in ("arm64", "x86_64"))
        ruby_url = f'{download}/{name}-{version}-{form}-macos-#{{arch}}.zip'
        install = f'app "{VIEWER}.app"' if name == VIEWER else f'binary "{name}/{name}"'
        (directory / f"{name}.rb").write_text(
            f'''# SPDX-FileCopyrightText: 2026 The {project} Authors
# SPDX-License-Identifier: Apache-2.0

cask "{name}" do
  arch arm: "arm64", intel: "x86_64"
  version "{version}"
  sha256 arm: "{digest(arm)}",
         intel: "{digest(intel)}"
  url "{ruby_url}"
  name "{name}"
  desc "{summary.rstrip('.')}"
  homepage "https://github.com/2pi-expressions/{project}"

  {install}
end
''', encoding="utf-8"
        )
    files = sorted(directory.iterdir())
    (directory / "SHA256SUMS").write_text(
        "".join(f"{digest(item)}  {item.name}\n" for item in files), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    building = commands.add_parser("build")
    building.add_argument("--project", choices=CLI, required=True)
    building.add_argument("--target", required=True)
    building.add_argument("--build-id")
    building.add_argument("--offline", action="store_true")
    collecting = commands.add_parser("collect")
    collecting.add_argument("--project", choices=CLI, required=True)
    collecting.add_argument("--version", required=True)
    collecting.add_argument("--directory", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        build(args.project, args.target, args.build_id, args.offline)
    elif VERSION.fullmatch(args.version):
        collect(args.project, args.version, args.directory)
    else:
        parser.error("The release version is invalid.")


if __name__ == "__main__":
    main()
