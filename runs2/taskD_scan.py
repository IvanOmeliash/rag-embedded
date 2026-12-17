"""Task D investigation: standalone definition lines vs inline defs vs usages."""
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path("C:/rag-embedded/corpus/esp-idf")
SPARSE = ["docs/en/get-started", "docs/en/api-guides", "docs/en/api-reference/peripherals"]

COMPLEX_FORM = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*(:[^{}]*)?\}")
SIMPLE_USE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
DEF_LINE = re.compile(r"^\s*\{([A-Za-z_][A-Za-z0-9_]*):[^}]*\}\s*$")

def_line_count = 0
inline_def_count = 0
use_with_def = 0
use_without_def = Counter()
keys_defined_standalone = set()
keys_defined_inline = set()
per_file = []

files = []
for s in SPARSE:
    files += sorted((ROOT / s).rglob("*.rst"))

for f in files:
    text = f.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    defs = set()
    file_def_lines = 0
    file_inline = 0
    for line in text.split("\n"):
        m = DEF_LINE.match(line)
        if m:
            defs.add(m.group(1))
            file_def_lines += 1
            continue
        for cm in COMPLEX_FORM.finditer(line):
            if ":" in cm.group(0)[1:-1]:
                key = cm.group(0)[1:].split(":", 1)[0]
                defs.add(key)
                file_inline += 1
    uses_with = 0
    uses_without = Counter()
    for line in text.split("\n"):
        if DEF_LINE.match(line):
            continue
        for um in SIMPLE_USE.finditer(line):
            key = um.group(1)
            if key in defs:
                uses_with += 1
            else:
                uses_without[key] += 1
    def_line_count += file_def_lines
    inline_def_count += file_inline
    use_with_def += uses_with
    use_without_def.update(uses_without)
    keys_defined_standalone.update(m.group(1) for m in (DEF_LINE.match(l) for l in text.split("\n")) if m)
    per_file.append((str(f.relative_to(ROOT)), file_def_lines, file_inline, uses_with, dict(uses_without)))

print(f"files scanned: {len(files)}")
print(f"standalone definition lines: {def_line_count}")
print(f"inline definition forms (inside a sentence): {inline_def_count}")
print(f"usages of keys WITH in-file definition: {use_with_def}")
print(f"usages of keys WITHOUT in-file definition: {sum(use_without_def.values())} "
      f"across {len(use_without_def)} distinct keys")
print("distinct keys without in-file definition:")
for k, v in use_without_def.most_common():
    print(f"  {k}: {v}")
print("distinct keys defined on standalone lines:", len(keys_defined_standalone))
