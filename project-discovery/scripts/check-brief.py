#!/usr/bin/env python3
"""Check a project-discovery brief against the documents it cites, then write BRIEF.md and OVERVIEW.html from it.

Usage: check-brief.py <run dir> --init         write an empty private/brief.json from private/sources.json
       check-brief.py <run dir>                check private/brief.json; when it passes, write BRIEF.md (to plan from) and
                                               OVERVIEW.html (for the owner, once "explain" is filled in)
       check-brief.py <run dir> --check-only   check, and fail if the two files are not what brief.json renders to
       check-brief.py --self-test              a passing brief, plus one broken copy per rule

references/brief.md describes every field. Exit 0: the brief passes. Exit 1: problems, one per line, "rule: detail".

What a pass proves: quotes are in the cited place, references connect, nothing unread is hidden, every requirement is
explained, every abbreviation has a meaning, the numbers in "facts" and "milestones" have a source, and the readiness it claims is backed by the entries that readiness needs.
What it cannot prove: that the reading is right, that the explanation is clear, that a web page supports its claim, or
that an owner answer was really given.

Python 3.9 or newer, standard library only.
"""
import copy
import hashlib
import json
import re
import sys
import tempfile
import unicodedata
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))  # "python3 -I" leaves this folder out
import overview  # noqa: E402

SUMMARY_LIMIT = 1000   # characters; the owner reads this part first
OPEN_QUESTIONS = 5     # without an answer, whether or not an assumption stands in for it; blocking ones may go over
SHORT_QUOTE = 8        # a shorter quote must be the whole unit, or it would match almost anywhere
LONG_NAME = 25         # an issuer or title this long may stand in BRIEF.md even though a quote contains it
LEAK = 40              # this many characters of a document in a row may not appear in the two results
QUICK = 2500           # characters of "what", "example", "problem" and "goal": about three minutes of reading
# Abbreviations that need no entry in "terms"
KNOWN = {'PDF', 'AI', 'IT', 'USB', 'QR', 'SMS', 'OK', 'WiFi', *(
    'พ.ศ. ค.ศ. ม.ค. ก.พ. มี.ค. เม.ย. พ.ค. มิ.ย. ก.ค. ส.ค. ก.ย. ต.ค. พ.ย. ธ.ค. กทม. ชม. กม. ซม. มม. ตร.ม. พ.ร.บ. อบต. อบจ. บจก. บมจ. '
    'กก. ดร. ผศ. รศ. ศ.ดร.').split()}
# Three forms: OCR or H2O, PoC or SaaS, ISO27001. Then Thai ones, which are consonants between full stops.
SHORT = re.compile(r'(?<![A-Za-z0-9])(?:[A-Z][A-Z0-9]*[A-Z]|(?=[A-Za-z]{3,4}(?![A-Za-z]))[A-Z]+[a-z]+[A-Z][A-Za-z]*|[A-Z]{2,}\d+)'
                   r'(?![A-Za-z0-9])|(?<![\u0e00-\u0e7f.])(?:[ก-ฮ]{2,5}\.|(?:[ก-ฮ]{1,4}[ะ-ู]?\.){2,5})')
DUTY = re.compile('ต้อง|ห้าม|จะต้อง|ภายใน|ไม่เกิน|ค่าปรับ|รับประกัน|shall|must|within|penalt|warrant|not exceed', re.I)
ADDED = re.compile(r'(?:^|\.)(?:note|cm|comment)\d+$')
# Words that turn a sentence around. Two readings that are 98% alike can still say the opposite.
MEANING = ('ไม่', 'มิ', 'ห้าม', 'งด', 'เว้น', 'ยกเลิก', 'น้อยกว่า', 'มากกว่า', 'เกิน', 'ต่ำกว่า', 'สูงกว่า', 'อย่างน้อย',
           'อย่างมาก', 'ภายใน', 'ภายนอก', 'ก่อน', 'หลัง', 'ต้อง', 'ควร', 'อาจ', 'เฉพาะ', 'หรือ', 'และ', 'หนึ่ง', 'สี่', 'ห้า',
           'เก้า', 'ร้อย', 'ล้าน', '<', '>', '≤', '≥', '%', '±')
MEANING_EN = ('not', 'no', 'never', 'none', 'must', 'shall', 'should', 'may', 'except', 'unless', 'only', 'within', 'without',
              'less', 'more', 'least', 'most', 'maximum', 'minimum', 'before', 'after', 'and', 'or')
TOPICS = ('internal', 'prior_art', 'tech')
FINISHED = ('ready', 'no_viable_option')
READINESS = {
    'draft': 'ร่าง ยังทำไม่เสร็จ',
    'blocked': 'รอคำตอบก่อนไปต่อ',
    'interpreted': 'ตีความเสร็จแล้ว ยังไม่ได้ค้นแนวทาง',
    'ready': 'พร้อมวางแผน',
    'no_viable_option': 'ไม่มีทางเลือกที่ผ่านข้อจำกัด',
}
NEXT = {
    'draft': 'ทำ brief ให้เสร็จ',
    'blocked': 'ตอบข้อที่ติดป้าย "ต้องตอบก่อน"',
    'interpreted': 'สั่ง `/project-discovery` ให้ค้นแนวทางต่อ หรือส่งคำถามให้ลูกค้า',
    'ready': 'วางแผนงานจากไฟล์นี้ (สั่ง `/plan` ได้ถ้ามี)',
    'no_viable_option': 'เลือกว่าจะผ่อนข้อจำกัดข้อไหน',
}
KINDS = {'reuse': 'ใช้ของเดิม', 'buy': 'ซื้อหรือเช่าใช้', 'build': 'พัฒนาเอง', 'mix': 'ผสม'}
LISTS = ('sources', 'answers', 'requirements', 'gaps', 'assumptions', 'questions', 'research', 'claims', 'options',
         'viewed', 'unread')
THAI_DIGITS = str.maketrans('๐๑๒๓๔๕๖๗๘๙', '0123456789')


def norm(text):
    """One spelling for text that PDF and Office files store differently. PDF text often splits sara am in two, puts
    a tone mark on the wrong side of it, and breaks lines inside words."""
    text = unicodedata.normalize('NFKC', str(text)).translate(THAI_DIGITS)
    text = ''.join(c for c in text if not c.isspace() and unicodedata.category(c) != 'Cf')
    return re.sub('\u0e4d([\u0e48-\u0e4b])', '\\1\u0e4d', text)


def meaning(text):
    """How often each word that decides the meaning occurs, and the numbers in order."""
    packed, words = norm(text), re.findall('[a-z]+', str(text).lower())
    return re.findall(r'\d+', packed), [packed.count(w) for w in MEANING], [words.count(w) for w in MEANING_EN]


def harmless(text, start, end):
    """Whether this part of a normalized text is only tone marks, or commas, quotes, brackets and full stops that belong to
    no number, unit or address. Everything else, a dash or a dot in a circle too, can change what the text says."""
    def joined(c):
        return c.isascii() and c.isalnum()

    before, after = text[max(0, start - 1):start], text[end:end + 1]
    for c in text[start:end]:
        if '\u0e48' <= c <= '\u0e4b':
            continue
        if c not in ',;:.()[]{}"\'“”‘’' or joined(before) and (joined(after) or c in '"\'“”‘’' and before.isdigit()) \
                or after.isdigit() and c in ',;:.([{' or c == '.' and joined(after):
            return False
    return True


def decisive(text):
    """Places in a normalized text that belong to a word which decides the meaning."""
    return {at for word in MEANING + MEANING_EN for match in re.finditer(re.escape(word), text, re.I)
            for at in range(*match.span())}


def numbers(text):
    """The numbers in a text, whatever digits and thousands separators it uses."""
    text = unicodedata.normalize('NFKC', str(text)).translate(THAI_DIGITS)
    return re.findall(r'\d+(?:\.\d+)?', re.sub(r'(?<=\d),(?=\d{3})', '', text))


def untouched(units, cited):
    """Parts that hold a number or a duty and that nothing cites: a paragraph, a table row, a slide, a whole sheet. A
    comment always counts, because somebody added it to change something. Pages have a rule of their own."""
    def part(name):
        if '!' in name:
            return name.rpartition('!')[0]
        return re.match(r'(s\d+(?=\.)|(?:.*\.)?t\d+\.r\d+|.*)', name).group()

    used, telling = {part(n) for n in cited}, {}
    for name, u in units.items():
        if not re.fullmatch(r'p\d+', name) and u['status'] == 'text' and (
                re.search(r'\d', u['text']) or DUTY.search(u['text']) or ADDED.search(name)):
            telling[part(name)] = True
    return [n for n in telling if n not in used]


def as_date(value):
    try:
        return date.fromisoformat(value) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(value)) else None
    except ValueError:
        return None


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def cell_index(name):
    match = re.fullmatch(r'\$?([A-Z]{1,3})\$?(\d+)', name)
    if not match:
        return None
    column = 0
    for letter in match.group(1):
        column = column * 26 + ord(letter) - 64
    return column, int(match.group(2))


def resolve(units, locator):
    """Units a locator names: one unit, a run such as p3-p5 or L10-L14, or a cell range such as Sheet!A1:C4."""
    if locator in units:
        return [units[locator]]
    cells = re.fullmatch(r'(.+)!([^!:]+):([^!:]+)', locator)
    if cells:
        start, end = cell_index(cells.group(2)), cell_index(cells.group(3))
        if not start or not end:
            return []
        found = []
        for name, u in units.items():
            sheet, _, cell = name.rpartition('!')
            at = cell_index(cell)
            if sheet == cells.group(1) and at and all(a <= b <= c for a, b, c in zip(start, at, end)):
                found.append((at[1], at[0], u))
        return [u for _, _, u in sorted(found, key=lambda f: f[:2])]
    run = re.fullmatch(r'(.*?)(\d+)-(?:\1)?(\d+)', locator)
    if run:
        names = [f'{run.group(1)}{n}' for n in range(int(run.group(2)), int(run.group(3)) + 1)]
        return [units[n] for n in names if n in units]
    return []


