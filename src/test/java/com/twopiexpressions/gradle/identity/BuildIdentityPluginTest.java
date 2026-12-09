// SPDX-FileCopyrightText: 2026 The Gradle Build Identity Authors
//
// SPDX-License-Identifier: Apache-2.0

package com.twopiexpressions.gradle.identity;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import org.gradle.testkit.runner.GradleRunner;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

final class BuildIdentityPluginTest {
    @TempDir
    Path project;

    @BeforeEach
    void initializeConsumer() throws IOException, InterruptedException {
        Files.writeString(project.resolve(".gitignore"), ".gradle/\nbuild/\n");
        Files.writeString(project.resolve("settings.gradle"), "rootProject.name = 'consumer'\n");
        Files.writeString(project.resolve("version-line.properties"), "component=example\nmajor=2\nminor=4\n");
        Files.writeString(project.resolve("build-identity.properties"), """
            completeness=alpha
            defaultBranch=main
            defaultAuthority=official
            defaultSourceState=exact
            defaultTrigger=on-demand
            defaultSeries=ordinary
            buildIdScheme=utc-minute-v1
            """);
        Files.writeString(project.resolve("build.gradle"), """
            plugins {
                id 'com.2pi-expressions.gradle.build-identity'
            }
            assert version == twopiBuildIdentity.version
            println "CONSUMER_VERSION=$version"
            println "CONSUMER_REVISION=${twopiBuildIdentity.sourceRevision}"
            """);
        git("init", "--quiet", "--initial-branch=main");
        git("add", ".");
        git("commit", "--quiet", "-m", "Set version line");
        git("commit", "--quiet", "--allow-empty", "-m", "Ordinary change");
    }

    @Test
    void derivesTheOfficialVersionFromTheConsumerHistory() throws IOException, InterruptedException {
        final String head = git("rev-parse", "HEAD");
        final String output = run("official", "--no-configuration-cache").build().getOutput();
        assertTrue(output.lines().anyMatch("CONSUMER_VERSION=2.4.1.42-alpha"::equals), output);
        assertTrue(output.contains("CONSUMER_REVISION=" + head), output);
    }

    @Test
    void continuesCountingAfterACommentAndResetsForANewVersionLine() throws IOException, InterruptedException {
        final Path line = project.resolve("version-line.properties");
        Files.writeString(line, "# Release instructions\n" + Files.readString(line));
        git("add", "version-line.properties");
        git("commit", "--quiet", "-m", "Document the version line");

        final String sameLine = run("official", "--no-configuration-cache").build().getOutput();
        assertTrue(sameLine.lines().anyMatch("CONSUMER_VERSION=2.4.2.42-alpha"::equals), sameLine);

        Files.writeString(line, "component=example\nmajor=2\nminor=5\n");
        git("add", "version-line.properties");
        git("commit", "--quiet", "-m", "Start the 2.5 line");

        final String newLine = run("official", "--no-configuration-cache").build().getOutput();
        assertTrue(newLine.lines().anyMatch("CONSUMER_VERSION=2.5.0.42-alpha"::equals), newLine);
    }

    @Test
    void preservesBranchAndDirtyStateInDeveloperVersions() throws IOException, InterruptedException {
        git("checkout", "--quiet", "-b", "feature/check");
        Files.writeString(project.resolve("local-note"), "A local edit");
        final String output = run("developer", "--no-configuration-cache").build().getOutput();
        assertTrue(output.contains("CONSUMER_VERSION=2.4.1.42-alpha.b-feature_2fcheck.dev.modified.dev-run"), output);
    }

    @Test
    void refusesOfficialIdentityWhenConfigurationCacheIsRequested() {
        final String output = run("official", "--configuration-cache").buildAndFail().getOutput();
        assertTrue(output.contains("an official build must not reuse a configuration cache entry"), output);
    }

    private GradleRunner run(final String authority, final String cacheOption) {
        final var environment = new HashMap<>(System.getenv());
        environment.keySet().removeIf(name -> name.startsWith("TWOPI_"));
        environment.put("TWOPI_BUILD_AUTHORITY", authority);
        environment.put("TWOPI_BUILD_ID", "42");
        return (
            GradleRunner.create().withProjectDir(project.toFile()).withPluginClasspath()
            .withArguments("--offline", cacheOption, "help").withEnvironment(environment)
        );
    }

    private String git(final String... arguments) throws IOException, InterruptedException {
        final var command = new ArrayList<>(List.of(
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"
        ));
        command.addAll(List.of(arguments));
        final Process process = new ProcessBuilder(command).directory(project.toFile()).redirectErrorStream(
            true
        ).start();
        final String output = new String(
            process.getInputStream().readAllBytes(), java.nio.charset.StandardCharsets.UTF_8
        );
        assertEquals(0, process.waitFor(), output);
        return output.strip();
    }
}
