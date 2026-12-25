#!/usr/bin/env python3
"""Find the owner's earlier work wherever it lives: this computer, the machines in ~/.ssh/config, GitHub, old chats.

Usage: find-work.py --map [--fresh]        every project, newest first, one line each
       find-work.py <words> [<words> ...]  which projects contain each word or phrase, most matched first
       find-work.py --self-test

Read only: it lists folders, reads README and manifest descriptions, and searches file contents. It prints paths, never
the matching lines, and skips files and folders that hold secrets by their names. Every place it could not search is
printed as NOT SEARCHED, so that a gap is known and not mistaken for "nothing there".

~/.config/project-discovery/places.json is optional:
  {"skip": ["old-host"], "roots": {"local": ["~/Documents/work"], "my-vps": ["/data"]}, "owners": ["a-github-org"]}
"roots" adds folders to the usual ones, "skip" leaves out machines, "owners" adds GitHub accounts.

The map is kept in ~/.cache/project-discovery/map.json for a day, or until places.json or the list of machines changes. Words go
to the machines and to GitHub code search exactly as typed, so use general ones: the kind of system, never a client's name.
Python 3.9 or newer, standard library only.
"""
import glob
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CACHE = Path.home() / '.cache/project-discovery/map.json'
PLACES = Path.home() / '.config/project-discovery/places.json'
MAX_AGE, SHAPE = 24 * 3600, 6  # an older map in another shape is made again
MAP_SECONDS, SEARCH_SECONDS = 90, 120
DEPTH = 6  # levels of folders below each place where projects are looked for
PARTS, EACH = 3, 25  # searches at the same time on one machine, and seconds for one folder
SSH = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', '-o', 'StrictHostKeyChecking=yes']
GITHUB = ('github.com', 'ssh.github.com')
CODE_HOSTS = ('gitlab.com', 'altssh.gitlab.com', 'bitbucket.org', 'altssh.bitbucket.org', 'codeberg.org', 'ssh.dev.azure.com')
HOMES = re.compile(r'/root|/(?:home|Users)/[^/]+')
MARKERS = ('package.json', 'pyproject.toml', 'requirements.txt', 'composer.json', 'go.mod', 'Cargo.toml', 'pom.xml',
           'docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'README.md', 'SKILL.md')
SECRETS = ('.env*', '*.pem', '*.key', '*secret*', '*credential*', '*password*', 'id_rsa*', 'id_ed25519*', '*.kdbx', '*.p12',
           '*.pfx', '*token*.json', '*token*.txt', '*token*.y*ml', '*.token', '.npmrc', '.netrc', '.pgpass')
SECRET_FOLDERS = ('*secret*', '*credential*', '.ssh', '.aws', '.gnupg')
# Generated files: a word in them says nothing about what the project does.
GENERATED = ('package-lock.json', '*.lock', '*.min.js', '*.map', '*.svg', '*.tsv', 'tokenizer.json', 'vocab.json',
             'vocab.txt', 'merges.txt', '*.npy', '*.npz', '*.mp4', '*.mov', '*.jpg', '*.jpeg', '*.png', '*.wav', '*.mp3',
             '*.zip', '*.gz', '*.pt', '*.safetensors', '*.gguf', '*.onnx')
# Hidden folders are left out as well: they hold tools and caches, not projects.
HEAVY = ('node_modules', 'venv', 'vendor', 'dist', 'build', '__pycache__', 'site-packages', 'snap', 'miniconda3',
         'anaconda3', 'Library', 'Applications', 'Pictures', 'Movies', 'Videos', 'Music', 'Public', 'lost+found', 'pkg')
ASKED = ('Desktop', 'Documents', 'Downloads')  # macOS asks for permission before a program may look into these

# Looking at a repository must not start anything. Its own configuration can name programs for git to run: those settings
# are switched off, and git may not fetch, which it otherwise does by itself when a partial clone misses something.
QUIET = '''export GIT_ALLOW_PROTOCOL=none GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0
quiet='-c log.showSignature=false -c core.fsmonitor=false'
unset GREP_OPTIONS
'''
# One POSIX script for every machine. $1 is a list of extra folders, one per line; $2 is not empty on a Mac. Git refuses a repository of another user, which is common
# when a server is read as root: then the two facts come from its files, and the date is the last time that copy moved.
MAP = r'''
mac=$2
printf 'H\t%s\n' "$HOME"
roots="$HOME"
for d in /opt /srv /var/www /data /home; do [ -d "$d" ] && roots="$roots
$d"; done
roots="$roots
$1"
printf '%s\n' "$roots" | sort -u | while IFS= read -r root; do
  case "$root" in '') continue;; '~/'*) root="$HOME/${root#??}";; esac
  [ -d "$root" ] || { printf 'W\t%s\n' "$root"; continue; }
  [ "$root" = /home ] && [ "${HOME#/home}" != "$HOME" ] && [ "$(ls /home | wc -l)" -le 1 ] && continue
  printf 'R\t%s\n' "$root"
  set -- -name '.*'
  [ -n "$mac" ] && set -- "$@" -o __ASKED__
  find -H "$root" -maxdepth __DEPTH__ -mindepth 1 \( -name .git -prune -print \) \
    -o \( -type d \( "$@" -o __PRUNE__ \) -prune \) \
    -o \( -type d -name '*cache*' ! -exec test -e '{}/.git' \; -prune \) \
    -o \( -type f \( __MARKERS__ \) -print \) 2>&1
done | sort -u | while IFS= read -r mark; do
  case "$mark" in [RW]*) printf '%s\n' "$mark"; continue;; find:*) printf 'W\t%s\n' "$mark"; continue;; /*) ;; *) continue;; esac
  dir=${mark%/*}; name=${mark##*/}; date=; remote=; text=
  if [ "$name" = .git ]; then
    if git $quiet -C "$dir" rev-parse --git-dir >/dev/null 2>&1 </dev/null; then
      date=$(git $quiet -C "$dir" log -1 --format=%cs 2>/dev/null </dev/null)
      remote=$(git $quiet -C "$dir" config --get remote.origin.url 2>/dev/null </dev/null)
    else
      own=$mark; [ -f "$mark" ] && own=$(sed -n 's/^gitdir: //p' "$mark" 2>/dev/null)
      remote=$(sed -n '/^\[remote "origin"\]/,/^\[b/s/^[[:space:]]*url[[:space:]]*=[[:space:]]*//p' "${own%/worktrees/*}/config" 2>/dev/null | head -n 1)
      stamp=$(tail -n 1 "$own/logs/HEAD" 2>/dev/null | sed -n 's/.*> \([0-9][0-9]*\) .*/\1/p')
      [ -n "$stamp" ] && date=$(date -d "@$stamp" +%F 2>/dev/null || date -r "$stamp" +%F 2>/dev/null)
    fi
  elif [ "$name" = README.md ] || [ "$name" = SKILL.md ]; then
    text=$(grep -v -e '^[[:space:]]*$' -e '^[<!\[-]' "$mark" 2>/dev/null | grep -ivE 'key|token|secret|passw|credential' |
      head -n 3 | tr '\t\n' '  ' | sed 's#//[^[:space:]]*@#//#g' | cut -c1-300)
  elif [ "$name" = package.json ]; then
    text=$(sed -nE 's/^.*"description"[[:space:]]*:[[:space:]]*"(([^"\\]|\\.)*)".*$/\1/p' "$mark" 2>/dev/null | head -n 1 |
      sed 's#//[^[:space:]]*@#//#g' | cut -c1-200)
  fi
  printf 'P\t%s\t%s\t%s\t%s\t%s\n' "$dir" "$name" "$date" "$remote" "$text"
done
if command -v docker >/dev/null 2>&1; then
  docker ps --format 'D{{"\t"}}{{.Names}}{{"\t"}}{{.Image}}' 2>/dev/null </dev/null || printf 'W\tDocker\n'
fi
printf 'END\n'
'''
# $1: folders to search, one per line; $2: words, one per line; $3 is not empty to search the chats as well. The files are
# read once for all words together, then each word is looked up in the few files that were found. A short plain word such as
# ETL must stand on its own, or it is found in getLogger too. When git cannot search a repository, for instance a damaged
# one, its files are searched instead, up to 20 MB each. Chats: only what the owner typed, which is small and says which
# project it was about. "F" says that a folder is finished, so that a time limit does not hide what was left, and "L" that
# it is too large: a folder with a dataset of 300,000 files may not cost the search of all others. "T" says that only the
# files that git tracks were searched, and "E" that some files may not be read. What git and grep say about that is only
# counted: it can hold text of the repository, which must not look like a line of ours.
SEARCH = r'''
words=$2; chats=$3; limit=
exec 3>&1
[ -n "$LC_ALL" ] && LANG=$LC_ALL && LC_CTYPE=$LC_ALL && export LANG LC_CTYPE && unset LC_ALL
export LC_MESSAGES=C  # the complaints in English, the letters as they were
searched() {  # what a command finds in $dir, one file per line, then "/" and its exit status
  { { (cd "$dir" 2>/dev/null || { echo denied >&2; exit 2; }; "$@" </dev/null); printf '/%s' "$?"; } 2>&1 >&4 |
    [ "$(LC_ALL=C grep -ciE 'denied|not permitted|input/output error')" -gt 0 ] && printf 'E\t%s\n' "$dir" >&3; } 4>&1 |
    tr '\000' '\n'
}
timeout __EACH__ true 2>/dev/null && limit='timeout __EACH__'
printf '%s\n' "$1" | while IFS= read -r dir; do
  [ -n "$dir" ] || continue
  [ -d "$dir" ] || { printf 'W\t%s\n' "$dir"; continue; }
  new=--untracked  # except in a home folder that is a repository: there it would be everything
  case "$dir" in "$HOME"|/root) new=;; /home/*/*|/Users/*/*) ;; /home/*|/Users/*) new=;; esac
  set -f; IFS='
'; set --; for word in $words; do set -- "$@" -e "$word"; done; unset IFS; set +f
  failed=2; files=; large=
  if [ -e "$dir/.git" ] && git $quiet -C "$dir" rev-parse --git-dir >/dev/null 2>&1 </dev/null; then
    [ -n "$new" ] || printf 'T\t%s\n' "$dir"
    # First all files that no rule leaves out, then the ones that git keeps: those may be left out by a rule, and still
    # answer in time when all files are too many
    for files_of in $new --no-untracked; do
      found=$(searched $limit git $quiet grep -z --no-color -lIiF $files_of "$@" -- . __GIT_SKIP__)
      failed=${found##*/}; files="$files
${found%/*}"
      [ "$failed" = 124 ] && large=1
      [ "$failed" -gt 1 ] && [ "$failed" != 124 ] && break
    done
    files=$(printf '%s\n' "$files" | sed '/^$/d' | sort -u)
  fi
  [ "$failed" -gt 1 ] && [ "$failed" != 124 ] && {
    found=$(searched $limit find . \( -type d ! -name . \( __SKIP_FOLDERS__ \) -prune \) \
      -o \( -type f -size -20000k ! \( __SKIP_FILES__ \) -exec grep -lIiF "$@" {} + \))
    failed=${found##*/}; files=$(printf '%s\n' "${found%/*}" | sed -e 's#^\./##' -e '/^$/d'); }
  [ "$large" ] || [ "$failed" = 124 ] && printf 'L\t%s\n' "$dir"
  [ -n "$files" ] && printf '%s\n' "$words" | while IFS= read -r word; do
    [ -n "$word" ] || continue
    how=-F; find=$word
    case "$word" in *[!A-Za-z0-9]*|?????*) ;; *) how=-E; find="(^|[^A-Za-z])$word([^A-Za-z]|\$)";; esac
    (cd "$dir" && printf '%s\n' "$files" | tr '\n' '\000' | xargs -0 grep -lIi "$how" -e "$find" -- 2>/dev/null) |
      awk -v d="$dir" -v w="$word" '{ n++; if (n <= 4) f = f "\t" $0 } END { if (n) printf "M\t%s\t%s\t%d%s\n", d, w, n, f }'
  done
  printf 'F\t%s\n' "$dir"
done
[ -n "$chats" ] && printf '%s\n' "$2" | while IFS= read -r word; do
  [ -n "$word" ] || continue
  grep -iF -e "$word" "$HOME/.claude/history.jsonl" 2>/dev/null | grep -o '"project":"[^"]*"' | sort | uniq -c |
    awk -v w="$word" '{ n = $1; sub(/^ *[0-9]+ "project":"/, ""); sub(/"$/, ""); printf "M\tchats in %s\t%s\t%d\n", $0, w, n }'
  n=$(grep -ciF -e "$word" "$HOME/.codex/history.jsonl" 2>/dev/null)
  [ "${n:-0}" -gt 0 ] && printf 'M\tCodex chats\t%s\t%d\n' "$word" "$n"
done
printf 'END\n'
'''


def either(names, test='-iname'):
    return ' -o '.join(f"{test} '{n}'" for n in names)


MAP = QUIET + MAP.replace('__DEPTH__', str(DEPTH)).replace('__ASKED__', either(ASKED, '-name')).replace('__PRUNE__', either(HEAVY, '-name')).replace('__MARKERS__', either(MARKERS, '-name'))
SEARCH = QUIET + (SEARCH.replace('__GIT_SKIP__', ' '.join(
              [f"':(exclude,icase,glob)**/{n}'" for n in SECRETS + GENERATED]
              + [f"':(exclude,icase,glob)**/{n}/**'" for n in (*HEAVY[:7], '.venv', *SECRET_FOLDERS)]))
          .replace('__EACH__', str(EACH)).replace('__SKIP_FOLDERS__', either(('.*', *HEAVY[:7], *SECRET_FOLDERS)))
          .replace('__SKIP_FILES__', either(SECRETS + GENERATED)))


def run(command, seconds, stdin=None):
    """(output, problem). Whatever arrived before a timeout is kept, and everything the command started is stopped."""
    try:
        job = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               start_new_session=True)
    except OSError as exc:
        return '', str(exc)
    problem = None
    try:
        out, err = job.communicate((stdin or '').encode('utf-8'), timeout=seconds)
    except subprocess.TimeoutExpired:
        problem = f'stopped after {seconds} seconds'
        os.killpg(job.pid, signal.SIGKILL)
        out, err = job.communicate()
    if job.returncode and not problem:
        problem = (err.decode('utf-8', 'replace').strip().splitlines() or [f'exit {job.returncode}'])[-1][:160]
    return out.decode('utf-8', 'replace'), problem