class Check:
    def __init__(self, run, today=None):
        self.run, self.private = run, run / 'private'
        self.today = today or date.today()
        self.problems, self.notes = [], []
        self.units, self.proven, self.files = {}, {}, {}

    def bad(self, rule, detail):
        self.problems.append(f'{rule}: {detail}')

    def load(self):
        try:
            self.inventory = json.loads((self.private / 'sources.json').read_text(encoding='utf-8'))
            self.brief = json.loads((self.private / 'brief.json').read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            self.bad('load', exc)
            return False
        if not isinstance(self.brief, dict):
            self.bad('shape', 'brief.json is not an object')
            return False
        for key in LISTS:
            rows = self.brief.get(key)
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                self.bad('shape', f'"{key}" must be a list of objects')
        return not self.problems

    def documents(self):
        for source in self.inventory:
            sid = source['id']
            for key, digest in (('original', 'sha256'), ('text', 'text_sha256')):
                path = self.private / source[key]
                if not path.exists():
                    self.bad('source-missing', f'{sid} {source[key]}')
                elif hashlib.sha256(path.read_bytes()).hexdigest() != source[digest]:
                    self.bad('source-changed', f'{sid} {source[key]} is not the file that was extracted')
            path = self.private / source['text']
            self.units[sid] = {u['locator']: u for u in json.loads(path.read_text(encoding='utf-8'))} \
                if path.exists() else {}
        listed = {s.get('id') for s in self.brief['sources']}
        for sid in self.units.keys() - listed:
            self.bad('source-unlisted', f'{sid} was read but is not in "sources"')
        for sid in listed - self.units.keys():
            self.bad('source-unknown', f'{sid} is not in the inventory')
        for source in self.brief['sources']:
            for key in ('revision', 'date', 'issuer'):
                if not filled(source.get(key)):
                    self.bad('source-facts', f'{source.get("id")} needs {key} ("unknown" is an answer)')

    def index(self):
        self.ids = {}
        for key, letter in (('answers', 'A'), ('requirements', 'R'), ('gaps', 'G'), ('assumptions', 'S'),
                            ('questions', 'Q'), ('research', 'K'), ('claims', 'C'), ('options', 'O')):
            for row in self.brief[key]:
                ident = str(row.get('id'))
                if not re.fullmatch(rf'{letter}\d+', ident):
                    self.bad('id', f'"{ident}" in {key} should look like {letter}1')
                elif ident in self.ids:
                    self.bad('id', f'{ident} is used twice')
                self.ids[ident] = row
                if key != 'research' and not filled(row.get('text')):
                    self.bad('empty', f'{ident} has no text')

    def refs(self, owner, names, letter):
        for name in names or []:
            if str(name)[:1] != letter or name not in self.ids:
                self.bad('reference', f'{owner} points at {name}, which does not exist')

    def evidence(self, owner, item):
        """Check one piece of evidence and return the source it came from, or None."""
        sid, locator = str(item.get('source')), str(item.get('locator'))
        if sid.startswith('A'):
            self.refs(owner, [sid], 'A')
            return sid if sid in self.ids else None
        if sid not in self.units:
            self.bad('reference', f'{owner} cites {sid}, which is not a source')
            return None
        found = resolve(self.units[sid], locator)
        if not found:
            self.bad('locator', f'{owner} cites {sid} {locator}, which does not exist')
            return None
        kind = item.get('type')
        if kind == 'text':
            quote = norm(item.get('quote') or '')
            if not quote:
                self.bad('quote', f'{owner} has no quote for {sid} {locator}')
            elif quote not in norm(''.join(u['text'] + '\n' for u in found)):
                self.bad('quote', f'{owner}: the quote is not in {sid} {locator}')
            elif '~~' not in quote and quote not in norm(re.sub(r'(?s)~~.*?~~', '\0', ''.join(u['text'] + '\n' for u in found))):
                self.bad('struck-out', f'{owner}: {sid} {locator} has this sentence struck out; quote it with its ~~ if that is the point')
            elif len(quote) < SHORT_QUOTE and quote not in [norm(u['text']) for u in found]:
                self.bad('quote', f'{owner}: the quote for {sid} {locator} is too short to prove anything')
        elif kind == 'visual':
            images = [u.get('image') for u in found]
            if not all(images) or not all((self.private / i).exists() for i in images):
                self.bad('visual', f'{owner}: {sid} {locator} has no picture to look at')
            if not filled(item.get('reads')):
                self.bad('visual', f'{owner}: write what {sid} {locator} says in "reads"')
            elif self.brief.get('readiness') in FINISHED + ('interpreted',):
                self.second_look(owner, item, f'{sid} {locator}')
        else:
            self.bad('evidence', f'{owner}: type must be text or visual, got {kind!r}')
        return sid

    def second_look(self, owner, item, place):
        if item.get('confirmed_by'):
            self.refs(owner, [item['confirmed_by']], 'A')
            return
        first, second = norm(item['reads']), norm(item.get('reread') or '')
        if not second:
            self.bad('visual-unconfirmed', f'{owner}: {place} needs a second reading or an owner answer')
        elif meaning(item['reads']) != meaning(item['reread']):
            self.bad('visual-unconfirmed', f'{owner}: the two readings of {place} differ in a number, a limit or a "not"')
        elif first != second:
            changes = [c[1:] for c in SequenceMatcher(None, first, second, autojunk=False).get_opcodes() if c[0] != 'equal']
            spots = ', '.join(f'"{first[a:b]}" / "{second[c:d]}"' for a, b, c, d in changes[:5])
            one, other = decisive(first), decisive(second)
            # Two careful readings may differ in a tone mark or a comma. Another letter, vowel or sign is another word.
            if any(not harmless(first, a, b) or not harmless(second, c, d) or one & set(range(a, b)) or other & set(range(c, d))
                   for a, b, c, d in changes):
                self.bad('visual-unconfirmed', f'{owner}: the two readings of {place} differ in {spots}')
            else:
                self.notes.append(f'{owner}: the readings of {place} differ in {spots}')

    def answers(self):
        self.answered = set()
        for row in self.brief['answers']:
            when = as_date(row.get('date'))
            if not when or when > self.today or not filled(row.get('who')):
                self.bad('answer', f'{row.get("id")} needs who said it and a date up to today')
            if row.get('question'):
                self.refs(row.get('id'), [row['question']], 'Q')
                self.answered.add(row['question'])
                if self.ids.get(row['question'], {}).get('status') != 'answered':
                    self.bad('answer', f'{row.get("id")} answers {row["question"]}, which is not "answered"')

    def requirements(self):
        assumed = {r for row in self.brief['assumptions'] for r in row.get('affects') or []}
        asked = {r for row in self.brief['questions'] for r in row.get('affects') or []}
        told = asked | {r for row in self.brief['assumptions'] if row.get('confirm') is True for r in row.get('affects') or []}
        covered = assumed | asked
        for row in self.brief['requirements']:
            ident, origin, status = row.get('id'), row.get('origin'), row.get('status')
            if row.get('scope') not in ('in', 'out', 'unclear') or origin not in ('stated', 'inferred', 'owner') \
                    or status not in ('confirmed', 'open', 'conflicting'):
                self.bad('requirement', f'{ident} has an unknown scope, origin or status')
            proof = row.get('evidence') or []
            places = [(self.evidence(ident, item), item.get('locator')) for item in proof]
            if origin == 'stated' and not any(s and s.startswith('D') for s, _ in places):
                self.bad('unsupported', f'{ident} is "stated" but cites no document')
            if origin == 'owner' and not any(s and s.startswith('A') for s, _ in places):
                self.bad('unsupported', f'{ident} is "owner" but cites no answer')
            if origin == 'inferred' and not filled(row.get('reason')):
                self.bad('unsupported', f'{ident} is "inferred" but gives no reason')
            if status == 'conflicting' and (len(set(places)) < 2 or not filled(row.get('decider'))):
                self.bad('conflict', f'{ident} needs evidence from both sides and who decides')
            if row.get('scope') != 'out' and not filled(row.get('acceptance')) \
                    and not filled(row.get('acceptance_missing')):
                self.bad('acceptance', f'{ident} needs an acceptance example, or what is missing to write one')
            if status in ('open', 'conflicting') and ident not in covered:
                self.bad('loose-end', f'{ident} is {status} but no question or assumption covers it')
            elif row.get('scope') == 'unclear' and ident not in covered:
                self.bad('loose-end', f'{ident} may or may not be in scope, but no question or assumption covers it')
            if status in ('open', 'conflicting') and ident in covered - told:
                self.notes.append(f'{ident} is {status}, but the client never hears about it: ask, or add "confirm": true to '
                                  'the assumption')
            quoted = numbers(' '.join(str(e.get('quote') or e.get('reads') or '') for e in proof))
            loose = [n for n in numbers(row.get('text')) if n not in quoted]
            if origin == 'stated' and loose:
                self.notes.append(f'{ident} says {", ".join(loose)}, which is in none of its quotes')
            if status == 'conflicting' and self.brief.get('readiness') in FINISHED and ident not in assumed:
                self.bad('readiness', f'{ident} is still conflicting: write which side the work assumes, or wait')

    def questions(self):
        still_open, unanswered, waiting = [], 0, 0
        for row in self.brief['questions']:
            ident, status = row.get('id'), row.get('status')
            self.refs(ident, row.get('affects'), 'R')
            proof = [self.evidence(ident, item) for item in row.get('evidence') or []]
            self.proven[ident] = bool(proof) and all(proof)
            if not isinstance(row.get('blocking'), bool) or status not in ('open', 'assumed', 'answered'):
                self.bad('question', f'{ident} needs blocking true/false and status open, assumed or answered')
            if not filled(row.get('changes')) or not filled(row.get('decider')):
                self.bad('question', f'{ident} needs what the answer changes and who can answer')
            if status == 'answered' and not self.closed(row):
                self.bad('question-closed', f'{ident} is "answered" but cites no owner answer or document')
            if status == 'assumed':
                self.refs(ident, [row.get('assumption')], 'S')
                if row.get('blocking'):
                    self.bad('question-closed', f'{ident} is blocking: it cannot be settled by an assumption')
            if status == 'open':
                still_open.append(row)
            unanswered += status != 'answered'
            waiting += status != 'answered' and row.get('blocking') is not True
        if unanswered > OPEN_QUESTIONS and waiting:
            self.bad('question', f'{unanswered} questions without an answer; keep the {OPEN_QUESTIONS} that change the '
                                 'most, and write the rest as assumptions')
        blocking = [r.get('id') for r in still_open if r.get('blocking')]
        readiness = self.brief.get('readiness')
        if blocking and readiness not in ('draft', 'blocked'):
            self.bad('readiness', f'{", ".join(map(str, blocking))} still blocks')
        if readiness == 'blocked' and not blocking:
            self.bad('readiness', 'nothing blocks: keep working instead of waiting')
        self.blocking = blocking
        self.remember(blocking)

    def closed(self, row):
        return row.get('id') in self.answered or self.proven.get(row.get('id'), False)

    def remember(self, blocking):
        """A question that once blocked may not vanish or be downgraded without an answer."""
        try:
            before = json.loads((self.private / 'blocking.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            before = []
        for ident in before:
            row = self.ids.get(ident)
            if ident not in blocking and not (row and row.get('status') == 'answered' and self.closed(row)):
                self.bad('question-closed', f'{ident} used to block and was dropped without an answer')
        self.blocked_once = sorted(set(before) | set(blocking))

    def coverage(self):
        """Every part that could not be read as text is seen, used or reported."""
        handled = set()
        items = [(e, 'evidence') for key in ('requirements', 'questions') for r in self.brief[key]
                 for e in r.get('evidence') or [] if e.get('type') == 'visual']
        items += [(e, 'viewed') for e in self.brief['viewed']] + [(e, 'unread') for e in self.brief['unread']]
        for item, where in items:
            sid = item.get('source')
            found = resolve(self.units.get(sid, {}), str(item.get('locator')))
            if not found:
                self.bad('locator', f'"{where}" names {sid} {item.get("locator")}, which does not exist')
            if where != 'evidence' and not filled(item.get('note')):
                self.bad('empty', f'"{where}" {sid} {item.get("locator")} needs a note')
            handled |= {(sid, u['locator']) for u in found if where == 'unread' or u['status'] != 'failed'}
        for sid, units in self.units.items():
            missed = [n for n, u in units.items() if u['status'] in ('look', 'failed') and (sid, n) not in handled]
            if missed:
                self.bad('unread', f'{sid} {", ".join(missed[:12])}{" ..." if len(missed) > 12 else ""}: look at the '
                                   'picture and cite it or list it in "viewed", or report it in "unread"')
            pages = [n for n in units if re.fullmatch(r'p\d+', n) and units[n]['status'] != 'empty']
            cited = {u['locator'] for key in ('requirements', 'questions') for r in self.brief[key]
                     for e in r.get('evidence') or [] if e.get('source') == sid
                     for u in resolve(units, str(e.get('locator')))}
            rest = [p for p in pages if p not in cited and (sid, p) not in handled]
            if rest:
                self.notes.append(f'{sid}: {len(pages) - len(rest)} of {len(pages)} pages cited; no requirement comes '
                                  f'from {", ".join(rest)}')
            rest = [n for n in untouched(units, cited) if (sid, n) not in handled]
            if rest:
                self.notes.append(f'{sid}: a number or a duty, but no requirement comes from {", ".join(rest[:20])}'
                                  f'{f" and {len(rest) - 20} more" if len(rest) > 20 else ""}')

    def research(self):
        for row in self.brief['gaps']:
            handling = str(row.get('handling'))
            self.refs(row.get('id'), [handling], handling[:1] if handling[:1] in ('Q', 'S') else 'Q')
        for row in self.brief['assumptions']:
            self.refs(row.get('id'), row.get('affects'), 'R')
            if not filled(row.get('if_wrong')):
                self.bad('assumption', f'{row.get("id")} does not say what happens if it is wrong')
            if row.get('confirm') not in (None, True, False):
                self.bad('assumption', f'{row.get("id")}: "confirm" is true or false')
        for row in self.brief['claims']:
            when = as_date(row.get('checked'))
            if not re.match(r'(https?://\S+\.\S+|repo:\S|library:\S|ticket:\S)', str(row.get('source'))):
                self.bad('claim', f'{row.get("id")} needs a source: https://, repo:, library: or ticket:')
            if not when or when > self.today:
                self.bad('claim', f'{row.get("id")} needs the date it was checked')
        for row in self.brief['research']:
            ident, result = row.get('id'), row.get('result')
            self.refs(ident, row.get('claims'), 'C')
            if not filled(row.get('question')) or result not in ('answered', 'not_found', 'skipped'):
                self.bad('research', f'{ident} needs a question and result answered, not_found or skipped')
            if result == 'answered' and not row.get('claims'):
                self.bad('research', f'{ident} is "answered" without a claim')
            if result != 'answered' and not filled(row.get('note')):
                self.bad('research', f'{ident} is {result}: say what was searched, or why not')
            if row.get('topic') == 'internal' and result != 'skipped' and not isinstance(row.get('not_searched'), list):
                self.bad('research', f'{ident} needs "not_searched": the places nobody could look in, or an empty list')
            for gap in row.get('not_searched') or []:
                self.need('research', f'{ident} not_searched', gap, 'place', 'why')
        for row in self.brief['options']:
            ident = row.get('id')
            self.refs(ident, row.get('cut_by'), 'R')
            self.refs(ident, row.get('claims'), 'C')
            if row.get('kind') not in KINDS or not isinstance(row.get('passes'), bool):
                self.bad('option', f'{ident} needs kind ({", ".join(KINDS)}) and passes true/false')
            if row.get('passes') is False and not row.get('cut_by'):
                self.bad('option', f'{ident} fails but names no requirement that rules it out')
            if row.get('passes') is True and row.get('cut_by'):
                self.bad('option', f'{ident} passes, yet "cut_by" names a requirement that rules it out')

    def readiness(self):
        state = self.brief.get('readiness')
        if state not in READINESS:
            self.bad('readiness', f'unknown readiness {state!r}')
        for key in ('title', 'summary'):
            if not filled(self.brief.get(key)):
                self.bad('empty', f'{key} is empty')
        if len(str(self.brief.get('summary'))) > SUMMARY_LIMIT:
            self.bad('summary', f'{len(self.brief["summary"])} characters; the limit is {SUMMARY_LIMIT}')
        if state in FINISHED and pick_missing(self.brief):
            self.bad('recommendation', 'technology needs at least one {for, pick, why}')
        pick, passing = self.brief.get('recommendation'), {o.get('id') for o in self.brief['options'] if o.get('passes')}
        if pick:
            if pick.get('option') not in passing:
                self.bad('recommendation', f'{pick.get("option")} is not an option that passes')
            else:
                if not self.ids[pick['option']].get('claims'):
                    self.bad('recommendation', f'{pick["option"]} rests on no claim')
                self.need('recommendation', pick['option'], self.ids[pick['option']], 'tradeoffs')
            for key in ('why', 'change_mind', 'risk_first'):
                if not filled(pick.get(key)):
                    self.bad('recommendation', f'{key} is empty')
            for row in pick.get('technology') or []:
                self.refs('technology', row.get('claims'), 'C')
                self.refs('technology', row.get('serves'), 'R')
                self.need('recommendation', 'technology', row, 'for', 'pick', 'why')
                if not row.get('serves'):
                    self.bad('recommendation', f'technology "{row.get("for")}": "serves" names the requirements it is for')
            used = [c for row in (self.ids.get(pick.get('option')) or {}, *(pick.get('technology') or [])) for c in row.get('claims') or []]
            counted = sorted({c for c in used if re.search(r'\d+ (?:จาก|of|out of) \d|ร้อยละ|percent|\d ?%', str((self.ids.get(c) or {}).get('text')))},
                             key=lambda c: int(c[1:]))
            if counted:  # what a number counted gets lost on its way through a ticket, an agent and a claim
                self.notes.append(f'the recommendation rests on the numbers in {", ".join(counted)}: open each source and check '
                                  f'what was counted, out of how many, and on what data')
            served = {r for row in pick.get('technology') or [] for r in row.get('serves') or []}
            for part in (self.brief.get('explain') or {}).get('parts') or []:
                if part.get('difficulty') == 'hard' and not served & set(part.get('requirements') or []):
                    self.notes.append(f'no technology is recommended for the hard part "{part.get("name")}"')
        if state not in FINISHED + ('interpreted',):
            return
        if not self.brief['requirements']:
            self.bad('readiness', 'there are no requirements')
        review = self.brief.get('review') or {}
        if review.get('kind') not in ('independent', 'self'):
            self.bad('review', 'say whether the review was independent or self')
        for finding in review.get('findings') or []:
            if finding.get('severity') not in ('major', 'minor') or not filled(finding.get('text')):
                self.bad('review', f'a finding needs text and severity major or minor: {finding.get("text")}')
            if finding.get('severity') == 'major' and not filled(finding.get('resolution')):
                self.bad('review', f'unresolved: {finding.get("text")}')
        if state == 'interpreted':
            return
        for topic in TOPICS:
            results = {r.get('result') for r in self.brief['research'] if r.get('topic') == topic}
            if not results - {'skipped'}:
                self.bad('readiness', f'nothing was searched for "{topic}"')
        if state == 'ready' and not pick:
            self.bad('readiness', 'ready without a recommendation')
        if state == 'no_viable_option' and (pick or passing or not self.brief['options']):
            self.bad('readiness', 'no_viable_option needs options that all fail, and no recommendation')

    def need(self, rule, owner, row, *keys):
        for key in keys:
            if not filled(row.get(key)):
                self.bad(rule, f'{owner}: "{key}" is empty')

    def explain(self):
        """The part the owner reads. A draft may do without it until the reading is finished."""
        e = self.brief.get('explain')
        if not e:
            if self.brief.get('readiness') != 'draft':
                self.bad('explain', 'there is no explanation, and that is what the owner reads first')
            return
        self.need('explain', 'explain', e, 'what', 'example', 'problem', 'goal', 'difficulty')
        size = sum(len(str(e.get(k) or '')) for k in ('what', 'example', 'problem', 'goal'))
        if size > QUICK:
            self.bad('explain', f'what, example, problem and goal have {size} characters together; the limit is {QUICK}')
        for key, *keys in (('people', 'who', 'does'), ('facts', 'label', 'value'), ('milestones', 'when', 'what'),
                           ('terms', 'term', 'means'), ('hidden', 'text', 'why', 'do'), ('examples', 'name', 'did', 'lesson'),
                           ('ours', 'name', 'did', 'lesson'),
                           ('parts', 'name', 'does', 'how', 'difficulty_why')):
            for number, row in enumerate(e.get(key) or [], 1):
                self.need('explain', f'{key} {number}', row, *keys)

        for key, *keys in (('facts', 'value'), ('milestones', 'when', 'what', 'note')):
            for number, row in enumerate(e.get(key) or [], 1):
                self.backed(f'{key} {number}', row, ' '.join(str(row.get(k) or '') for k in keys))

        placed = set()
        for part in e.get('parts') or []:
            self.refs(f'part "{part.get("name")}"', part.get('requirements'), 'R')
            placed |= set(part.get('requirements') or [])
            if part.get('difficulty') not in overview.LEVELS or not part.get('requirements'):
                self.bad('explain', f'part "{part.get("name")}" needs requirements and difficulty easy, medium or hard')
        homeless = [r.get('id') for r in self.brief['requirements'] if r.get('scope') != 'out' and r.get('id') not in placed]
        if homeless:
            self.bad('explain', f'no part covers {", ".join(map(str, homeless))}')

        flows = e.get('flows') or []
        if not any(f.get('kind') == 'new' for f in flows):
            self.bad('explain', 'draw at least one flow of kind "new": how the work goes once the system exists')
        for flow in flows:
            name, steps = f'flow "{flow.get("title")}"', flow.get('steps') or []
            self.need('explain', name, flow, 'title')
            if flow.get('kind') not in ('today', 'new') or len(steps) < 2:
                self.bad('explain', f'{name} needs kind today or new, and at least two steps')
            for number, step in enumerate(steps, 1):
                self.need('explain', f'{name} step {number}', step, 'who', 'does')
                turn = step.get('else')
                if turn and (not filled(turn.get('when')) or turn.get('to') not in range(1, len(steps) + 1)
                             or turn['to'] == number):
                    self.bad('explain', f'{name} step {number}: "else" needs when, and the number of another step in "to"')
        if e.get('map'):
            nodes = [n for z in e['map']['zones'] for n in z['nodes']]
            for row in [*e['map']['zones'], *nodes]:
                self.need('explain', 'map', row, 'name')
            known = [n['id'] for n in nodes]
            if len(set(known)) < len(known):
                self.bad('explain', 'map: two nodes have the same id')
            for link in e['map']['links']:
                self.need('explain', 'map link', link, 'label')
                if link['from'] not in known or link['to'] not in known or link['from'] == link['to']:
                    self.bad('explain', f'map: the link {link["from"]} to {link["to"]} needs two nodes that exist')

        for row in e.get('hidden') or []:
            for ref in row.get('refs') or ['nothing']:
                self.refs(f'hidden "{row.get("text")}"', [ref], str(ref)[:1])
        if not e.get('hidden') and (self.brief['gaps'] or any(r.get('origin') == 'inferred' for r in self.brief['requirements'])):
            self.bad('explain', 'there are gaps or inferred requirements, but "hidden" is empty')
        for key, topic in (('examples', 'prior_art'), ('ours', 'internal')):
            for row in e.get(key) or []:
                self.refs(f'{key} "{row.get("name")}"', row.get('claims') or ['nothing'], 'C')
            if not e.get(key) and any(k.get('topic') == topic and k.get('result') == 'answered' for k in self.brief['research']):
                self.bad('explain', f'the research on "{topic}" found something, but "{key}" is empty')
        for row in self.brief['questions']:
            listen = row.get('listen_for') or []
            if row.get('status') != 'answered' and (len(listen) < 2 or not all(
                    filled(x.get('answer')) and filled(x.get('means')) for x in listen)):
                self.bad('explain', f'{row.get("id")} needs "listen_for": two or more answers and what each one means')
            for key in ('answer', 'means'):
                if len({norm(x.get(key)) for x in listen}) < len(listen):
                    self.bad('explain', f'{row.get("id")}: two entries of "listen_for" have the same "{key}"')

    def backed(self, owner, row, text):
        """A number the owner will repeat to the client has to be in an entry that the page can point at."""
        names = row.get('refs') or ['nothing']
        for name in names:
            self.refs(owner, [name], name[:1] if name[:1] in ('R', 'A', 'S', 'C') else 'R')
        there = set()
        for entry in filter(None, map(self.ids.get, names)):
            said = [entry.get('text'), entry.get('acceptance')]
            said += [e.get(k) for e in entry.get('evidence') or [] for k in ('quote', 'reads')]
            there |= set(numbers(' '.join(str(x) for x in said if x)))
        missing = [n for n in numbers(text) if n not in there]
        if missing or not row.get('refs'):
            self.bad('explain', f'{owner}: {", ".join(missing) or "it"} has no source; "refs" names the entries that say it')

    def jargon(self, page):
        """The page must explain every abbreviation it uses."""
        words = overview.visible(page.split('<section id="source">')[0])
        known = ' '.join(str(t.get('term')) for t in self.brief['explain'].get('terms') or [])
        found = {re.sub(r'(?<=[A-Z]{2})\d+$', '', w) for w in SHORT.findall(words)} - KNOWN
        missing = sorted(w for w in found if not re.search(rf'(?<![A-Za-zก-ฮ.]){re.escape(w)}(?![A-Za-z])', known))
        if missing:
            self.bad('jargon', f'the owner may not know {", ".join(missing)}: explain them in "terms" or use other words')

    def leaks(self, name, text):
        """The two results may be shared, so they repeat neither the documents nor a reading of their pictures."""
        body = norm(text)
        for name_of_file in (norm(s['name']) for s in self.inventory):  # a file may have the name of its own first line
            body = body.replace(name_of_file, '\n') if len(name_of_file) >= LONG_NAME else body
        there = {body[i:i + LEAK] for i in range(len(body) - LEAK + 1)}
        names = sorted({norm(n) for s in self.brief['sources'] for n in (s.get('issuer'), self.brief['title'])
                        if len(norm(n or '')) >= LONG_NAME}, key=len, reverse=True)
        texts = [(f'{sid} {place}', u['text']) for sid, units in self.units.items() for place, u in units.items()]
        texts += [(row.get('id'), item.get(part)) for key in ('requirements', 'questions') for row in self.brief[key]
                  for item in row.get('evidence') or [] for part in ('quote', 'reads')]  # a quote can span short lines
        texts += [(sid, ' '.join(u['text'] for u in units.values())) for sid, units in self.units.items()]  # over short lines
        found = []
        for place, words in texts:
            words = norm(words or '')
            for official in names:
                words = words.replace(official, '\n')  # a long official name is not a copied sentence
            for part in words.split('\n'):
                at = next((i for i in range(len(part) - LEAK + 1) if part[i:i + LEAK] in there), None)
                if at is not None and not any(p.startswith(f'{place} ') for p in found):
                    found.append(place)
                    self.bad('quote-leak', f'{name} repeats {place} word for word: "{part[at:at + LEAK]}"')
                if at is not None:
                    break

    def all(self):
        if not self.load():
            return
        try:
            self.documents()
            self.index()
            self.answers()
            for step in (self.requirements, self.questions, self.coverage, self.research, self.readiness,
                         self.explain):
                step()
            if not self.problems:
                self.files = {'BRIEF.md': render(self.brief, self.inventory)}
                self.leaks('BRIEF.md', self.files['BRIEF.md'])
                if self.brief.get('explain'):
                    self.files['OVERVIEW.html'] = page = overview.render(self.brief, self.inventory)
                    self.leaks('OVERVIEW.html', overview.visible(page))
                    self.jargon(page)
            if not self.problems:
                (self.private / 'blocking.json').write_text(json.dumps(self.blocked_once), encoding='utf-8')
        except (AttributeError, KeyError, TypeError, ValueError) as exc:
            self.bad('shape', f'a field has the wrong type: {type(exc).__name__} {exc}')


def pick_missing(brief):
    return bool(brief.get('recommendation')) and not brief['recommendation'].get('technology')


def one_line(text):
    return ' '.join(str(text).split())


def places(row):
    shown = []
    for item in row.get('evidence') or []:
        name = item['source'] if str(item['source']).startswith('A') else f'{item["source"]} {item.get("locator")}'
        if name not in shown:
            shown.append(name)
    return ', '.join(shown)


def render(brief, inventory):
    out = [f'# {one_line(brief["title"])}', '',
           '<!-- สร้างจาก private/brief.json ด้วย check-brief.py ห้ามแก้ไฟล์นี้ด้วยมือ -->', '',
           f'**สถานะ:** {READINESS[brief["readiness"]]}  ', f'**ขั้นต่อไป:** {NEXT[brief["readiness"]]}', '',
           '## สรุป', '', brief['summary'].strip(), '']

    def section(title, rows):
        if rows:
            out.extend([f'## {title}', '', *rows, ''])

    rows = []
    for q in sorted(brief['questions'], key=lambda q: (q['status'] != 'open', not q['blocking'])):
        if q['status'] == 'open':
            label = 'ต้องตอบก่อน' if q['blocking'] else 'ไม่ต้องรอ'
        else:
            label = 'ตอบแล้ว' if q['status'] == 'answered' else f'ใช้สมมติฐาน {q["assumption"]}'
        rows.append(f'- **{q["id"]} ({label})** {one_line(q["text"])}')
        rows.append(f'  - ผลของคำตอบ: {one_line(q["changes"])} ผู้ตอบ: {one_line(q["decider"])}'
                    + (f' ต้องได้คำตอบ: {one_line(q["by"])}' if filled(q.get('by')) else ''))
        rows += [f'  - ถ้าตอบว่า {one_line(x["answer"])}: {one_line(x["means"])}' for x in q.get('listen_for') or []
                 if q['status'] != 'answered']
        rows += [f'  - คำตอบ {a["id"]}: {one_line(a["text"])}' for a in brief['answers'] if a.get('question') == q['id']]
    section('คำถาม', rows)

    pick = brief.get('recommendation')
    rows = []
    if pick:
        option = next(o for o in brief['options'] if o['id'] == pick['option'])
        rows += [f'**{pick["option"]}: {one_line(option["text"])}**', '', f'- เพราะ: {one_line(pick["why"])}',
                 f'- จะเปลี่ยนใจเมื่อ: {one_line(pick["change_mind"])}', f'- ลองก่อน: {one_line(pick["risk_first"])}']
        for t in pick.get('technology') or []:
            tail = f' ({", ".join(t["claims"])})' if t.get('claims') else ' (ความเห็น ไม่ได้ค้นยืนยัน)'
            rows.append(f'- {one_line(t["for"])} ({", ".join(t["serves"])}): **{one_line(t["pick"])}** {one_line(t["why"])}{tail}')
    section('คำแนะนำ', rows)
    rows = []
    for o in brief['options']:
        verdict = 'ผ่าน' if o['passes'] else f'ไม่ผ่าน ติด {", ".join(o["cut_by"])}'
        tail = f' ({", ".join(o["claims"])})' if o.get('claims') else ''
        rows.append(f'- **{o["id"]} {KINDS[o["kind"]]} ({verdict})** {one_line(o["text"])}{tail}')
        if filled(o.get('tradeoffs')):
            rows.append(f'  - ข้อแลกเปลี่ยน: {one_line(o["tradeoffs"])}')
    section('ทางเลือก', rows)

    for scope, title in (('in', 'อยู่ในขอบเขต'), ('unclear', 'ยังไม่ชัดว่าอยู่ในขอบเขตไหม'), ('out', 'นอกขอบเขต')):
        rows = []
        for r in brief['requirements']:
            if r['scope'] != scope:
                continue
            labels = [{'inferred': 'เราตีความเอง', 'owner': 'เจ้าของบอก'}.get(r['origin']),
                      {'open': 'ยังไม่ยืนยัน', 'conflicting': 'เอกสารขัดกัน'}.get(r['status'])]
            note = ''.join(f' [{x}]' for x in labels if x)
            where = f' ({places(r)})' if places(r) else ''
            rows.append(f'- **{r["id"]}** {one_line(r["text"])}{where}{note}')
            if r['origin'] == 'inferred':
                rows.append(f'  - เหตุผล: {one_line(r["reason"])}')
            if filled(r.get('acceptance')):
                rows.append(f'  - ตรวจรับ: {one_line(r["acceptance"])}')
            elif filled(r.get('acceptance_missing')):
                rows.append(f'  - ยังเขียนเกณฑ์ตรวจรับไม่ได้ ขาด: {one_line(r["acceptance_missing"])}')
        section(title, rows)

    section('เอกสารไม่ได้พูดถึง', [f'- **{g["id"]}** {one_line(g["text"])} (ดู {g["handling"]})' for g in brief['gaps']])
    section('สมมติฐาน', [f'- **{s["id"]}**{" (ขอให้ลูกค้ายืนยัน)" if s.get("confirm") else ""} {one_line(s["text"])} ถ้าผิด: {one_line(s["if_wrong"])}'
                         for s in brief['assumptions']])
    label = {'answered': 'ได้คำตอบ', 'not_found': 'หาไม่เจอ', 'skipped': 'ไม่ได้ค้น'}
    rows = []
    for k in brief['research']:
        note = f' {one_line(k["note"])}' if filled(k.get('note')) else ''
        refs = f' ({", ".join(k["claims"])})' if k.get('claims') else ''
        rows.append(f'- **{k["id"]} ({label[k["result"]]})** {one_line(k["question"])}{note}{refs}')
        rows += [f'  - ยังไม่ได้ค้น {one_line(g["place"])}: {one_line(g["why"])}' for g in k.get('not_searched') or []]
    section('สิ่งที่ค้น', rows)
    section('หลักฐาน', [f'- **{c["id"]}** {one_line(c["text"])} ที่มา: {one_line(c["source"])} (ตรวจ {c["checked"]})'
                        for c in brief['claims']])
    section('อ่านไม่ได้', [f'- {u["source"]} {u["locator"]}: {one_line(u["note"])}' for u in brief['unread']])

    review = brief.get('review') or {}
    rows = []
    if review.get('kind'):
        rows.append('ตรวจโดย agent อิสระ' if review['kind'] == 'independent' else 'ทบทวนเองใน session หลัก ไม่ได้ตรวจโดยอิสระ')
        rows += [''] if review.get('findings') else []
        rows += [f'- {one_line(f["text"])} แก้โดย: {one_line(f.get("resolution") or "ยังไม่ได้แก้")}'
                 for f in review.get('findings') or []]
    section('การตรวจทาน', rows)

    names = {s['id']: s for s in inventory}
    section('เอกสาร', [f'- **{s["id"]}** {names[s["id"]]["name"]} ฉบับ: {one_line(s["revision"])} วันที่: '
                       f'{one_line(s["date"])} ผู้ออก: {one_line(s["issuer"])}' for s in brief['sources']])
    return '\n'.join(out).rstrip() + '\n'


def init(run):
    target = run / 'private' / 'brief.json'
    if target.exists():
        print(f'{target} already exists')
        return 1
    inventory = json.loads((run / 'private' / 'sources.json').read_text(encoding='utf-8'))
    brief = {'title': '', 'readiness': 'draft', 'summary': '', **{key: [] for key in LISTS},
             'recommendation': None, 'review': {'kind': '', 'findings': []}, 'explain': None}
    brief['sources'] = [{'id': s['id'], 'revision': '', 'date': '', 'issuer': ''} for s in inventory]
    target.write_text(json.dumps(brief, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'wrote {target}')
    return 0


def check(run, only=False):
    result = Check(run)
    result.all()
    for name, text in result.files.items() if not result.problems else ():
        target = run / name
        if not only:
            target.write_text(text, encoding='utf-8')
        elif not target.exists() or target.read_text(encoding='utf-8') != text:
            result.bad('stale', f'{name} is not what brief.json renders to; run without --check-only')
    for problem in result.problems:
        print(f'PROBLEM {problem}')
    if result.problems:
        print(f'brief FAILED: {len(result.problems)} problems')
        return 1
    for note in result.notes:
        print(f'NOTE {note}')
    b = result.brief
    print(f'brief ok: {b["readiness"]}, {len(b["requirements"])} requirements, {len(b["claims"])} claims, '
          f'{len(result.blocking)} blocking questions; {" and ".join(result.files)} {"match" if only else "written"}')
    if len(result.files) == 1:
        print('NOTE no OVERVIEW.html yet: fill in "explain" so that the owner can read what the project is')
    return 0


HEADING = 'แผนงานโครงการระบบจองห้องประชุมสำนักงานใหญ่ประจำปีงบประมาณ'
SHORT_LINES = ('ส่งรายงานทุกเดือนพร้อม', 'ไฟล์ต้นฉบับทั้งหมดให้แก่', 'สำนักงานตามที่ตกลงกัน', 'ไว้ในสัญญาฉบับล่าสุด')


def fixture(run):
    """A small brief that uses every kind of entry and passes."""
    private = run / 'private'
    for name in ('originals', 'text', 'images'):
        (private / name).mkdir(parents=True)
    (private / 'images/D1-p3.png').write_bytes(b'png')
    long_quote = 'ผู้รับจ้างต้องจัดทำระบบจองห้องประชุมให้รองรับผู้ใช้งานพร้อมกันไม่น้อยกว่า ๕๐๐ คน'
    documents = {
        'D1': [{'locator': 'p1', 'text': 'ผู้รับจ้างต้องจัดทําระบบจองห้องประชุมให้รอง\r\nรับผู้ใช้งานพร้อมกันไม่น้อยกว่า 500 คน',
                'status': 'text'},
               {'locator': 'p2', 'text': 'ส่งมอบภายใน 90 วัน นับถัดจากวันลงนาม', 'status': 'text'},
               {'locator': 'p3', 'text': '', 'status': 'look', 'reason': 'scan', 'image': 'images/D1-p3.png'},
               {'locator': 'p4', 'text': '', 'status': 'failed', 'reason': 'broken'}],
        'D2': [{'locator': 'แผน!B2', 'text': 'ส่งมอบ', 'status': 'text'},
               {'locator': 'แผน!C2', 'text': '120 วัน', 'status': 'text'},
               {'locator': 'แผน!B3', 'text': '~~ต้องมีแอปมือถือ~~ ใช้เว็บก็พอ', 'status': 'text'},
               {'locator': 'L1', 'text': HEADING, 'status': 'text'},  # the file has the name of its own first line
               *({'locator': f'L{n}', 'text': line, 'status': 'text'} for n, line in enumerate(SHORT_LINES, 2))],
    }
    inventory = []
    for sid, units in documents.items():
        body = json.dumps(units, ensure_ascii=False)
        (private / f'originals/{sid}').write_text(sid, encoding='utf-8')
        (private / f'text/{sid}.json').write_text(body, encoding='utf-8')
        inventory.append({'id': sid, 'name': f'{HEADING}.pdf' if sid == 'D2' else f'{sid}.pdf', 'status': 'read', 'original': f'originals/{sid}',
                          'sha256': hashlib.sha256(sid.encode()).hexdigest(), 'text': f'text/{sid}.json',
                          'text_sha256': hashlib.sha256(body.encode('utf-8')).hexdigest(), 'notes': []})
    (private / 'sources.json').write_text(json.dumps(inventory, ensure_ascii=False), encoding='utf-8')
    return {
        'title': 'ระบบจองห้องประชุม', 'readiness': 'ready', 'summary': 'ทำระบบจองห้องสำหรับ 500 คน',
        'sources': [{'id': 'D1', 'revision': '1', 'date': '2026-01-05', 'issuer': 'ลูกค้า'},
                    {'id': 'D2', 'revision': 'unknown', 'date': 'unknown', 'issuer': 'ลูกค้า'}],
        'answers': [{'id': 'A1', 'date': '2026-01-10', 'who': 'เจ้าของ', 'question': 'Q1', 'text': 'ใช้ 90 วัน'}],
        'requirements': [
            {'id': 'R1', 'text': 'ใช้พร้อมกันได้ 500 คน', 'scope': 'in', 'origin': 'stated', 'status': 'confirmed',
             'evidence': [{'source': 'D1', 'locator': 'p1', 'type': 'text', 'quote': long_quote}],
             'acceptance': 'ทดสอบโหลด 500 คนพร้อมกัน จองสำเร็จทุกคน'},
            {'id': 'R2', 'text': 'ส่งมอบใน 90 วัน', 'scope': 'in', 'origin': 'stated', 'status': 'confirmed',
             'evidence': [{'source': 'D1', 'locator': 'p1-p2', 'type': 'text', 'quote': 'ส่งมอบภายใน 90 วัน'},
                          {'source': 'D2', 'locator': 'แผน!B2:C2', 'type': 'text', 'quote': 'ส่งมอบ 120 วัน'},
                          {'source': 'A1'}],
             'acceptance': 'ส่งมอบก่อนวันที่ 90'},
            {'id': 'R3', 'text': 'ใช้บนมือถือได้', 'scope': 'unclear', 'origin': 'inferred', 'status': 'open',
             'reason': 'ผู้ใช้จองระหว่างเดินทาง', 'evidence': [], 'acceptance_missing': 'รุ่นมือถือที่ต้องรองรับ'},
            {'id': 'R4', 'text': 'มีผังห้อง 3 ชั้น', 'scope': 'in', 'origin': 'stated', 'status': 'confirmed',
             'evidence': [{'source': 'D1', 'locator': 'p3', 'type': 'visual', 'reads': 'ผังห้องประชุม 3 ชั้น',
                           'reread': 'ผังห้องประชุม ๓ ชั้น'}], 'acceptance': 'เลือกห้องได้ครบ 3 ชั้น'}],
        'gaps': [{'id': 'G1', 'text': 'ไม่บอกว่าใครอนุมัติ', 'handling': 'Q2'},
                 {'id': 'G2', 'text': 'ไม่บอกว่าต้องมีภาษาอังกฤษไหม', 'handling': 'S2'}],
        'assumptions': [{'id': 'S1', 'text': 'ใช้ผ่านเว็บบนมือถือ', 'affects': ['R3'], 'if_wrong': 'ต้องทำแอป'},
                        {'id': 'S2', 'text': 'หน้าจอเป็นภาษาไทย', 'affects': ['R1'], 'if_wrong': 'ต้องแปลทั้งระบบ', 'confirm': True},
                        {'id': 'S3', 'text': 'เก็บประวัติการจองหนึ่งปี', 'affects': ['R1'], 'if_wrong': 'ต้องเพิ่มที่เก็บ'}],
        'questions': [
            {'id': 'Q1', 'text': 'ส่งมอบ 90 หรือ 120 วัน', 'blocking': True, 'status': 'answered', 'affects': ['R2'],
             'changes': 'จำนวนคน', 'decider': 'ลูกค้า',
             'listen_for': [{'answer': '90', 'means': 'ใช้คนเพิ่ม'}, {'answer': '120', 'means': 'ทีมเดิมพอ'}]},
            {'id': 'Q2', 'text': 'ใครอนุมัติการจอง', 'blocking': False, 'status': 'open', 'affects': ['R1'],
             'changes': 'ขั้นตอนอนุมัติ', 'decider': 'ลูกค้า',
             'by': 'ก่อนเสนอราคา',
             'listen_for': [{'answer': 'หัวหน้าทุกครั้ง', 'means': 'เพิ่มหน้าอนุมัติ'}, {'answer': 'ไม่มีใคร', 'means': 'งานเท่าเดิม'}]},
            {'id': 'Q3', 'text': 'ต้องมีแอปไหม', 'blocking': False, 'status': 'assumed', 'assumption': 'S1',
             'affects': ['R3'], 'changes': 'ค่าทำแอป', 'decider': 'ลูกค้า',
             'listen_for': [{'answer': 'ใช่', 'means': 'งานเพิ่ม'}, {'answer': 'ไม่', 'means': 'งานเท่าเดิม'}]}],
        'research': [
            {'id': 'K1', 'topic': 'internal', 'question': 'ทีมเคยทำไหม', 'result': 'not_found', 'note': 'ค้นคำว่า จองห้อง',
             'not_searched': [{'place': 'vps-b', 'why': 'ต่อไม่ติด'}]},
            {'id': 'K2', 'topic': 'prior_art', 'question': 'มีของใช้ได้ไหม', 'result': 'answered', 'claims': ['C1']},
            {'id': 'K3', 'topic': 'tech', 'question': 'ใช้อะไรทำ', 'result': 'answered', 'claims': ['C1']}],
        'claims': [{'id': 'C1', 'text': 'มีระบบเปิดให้ใช้ฟรี', 'source': 'https://example.com/a', 'checked': '2026-01-10'}],
        'options': [
            {'id': 'O1', 'text': 'ปรับระบบเปิด', 'kind': 'reuse', 'passes': True, 'claims': ['C1'], 'tradeoffs': 'ปรับยาก'},
            {'id': 'O2', 'text': 'เช่าใช้', 'kind': 'buy', 'passes': False, 'cut_by': ['R1']}],
        'recommendation': {'option': 'O1', 'why': 'เร็วสุด', 'change_mind': 'ถ้าต่อระบบล็อกอินไม่ได้', 'risk_first': 'ต่อล็อกอิน',
                           'technology': [{'for': 'เก็บข้อมูล', 'pick': 'PostgreSQL', 'why': 'ทีมใช้อยู่', 'serves': ['R1'], 'claims': ['C1']}]},
        'review': {'kind': 'independent', 'findings': [{'severity': 'major', 'text': 'ตกเรื่องผังห้อง', 'resolution': 'เพิ่ม R4'}]},
        'viewed': [], 'unread': [{'source': 'D1', 'locator': 'p4', 'note': 'ไฟล์เสีย ขอหน้าใหม่'}],
        'explain': {
            'what': 'เว็บให้พนักงานจองห้องประชุมเอง', 'example': 'สมชายเปิดมือถือ เลือกห้อง แล้วกดจอง',
            'problem': 'วันนี้จองผ่านโทรศัพท์และชนกันบ่อย', 'goal': 'จองได้เองโดยไม่ชนกัน', 'difficulty': 'ปานกลาง',
            'facts': [{'label': 'เวลา', 'value': '90 วัน', 'refs': ['R2']}], 'people': [{'who': 'พนักงาน', 'does': 'จองห้อง'}],
            'parts': [{'name': 'จองห้อง', 'does': 'เลือกห้องและเวลา', 'how': 'เว็บที่เรียก API', 'difficulty': 'medium',
                       'difficulty_why': 'ต้องกันจองชน', 'requirements': ['R1', 'R2', 'R3', 'R4']}],
            'flows': [{'title': 'การจอง', 'kind': 'new', 'steps': [
                {'who': 'พนักงาน', 'does': 'เลือกห้อง'},
                {'who': 'ระบบ', 'does': 'ตรวจว่าว่าง', 'else': {'when': 'ห้องไม่ว่าง', 'to': 1}},
                {'who': 'พนักงาน', 'does': 'ได้รับยืนยัน', 'note': 'ทางอีเมล'}]}],
            'map': {'zones': [{'name': 'ผู้ใช้', 'nodes': [{'id': 'web', 'name': 'หน้าเว็บ', 'does': 'จองห้อง'}]},
                              {'name': 'ระบบ', 'nodes': [{'id': 'db', 'name': 'ฐานข้อมูล'}]}],
                    'links': [{'from': 'web', 'to': 'db', 'label': 'บันทึกการจอง'}]},
            'milestones': [{'when': 'วันที่ 90', 'what': 'ส่งมอบ', 'note': 'จ่ายทั้งหมด', 'refs': ['R2']}],
            'hidden': [{'text': 'ไม่มีคนอนุมัติ', 'why': 'อาจต้องเพิ่มขั้นตอน', 'do': 'ถามในที่ประชุม', 'refs': ['G1', 'Q2']}],
            'examples': [{'name': 'ระบบเปิด', 'did': 'ให้ใช้ฟรี', 'lesson': 'เริ่มจากของเดิมได้', 'claims': ['C1']}],
            'terms': [{'term': 'API', 'means': 'ช่องทางที่โปรแกรมคุยกัน', 'here': 'หน้าเว็บใช้คุยกับฐานข้อมูล'}]},
    }


def self_test():
    """Each case breaks one thing and names the rule that must catch it."""
    def put(path, value):
        def change(brief):
            *steps, last = path
            node = brief
            for step in steps:
                node = node[step]
            if value is DROP:
                del node[last]
            else:
                node[last] = value
        return change

    DROP = object()
    R, Q, X, ev = 'requirements', 'questions', 'explain', 'evidence'
    good_quote = 'ผู้รับจ้างต้องจัดทำระบบจองห้องประชุมให้รองรับผู้ใช้งานพร้อมกันไม่น้อยกว่า 500 คน'
    cases = [
        ('duplicate id', 'id', put([R, 1, 'id'], 'R1')),
        ('unknown question', 'reference', put(['gaps', 0, 'handling'], 'Q9')),
        ('swapped page', 'quote', put([R, 0, ev, 0, 'locator'], 'p2')),
        ('page that does not exist', 'locator', put([R, 0, ev, 0, 'locator'], 'p40')),
        ('invented quote', 'quote', put([R, 0, ev, 0, 'quote'], 'ผู้รับจ้างต้องทำแอปมือถือด้วย')),
        ('changed number', 'quote', put([R, 0, ev, 0, 'quote'], 'พร้อมกันไม่น้อยกว่า 5000 คน')),
        ('quote too short', 'quote', put([R, 0, ev, 0, 'quote'], 'คน')),
        ('evidence removed', 'unsupported', put([R, 0, ev], [])),
        ('inferred without reason', 'unsupported', put([R, 2, 'reason'], '')),
        ('no acceptance', 'acceptance', put([R, 0, 'acceptance'], '')),
        ('one-sided conflict', 'conflict', lambda b: b[R][0].update(status='conflicting', decider='ลูกค้า')),
        ('conflict left in a ready brief', 'readiness', lambda b: b[R][1].update(status='conflicting', decider='ลูกค้า')),
        ('open requirement nobody asks about', 'loose-end', lambda b: (b[Q][2].update(affects=[]),
                                                                       b['assumptions'][0].update(affects=[]))),
        ('blocker reopened but ready', 'readiness', put([Q, 0, 'status'], 'open')),
        ('answer deleted', 'question-closed', put(['answers', 0, 'question'], None)),
        ('blocker downgraded', 'question-closed', lambda b: (b[Q][0].update(blocking=False, status='open'),
                                                             b['answers'][0].update(question=None))),
        ('blocker dropped', 'question-closed', lambda b: (b[Q].pop(0), b['answers'][0].update(question=None))),
        ('blocker assumed away', 'question-closed', lambda b: b[Q][0].update(status='assumed', assumption='S1')),
        ('answer from the future', 'answer', put(['answers', 0, 'date'], '2999-01-01')),
        ('waiting with nothing to wait for', 'readiness', put(['readiness'], 'blocked')),
        ('six questions, five of them assumed', 'question', lambda b: b[Q].extend(
            {**b[Q][2], 'id': f'Q{n}'} for n in range(4, 8))),
        ('claim without source', 'claim', put(['claims', 0, 'source'], 'จำได้')),
        ('claim without date', 'claim', put(['claims', 0, 'checked'], '')),
        ('answered without claim', 'research', put(['research', 1, 'claims'], [])),
        ('topic not researched', 'readiness', lambda b: b['research'].pop(0)),
        ('recommends a failing option', 'recommendation', put(['recommendation', 'option'], 'O2')),
        ('ready without recommendation', 'readiness', put(['recommendation'], None)),
        ('no viable option, yet one passes', 'readiness', lambda b: b.update(readiness='no_viable_option', recommendation=None)),
        ('failing option without cause', 'option', put(['options', 1, 'cut_by'], [])),
        ('major finding open', 'review', put(['review', 'findings', 0, 'resolution'], '')),
        ('no review', 'review', put(['review'], {})),
        ('unreadable page hidden', 'unread', put(['unread'], [])),
        ('unreadable page called viewed', 'unread', lambda b: (b['unread'].clear(), b['viewed'].append(
            {'source': 'D1', 'locator': 'p4', 'note': 'ดูแล้ว'}))),
        ('scan never looked at', 'unread', lambda b: b[R].pop(3)),
        ('scan read once', 'visual-unconfirmed', put([R, 3, ev, 0, 'reread'], DROP)),
        ('scan readings disagree on a number', 'visual-unconfirmed', put([R, 3, ev, 0, 'reread'], 'ผังห้องประชุม 8 ชั้น')),
        ('scan readings disagree on a "not"', 'visual-unconfirmed', put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual', 'reads': 'ผู้รับจ้างต้องจัดเก็บข้อมูลลูกค้านอกประเทศไทย',
            'reread': 'ผู้รับจ้างต้องไม่จัดเก็บข้อมูลลูกค้านอกประเทศไทย'})),
        ('scan readings disagree on a limit', 'visual-unconfirmed', put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual', 'reads': 'รองรับผู้ใช้งานพร้อมกันได้ไม่น้อยกว่า 500 คน ตลอดอายุสัญญา',
            'reread': 'รองรับผู้ใช้งานพร้อมกันได้ไม่มากกว่า 500 คน ตลอดอายุสัญญา'})),
        ('a "not" that moved to the other half', 'visual-unconfirmed', put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual',
            'reads': 'ระบบต้องไม่อนุญาตให้ผู้ใช้ส่งออกข้อมูลส่วนบุคคล แต่อนุญาตให้เจ้าหน้าที่ส่งออกข้อมูลส่วนบุคคล',
            'reread': 'ระบบต้องอนุญาตให้ผู้ใช้ส่งออกข้อมูลส่วนบุคคล แต่ไม่อนุญาตให้เจ้าหน้าที่ส่งออกข้อมูลส่วนบุคคล'})),
        ('scan readings with another word', 'visual-unconfirmed', put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual',
            'reads': 'ผู้รับจ้างส่งรายงานฉบับสมบูรณ์พร้อมไฟล์ต้นฉบับทั้งหมดให้สำนักงานตามที่ตกลงกันไว้ในสัญญา',
            'reread': 'ผู้ว่าจ้างส่งรายงานฉบับสมบูรณ์พร้อมไฟล์ต้นฉบับทั้งหมดให้สำนักงานตามที่ตกลงกันไว้ในสัญญา'})),
        *((f'scan readings that differ in one sign or letter: {one} / {other}', 'visual-unconfirmed', put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual', 'reads': one, 'reread': other})) for one, other in (
                ('แม่นยำ ≥ 95 ในสิบวัน', 'แม่นยำ ≤ 95 ในสิบวัน'), ('ค่าปรับ 3% ต่อวัน', 'ค่าปรับ 3 ต่อวัน'),
                ('หักค่าจ้าง 3 งวด', 'หกค่าจ้าง 3 งวด'), ('ส่งในสิบวัน', 'ส่งในสืบวัน'), ('ราคา $ 300', 'ราคา ฿ 300'),
                ('ราคา 1,500 บาท', 'ราคา 1.500 บาท'), ('ผลต่าง -5 องศา', 'ผลต่าง 5 องศา'),
                ('ส่งที่ somchai_j@acme.co.th', 'ส่งที่ somchai-j@acme.co.th'), ('เว็บ acme-th.com', 'เว็บ acmeth.com'),
                ('เว็บ a.acme.com', 'เว็บ aacme.com'), ('ปรับ -฿500', 'ปรับ ฿500'), ('ผลต่าง -.5 องศา', 'ผลต่าง .5 องศา'),
                ('(•) เช่าใช้ ( ) ซื้อขาด', '( ) เช่าใช้ (•) ซื้อขาด'), ('จอ 55" สองเครื่อง', "จอ 55' สองเครื่อง"),
                ('ส่งที่อาคารเก้า', 'ส่งที่อาคารเก่า'), ('ทำสี่ห้อง', 'ทำสีห้อง'))),
        ('sentence over several short lines, copied and not quoted', 'quote-leak', put([R, 0, 'text'], ''.join(SHORT_LINES))),
        ('sentence over several short lines, copied', 'quote-leak', lambda b: (b[R][0][ev].append(
            {'source': 'D2', 'locator': 'L2-L5', 'type': 'text', 'quote': ''.join(SHORT_LINES)}), b[R][0].update(text=''.join(SHORT_LINES)))),
        ('unreadable page hidden behind an open question', 'unread', lambda b: (b['unread'].clear(), b[Q][1].update(
            evidence=[{'source': 'D1', 'locator': 'p4', 'type': 'visual'}]))),
        ('nothing was researched', 'readiness', lambda b: (b.update(claims=[]), b['options'][0].update(claims=[]), [
            k.update(result='skipped', claims=[], note='ไม่ได้ค้น') for k in b['research']])),
        ('recommendation without evidence', 'recommendation', put(['options', 0, 'claims'], [])),
        ('part of a quote copied into the brief', 'quote-leak', lambda b: b[R][0].update(text=b[R][0][ev][0]['quote'][:55])),
        ('summary too long', 'summary', put(['summary'], 'ก' * (SUMMARY_LIMIT + 1))),
        ('document text copied into the brief', 'quote-leak', lambda b: b[R][0].update(text=b[R][0][ev][0]['quote'])),
        ('source not listed', 'source-unlisted', lambda b: b['sources'].pop()),
        ('source facts missing', 'source-facts', put(['sources', 0, 'revision'], '')),
        ('no explanation', 'explain', put([X], None)),
        ('explanation without the problem', 'explain', put([X, 'problem'], ' ')),
        ('quick part too long', 'explain', put([X, 'what'], 'ก' * QUICK)),
        ('requirement in no part', 'explain', put([X, 'parts', 0, 'requirements'], ['R1', 'R2', 'R4'])),
        ('part with an unknown requirement', 'reference', put([X, 'parts', 0, 'requirements', 0], 'R9')),
        ('part without difficulty', 'explain', put([X, 'parts', 0, 'difficulty'], 'บ้าง')),
        ('only the old way of working', 'explain', put([X, 'flows', 0, 'kind'], 'today')),
        ('jump to a step that does not exist', 'explain', put([X, 'flows', 0, 'steps', 1, 'else', 'to'], 7)),
        ('link to nowhere', 'explain', put([X, 'map', 'links', 0, 'to'], 'mail')),
        ('hidden point without a source', 'reference', put([X, 'hidden', 0, 'refs'], [])),
        ('gaps, but nothing hidden', 'explain', put([X, 'hidden'], [])),
        ('hidden point that leaves the owner without a next step', 'explain', put([X, 'hidden', 0, 'do'], '')),
        ('TOR is an abbreviation too', 'jargon', put([X, 'what'], 'เว็บจองห้องตาม TOR')),
        ('example without a source', 'reference', put([X, 'examples', 0, 'claims'], [])),
        ('found others, shows none', 'explain', put([X, 'examples'], [])),
        ('question the owner cannot follow up', 'explain', put([Q, 1, 'listen_for'], [])),
        ('abbreviation nobody explains', 'jargon', put([X, 'what'], 'เว็บจองห้องที่ใช้ SSO')),
        ('document text copied into the explanation', 'quote-leak', put(
            [X, 'goal'], 'ระบบ API ' + good_quote[:50])),
        ('document text that no quote contains', 'quote-leak', lambda b: (b[R][0][ev][0].update(quote='ไม่น้อยกว่า 500 คน'), b[X].update(
            goal='ผู้รับจ้างต้องจัดทำระบบจองห้องประชุมให้รองรับผู้ใช้งานจำนวนมาก'))),
        ('two answers that are the same', 'explain', put([Q, 1, 'listen_for', 1], {'answer': 'หัวหน้า ทุกครั้ง', 'means': 'งานเท่าเดิม'})),
        ('two answers that lead to the same thing', 'explain', put([Q, 1, 'listen_for', 1, 'means'], 'เพิ่มหน้าอนุมัติ')),
        ('technology for nothing in the project', 'recommendation', put(['recommendation', 'technology', 0, 'serves'], [])),
        ('technology for an unknown requirement', 'reference', put(['recommendation', 'technology', 0, 'serves'], ['R9'])),
        ('recommendation without its price', 'recommendation', put(['options', 0, 'tradeoffs'], '')),
        ('nothing said about places that were not searched', 'research', put(['research', 0, 'not_searched'], DROP)),
        ('place not searched, without a reason', 'research', put(['research', 0, 'not_searched', 0, 'why'], '')),
        ('ready without technology', 'recommendation', put(['recommendation', 'technology'], [])),
        ('finding without a severity', 'review', put(['review', 'findings', 0, 'severity'], 'high')),
        ('unclear scope nobody asks about', 'loose-end', put([R, 3, 'scope'], 'unclear')),
        ('passing option that a requirement rules out', 'option', put(['options', 0, 'cut_by'], ['R1'])),
        ('recommends an option that a requirement rules out', 'recommendation', lambda b: (
            b['options'][0].update(passes=False, cut_by=['R1']))),
        ('answer to a question that is still open', 'answer', put(['answers', 0, 'question'], 'Q2')),
        ('fact without a source', 'explain', put([X, 'facts', 0, 'refs'], [])),
        ('fact with a number of its own', 'explain', put([X, 'facts', 0, 'value'], '60 วัน')),
        ('fact whose number is only in the name of its source', 'explain', put([X, 'facts', 0, 'value'], '2 ล้านบาท')),
        ('quote of a sentence that was struck out', 'struck-out', put([R, 2, ev], [
            {'source': 'D2', 'locator': 'แผน!B3', 'type': 'text', 'quote': 'ต้องมีแอปมือถือ'}])),
        ('milestone with a number of its own', 'explain', put([X, 'milestones', 0, 'note'], 'จ่าย 40%')),
        ('own work was found, but not shown', 'explain', lambda b: b['research'][0].update(result='answered', claims=['C1'])),
        ('Thai abbreviation nobody explains', 'jargon', put([X, 'what'], 'เว็บจองห้องตาม มอก. ล่าสุด')),
        ('abbreviation with small letters', 'jargon', put([X, 'what'], 'เริ่มจาก PoC ก่อน')),
        ('abbreviation with a number', 'jargon', put([X, 'what'], 'เว็บจองห้องตาม ISO27001')),
        ('abbreviation right after the number of a step', 'jargon', put([X, 'flows', 0, 'steps', 0, 'does'], 'SSO ตรวจสิทธิ์')),
        ('explanation of the wrong type', 'shape', put([X, 'parts'], ['จองห้อง'])),
        ('wrong type', 'shape', put([R], {})),
        ('wrong nested type', 'shape', put([R, 0, ev], ['D1'])),
    ]
    unfinished = {'readiness': 'draft', 'research': [], 'claims': [], 'options': [], 'recommendation': None, 'review': {}}
    passing = {
        'a draft without an explanation': lambda b: b.update(unfinished, explain=None),
        'the first explanation, before research': lambda b: (b.update(unfinished), b[X].pop('examples')),
        'blocked while a blocker is open': lambda b: (b.update(readiness='blocked', recommendation=None),
                                                      b[Q][0].update(status='open'), b['answers'][0].update(question=None)),
        'interpreted only': lambda b: (b.update(readiness='interpreted', research=[], claims=[], options=[],
                                                recommendation=None), b[X].pop('examples')),
        'no viable option': lambda b: (b.update(readiness='no_viable_option', recommendation=None),
                                       b['options'][0].update(passes=False, cut_by=['R2'])),
        'conflict with a written assumption': lambda b: (b[R][1].update(status='conflicting', decider='ลูกค้า'),
                                                         b['assumptions'][0]['affects'].append('R2')),
        'six blocking questions': lambda b: (b.update(readiness='blocked', recommendation=None), b[Q].clear(), b[Q].extend(
            {'id': f'Q{n}', 'text': 'เลือกทางไหน', 'blocking': True, 'status': 'open', 'affects': ['R3'], 'changes': 'ทิศทาง',
             'decider': 'ลูกค้า', 'listen_for': good['questions'][1]['listen_for']} for n in range(1, 7)), b['answers'][0].update(question=None), b['gaps'][0].update(handling='S1'),
            b[X]['hidden'][0].update(refs=['G1'])),
        'a quote that contains the name of the issuer': lambda b: (
            b['sources'][0].update(issuer='ห้องประชุมให้รองรับผู้ใช้งานพร้อมกันไม่น้อยกว่า 500 คน'),),
        'own work that was found and shown': lambda b: (b['research'][0].update(result='answered', claims=['C1']), b[X].update(
            ours=[{'name': 'ระบบจองรถ', 'did': 'ใช้จองรถอยู่แล้ว', 'lesson': 'ใช้หน้าปฏิทินต่อได้', 'claims': ['C1']}])),
        'a struck-out sentence that is quoted as one': put([R, 2, ev], [
            {'source': 'D2', 'locator': 'แผน!B3', 'type': 'text', 'quote': '~~ต้องมีแอปมือถือ~~'}]),
        'words everybody knows, and an explained one with a number': lambda b: b[X].update(
            what='ใช้ในปี พ.ศ. 2570 ผ่าน WiFi ตาม ISO27001', terms=b[X]['terms'] + [{'term': 'ISO', 'means': 'มาตรฐานสากล'}]),
        'scan readings that differ in a tone mark': put([R, 3, ev, 0, 'reread'], 'ผั่งห้องประชุม 3 ชั้น.'),
        'scan readings that differ in quotes, brackets and a comma': put([R, 3, ev, 0], {
            'source': 'D1', 'locator': 'p3', 'type': 'visual', 'reads': 'ผัง “ห้องประชุม” 3 ชั้น (API), ชั้นละห้อง',
            'reread': 'ผัง "ห้องประชุม" 3 ชั้น API ชั้นละห้อง'}),
        'scan confirmed by the owner': lambda b: (b[R][3][ev][0].pop('reread'), b[R][3][ev][0].update(confirmed_by='A1')),
        'blocker settled by a document': lambda b: (b['answers'][0].update(question=None), b[Q][0].update(
            evidence=[{'source': 'D1', 'locator': 'p2', 'type': 'text', 'quote': 'ภายใน 90 วัน'}])),
    }
    failures = []
    with tempfile.TemporaryDirectory() as folder:
        run = Path(folder) / 'run'
        good = fixture(run)
        store = run / 'private/brief.json'

        def outcome(change=None):
            brief = copy.deepcopy(good)
            if change:
                change(brief)
            store.write_text(json.dumps(brief, ensure_ascii=False), encoding='utf-8')
            (run / 'private/blocking.json').write_text('["Q1"]', encoding='utf-8')
            result = Check(run)
            result.all()
            return result

        def expect(name, rule, result):
            if not any(p.startswith(f'{rule}:') for p in result.problems):
                failures.append(f'"{name}" was not caught by {rule}: {result.problems}')

        base = outcome()
        if base.problems:
            failures.append(f'the good brief fails: {base.problems}')
        else:
            text = render(base.brief, base.inventory)
            for ident in list(base.ids) + ['D1', 'D2']:
                if not re.search(rf'\b{ident}\b', text):
                    failures.append(f'{ident} is missing from BRIEF.md')
            page = overview.visible(base.files['OVERVIEW.html'])
            for word in ('R1', 'R4', 'Q2', 'Q3', 'C1', 'สมชาย', 'กลับไปขั้น 1', 'บันทึกการจอง', 'PostgreSQL', 'วันที่ 90',
                         'ช่องทางที่โปรแกรมคุยกัน', 'ไฟล์เสีย', 'ถ้าตอบว่า ใช่', 'ต่อล็อกอิน', 'ปรับยาก', 'ก่อนเสนอราคา',
                         'vps-b (ต่อไม่ติด)', 'ขอให้ลูกค้ายืนยัน', 'เรื่องแรกที่ต้องรู้'):
                if word not in page:
                    failures.append(f'{word} is missing from OVERVIEW.html')
            whole = base.files['OVERVIEW.html']
            top = page[:page.index('รหัสเล็ก ๆ')]  # the state must not promise more than the page below it
            if 'ยังต้องถามลูกค้า 3 เรื่อง (1 เรื่องก่อนเสนอราคา)' not in top or 'ยังไม่ได้ค้น 1 ที่' not in top or 'ครบแล้ว' in top:
                failures.append(f'the top of the page hides what is still open: {top[:300]}')
            for word in ('R ข้อกำหนด', 'ทำต่อ: ถามในที่ประชุม', 'AI อีกตัว', 'ไม่ระบุฉบับ',
                         'หน้าจอเป็นภาษาไทย', 'ต้องแปลทั้งระบบ', 'อีก 2 ข้ออยู่ในคำถาม', 'ต้องเพิ่มที่เก็บ', 'ไม่บอกว่าต้องมีภาษาอังกฤษไหม',
                         'เมื่อมีระบบใหม่', '90 วัน R2', 'วันที่ 90 R2'):
                if word not in page:
                    failures.append(f'{word} is missing from OVERVIEW.html')
            if f'data-tip="{base.brief["gaps"][0]["text"]}"' not in whole:
                failures.append('the reader cannot see what G1 stands for')
            if not re.search(r'data-copy="[^"]*ใครอนุมัติการจอง[^"]*หน้าจอเป็นภาษาไทย', whole):
                failures.append('an assumption that the client has to confirm is not in the text to send')
            alone = overview.visible(outcome(put(['review', 'kind'], 'self')).files['OVERVIEW.html'])
            if 'unknown' in page or 'AI อีกตัว' in alone or alone.count('ยังไม่มีคนอื่นตรวจ') != 2:
                failures.append('OVERVIEW.html is not the same everywhere about its sources or its review')
        for name, change in passing.items():
            result = outcome(change)
            if result.problems:
                failures.append(f'"{name}" should pass: {result.problems}')
        pages = {name: overview.visible(outcome(passing[name]).files.get('OVERVIEW.html', '')) for name in (
            'blocked while a blocker is open', 'own work that was found and shown')}
        waiting, own = pages.values()
        if 'vps-b (ต่อไม่ติด)' not in own:
            failures.append('a place that was not searched disappears as soon as something else was found')
        open_end = outcome(lambda b: (b['assumptions'][0].update(confirm=False), b[Q].pop(2), b[X]['parts'][0].update(difficulty='hard'),
                                      b['recommendation']['technology'][0].update(serves=['R2']))).notes
        if not any(n.startswith('R3 ') and 'client' in n for n in open_end):
            failures.append(f'an open requirement that the client never hears about: {open_end}')
        counted = outcome(put(['claims', 0, 'text'], 'อ่านถูก 84 จาก 120 ช่อง')).notes
        if not any('numbers in C1:' in n for n in counted) or any('numbers in' in n for n in base.notes):
            failures.append(f'a recommendation that rests on a number says nothing about checking it: {counted}')
        if any('no technology' in n for n in open_end):
            failures.append('a hard part that has a technology is reported')
        if 'กำลังค้นข้อมูล' in waiting or 'รอคำตอบ' not in waiting:
            failures.append('a brief that waits for an answer says that it is still searching')
        if 'งานของทีมเราที่ใช้ต่อได้' not in own or 'ใช้หน้าปฏิทินต่อได้' not in own:
            failures.append('OVERVIEW.html does not show the work of the team itself')
        texts = {'para1': 'ต้องส่ง 3 ชุด', 'para2': 'คำนำ', 'para3': 'ห้ามส่งช้า', 't1.r2.c1': 'ค่าปรับ', 't1.r2.c2': '0.1%',
                 'ราคา!B4': '500', 'ราคา!B5': '600', 'สรุป!A1': '7', 's3.sh1': 'รับประกัน 1 ปี', 'p3.note1': 'ใน 45 วัน', 'cm2': 'ยกเลิกข้อนี้'}
        left = untouched({n: {'locator': n, 'text': t, 'status': 'text'} for n, t in texts.items()}, {'para1', 'ราคา!B4'})
        if left != ['para3', 't1.r2', 'สรุป', 's3', 'p3.note1', 'cm2']:
            failures.append(f'parts with a number or a duty that nothing cites: {left}')
        hostile = outcome(put([X, 'what'], '<script>alert(1)</script><img src=x>')).files.get('OVERVIEW.html', '')
        if '<img' in hostile or 'alert(1)</script>' in hostile or '&lt;img' not in hostile:
            failures.append('text from the brief can put tags into OVERVIEW.html')
        if re.search(r'(?:src=|url\(|@import|<link)', hostile.replace('src=x&gt;', '').replace("'url(#'", '')):
            failures.append('OVERVIEW.html loads something from elsewhere')
        for name, rule, change in cases:
            expect(name, rule, outcome(change))

        store.write_text(json.dumps({**good, 'title': '', 'questions': [{**good['questions'][1], 'id': 'Q9', 'blocking': True}],
                                     'readiness': 'blocked'}, ensure_ascii=False), encoding='utf-8')
        (run / 'private/blocking.json').write_text('["Q1"]', encoding='utf-8')
        Check(run).all()
        if json.loads((run / 'private/blocking.json').read_text(encoding='utf-8')) != ['Q1']:
            failures.append('a brief that fails still adds to the list of blocking questions')

        text_file = run / 'private/text/D1.json'
        original = text_file.read_text(encoding='utf-8')
        text_file.write_text(original.replace('500', '900'), encoding='utf-8')
        expect('extracted text edited', 'source-changed', outcome())
        text_file.write_text(original, encoding='utf-8')
        if norm('น\u0e4d\u0e49าหนัก') != norm('น้ำหนัก') or norm('๑๒ ก\u200bข') != '12กข':
            failures.append('Thai spellings are not normalized')
        store.write_text(json.dumps(good, ensure_ascii=False), encoding='utf-8')
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            first = check(run)
            same = check(run, only=True)
            with (run / 'BRIEF.md').open('a', encoding='utf-8') as handle:
                handle.write('แก้ด้วยมือ\n')
            edited = check(run, only=True)
        if (first, same, edited) != (0, 0, 1):
            failures.append(f'BRIEF.md edits are not caught: {(first, same, edited)}')
    for failure in failures:
        print('PROBLEM', failure)
    print(f'check-brief self-test: {"FAILED" if failures else "ok"}, {len(cases) + 2} broken briefs, '
          f'{len(passing) + 1} good ones')
    return 1 if failures else 0


def main(argv):
    if argv == ['--self-test']:
        return self_test()
    flags = {a for a in argv if a.startswith('-')}
    paths = [a for a in argv if not a.startswith('-')]
    if len(paths) != 1 or flags - {'--init', '--check-only'} or len(flags) > 1:
        print(__doc__)
        return 2
    run = Path(paths[0])
    return init(run) if '--init' in flags else check(run, only='--check-only' in flags)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
