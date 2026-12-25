#!/bin/sh
# The verify command: every self-test at once, the standard-library scripts also on the oldest Python found (3.9 is the
# promise), the search also under dash, the shell of most servers, and the links in SKILL.md.
cd "$(dirname "$0")" || exit 1
out=$(mktemp -d) || exit 1
trap 'rm -rf "$out"' EXIT
old=python3
for name in python3.9 /usr/bin/python3; do
  "$name" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 9))' 2>/dev/null && old=$name && break
done
uv run --quiet scripts/extract.py --self-test >"$out/1" 2>&1 & a=$!
python3 scripts/check-brief.py --self-test >"$out/2" 2>&1 & b=$!
"$old" -I scripts/check-brief.py --self-test >"$out/3" 2>&1 & c=$!
"$old" scripts/find-work.py --self-test >"$out/4" 2>&1 & d=$!
e=
if [ -x /bin/dash ]; then
  mkdir "$out/bin" && ln -s /bin/dash "$out/bin/sh"
  PATH="$out/bin:$PATH" python3 scripts/find-work.py --self-test >"$out/5" 2>&1 & e=$!
fi
failed=0
n=0
for job in "$a" "$b" "$c" "$d" $e; do
  n=$((n + 1))
  if wait "$job"; then tail -n 1 "$out/$n"; else failed=1; cat "$out/$n"; fi
done
echo "oldest Python tried: $("$old" --version); dash: ${e:+tried}"
python3 - <<'PY' || failed=1
import ast, re, sys
from pathlib import Path
bad = []
for script in Path('scripts').glob('*.py'):
    try:
        ast.parse(script.read_text(encoding='utf-8'), feature_version=(3, 9))
    except SyntaxError as exc:
        bad.append(f'{script}: {exc}')
skill = Path('SKILL.md').read_text(encoding='utf-8')
head = re.match(r'---\nname: (.+)\ndescription: (.+)\n---\n', skill)
if not head or head.group(1) != 'project-discovery':
    bad.append('SKILL.md: the front matter must be name and description, each on one line')
elif len(head.group(2)) > 1024:
    bad.append(f'SKILL.md: the description has {len(head.group(2))} characters; the limit is 1024')
prompts = ' '.join(Path('references/research.md').read_text(encoding='utf-8').split())
for rule in ('fork_turns="none"', 'Never the `fork` type'):  # without these an agent sees the whole conversation
    if rule not in prompts:
        bad.append(f'references/research.md no longer says {rule}')
style = Path('scripts/overview.py').read_text(encoding='utf-8')
if 'var(--card' in style:  # in an Orca chat --card is the colour of the page, so boxes and lanes disappear
    bad.append('scripts/overview.py: mix the box colour from --text and --paper, not from --card')
if not re.search(r'^html\{[^}]*background:var\(--background,', style, re.M):  # a shared page sits in a white frame, no theme
    bad.append('scripts/overview.py: html must always paint its own background, also inside a frame')
if "getPropertyValue('--background')" not in style:
    bad.append('scripts/overview.py: a frame that gives no theme needs the margins of a page on its own')
for name in set(re.findall(r'(?:references|scripts)/[\w-]+\.\w+', skill)):
    if not Path(name).exists():
        bad.append(f'SKILL.md names {name}, which does not exist')
print('\n'.join(f'PROBLEM {b}' for b in bad) or 'skill files: ok')
sys.exit(bool(bad))
PY
exit $failed
