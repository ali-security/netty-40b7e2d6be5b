#!/usr/bin/env python3
# Prints a compact Surefire summary for the modules built in this job: the
# tests/passed/failed/skipped totals and every skipped test grouped by reason.
# A JUnit assumption that carries no message ("assumption is not true") is
# explained by the assumption's own source line, taken from the skip's stack
# trace, so every skip in the log names why it was skipped.
import collections
import glob
import os
import re
import xml.etree.ElementTree as ET

GENERIC = ("assumption is not true", "assumption is not false", "")
FRAME = re.compile(r"at (?:[\w.$/@]+/)?(io\.netty\.[\w.$]+)\.[\w$<>]+\((\w+\.java):(\d+)\)")

# Messages that are terse in the source; the explanation is what the throwing code means.
EXPLAIN = {
    "Not supported": "SocketTest.level()/optname() default - this transport's socket test defines no "
                     "raw socket option to round-trip, so the raw/int option test does not apply",
}

# Test sources, plus the src/main trees of the testsuite modules that hold abstract test classes.
sources = {}
for root, dirs, files in os.walk("."):
    dirs[:] = [d for d in dirs if d not in ("target", ".git", "node_modules")]
    path = root + os.sep
    if os.sep + "src" + os.sep + "test" + os.sep in path or (
            os.sep + "src" + os.sep + "main" + os.sep in path and "test" in path.split(os.sep + "src")[0]):
        for name in files:
            if name.endswith(".java"):
                full = os.path.join(root, name)
                if name not in sources or os.sep + "src" + os.sep + "test" + os.sep in path:
                    sources[name] = full


def source_line(text):
    for cls, fname, line in FRAME.findall(text or ""):
        if cls.startswith("io.netty.") and fname in sources:
            try:
                with open(sources[fname], encoding="utf-8", errors="replace") as fh:
                    lines = fh.readlines()
                return "%s:%s `%s`" % (fname, line, lines[int(line) - 1].strip()[:140])
            except (OSError, IndexError):
                return "%s:%s" % (fname, line)
    return None


def assume_in_method(classname, method, depth=0):
    """First assume*/abort call in the skipped test's method body, walking up superclasses."""
    fname = classname.rsplit(".", 1)[-1].split("$")[0] + ".java"
    if fname not in sources or depth > 6:
        return None
    method = re.sub(r"[\[(].*$", "", method)
    try:
        with open(sources[fname], encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return None
    for i, text in enumerate(lines):
        if re.search(r"\bvoid\s+" + re.escape(method) + r"\s*\(", text) and not text.strip().startswith(("//", "*")):
            for j in range(i, min(i + 40, len(lines))):
                if re.search(r"\bassume\w*\s*\(|abort\(", lines[j]):
                    return "%s:%d `%s`" % (fname, j + 1, lines[j].strip()[:140])
            break
    parent = re.search(r"\bclass\s+\w+(?:<[^{]*?>)?\s+extends\s+([\w.]+)", "".join(lines))
    if parent:
        return assume_in_method(parent.group(1), method, depth + 1)
    return None


def reason_of(skipped, classname="", method=""):
    message = (skipped.get("message") or "").strip()
    text = skipped.text or ""
    first = message or text.strip().split("\n", 1)[0].strip()
    bare = re.sub(r"^(org\.opentest4j\.TestAbortedException:\s*)?(Assumption failed:\s*)?", "", first).strip()
    if bare in GENERIC:
        where = source_line(text)
        if where:
            return "assumption not met at " + where
        where = assume_in_method(classname, method)
        if where:
            return "assumption not met at " + where
        return "assumption not met (no message)"
    if re.match(r"^public .* is @Disabled$", first):
        return "@Disabled in upstream source without a reason string"
    if bare in EXPLAIN:
        return "%s: %s" % (bare, EXPLAIN[bare])
    return first.replace("\n", " ")[:200]


tot = collections.Counter()
skipped = collections.defaultdict(list)
for report in sorted(glob.glob("**/target/surefire-reports/TEST-*.xml", recursive=True)):
    try:
        suite = ET.parse(report).getroot()
    except ET.ParseError:
        continue
    for key in ("tests", "failures", "errors", "skipped"):
        tot[key] += int(suite.get(key, 0) or 0)
    for case in suite.iter("testcase"):
        sk = case.find("skipped")
        if sk is not None:
            name = case.get("classname", "").rsplit(".", 1)[-1] + "." + case.get("name", "")
            skipped[reason_of(sk, case.get("classname", ""), case.get("name", ""))].append(name)

print("SKIPPED TESTS BY REASON (%d reasons, %d skipped):" % (len(skipped), sum(map(len, skipped.values()))))
for reason, names in sorted(skipped.items(), key=lambda kv: -len(kv[1])):
    listed = ", ".join(sorted(set(re.sub(r"\[\d+\]$", "", n) for n in names)))
    if len(listed) > 240:
        listed = listed[:240] + " ..."
    print("  [%d] %s :: %s" % (len(names), reason, listed))
passed = tot["tests"] - tot["failures"] - tot["errors"] - tot["skipped"]
print("SUREFIRE TOTAL: tests=%d passed=%d failures=%d errors=%d skipped=%d"
      % (tot["tests"], passed, tot["failures"], tot["errors"], tot["skipped"]))
