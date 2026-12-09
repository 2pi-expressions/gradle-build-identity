# Why build identity

Every artifact needs a version, and the build usually knows most of what
should go into it. The people making the change should decide when they want
to start a new release line. Build Identity takes care of the work that repeats
on each build, so you can find out which source and invocation produced an
artifact later.

## Why routine version bumps cause trouble

If you ask every developer to edit a version on each change, unrelated work
competes for the same line in source control. Someone has to resolve the merge
and pick another number. If the update happens later, it's easy to forget it
or produce two artifacts with the same version. Automating increments in one
place helps only part of the problem if a different build path can still
produce an artifact whose source is hard to trace.

## What a version can tell you

Semantic Versioning assigns meaning to changes in a declared public API.
That can help consumers when the public contract is clear. Judging practical
compatibility can still take work. A small change to observable behavior can
matter to someone relying on it, and different consumers can be affected in
different ways. Build Identity keeps the version line as an explicit project
decision and derives the remaining facts about the build. Use the project's
compatibility policy and release notes to assess upgrade impact.
[Semantic Versioning specification](https://semver.org/)

## What the build takes care of

The major and minor numbers in `version-line.properties` mark a deliberately
chosen version line. If two branches really do change that decision, the
conflict is worth resolving. The patch counter comes from the commits on the
current line. The build adds its own identifier and records the revision,
source state, authority and trigger. Nobody has to edit a version file just to
give an ordinary build an identity.

The plugin sets the Gradle version and exposes a structured record for an
artifact manifest or generated version information. That gives a user or an
agent a way to trace a report back to the build that ran.
[Apply the plugin](../README.md#use-the-identity-in-a-build)
