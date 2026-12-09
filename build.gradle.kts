// SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
//
// SPDX-License-Identifier: Apache-2.0

import org.gradle.api.publish.maven.tasks.PublishToMavenRepository

plugins {
    id("com.gradle.plugin-publish") version "2.2.1"
    `kotlin-dsl`
    `maven-publish`
}

// Bootstrap the producer with the same source that consumers apply as a compiled plugin.
apply(from = "src/main/kotlin/com.2pi-expressions.gradle.build-identity.gradle.kts")

group = "com.2pi-expressions.gradle"

repositories {
    mavenCentral()
    gradlePluginPortal()
}

dependencies {
    testImplementation(gradleTestKit())
    testImplementation(platform("org.junit:junit-bom:6.1.3"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

tasks.test {
    useJUnitPlatform()
}

gradlePlugin {
    website.set("https://github.com/2pi-expressions/gradle-build-identity")
    vcsUrl.set("https://github.com/2pi-expressions/gradle-build-identity.git")
    plugins.configureEach {
        tags.set(listOf("build", "versioning", "git"))
    }
    plugins.configureEach {
        displayName = "2π Gradle Build Identity"
        description = "Derives a Gradle artifact version and build record from source and invocation facts."
    }
}

tasks.named<com.gradle.publish.PublishTask>("publishPlugins") {
    val releaseTag = "v${project.version}"
    val publish = providers.environmentVariable("RELEASE_PUBLISH")
    val authority = providers.environmentVariable("TWOPI_BUILD_AUTHORITY")
    val actions = providers.environmentVariable("GITHUB_ACTIONS")
    val event = providers.environmentVariable("GITHUB_EVENT_NAME")
    val ref = providers.environmentVariable("GITHUB_REF")
    doFirst {
        if (!validateOnly.getOrElse(false)) {
            require(
                publish.orNull == "true" && authority.orNull == "official" &&
                    actions.orNull == "true" && event.orNull == "push" && ref.orNull == "refs/tags/$releaseTag"
            ) { "Plugin publication requires an enabled official GitHub tag push." }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
        freeCompilerArgs.add("-Xjdk-release=17")
    }
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
    withSourcesJar()
    withJavadocJar()
}

tasks.named<Jar>("javadocJar") {
    from("src/main/javadoc")
    from("docs/identity.md")
}

tasks.withType<Jar>().configureEach {
    isPreserveFileTimestamps = false
    isReproducibleFileOrder = true
    from(files("LICENSE", "NOTICE")) { into("META-INF") }
}

publishing {
    repositories {
        maven {
            name = "releaseStaging"
            url = layout.buildDirectory.dir("release-maven").get().asFile.toURI()
        }
    }
    publications.withType<MavenPublication>().configureEach {
        pom {
            name.set(artifactId)
            description.convention("2π Gradle Build Identity")
            url.set("https://github.com/2pi-expressions/gradle-build-identity")
            licenses {
                license {
                    name.set("Apache License 2.0")
                    url.set("https://www.apache.org/licenses/LICENSE-2.0")
                }
            }
            developers {
                developer {
                    id.set("authors")
                    name.set("The Gradle Build Identity Authors")
                }
            }
            scm {
                url.set("https://github.com/2pi-expressions/gradle-build-identity")
                connection.set("scm:git:https://github.com/2pi-expressions/gradle-build-identity.git")
            }
        }
    }
}

tasks.register("stageMavenPublications") {
    group = "publishing"
    description = "Stages the versioned plugin and its marker for review."
    dependsOn(provider {
        tasks.withType<PublishToMavenRepository>().filter { it.repository.name == "releaseStaging" }
    })
}
