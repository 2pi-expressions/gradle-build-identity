# How Gradle Build Identity came to be

I've worked on build and release setups both personally and at work, and I've
put versioning automation together more than once. There was usually some
halfway solution that still left a chore for the next developer. Somebody had
to remember to bump a version, or two changes that had nothing to do with each
other conflicted because both touched the same number. After the build went
out, it could still be hard to tell where the artifact had come from.

I also ran into the limits of trying to make every version number say something
about compatibility. Even a small change can matter to a consumer that relied
on a particular detail. People should still make decisions about what they mean
to release, and the build can do the repetitive work of identifying what went
into it. I wanted that routine to happen on its own, every time.
[Why build identity](why.md)

## Why it made sense to share it

There are plenty of ways to put numbers on builds. The useful part here is
keeping routine version changes out of the way while giving someone the build
details they need to investigate a failure. There are more ways to produce a
build now, whether that comes from people working in parallel, automation or an
agent. Knowing which one actually ran has become more valuable.

AI gave me the time to revisit an approach I'd used before, package it as a
Gradle plugin, and write down the rules for people encountering it for the
first time. Once I could do that in the time I had, it made sense to share.
Other teams could use it without having to build the same thing again.

## Knowing where the build information comes from

I deliberately set aside time to combat slop and catch errors that could make
the build information misleading. A version can look entirely plausible while
saying very little about the bytes someone downloaded, so I made each field
traceable. The contract says how the values are derived and how to interpret
them. An official build requires complete Git history and known source
information. If a caller supplies a revision and Git is available, the plugin
checks that it agrees with the checkout. The release procedure calls for
keeping the source revision, artifact digest, and publication receipt when
claiming an exact source for a distributed artifact. That gives a maintainer a
way to test the claim.

Documentation is the part of this project a release maintainer is most likely
to need months later. I wrote down the everyday cases as well as the
exceptions, and kept the plugin independent of other build conventions so it
can be applied early. The release procedure stages the plugin and its marker
from a reviewed tag. I looked closely at the rules and the main implementation
decisions. My own line-by-line review covered part of the implementation.
[Read the identity contract](identity.md) · [Build and release](contributors/releasing.md)

## Using the build information

The plugin is useful any time the first question about a failure is which build
was running. You can trace the version back to its inputs yourself. If you're
curious about AI, ask an agent to do the same and see what it gets right. A
team that already uses agents can include the build details in a
troubleshooting request and check the answer against the artifact that ran. The
contract is also there for maintainers who want to understand what their own
pipelines can tell them about a release.

## A shared home for the work

I use this approach in my own builds, so I expect I’ll revisit it when those
builds need something different.

I’d be grateful for feedback and contributions. The 2π Expressions profile
explains why I wanted a common home for this work.
[About 2π Expressions](https://github.com/2pi-expressions)
