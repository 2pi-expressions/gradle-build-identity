// SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
//
// SPDX-License-Identifier: Apache-2.0

import org.gradle.api.configuration.BuildFeatures
import javax.inject.Inject
import java.nio.charset.StandardCharsets
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Collections
import java.util.Properties

fun readBuildIdentityProperties(fileName: String): Properties = Properties().apply {
    val file = projectDir.resolve(fileName)
    require(file.isFile) {
        "Build Identity needs $file in the project that applies the plugin"
    }
    file.inputStream().use { load(it) }
}

fun Properties.requiredBuildIdentityProperty(name: String): String =
    getProperty(name)?.takeIf { it.isNotBlank() }
        ?: error("Missing required '$name' in build identity properties")

fun Properties.requiredBuildIdentityProperty(name: String, allowed: Set<String>): String =
    requiredBuildIdentityProperty(name).also {
        require(it in allowed) { "'$name' in build identity properties must be one of $allowed, not '$it'" }
    }

fun Properties.requiredBuildIdentityNumber(name: String): Int =
    requiredBuildIdentityProperty(name).let { text ->
        require(text.matches(Regex("0|[1-9][0-9]{0,8}"))) {
            "'$name' in build identity properties must be a non-negative integer without leading zeros, not '$text'"
        }
        text.toInt()
    }

/** Runs Git in the project directory; null when Git is absent, the directory is not a work tree, or Git fails. */
fun buildIdentityGitOutput(vararg arguments: String): String? = runCatching {
    val execution = providers.exec {
        commandLine(listOf("git") + arguments)
        workingDir(projectDir)
        isIgnoreExitValue = true
    }
    if (execution.result.get().exitValue == 0) {
        execution.standardOutput.asText.get().trim()
    } else {
        null
    }
}.getOrNull()

/** Encodes an open-ended label as one lowercase ASCII segment with reversible byte escapes. */
fun buildIdentityLabelSegment(value: String): String = buildString {
    for (byte in value.toByteArray(StandardCharsets.UTF_8)) {
        val code = byte.toInt() and 0xff
        val character = code.toChar()
        if (character in 'a'..'z' || character in '0'..'9' || character == '-') {
            append(character)
        } else {
            append('_').append(code.toString(16).padStart(2, '0'))
        }
    }
}

abstract class IdentityBuildFeatures {
    @get:Inject abstract val features: BuildFeatures
}

val sourceStates = setOf("exact", "modified", "unknown")
val authorities = setOf("official", "developer")
val triggers = setOf("scheduled", "on-demand", "developer")
val versionLine = readBuildIdentityProperties("version-line.properties")
val buildDefaults = readBuildIdentityProperties("build-identity.properties")
val componentName = versionLine.requiredBuildIdentityProperty("component")
val majorVersion = versionLine.requiredBuildIdentityNumber("major")
val minorVersion = versionLine.requiredBuildIdentityNumber("minor")
val completeness = buildDefaults.requiredBuildIdentityProperty("completeness", setOf("alpha", "beta"))
val defaultBranch = buildDefaults.requiredBuildIdentityProperty("defaultBranch")
val defaultAuthority = buildDefaults.requiredBuildIdentityProperty("defaultAuthority", authorities)
val defaultSourceState = buildDefaults.requiredBuildIdentityProperty("defaultSourceState", setOf("exact", "modified"))
val defaultTrigger = buildDefaults.requiredBuildIdentityProperty("defaultTrigger", triggers)
val defaultSeries = buildDefaults.requiredBuildIdentityProperty("defaultSeries")
val buildIdScheme = buildDefaults.requiredBuildIdentityProperty("buildIdScheme")
val invocationKey = "twopiBuildInvocation"
val invocation = if (rootProject.extensions.extraProperties.has(invocationKey)) {
    @Suppress("UNCHECKED_CAST")
    rootProject.extensions.extraProperties[invocationKey] as Map<String, String>
} else {
    val instant = Instant.now()
    val authority = System.getenv("TWOPI_BUILD_AUTHORITY") ?: "developer"
    // Git's own revision decides whether there is any source evidence. Without it, branch and state are unknown
    // rather than claimed: a missing work tree is not a detached checkout, and absent status output is not exact.
    val headRevision = buildIdentityGitOutput("rev-parse", "HEAD")
    val suppliedRevision = System.getenv("TWOPI_SOURCE_REVISION")
    require(suppliedRevision == null || headRevision == null || suppliedRevision == headRevision) {
        "TWOPI_SOURCE_REVISION $suppliedRevision differs from the checked-out revision $headRevision"
    }
    val gitState = if (headRevision == null) {
        null
    } else {
        buildIdentityGitOutput("status", "--porcelain=v1", "--untracked-files=normal")?.let {
            if (it.isEmpty()) "exact" else "modified"
        }
    }
    Collections.unmodifiableMap(linkedMapOf(
        "buildTime" to instant.toString(),
        "buildId" to (System.getenv("TWOPI_BUILD_ID")
            ?: DateTimeFormatter.ofPattern("yyMMddHHmm").withZone(ZoneOffset.UTC).format(instant)),
        "buildIdScheme" to (System.getenv("TWOPI_BUILD_ID_SCHEME")
            ?: if (System.getenv("TWOPI_BUILD_ID") == null) buildIdScheme else "supplied"),
        "sourceRevision" to (suppliedRevision ?: headRevision ?: "unknown"),
        "sourceBranch" to (System.getenv("TWOPI_SOURCE_BRANCH")
            ?: if (headRevision == null) {
                "unknown"
            } else {
                buildIdentityGitOutput("symbolic-ref", "--quiet", "--short", "HEAD") ?: "detached"
            }),
        "sourceState" to (System.getenv("TWOPI_SOURCE_STATE") ?: gitState ?: "unknown"),
        "authority" to authority,
        "trigger" to (System.getenv("TWOPI_BUILD_TRIGGER")
            ?: if (authority == "developer") "developer" else defaultTrigger),
        "series" to (System.getenv("TWOPI_BUILD_SERIES") ?: defaultSeries),
        "historyComplete" to (headRevision != null
            && buildIdentityGitOutput("rev-parse", "--is-shallow-repository") == "false").toString(),
    )).also { rootProject.extensions.extraProperties[invocationKey] = it }
}
val buildInstant = invocation.getValue("buildTime")
val buildId = invocation.getValue("buildId").also {
    require(it.matches(Regex("0|[1-9][0-9]*"))) {
        "TWOPI_BUILD_ID must be ASCII digits without leading zeros, not '$it'"
    }
}
val invocationBuildIdScheme = invocation.getValue("buildIdScheme")
val sourceRevision = invocation.getValue("sourceRevision")
val sourceBranch = invocation.getValue("sourceBranch")
val sourceState = invocation.getValue("sourceState")
val buildAuthority = invocation.getValue("authority")
val buildTrigger = invocation.getValue("trigger")
val buildSeries = invocation.getValue("series")
val historyComplete = invocation.getValue("historyComplete").toBoolean()
require(sourceRevision.isNotBlank()) { "source revision must not be blank" }
require(sourceBranch.isNotBlank()) { "source branch must not be blank" }
require(sourceState in sourceStates) { "TWOPI_SOURCE_STATE must be one of $sourceStates" }
require(buildAuthority in authorities) { "TWOPI_BUILD_AUTHORITY must be official or developer" }
require(buildTrigger in triggers) { "TWOPI_BUILD_TRIGGER must be scheduled, on-demand, or developer" }
require(buildSeries.isNotBlank()) { "build series must not be blank" }
if (buildAuthority == "official") {
    // An official identity must be derivable from complete Git evidence and must name this invocation.
    require(sourceState != "unknown" && sourceRevision != "unknown") {
        "an official build needs a Git checkout from which its source revision and state can be read"
    }
    require(historyComplete) {
        "an official build needs the complete Git history to count its patch; fetch it with git fetch --unshallow"
    }
    val cache = objects.newInstance(IdentityBuildFeatures::class.java).features.configurationCache
    require(!cache.requested.getOrElse(false) && !cache.active.get()) {
        "an official build must not reuse a configuration cache entry, which would repeat an earlier build's " +
            "time and build ID; run it with --no-configuration-cache"
    }
}
// Search changes along the same first-parent history that the patch counts. Comments and other property edits
// are ordinary commits. A different major/minor pair, or an absent version-line file, begins another line.
val versionLineHistory =
    buildIdentityGitOutput("log", "--first-parent", "--format=%H", "--", "version-line.properties").orEmpty()
