package com.vitek.slicer.core

/**
 * Minimal JSON reader for slicer profiles.
 *
 * Profiles from PrusaSlicer/OrcaSlicer are plain JSON, but values come in many shapes:
 * strings, numbers, arrays of strings (per extruder) and nested objects. Keeping a tiny parser
 * here avoids a dependency and keeps [slicer-core] usable on any JVM and on Android.
 */
object Json {

    sealed class Value {
        class Obj(val values: Map<String, Value>) : Value() {
            operator fun get(key: String): Value? = values[key]
        }
        class Arr(val items: List<Value>) : Value()
        class Str(val value: String) : Value()
        class Num(val value: Double) : Value()
        class Bool(val value: Boolean) : Value()
        object Null : Value()
    }

    fun parse(text: String): Value {
        val p = Parser(text)
        p.skipWs()
        val v = p.parseValue()
        p.skipWs()
        return v
    }

    /** Convenience: the value as a string, arrays collapse to their first element. */
    fun Value?.asStringOrNull(): String? = when (this) {
        is Value.Str -> value
        is Value.Num -> if (value == Math.floor(value) && !value.isInfinite()) value.toLong().toString() else value.toString()
        is Value.Bool -> if (value) "1" else "0"
        is Value.Arr -> items.firstOrNull().asStringOrNull()
        else -> null
    }

    fun Value?.asDoubleOrNull(): Double? = when (this) {
        is Value.Num -> value
        is Value.Str -> value.trim().removeSuffix("%").toDoubleOrNull()
        is Value.Arr -> items.firstOrNull().asDoubleOrNull()
        else -> null
    }

    private class Parser(private val s: String) {
        private var i = 0

        fun skipWs() {
            while (i < s.length && s[i].let { it == ' ' || it == '\n' || it == '\r' || it == '\t' }) i++
        }

        fun parseValue(): Value {
            if (i >= s.length) throw ProfileFormatException("Неожиданный конец JSON")
            return when (s[i]) {
                '{' -> parseObj()
                '[' -> parseArr()
                '"' -> Value.Str(parseString())
                't', 'f' -> parseBool()
                'n' -> { expect("null"); Value.Null }
                else -> parseNumber()
            }
        }

        private fun parseObj(): Value.Obj {
            expectChar('{')
            val map = LinkedHashMap<String, Value>()
            skipWs()
            if (peek() == '}') { i++; return Value.Obj(map) }
            while (true) {
                skipWs()
                val key = parseString()
                skipWs()
                expectChar(':')
                skipWs()
                map[key] = parseValue()
                skipWs()
                when (peek()) {
                    ',' -> { i++ }
                    '}' -> { i++; return Value.Obj(map) }
                    else -> throw ProfileFormatException("Ожидалась , или } в JSON (позиция $i)")
                }
            }
        }

        private fun parseArr(): Value.Arr {
            expectChar('[')
            val list = ArrayList<Value>()
            skipWs()
            if (peek() == ']') { i++; return Value.Arr(list) }
            while (true) {
                skipWs()
                list.add(parseValue())
                skipWs()
                when (peek()) {
                    ',' -> { i++ }
                    ']' -> { i++; return Value.Arr(list) }
                    else -> throw ProfileFormatException("Ожидалась , или ] в JSON (позиция $i)")
                }
            }
        }

        private fun parseString(): String {
            expectChar('"')
            val sb = StringBuilder()
            while (i < s.length) {
                val c = s[i++]
                when (c) {
                    '"' -> return sb.toString()
                    '\\' -> {
                        if (i >= s.length) break
                        when (val e = s[i++]) {
                            '"' -> sb.append('"')
                            '\\' -> sb.append('\\')
                            '/' -> sb.append('/')
                            'b' -> sb.append('\b')
                            'f' -> sb.append('\u000C')
                            'n' -> sb.append('\n')
                            'r' -> sb.append('\r')
                            't' -> sb.append('\t')
                            'u' -> {
                                if (i + 4 <= s.length) {
                                    val code = s.substring(i, i + 4).toIntOrNull(16) ?: 0
                                    sb.append(code.toChar())
                                    i += 4
                                }
                            }
                            else -> sb.append(e)
                        }
                    }
                    else -> sb.append(c)
                }
            }
            throw ProfileFormatException("Незакрытая строка в JSON")
        }

        private fun parseBool(): Value.Bool = when {
            s.startsWith("true", i) -> { i += 4; Value.Bool(true) }
            s.startsWith("false", i) -> { i += 5; Value.Bool(false) }
            else -> throw ProfileFormatException("Некорректное значение в JSON (позиция $i)")
        }

        private fun parseNumber(): Value.Num {
            val start = i
            while (i < s.length && (s[i].isDigit() || s[i] in "+-.eE")) i++
            val text = s.substring(start, i)
            val d = text.toDoubleOrNull() ?: throw ProfileFormatException("Плохое число «$text» в JSON")
            return Value.Num(d)
        }

        private fun peek(): Char = if (i < s.length) s[i] else '\u0000'

        private fun expectChar(c: Char) {
            skipWs()
            if (i >= s.length || s[i] != c) throw ProfileFormatException("Ожидался «$c» в JSON (позиция $i)")
            i++
        }

        private fun expect(word: String) {
            if (!s.startsWith(word, i)) throw ProfileFormatException("Ожидалось «$word» в JSON")
            i += word.length
        }
    }
}

class ProfileFormatException(message: String) : Exception(message)
