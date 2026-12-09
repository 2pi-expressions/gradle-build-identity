# Build identity fields

The consuming Gradle project owns `version-line.properties` (component, major and minor) and
`build-identity.properties` (completeness and the project's defaults). The plugin sets `project.version` and
stores the full identity in the read-only `twopiBuildIdentity` map. Generate manifest and runtime fields from
that record.

## Read a version

The core has the form `major.minor.patch.build-completeness`. The current release qualifiers are `alpha` and `beta`. The patch counts first-parent commits after the
current major and minor values reached the branch. Other edits to the properties file leave that line intact. The build ID comes from the invoker or defaults to UTC
`YYMMDDHHmm`. A release pipeline that can build twice within a minute supplies its own numeric ID.

Nondefault qualifiers follow the core in branch, authority, source state, trigger and series order. For example,
`-alpha.dev.modified.dev-run` identifies a developer invocation with modified source and a developer trigger.
The map preserves fields omitted from the version and retains the revision, build time, ID scheme and Git history
completeness.

For example, `0.1.37.2612062241-alpha` is the 37th commit after the start of the `0.1`
version line, built at 22:41 UTC on 2026-12-06 under the default clock-based ID scheme.

## Compare source and choose an artifact

The build ID and build time identify an invocation. Two builds of the same clean Git revision have equal
source and can differ in toolchain, resolved inputs or output bytes. The revision identifies the source
and the artifact checksum identifies the packaged result.

Use Git ancestry for source order. A build of a descendant commit has newer source than a build of its
ancestor. The patch count reflects that progression on one first-parent version line. A modified checkout
is a change on top of its recorded base revision and is newer than that base. Two modified checkouts of
the same base need additional provenance to establish that one includes changes from the other. A build
timestamp supplies no such evidence.

Maven and Gradle compare the full version string to interpret a dependency range. The build ID currently
comes before the source-state qualifier in that string, and the two tools can also order the qualifiers
differently. A dependency range that mixes local and official artifacts can therefore give the wrong
answer about which source it includes at either bound.

Use exact released versions in consuming projects. For development, select the local source explicitly
with an included Gradle build or use the exact coordinate in an isolated local Maven repository.
This also lets the developer select their build when the source is equal. If sharing a modified
artifact, include its exact version, base revision and checksum. For a sequence of shared changes,
local commits provide a verifiable source order.

## Fields in `twopiBuildIdentity`

| Key | Value |
| --- | --- |
| `component` | Component name from `version-line.properties`. |
| `version` | Exact Gradle version written to the artifact metadata. |
| `major`, `minor`, `patch` | Integer version line and first-parent patch count. |
| `buildId` | Decimal string from the invoker or the UTC build minute. Treat it as text to preserve the full ID. |
| `buildIdScheme` | How the ID was assigned, such as `utc-minute-v1` or `supplied`. |
| `buildTime` | UTC instant as an ISO-8601 string. |
| `completeness` | `alpha` or `beta`. |
| `sourceRevision` | Git revision, supplied revision, or `unknown`. |
| `sourceBranch` | Branch label, `detached`, or `unknown`. |
| `sourceState` | `exact`, `modified`, or `unknown`. |
| `historyComplete` | Boolean indicating whether the Git checkout has full history. |
| `authority` | `official` or `developer`. |
| `trigger` | `scheduled`, `on-demand`, or `developer`. |
| `series` | Caller-selected series, such as `ordinary` or `nightly`. |
| `defaultBranch`, `defaultAuthority`, `defaultSourceState`, `defaultTrigger`, `defaultSeries` | Values from `build-identity.properties` that determine which qualifiers are omitted from the version. |

## Identify an official build

Developer invocations can reuse Gradle configuration cache entries. Use
`--no-configuration-cache` when the build must produce a fresh time and ID.

The build runner declares its role with `TWOPI_BUILD_AUTHORITY=official`. Branch, trigger, series and source
state are independent fields. An official invocation requires full Git history, known revision and reported
source state, and configuration-cache reuse disabled. An official invocation can report modified source.

Git supplies the default branch, revision and state. A detached checkout reports `detached` unless the caller
supplies a branch label. A revision override must agree with HEAD when Git is available. A source-state override
is the caller's declaration and takes precedence over the Git default. A developer invocation from an archive
can supply external source labels even though Git history is unavailable.

For a release that claims exact source, the controlled publishing job checks its checkout and records the artifact
digest with the source revision and publication receipt. The `official` qualifier names the build runner's
declared role. The publishing record provides evidence that the runner actually produced the distributed bytes.