val lineAnchor = versionLineHistory.lineSequence().filter(String::isNotBlank).takeWhile { revision ->
    val archived = buildIdentityGitOutput("show", "$revision:./version-line.properties") ?: return@takeWhile false
    val properties = Properties().apply { load(archived.reader()) }
    properties.getProperty("major")?.toIntOrNull() == majorVersion &&
        properties.getProperty("minor")?.toIntOrNull() == minorVersion
}.lastOrNull()
val patchVersion = if (lineAnchor.isNullOrBlank()) {
    0
} else {
    buildIdentityGitOutput("rev-list", "--first-parent", "--count", "$lineAnchor..HEAD")?.toIntOrNull() ?: 0
}
val versionQualifiers = buildList {
    if (sourceBranch != defaultBranch) add("b-${buildIdentityLabelSegment(sourceBranch)}")
    if (buildAuthority != defaultAuthority) add(if (buildAuthority == "developer") "dev" else buildAuthority)
    if (sourceState != defaultSourceState) add(sourceState)
    if (buildTrigger != defaultTrigger) add(if (buildTrigger == "developer") "dev-run" else buildTrigger)
    if (buildSeries != defaultSeries) {
        add(when (buildSeries) {
            "nightly", "ordinary" -> buildSeries
            else -> "s-${buildIdentityLabelSegment(buildSeries)}"
        })
    }
}
val baseVersion = "$majorVersion.$minorVersion.$patchVersion.$buildId-$completeness"
val fullVersion = baseVersion + versionQualifiers.joinToString(separator = "", prefix = "") { ".$it" }

version = fullVersion
extensions.extraProperties["twopiBuildIdentity"] = Collections.unmodifiableMap(linkedMapOf(
    "component" to componentName,
    "version" to fullVersion,
    "major" to majorVersion,
    "minor" to minorVersion,
    "patch" to patchVersion,
    "sourceRevision" to sourceRevision,
    "sourceBranch" to sourceBranch,
    "sourceState" to sourceState,
    "historyComplete" to historyComplete,
    "authority" to buildAuthority,
    "trigger" to buildTrigger,
    "series" to buildSeries,
    "buildId" to buildId,
    "buildIdScheme" to invocationBuildIdScheme,
    "completeness" to completeness,
    "buildTime" to buildInstant,
    "defaultBranch" to defaultBranch,
    "defaultAuthority" to defaultAuthority,
    "defaultSourceState" to defaultSourceState,
    "defaultTrigger" to defaultTrigger,
    "defaultSeries" to defaultSeries,
))

logger.lifecycle("$componentName version: $fullVersion")
