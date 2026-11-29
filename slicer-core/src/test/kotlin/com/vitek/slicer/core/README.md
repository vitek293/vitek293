# Тесты ядра

`./gradlew :slicer-core:test` — обычные JVM-тесты (JUnit через `kotlin("test")`), Android SDK
не нужен. Ядро намеренно не использует `android.*`, поэтому здесь проверяется та же геометрия,
что исполняется на телефоне.

Запуск «глазами» (нарезать образцы и посмотреть превью):

```bash
kotlinc slicer-core/src/main/kotlin/com/vitek/slicer/core/*.kt \
        tools/core-check/PreviewDemo.kt -include-runtime -d demo.jar
java -jar demo.jar /tmp/preview_out
```
