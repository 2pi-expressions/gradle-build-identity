# 2π Gradle Build Identity

[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Build checks](https://github.com/2pi-expressions/gradle-build-identity/actions/workflows/check.yml/badge.svg)](https://github.com/2pi-expressions/gradle-build-identity/actions/workflows/check.yml)
[![Gradle Plugin Portal](https://img.shields.io/gradle-plugin-portal/v/com.2pi-expressions.gradle.build-identity?label=Gradle%20Plugin%20Portal)](https://plugins.gradle.org/plugin/com.2pi-expressions.gradle.build-identity)

When someone reports a problem with a built artifact, its version should tell
you which build they ran. The Gradle Build Identity plugin combines your
chosen version line with Git and build information. It sets the version
automatically and gives you a record you can put in a manifest or expose at
runtime. A person or a coding agent can use that record to investigate the
artifact that actually ran.
[Why build identity](docs/why.md)

## Use the identity in a build

Apply the plugin in `build.gradle.kts`, using its Gradle Plugin Portal version. The plugin runs with
Gradle 9.9.1 on Java 17 or newer.
[Gradle Plugin Portal](https://plugins.gradle.org/plugin/com.2pi-expressions.gradle.build-identity)

```kotlin
plugins {
    id("com.2pi-expressions.gradle.build-identity") version "RELEASE_VERSION"
}
```

Give the consumer a `version-line.properties` file.

```properties
component=my-app
major=0
minor=1
```

Add `build-identity.properties` for the defaults used to interpret builds.

```properties
completeness=alpha
defaultBranch=main
defaultAuthority=official
defaultSourceState=exact
defaultTrigger=on-demand
defaultSeries=ordinary
buildIdScheme=utc-minute-v1
```

The plugin sets `project.version` and exposes the read-only map
`twopiBuildIdentity` in the project extra properties. Use that map when
writing build information to a manifest or runtime class. For example, a
project that also applies the Java plugin can record the calculated version
and source revision in its JAR.

```kotlin
val identity = extensions.extraProperties["twopiBuildIdentity"] as Map<*, *>
tasks.jar {
    manifest.attributes(
        "Build-Version" to project.version.toString(),
        "Build-Revision" to requireNotNull(identity["sourceRevision"]),
    )
}
```

Choose the fields appropriate to the audience for the artifact.
[Identity fields and coordinate format](docs/identity.md)

The plugin reads Git in the project where it is applied. Without a Git work
tree, a developer build records unavailable source information as
`unknown`. Official builds require complete Git history, known source
information, and a run with the configuration cache disabled. These
environment variables supply facts for the current build.

| Variable | Overrides |
|---|---|
| `TWOPI_BUILD_AUTHORITY` | `developer` (default) or `official` |
| `TWOPI_BUILD_ID`, `TWOPI_BUILD_ID_SCHEME` | The build ID and its allocation scheme |
| `TWOPI_SOURCE_REVISION` | The revision, which must match Git's HEAD when available |
| `TWOPI_SOURCE_BRANCH`, `TWOPI_SOURCE_STATE` | The reported branch and state |
| `TWOPI_BUILD_TRIGGER`, `TWOPI_BUILD_SERIES` | The trigger and series |

## Try from source

From this checkout, run `./gradlew check` with JDK 17 or newer. To apply the plugin
from a sibling checkout before a release is available, include its build
from `settings.gradle.kts` in the consuming project.

```kotlin
pluginManagement {
    includeBuild("../gradle-build-identity")
}
```

Use the same plugin ID in the consumer's `plugins` block, with the version
omitted. For a test that uses a packaged artifact, follow the staging
instructions. [Build and release](docs/contributors/releasing.md)

## Project routes

- [`AGENTS.md`](AGENTS.md) — agent and maintainer working rules.
- [Plugin implementation](src/main/kotlin/com.2pi-expressions.gradle.build-identity.gradle.kts).
- [License](LICENSE) and [attribution](NOTICE).

## Behind the project

[How Gradle Build Identity came to be](docs/provenance.md)

[Build and release](docs/contributors/releasing.md)
