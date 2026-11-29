plugins {
    id("org.jetbrains.kotlin.jvm")
}

kotlin {
    jvmToolchain(17)
}

dependencies {
    // kotlin("test") without a version resolves to kotlin-test-junit (JUnit 4) by default
    // when JUnit 5 is not on the classpath, which then fails under useJUnitPlatform().
    // Pin JUnit 5 explicitly so the same engine runs locally and in CI.
    testImplementation(kotlin("test-junit5"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.10.2")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.10.2")
}

tasks.test {
    useJUnitPlatform()
    testLogging {
        events("passed", "skipped", "failed")
        showStandardStreams = false
    }
}