def script_on(host, script, arguments, seconds):
    if host == 'local':
        out, problem = run(['sh', '-s', '--', *arguments], seconds, script)
    else:
        # The far side stops by itself a little earlier: closing the connection does not stop what runs there.
        far = 'nice -n 19 sh -s -- ' + ' '.join("'" + a.replace("'", "'\\''") + "'" for a in arguments)
        out, problem = run([*SSH, host, f'timeout -k 5 {seconds - 10} {far}'], seconds, script)
        if problem and not out and re.search(r'timeout.*(not found|unknown)|exit 127', problem, re.I):
            out, problem = run([*SSH, host, far], seconds, script)
        elif problem == 'exit 124':
            problem = f'stopped after {seconds - 10} seconds'
    if not problem and not out.rstrip().endswith('END'):
        problem = 'the answer was cut short'
    return out, problem


def places():
    try:
        return json.loads(PLACES.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except ValueError as exc:  # it may name machines to leave alone, so going on without it is not safe
        sys.exit(f'{PLACES} is not valid JSON: {exc}')


def host_names(config):
    """Every name in an SSH configuration and in the files that it includes."""
    names, files, seen = [], [config], set()
    while files:
        path = files.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
            match = re.match(r'\s*(include|host)(?:\s*=\s*|\s+)(.+)', line, re.I)
            if not match:
                continue
            try:
                values = shlex.split(match.group(2), comments=True)
            except ValueError:
                values = match.group(2).split()
            if match.group(1).lower() == 'host':
                names += [n for n in values if not re.search(r'[*?!]', n)]
            else:
                files += [Path(f) for v in values for f in glob.glob(str(config.parent / Path(v).expanduser()))]
    return list(dict.fromkeys(names))


def by_machine(accounts, skip):
    """(names of each machine, names left out and why). One name per user; the user that is not root goes first."""
    found, left = {}, []
    for name, facts in accounts:
        address = facts.get('hostname', name).lower()
        if name in skip:
            left.append((name, 'left out in places.json'))
        elif address in CODE_HOSTS:
            left.append((name, 'a code host other than GitHub'))
        elif address not in GITHUB:
            found.setdefault((address, facts.get('port')), {}).setdefault(facts.get('user'), name)
    return [[users[u] for u in sorted(users, key=lambda u: u == 'root')] for users in found.values()], left


def machines(names, skip):
    with ThreadPoolExecutor(10) as pool:
        shown = pool.map(lambda n: run(['ssh', '-G', n], 10)[0], names)
        return by_machine([(name, dict(line.split(' ', 1) for line in out.splitlines() if ' ' in line))
                           for name, out in zip(names, shown)], skip)


def warnings(output, mark='W'):
    """What the far side could not read: folders, or Docker."""
    found = [line.partition('\t')[2] for line in output.splitlines() if line.startswith(f'{mark}\t')]
    return sorted({re.sub(r"^find: [‘'`\"]?(.*?)[’'\"]?: [^:]*$", r'\1', f) for f in found})


def in_order(name):
    """Release 10 comes after release 9."""
    return [(int(part), '') if part.isdigit() else (-1, part) for part in re.findall(r'[0-9]+|[^0-9]+', name)]


def projects(output):
    """Folders with a repository, and folders with a manifest that are not inside another project."""
    seen, running, roots, homes = {}, [], set(), set()
    for line in output.splitlines():
        kind, *cells = line.split('\t')
        if kind in 'RH' and len(cells) == 1:
            (roots if kind == 'R' else homes).add(cells[0])
        if kind == 'D' and len(cells) == 2:
            running.append(f'{cells[0]} ({cells[1]})')
        if kind != 'P' or len(cells) != 5:
            continue
        folder, mark, date, remote, text = cells
        row = seen.setdefault(folder, {'path': folder, 'git': False, 'date': '', 'remote': '', 'about': ''})
        row['git'] |= mark == '.git'
        row['date'] = date or row['date']
        row['remote'] = re.sub(r'//\S*@', '//', remote) or row['remote']  # a token can sit in the address
        about = text.replace('\\"', '"').strip(' #')
        if about and (not row['about'] or mark == 'package.json'):
            row['about'] = about
    homes |= {folder for folder in seen if HOMES.fullmatch(folder)}
    # A file left in somebody's home folder does not make it a project
    seen = {folder: row for folder, row in seen.items() if row['git'] or folder not in homes}
    for folder in sorted(seen):  # a server keeps every release of the same thing: the newest stands for all
        family = re.match(r'(.*/releases)/[^/]+', folder)
        if family:
            seen[folder]['family'] = family.group(1)
    newest = {}
    for folder, row in seen.items():
        if 'family' in row:
            one = re.match(r'.*/releases/[^/]+', folder).group()
            newest[row['family']] = max(newest.get(row['family'], one), one, key=in_order)
    seen = {f: r for f, r in seen.items() if 'family' not in r or f'{f}/'.startswith(newest[r.pop('family')] + '/')}
    kept, tops = [], []
    for folder in sorted(seen):
        inside = any(folder.startswith(top + '/') for top in tops)
        if seen[folder]['git'] or not inside:
            kept.append(seen[folder])
        if not inside and folder not in roots | homes:
            tops.append(folder)
    return kept, running


def github(owners):
    if not shutil.which('gh'):
        return [], [], 'gh is not installed'
    me, problem = run(['gh', 'api', 'user', '--jq', '.login'], 20)
    if problem:
        return [], [], problem
    orgs, problem = run(['gh', 'api', 'user/orgs', '--paginate', '--jq', '.[].login'], 20)
    names = list(dict.fromkeys([me.strip(), *orgs.split(), *owners]))
    rows, trouble = [], [f'the list of organisations: {problem}'] if problem else []
    with ThreadPoolExecutor(6) as pool:
        fields = 'nameWithOwner,description,pushedAt,isArchived,isPrivate'
        for name, (out, bad) in zip(names, pool.map(
                lambda n: run(['gh', 'repo', 'list', n, '--limit', '500', '--json', fields], 60), names)):
            if bad:
                trouble.append(f'{name}: {bad}')
                continue
            rows += [{'path': r['nameWithOwner'], 'git': True, 'date': (r['pushedAt'] or '')[:10], 'remote': '', 'private': r['isPrivate'],
                      'about': (r['description'] or '') + (' [archived]' if r['isArchived'] else '')}
                     for r in json.loads(out)]
    return names, rows, '; '.join(trouble) or None


def under(path, top):
    return f'{path}/'.startswith(top.rstrip('/') + '/')


def looked(path, root):
    """Whether the map opens this folder when it starts at this root: not too deep, hidden or left out."""
    inside = path[len(root.rstrip('/')):].strip('/').split('/')
    return under(path, root) and len(inside) < DEPTH and not any(p[:1] == '.' or p in HEAVY or 'cache' in p for p in inside)


def one_machine(scans):
    """The accounts of one machine, the one that sees the most first, each project and container listed once. An account
    without a project of its own stays, because it has its own chats. What one account may not read, another one often can:
    a project goes to the account that reads the most of it, and only what no account has read counts as unread."""
    def missed(place, path):
        return bool(place['problem']), sum(under(f, path) for f in place['unread'])

    def has_read(place, path):
        if not path.startswith('/'):  # Docker
            return path not in place['unread']
        return any(looked(path, r) for r in place['roots']) and not any(under(path, f) for f in place['unread'])

    order, best, running, places = sorted(scans, key=lambda p: -len(p['projects'])), {}, set(), []
    for place in order:
        for path in (p['path'] for p in place['projects']):
            if path not in best or missed(place, path) < missed(best[path], path):
                best[path] = place
    for place in order:
        shown = [r for r in place['running'] if r not in running]
        running |= set(shown)
        places.append({**place, 'projects': [p for p in place['projects'] if best[p['path']] is place], 'running': shown, 'unread': []})
    able = [p for p in scans if not p['problem']]
    if able:
        first = next(p for p in places if not p['problem'])
        first['unread'] = sorted({f for p in able for f in p['unread'] if not any(has_read(other, f) for other in able)})
    return places


def mac_folders(roots):
    listed = {os.path.expanduser(r).rstrip('/') for r in roots.get('local', [])}
    return [n for n in ASKED if str(Path.home() / n) not in listed]


def make_map(config, names):
    extra = config.get('roots', {})

    def scan(name):
        mac = 'mac' if name == 'local' and sys.platform == 'darwin' else ''
        out, bad = script_on(name, MAP, ['\n'.join(extra.get(name, [])), mac], MAP_SECONDS)
        rows, running = projects(out)
        return {'name': name, 'projects': rows, 'running': running, 'problem': bad, 'unread': warnings(out), 'roots': warnings(out, 'R')}

    groups, left = machines(names, set(config.get('skip', [])))
    with ThreadPoolExecutor(10) as pool:
        hosts = pool.submit(github, config.get('owners', []))
        jobs = [[pool.submit(scan, name) for name in names] for names in [['local'], *groups]]
        found = [place for group in jobs for place in one_machine([j.result() for j in group])]
    owners, rows, problem = hosts.result()
    found.append({'name': 'github', 'projects': rows, 'running': [], 'problem': problem, 'owners': owners})
    closed = mac_folders(extra) if sys.platform == 'darwin' else []
    if closed:
        left.append((f'local {", ".join(closed)}', 'macOS asks for permission; add them to "roots" in places.json'))
    found += [{'name': name, 'projects': [], 'running': [], 'problem': why} for name, why in left]
    return {'made': time.time(), 'shape': SHAPE, 'setup': [config, names], 'places': found}


def keep(path, known):
    """Save the map for a day. A sandbox may forbid it, and that must not cost the answer."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(json.dumps(known, ensure_ascii=False), encoding='utf-8')
    except OSError as exc:
        return f'the map was not saved and will be made again next time: {exc}'


def still_good(known, config, names):
    """An older map may hold a machine that the owner has left out since then."""
    return known['shape'] == SHAPE and time.time() - known['made'] < MAX_AGE and known['setup'] == [config, names]


def load_map(fresh=False):
    config, names = places(), host_names(Path.home() / '.ssh/config')
    try:
        known = json.loads(CACHE.read_text(encoding='utf-8'))
        if not fresh and still_good(known, config, names):
            return known
    except (OSError, ValueError, KeyError):
        pass
    known = make_map(config, names)
    trouble = keep(CACHE, known)
    if trouble:
        print(f'NOTE {trouble}')
    return known


def slug(remote):
    match = re.search(r'[:/]([^/:]+/[^/]+?)(?:\.git)?/?$', remote)
    return match.group(1).lower() if match else ''


def fold(rows, key):
    """Worktrees and clones of one repository as one row, the first of them, with the paths of the others."""
    groups = {}
    for row in rows:
        groups.setdefault(slug(key(row).get('remote', '')) or id(row), []).append(row)
    return [(group[0], group[1:]) for group in groups.values()]


def cloned_anywhere(known):
    return {slug(p.get('remote', '')) for place in known['places'] for p in place['projects']}


def unsearched(known):
    """GitHub's code search answers "nothing" for private repositories instead of saying that it does not cover them."""
    cloned = cloned_anywhere(known)
    return [p['path'] for place in known['places'] if place['name'] == 'github' for p in place['projects']
            if p['private'] and p['path'].lower() not in cloned]


def show_map(known):
    cloned = cloned_anywhere(known)
    for place in known['places']:
        rows = sorted(place['projects'], key=lambda p: p['date'], reverse=True)
        if place['name'] == 'github':
            rows = [p for p in rows if p['path'].lower() not in cloned]
        if rows or place['running']:
            note = ', not cloned on any machine' if place['name'] == 'github' else ''
            print(f'== {place["name"]}: {len(rows)} folders{note}')
        for p, copies in fold(rows, dict):
            more = f' (+{len(copies)} copies)' if copies else ''
            print(f'{p["date"] or "no date":10}  {p["path"]}{more}  {p["about"][:140]}'.rstrip())
        if place['running']:
            print(f'running now: {", ".join(place["running"])}')
    empty = [p['name'] for p in known['places'] if not (p['projects'] or p['running'] or p['problem'])]
    if empty:
        print(f'reached, but no project that is not listed above: {", ".join(empty)}')
    gaps(known)


def some(names, limit=8):
    return ', '.join(names[:limit]) + (f' and {len(names) - limit} more' if len(names) > limit else '')


def to_search(known):
    """Every place that answered, with or without projects: it can still hold chats."""
    return [p for p in known['places'] if p['name'] != 'github' and (p['projects'] or not p['problem'])]


def gaps(known, more=()):
    for place in known['places']:
        if place['problem']:
            print(f'NOT SEARCHED{" COMPLETELY" if place["projects"] else ""} {place["name"]}: {place["problem"]}')
        if place.get('unread'):
            print(f'NOT SEARCHED COMPLETELY {place["name"]}: could not read {some(place["unread"])}')
    for line in more:
        print(f'NOT SEARCHED {line}')


def rank(hits):
    """Projects by how many different words they contain, then by how many files. """
    table = {}
    for place, folder, word, count, files in hits:
        table.setdefault((place, folder), {})[word] = (count, files)
    return sorted(table.items(), key=lambda item: (-len(item[1]), -sum(c for c, _ in item[1].values()), item[0]))


def shares(known):
    """(machine, folders, with its chats?): the folders of a machine in a few equal parts, searched at the same time."""
    for place in to_search(known):
        folders = [p['path'] for p in sorted(place['projects'], key=lambda p: p.get('date', ''), reverse=True)]
        for part in range(PARTS):
            if folders[part::PARTS] or part == 0:
                yield place['name'], folders[part::PARTS], part == 0


def unfinished(folders, output):
    told = {line[2:] for line in output.splitlines() if line[:2] in ('F\t', 'W\t')}
    return [f for f in folders if f not in told]


def search(known, words):
    hits, trouble = [], []

    def one(name, folders, chats):
        out, bad = script_on(name, SEARCH, ['\n'.join(folders), '\n'.join(words), 'chats' * chats], SEARCH_SECONDS)
        rows = [line.split('\t') for line in out.splitlines() if line.startswith('M\t')]
        gone, large, left = warnings(out), warnings(out, 'L'), unfinished(folders, out)
        shut, tracked = warnings(out, 'E'), warnings(out, 'T')
        if bad and left:
            bad += f', before these were done: {some(left)}'
        return ([(name, r[1], r[2], int(r[3]), r[4:]) for r in rows],
                ([f'{name}: {bad}'] if bad else [])
                + ([f'COMPLETELY {name}, too large to finish in {EACH} seconds: {some(large)}'] if large else [])
                + ([f'COMPLETELY {name}, files that this account may not read in: {some(shut)}'] if shut else [])
                + ([f'COMPLETELY {name}, only the files that git tracks, in a home folder: {some(tracked)}'] if tracked else [])
                + ([f'{name}, folders that are gone since the map was made (--fresh): {some(gone)}'] if gone else []))

    def code(owners):
        """One word after the other: GitHub allows about ten code searches a minute."""
        scope = [part for owner in owners for part in ('--owner', owner)]
        rows, bad, waited = [], [], False
        for word in words:
            command = ['gh', 'search', 'code', word, *scope, '--limit', '100', '--json', 'repository,path']
            out, problem = run(command, 60)
            if problem and re.search(r'\b(403|429)\b|rate limit', problem) and not waited:
                waited = True
                reset, _ = run(['gh', 'api', 'rate_limit', '--jq', '.resources.code_search.reset'], 20)
                time.sleep(min(65, max(5, int(reset.strip() or 0) - time.time() + 1)) if reset.strip().isdigit() else 60)
                out, problem = run(command, 60)
            if problem:
                bad.append(f'GitHub code search for "{word}": {problem}')
            table = {}
            for hit in json.loads(out) if out and not problem else []:
                table.setdefault(hit['repository']['nameWithOwner'], []).append(hit['path'])
            rows += [('github', name, word, len(files), files[:4]) for name, files in table.items()]
        far = unsearched(known)
        if far:
            bad.append(f'in {len(far)} private GitHub repositories that are on no machine, because GitHub does not search them '
                       f'(for one that looks close: gh repo clone <name> <temporary folder> -- --depth 1): {", ".join(far)}')
        return rows, bad

    owners = next((p.get('owners') for p in known['places'] if p['name'] == 'github'), None)
    with ThreadPoolExecutor(24) as pool:
        jobs = [pool.submit(one, *share) for share in shares(known)]
        jobs += [pool.submit(code, owners)] if owners else []
        for job in jobs:
            rows, bad = job.result()
            hits += rows
            trouble += bad
    about = {(p['name'], q['path']): q for p in known['places'] for q in p['projects']}
    ranked = fold(rank(hits), lambda item: about.get(item[0], {}))
    for ((place, folder), found), copies in ranked[:40]:
        facts = about.get((place, folder), {})
        print(f'{place}: {folder}  {facts.get("date", "")}  {facts.get("about", "")[:100]}'.rstrip())
        for word, (count, files) in found.items():
            print(f'    "{word}" {count}: {" | ".join(files)}')
        if copies:
            others = [f'{key[0]}: {key[1]}' for key, _ in copies]
            print(f'    copies: {" | ".join(others[:3])}{f" and {len(others) - 3} more" if len(others) > 3 else ""}')
    if len(ranked) > 40:
        print(f'{len(ranked) - 40} more projects matched less')
    if not ranked:
        print('nothing found')
    gaps(known, trouble)


def self_test():
    problems = []

    def same(what, got, want):
        if got != want:
            problems.append(f'{what}: expected {want}, got {got}')

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        trap, sprung = root / 'trap.sh', root / 'sprung'
        for name, body in {'repo/README.md': '# Room booking\n\nBooks rooms', 'repo/src/a.py': 'def Read_Scan(): pass  # run_etl',
                           'repo/src/b.py': 'getLogger()', 'repo/.venv/c.py': 'read_scan',
                           'repo/.env': 'read_scan=secret', 'repo/web/package.json': '{"description": "inner"}',
                           'package.json': '{"description": "left in the home folder by accident"}',
                           'loose/package.json': '{\n "description": "Loose tool",\n "x": 1}', 'loose/x.txt': 'read_scan',
                           'loose/src/deep/y.py': 'read_scan', 'loose/.hidden/z.py': 'read_scan',
                           'loose/my secret.txt': 'read_scan', 'loose/node_modules/y.txt': 'read_scan',
                           'loose/SECRETS.txt': 'read_scan', 'loose/api_token.json': 'read_scan',
                           'loose/Secret_area/plain.txt': 'read_scan', 'repo/Credentials/plain.txt': 'read_scan',
                           'flat/package.json': '{"name": "x", "description": "One \\"flat\\" line", "privateNote": "SAMPLE_ONLY"}',
                           'flat/README.md': 'api_key = SAMPLE_ONLY\n',
                           'gone/.git': 'gitdir: /nowhere', 'gone/README.md': 'Its repository was removed: read_scan',
                           '.tool/package.json': '{}', 'app/releases/1/package.json': '{}',
                           'app/releases/9/package.json': '{}', 'app/releases/10/package.json': '{}',
                           '.far/off/go.mod': 'module x', 'Documents/plan/go.mod': 'module x', 'hf_cache/x/go.mod': 'module x',
                           'trap.sh': f'#!/bin/sh\ntouch "{sprung}"\n',
                           '.ssh/config': 'Host one *.lan\nHost\ttwo\n Include more/*.conf\ninclude "' + f'{root}/abs.conf"\n',
                           '.ssh/more/a.conf': 'Host=three', 'abs.conf': 'Host four'}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(body, encoding='utf-8')
        trap.chmod(0o755)
        (root / 'loose/data.txt').write_text('read_scan\n' * 2_100_000, encoding='utf-8')
        (root / '.claude').mkdir()
        (root / 'closed').mkdir()
        (root / '.claude/history.jsonl').write_text('{"display":"fix READ_SCAN","project":"/w/old"}\n', encoding='utf-8')

        def git(*step, feed=None):
            return subprocess.run(['git', '-C', str(root / 'repo'), '-c', 'user.name=t', '-c', 'user.email=t@example.com', *step],
                                  check=True, capture_output=True, text=True, input=feed).stdout

        git('init', '-q')
        git('remote', 'add', 'origin', 'https://me:token123@github.com/a/b.git')
        git('add', '.')
        git('commit', '-qm', 'x')
        git('worktree', 'add', '-q', str(root / 'tree'))
        # A repository may name programs that git then runs. Looking at it must not start them.
        signed = git('cat-file', 'commit', 'HEAD').replace(
            '\n\n', '\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n abc\n -----END PGP SIGNATURE-----\n\n', 1)
        git('update-ref', 'HEAD', git('hash-object', '-t', 'commit', '-w', '--stdin', feed=signed).strip())
        for name in ('partial', 'redis-cache'):
            subprocess.run(['git', 'init', '-q', '-b', 'main', str(root / name)], check=True)
        # A partial clone fetches what is missing as soon as git looks for it, with the program that it names itself.
        (root / 'partial/.git/refs/heads/main').write_text('1' * 40 + '\n', encoding='utf-8')
        for key, value in (('core.repositoryFormatVersion', '1'), ('extensions.partialClone', 'origin'), ('remote.origin.promisor', 'true'),
                           ('remote.origin.url', 'ssh://nobody@localhost/x.git'), ('core.sshCommand', str(trap))):
            subprocess.run(['git', '-C', str(root / 'partial'), 'config', key, value], check=True)
        (root / 'way').symlink_to(root / '.far')
        for key, value in (('log.showSignature', 'true'), ('gpg.program', str(trap)), ('core.fsmonitor', str(trap))):
            git('config', key, value)

        def look(mac=''):
            (root / 'closed').chmod(0)
            out, bad = script_on('local', MAP, [f'{root}/no-such-folder\n{root}/way', mac], 60)
            (root / 'closed').chmod(0o755)
            rows = {Path(p['path']).name: p for p in projects(out)[0] if p['path'].startswith(str(root))}
            same('folders that could not be read', [w for w in warnings(out) if str(root) in w],
                 [f'{root}/closed', f'{root}/no-such-folder'])
            same('text beside a description', 'SAMPLE_ONLY' in out, False)
            found, worse = script_on(
                'local', SEARCH, ['\n'.join([*(p['path'] for p in rows.values()), f'{root}/moved']), "read_scan\nit's\nETL", 'chats'], 60)
            same('folders without an end', unfinished([p['path'] for p in rows.values()] + [f'{root}/moved', '/late'], found), ['/late'])
            same('a folder that went away after the map was made', warnings(found), [f'{root}/moved'])
            same('an account that has only chats', script_on('local', SEARCH, ['', 'read_scan', 'chats'], 60),
                 ('M\tchats in /w/old\tread_scan\t1\nEND\n', None))
            return rows, found, (bad, worse)

        before = dict(os.environ)
        os.environ['HOME'] = str(root)
        try:
            looks = {'own files': look()}
            os.environ['GIT_TEST_ASSUME_DIFFERENT_OWNER'] = '1'  # git's own switch for testing its ownership check
            looks['files of another user'] = look('mac')
        finally:
            os.environ.clear()
            os.environ.update(before)
        same('programs named by a repository that were started', sprung.exists(), False)
        for case, (rows, found, bad) in looks.items():
            same(f'{case}: problems of the scripts', bad, (None, None))
            same(f'{case}: projects', sorted(rows), sorted(
                ['10', 'flat', 'gone', 'loose', 'off', 'partial', 'redis-cache', 'repo', 'tree'] + ['plan'] * (case == 'own files')))
            for name in ('repo', 'tree'):
                same(f'{case}: facts of {name}', [rows.get(name, {}).get(k) for k in ('git', 'remote', 'about')],
                     [True, 'https://github.com/a/b.git', 'Room booking Books rooms'])
                same(f'{case}: date of {name}', rows.get(name, {}).get('date'), time.strftime('%Y-%m-%d'))
            same(f'{case}: descriptions', [rows.get(n, {}).get('about') for n in ('loose', 'flat')],
                 ['Loose tool', 'One "flat" line'])
            matches = sorted((Path(c[1]).name, c[2], c[3], *sorted(c[4:]))
                             for c in (line.split('\t') for line in found.splitlines()) if c[0] == 'M')
            same(f'{case}: matches', matches, [
                ('gone', 'read_scan', '1', 'README.md'), ('loose', 'read_scan', '2', 'src/deep/y.py', 'x.txt'),
                ('old', 'read_scan', '1'), ('repo', 'ETL', '1', 'src/a.py'), ('repo', 'read_scan', '1', 'src/a.py'),
                ('tree', 'ETL', '1', 'src/a.py'), ('tree', 'read_scan', '1', 'src/a.py')])

        # Folders that the account may read only in part, and settings that change what git prints
        odd = root / 'odd'
        for name in ('evil/a.py', 'kept/a.py', 'locked/a.py', 'locked/sub/b.py', 'shut/a.py', 'half/a.py', 'half/b.py', 'colour/a.py', 'quoted/we"ird.py',
                     'quoted/ไทย.py', 'untracked.py'):
            (odd / name).parent.mkdir(parents=True, exist_ok=True)
            (odd / name).write_text('read_scan', encoding='utf-8')
        (odd / 'README.md').write_text(f'Runs on postgres://app:a/b@SAMPLE_ONLY@db/x {"long " * 47}https://me:SAMPLE_ONLY@example.com', encoding='utf-8')
        for name in ('.', 'half', 'colour', 'quoted', 'evil', 'kept'):
            subprocess.run(['git', 'init', '-q', str(odd / name)], check=True)
            subprocess.run(['git', '-C', str(odd / name), 'config', 'color.ui', 'always'], check=True)
        # Text of a repository in what git complains about, and a file that git keeps although a rule leaves it out
        subprocess.run(['git', '-C', str(odd / 'evil'), 'config', 'grep.threads', 'x\nM\tdenied'], check=True)
        subprocess.run(['git', '-C', str(odd / 'kept'), 'add', 'a.py'], check=True)
        (odd / 'kept/.gitignore').write_text('a.py\n', encoding='utf-8')
        closed = [odd / name for name in ('locked/sub', 'shut', 'half/b.py')]
        for path in closed:
            path.chmod(0)
        os.environ['HOME'] = str(odd)
        found, bad = script_on('local', SEARCH, ['\n'.join(
            str(odd / n) for n in ('evil', 'kept', 'locked', 'shut', 'half', 'colour', 'quoted', '.')), 'read_scan', ''], 60)
        shown, _ = script_on('local', MAP, ['', ''], 60)
        os.environ['HOME'] = before['HOME']
        for path in closed:
            path.chmod(0o755)
        same('files found in odd folders', [bad, sorted((Path(c[1]).name, *sorted(c[4:])) for c in (
            line.split('\t') for line in found.splitlines()) if c[0] == 'M')], [None, [
                ('colour', 'a.py'), ('evil', 'a.py'), ('half', 'a.py'), ('kept', 'a.py'), ('locked', 'a.py'), ('quoted', 'we"ird.py', 'ไทย.py')]])
        same('folders with files that could not be read', [Path(f).name for f in warnings(found, 'E')], ['evil', 'half', 'locked', 'shut'])
        same('a home folder searched only in part', [Path(f).name for f in warnings(found, 'T')], ['odd'])
        same('a password in the text of a README', ['SAMPLE_ONLY' in shown, 'postgres://db/x' in shown], [False, True])

        same('names in the SSH configuration', sorted(host_names(root / '.ssh/config')), ['four', 'one', 'three', 'two'])
        late = root / 'late'
        same('a slow command', run(['sh', '-c', f'echo early; sh -c "sleep 0.6; touch {late}"; true'], 0.2),
             ('early\n', 'stopped after 0.2 seconds'))
        time.sleep(0.8)
        slow = root / 'bin/timeout'  # stands for a machine where the limit is reached
        slow.parent.mkdir()
        slow.write_text('#!/bin/sh\n[ "$2" = true ] || exit 124\n', encoding='utf-8')
        slow.chmod(0o755)
        os.environ['PATH'] = f'{slow.parent}:{before["PATH"]}'
        out, _ = script_on('local', SEARCH, [f'{root}/repo\n{root}/loose', 'read_scan', ''], 60)
        os.environ['PATH'] = before['PATH']
        same('folders too large to finish', [warnings(out, 'L'), unfinished([f'{root}/repo'], out), 'M\t' in out],
             [[f'{root}/loose', f'{root}/repo'], [], False])
        same('work that goes on after the time limit', late.exists(), False)
        same('a cache that cannot be written', bool(keep(root / 'package.json/map.json', {})), True)

    def account(name, host, port='22', user='ann'):
        return name, {'hostname': host, 'port': port, 'user': user}

    same('machines', by_machine([account('a', '10.0.0.1', user='root'), account('b', '10.0.0.1'), account('b2', '10.0.0.1'),
                                 account('c', 'localhost', '2201'), account('d', 'localhost', '2202'),
                                 account('e', 'github.com'), account('f', 'ssh.github.com', '443'),
                                 account('g', 'gitlab.com'), account('h', '10.0.0.9')], {'h'}),
         ([['b', 'a'], ['c'], ['d']], [('g', 'a code host other than GitHub'), ('h', 'left out in places.json')]))
    seen = [{'name': 'b', 'projects': [{'path': '/x'}, {'path': '/y'}], 'running': [], 'problem': None, 'unread': ['/root', 'Docker', '/q']},
            {'name': 'a', 'projects': [{'path': '/y'}, {'path': '/root/z'}], 'running': ['web'], 'problem': None, 'unread': ['/q']},
            {'name': 'd', 'projects': [{'path': '/y'}], 'running': ['web'], 'problem': None, 'unread': ['/q']},
            {'name': 'c', 'projects': [], 'running': [], 'problem': 'no login', 'unread': []}]
    seen = [{**p, 'roots': ['/']} for p in seen]
    same('accounts of one machine', [(p['name'], [q['path'] for q in p['projects']], p['running'], p['problem'], p['unread'])
                                     for p in one_machine(seen)],
         [('b', ['/x', '/y'], [], None, ['/q']), ('a', ['/root/z'], ['web'], None, []), ('d', [], [], None, []),
          ('c', [], [], 'no login', [])])
    def reader(name, unread, roots, *paths):
        return {'name': name, 'projects': [{'path': p} for p in paths], 'running': [], 'problem': None, 'unread': unread, 'roots': roots}

    def together(*scans):
        return [(p['name'], [q['path'] for q in p['projects']], p['unread']) for p in one_machine(scans)]

    same('a folder that no account read, below one that only one account read', together(
        reader('ann', ['/home/ann/app/db', '/lost'], ['/home/ann', '/opt'], '/home/ann/app'),
        reader('shop', ['/home/ann'], ['/home', '/opt'])), [('ann', ['/home/ann/app'], ['/home/ann/app/db', '/lost']), ('shop', [], [])])
    for deep in ('/home/ann/1/2/3/4/app', '/home/ann/.old/app', '/home/ann/hf_cache/app', '/home/ann/build/app'):
        same(f'a folder below which the other account does not look: {deep}', together(
            reader('ann', [deep], ['/home/ann'], '/home/ann/x'), reader('shop', [], ['/home'])), [('ann', ['/home/ann/x'], [deep]), ('shop', [], [])])
    same('a project goes to the account that reads all of it', together(
        reader('ann', ['/opt/app/private'], ['/home/ann', '/opt'], '/opt/app', '/srv/b', '/home/ann/x'),
        reader('root', [], ['/root', '/opt', '/srv'], '/opt/app', '/srv/b')),
        [('ann', ['/srv/b', '/home/ann/x'], []), ('root', ['/opt/app'], [])])
    place = {'projects': [], 'running': [], 'problem': None, 'unread': []}
    same('places to search', [p['name'] for p in to_search({'places': [
        {**place, 'name': 'only-chats'}, {**place, 'name': 'offline', 'problem': 'x'}, {**place, 'name': 'github'},
        {**place, 'name': 'half', 'problem': 'x', 'projects': [{'path': '/p'}]}]})], ['only-chats', 'half'])
    many = {**place, 'name': 'm', 'projects': [{'path': f'/{n}', 'date': str(n)} for n in range(5)]}
    same('shares of the work', list(shares({'places': [many, {**place, 'name': 'only-chats'}]})),
         [('m', ['/4', '/1'], True), ('m', ['/3', '/0'], False), ('m', ['/2'], False), ('only-chats', [], True)])
    same('a map made before a machine was left out', [
        still_good({'shape': SHAPE, 'made': time.time(), 'setup': old}, {'skip': ['vps-a']}, ['vps-a'])
        for old in ([{}, ['vps-a']], [{'skip': ['vps-a']}, ['vps-a']], [{'skip': ['vps-a']}, ['vps-a', 'gone']])], [False, True, False])
    listed = 'R\t/srv\nP\t/srv\tpackage.json\t\t\t\nP\t/srv/a\tpackage.json\t\t\t\nP\t/home/ann\tREADME.md\t\t\t\nP\t/home/ann/b\tgo.mod\t\t\t\n'
    same('a manifest in a search folder', [p['path'] for p in projects(listed)[0]], ['/home/ann/b', '/srv', '/srv/a'])
    shop = 'H\t/home/ann\nP\t/home/shop\t.git\t2025-01-01\t\t\nP\t/home/shop\tREADME.md\t\t\tShop\nP\t/home/shop/tool\tgo.mod\t\t\t\n'
    same('a repository that is a home folder', [p['path'] for p in projects(shop)[0]], ['/home/shop', '/home/shop/tool'])
    same('folders macOS asks about', [mac_folders({}), mac_folders({'local': ['/Volumes/x', '~/Desktop', '~/Documents/w']})],
         [['Desktop', 'Documents', 'Downloads'], ['Documents', 'Downloads']])
    known = {'places': [{'name': 'l', 'projects': [{'path': '/p', 'remote': 'git@github.com:me/kept.git'}]},
                        {'name': 'github', 'projects': [{'path': 'me/kept', 'private': True}, {'path': 'me/open', 'private': False},
                                                        {'path': 'me/far', 'private': True}]}]}
    same('private repositories that GitHub does not search', unsearched(known), ['me/far'])
    same('order', [key[1] for key, _ in rank([('l', 'a', 'x', 9, []), ('l', 'b', 'x', 1, []), ('l', 'b', 'y', 1, [])])], ['b', 'a'])
    template = {'about': 'This is a project bootstrapped with create-app', 'remote': ''}
    clone = {'about': '', 'remote': 'git@github.com:me/shared-project.git'}
    same('copies', [len(copies) for _, copies in fold([clone, template, dict(clone), dict(template), {}], dict)], [1, 0, 0, 0])
    for problem in problems:
        print('PROBLEM', problem)
    print(f'find-work self-test: {"FAILED" if problems else "ok"}')
    return 1 if problems else 0


def main(argv):
    if argv == ['--self-test']:
        return self_test()
    flags, words = {a for a in argv if a.startswith('--')}, [a for a in argv if not a.startswith('--')]
    if flags - {'--map', '--fresh'} or bool(words) == ('--map' in flags) or any('\n' in w or not w.strip() for w in words):
        print(__doc__)
        return 2
    known = load_map('--fresh' in flags)
    search(known, words) if words else show_map(known)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
