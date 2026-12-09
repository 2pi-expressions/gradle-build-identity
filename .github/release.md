# Tag release helper

Each repository has its own release job. The job runs the helper from its checkout or its pinned
Build Identity sibling. The helper verifies that the tag names the checked-out commit, the commit
is on the main line, and Gradle derives the tag’s official version.

- `stage --repository PATH` assembles the Gradle publication. Repeat `--task TASK` for additional archives.
  Repeat `--library GROUP:ARTIFACT` for the Central bundle. The bundle includes only those exact libraries,
  their checksums and signatures. A rehearsal uses a disposable signer and saves its public key
  alongside the bundle so the signatures can be verified. Publishing uses
  `SIGNING_KEY` and `SIGNING_PASSWORD`. The stage reads its checkout from `GITHUB_REF_NAME`
  and reports the bundle’s library count, file count and size.
- `central` submits the bundle. With `RELEASE_PUBLISH=validate`, it drops a validated user-managed
  deployment. With `RELEASE_PUBLISH=true`, it waits for Maven Central to serve the matching bytes.
  It accepts `SONATYPE_MAVEN_CENTRAL_USERNAME_PASSWORD_BASE64`. If that value cannot be decoded as a
  `username:password` pair, the helper encodes `SONATYPE_MAVEN_CENTRAL_USERNAME` and
  `SONATYPE_MAVEN_CENTRAL_PASSWORD` in memory. Provide credentials as Actions secrets.
  Both modes wait up to an hour and log the named deployment’s ID. If the wait expires, check that
  deployment in the Central Portal before rerunning the job. An automatic deployment can still finish.
  A retry can reuse the published version when the newly staged bytes match every published payload.
  For a timed-out validation, drop the user-managed deployment after inspecting it in the Portal.
- `portal` submits the plugin. Use `--task :gradle-plugin:publishPlugins` for Humanizer’s plugin module.
  Use `--validate-only` to preflight a submission even in publishing mode.
  Conventions uses `--quality-gates` on both `stage` and `portal` so the staged dependency version is
  the one used for submission.

Both submission commands require an enabled GitHub tag push. Validation uses
Gradle’s `publishPlugins --validate-only`, which contacts the Portal with credentials. The build's
Plugin Portal task permits publication only with `RELEASE_PUBLISH=true`.

Run `python3 -B .github/test_release.py` from the checkout to exercise the offline publication guard,
bundle selection and Central upload protocol against a loopback stand-in.

## Application distributions

The pinned `distributions.py` helper runs from the application checkout. Each hosted job supplies
its matching OS and processor and runs the native qualification tasks. The viewer also uses
`JPACKAGE_JAVA_HOME` to bundle a tested Java runtime. Linux jobs build Debian, RPM and Arch packages
with nFPM and execute the launchers after extracting each package. Linux native CLIs keep the
Gradle build's UPX compression. The release jobs use uncompressed native binaries on macOS and Windows.

For a candidate, run the application's **Checks** workflow with the distributions input enabled.
For local reproduction, build from a full checkout with a supported native JDK and pass the same UTC
minute as the candidate. On Linux the script also needs `dpkg-deb`, `rpm2cpio`, `cpio` and `zstd`.

```sh
python3 -B ../gradle-build-identity/.github/distributions.py build \
  --project diaglog --target linux-x86_64 --build-id "$(date -u +%y%m%d%H%M)"
```

On a release tag, commands use the version from the tag. The release job collects the complete
matrix, generates the architecture-selecting Homebrew casks and writes `SHA256SUMS` before
contacting the publication services. Put the casks in the `Casks/` directory of a Homebrew tap.
