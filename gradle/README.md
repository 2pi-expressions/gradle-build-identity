# Gradle implementation

The [plugin source](../src/main/kotlin/com.2pi-expressions.gradle.build-identity.gradle.kts)
implements the [build identity contract](../docs/identity.md). Gradle compiles
it and publishes a marker for `com.2pi-expressions.gradle.build-identity`.
The plugin build uses the same source to derive its own version. Keep its
implementation independent of consuming plugins.

[Apply the plugin](../README.md#use-the-identity-in-a-build) · [Build and release](../docs/contributors/releasing.md)
