#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["pypdfium2==5.16.0", "pillow>=10", "python-docx==1.2.0", "openpyxl==3.1.5", "python-pptx==1.0.2"]
# ///
"""Read project documents into text units that check-brief.py can compare quotes against.

Usage: uv run extract.py <run dir> <file> [<file> ...]
       uv run extract.py --page <run dir> <id> <locator>...   draw PDF pages, for a diagram that came out as loose words
       uv run extract.py --self-test

Writes <run dir>/private/: originals/ (a copy of each file), text/<id>.json (units), text/<id>.txt (the same text to
read, each unit after its [locator]), images/ (pages and pictures that must be looked at) and sources.json (the
inventory). A file already in the inventory keeps its ID; a changed file gets
a new one, so two revisions stay side by side. Reads PDF, .docx, .xlsx, .pptx, .txt, .md and .csv.

A unit is {"locator", "text", "status"}. Status: `text` was read; `look` has an image to look at, with the reason;
`failed` could not be read; `empty` is a blank page. Locators:
  PDF p3, p3.img (pictures on it), p3.note1 (a comment or a filled field), p3.marks (marks without words) |
  Word para12, t1.r2.c3, hdr1.para1, ftr1-first.para1, fn2, cm1 | Excel Sheet!B4 | PowerPoint s3.sh2, s3.notes | text L10
  Any Office file: img1 (a picture), chart1, diagram1, drawing1, comment1 (their words, without the layout), file1 (a file
  inside the file). ~~30~~ is struck out in the original, [?] a character that could not be read, 10^6 a raised digit.

Exit 0: every file opened (parts may still need eyes, listed as LOOK). Exit 1: a file could not be read at all.
"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path

THIN = 20            # a page with fewer readable characters than this is treated as a picture
ODD_SHARE = 0.02     # share of broken characters that marks a page's text layer as unreliable
PICTURE_SHARE = 0.4  # share of the page covered by images that makes it worth looking at
SMALL_PICTURE = 12   # points; a smaller image is a line or a dot, unless it is long and high enough for a line of words.
WORDS_HIGH, WORDS_WIDE = 5, 40  # A picture seen before, such as a logo, counts once
RENDER_SCALE = 2     # 144 dpi
MAX_PICTURE = 50 * 1024 * 1024
PICTURES = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tif', '.tiff', '.webp', '.emf', '.wmf', '.svg'}
A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
M = '{http://schemas.openxmlformats.org/officeDocument/2006/math}'
MC = '{http://schemas.openxmlformats.org/markup-compatibility/2006}'
# Older Thai fonts for Windows keep shifted copies of vowels and tone marks at U+F700-F71A. Many PDFs carry those codes.
# The same pairs as hb-ot-shaper-thai.cc in HarfBuzz.
OLD_THAI = dict(zip(range(0xF700, 0xF71B), (
    0x0E10, 0x0E34, 0x0E35, 0x0E36, 0x0E37,                                  # tho than without its base, vowels
    0x0E48, 0x0E49, 0x0E4A, 0x0E4B, 0x0E4C, 0x0E48, 0x0E49, 0x0E4A, 0x0E4B, 0x0E4C,          # marks, two positions
    0x0E0D, 0x0E31, 0x0E4D, 0x0E47,                                          # yo ying without its base, marks above
    0x0E48, 0x0E49, 0x0E4A, 0x0E4B, 0x0E4C, 0x0E38, 0x0E39, 0x0E3A)))        # marks, vowels below

# Symbol fonts, by the codes that Office keeps in the private area. Any other code there becomes [?].
SYMBOL = dict(zip((0xF0B3, 0xF0A3, 0xF0B1, 0xF0B4, 0xF0B8, 0xF0B9, 0xF0BB, 0xF0B0, 0xF0B7, 0xF0A5, 0xF0AE, 0xF06D),
                  '≥≤±×÷≠≈°•∞→µ'))
def in_symbol_font(codes, characters):
    return {0xF000 + ord(code): character for code, character in zip(codes, characters)}


FONTS = {
    'symbol': {**in_symbol_font(map(chr, range(0x21, 0x40)), '!∀#∃%&∋()∗+,−./0123456789:;<=>?'), **in_symbol_font('@[\\]^_{|}~', '≅[∴]⊥_{|}∼'),
               **in_symbol_font('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz',
                                'ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖαβχδεφγηιϕκλµνοπθρστυϖωξψζ'), **SYMBOL},
    'wingdings': in_symbol_font('þý¨oqrxüû§ln\xe0vØ', '☑☒☐☐☐☐☒✓✗•●■→❖➢'),
    'wingdings2': in_symbol_font('PORQST£', '✓✗☑☒☒☒☐'),
    'webdings': in_symbol_font('ar', '✓✗'), 'marlett': in_symbol_font('ar', '✓✗'),
    'zapfdingbats': in_symbol_font('345678noq', '✓✔✕✖✗✘■❏❑'),
}
SYMBOL_FONT = re.compile('symbol|dings|dingbats|marlett', re.I)
OFFICE_PARTS = (('charts/chart', 'chart'), ('diagrams/data', 'diagram'), ('drawings/drawing', 'drawing'),
                ('comments/', 'comment'))
# Marks that change or point at the text below them, whether or not they carry words of their own
MARKS = ('STRIKEOUT', 'STAMP', 'INK', 'REDACT', 'CARET', 'LINE', 'SQUARE', 'CIRCLE', 'POLYGON', 'POLYLINE', 'FILEATTACHMENT')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def unit(locator, text, status='text', **extra):
    return {'locator': locator, 'text': text, 'status': status, **extra}


def odd_share(text):
    """Share of characters a broken font map leaves behind: private use, unassigned, control, replacement."""
    seen = [c for c in text if not c.isspace()]
    odd = [c for c in seen if c == '\ufffd' or unicodedata.category(c) in ('Co', 'Cn', 'Cc')]
    return len(odd) / len(seen) if seen else 0


def pdf_notes(pdf, page, locator, raw):
    """What people added on top of a page: comments, boxes with text, filled form fields, and marks."""
    import ctypes

    kinds = {getattr(raw, name): name[11:] for name in dir(raw) if re.fullmatch('FPDF_ANNOT_[A-Z0-9]+', name)}
    said, marks, choices = [], [], {}
    form = pdf.formenv.raw if pdf.formenv else None

    def value(call, *names):
        size = call(*names, None, 0)
        room = ctypes.create_string_buffer(size + 2)
        call(*names, ctypes.cast(room, ctypes.POINTER(raw.FPDF_WCHAR)), size)
        return room.raw[:size].decode('utf-16-le', 'replace').rstrip('\0').strip()

    def field(note):
        name = value(raw.FPDFAnnot_GetFormFieldAlternateName, form, note) or value(raw.FPDFAnnot_GetFormFieldName, form, note)
        kind = raw.FPDFAnnot_GetFormFieldType(form, note)
        ticked = value(raw.FPDFAnnot_GetStringValue, note, b'AS') not in ('', 'Off')  # what the page shows
        if kind == raw.FPDF_FORMFIELD_CHECKBOX:
            return f'{"☑" if ticked else "☐"} {name}'
        if kind == raw.FPDF_FORMFIELD_RADIOBUTTON:  # one answer for the whole group
            choices.setdefault(name, '☐')
            if ticked:
                choices[name] = value(raw.FPDFAnnot_GetFormFieldExportValue, form, note)
            return ''
        text = value(raw.FPDFAnnot_GetFormFieldValue, form, note)
        if kind in (raw.FPDF_FORMFIELD_LISTBOX, raw.FPDF_FORMFIELD_COMBOBOX):  # all that were chosen, in the words of the page
            text = ', '.join(value(raw.FPDFAnnot_GetOptionLabel, form, note, n)
                             for n in range(raw.FPDFAnnot_GetOptionCount(form, note))
                             if raw.FPDFAnnot_IsOptionSelected(form, note, n)) or text
        return f'{name}: {text}' if text else ''

    def say(text, kind):
        said.append(unit(f'{locator}.note{len(said) + 1}', text.translate(OLD_THAI), reason=kind))

    for number in range(raw.FPDFPage_GetAnnotCount(page.raw)):
        note = raw.FPDFPage_GetAnnot(page.raw, number)
        kind = kinds.get(raw.FPDFAnnot_GetSubtype(note), 'UNKNOWN')
        if kind == 'WIDGET':
            text = field(note) if form else ''
        else:
            text = '' if kind in ('LINK', 'POPUP') else value(raw.FPDFAnnot_GetStringValue, note, b'Contents')
        if kind in MARKS or kind == 'FREETEXT' and not text:
            marks.append(kind.lower())
        if text:
            say(text, {'WIDGET': 'form field', 'TEXT': 'comment'}.get(kind, kind.lower()))
        raw.FPDFPage_CloseAnnot(note)
    for name, chosen in choices.items():
        say(f'{name}: {chosen}', 'form field')
    return said, marks


def pdf_symbols(textpage, text, lost, raw):
    """Codes without a meaning of their own, read with the help of the font that each of them is written in."""
    import ctypes

    def private(char):
        return '\ue000' <= char <= '\uf8ff'

    if not any(map(private, text)):
        return text
    fonts = []
    for index in range(raw.FPDFText_CountChars(textpage.raw)):
        if private(chr(raw.FPDFText_GetUnicode(textpage.raw, index)).translate(OLD_THAI)):
            size = raw.FPDFText_GetFontInfo(textpage.raw, index, None, 0, None)
            room = ctypes.create_string_buffer(size + 1)
            raw.FPDFText_GetFontInfo(textpage.raw, index, room, size, None)
            fonts.append(room.value.decode('utf-8', 'replace').rpartition('+')[2])
    known = iter(fonts if len(fonts) == sum(map(private, text)) else [])
    return ''.join(symbols(c, next(known, 'unknown') or 'unknown', lost) if private(c) else c for c in text)


def read_pdf(path, sid, images):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw

    units, notes, shown, lost = [], [], set(), set()
    pdf = pdfium.PdfDocument(str(path))
    if pdf.get_formtype() != raw.FORMTYPE_NONE:
        pdf.init_forms()  # before any page is opened
    try:
        for number in range(1, len(pdf) + 1):
            locator = f'p{number}'
            try:
                page = pdf[number - 1]
                textpage = page.get_textpage()
                raw_text = textpage.get_text_range()
                text = raw_text.translate(OLD_THAI)
                if text != raw_text and not notes:
                    notes.append('uses an old Thai font: its shifted vowels and tone marks were mapped to normal ones')
                text = pdf_symbols(textpage, text, lost, raw)
                width, height = page.get_size()
                objects = list(page.get_objects(max_depth=4))
                covered = fresh = 0
                for obj in objects:
                    if obj.type == raw.FPDF_PAGEOBJ_IMAGE:
                        left, bottom, right, top = (obj.get_bounds if hasattr(obj, 'get_bounds') else obj.get_pos)()
                        covered += max(0, right - left) * max(0, top - bottom)
                        thin, long = sorted((right - left, top - bottom))
                        if thin >= SMALL_PICTURE or thin >= WORDS_HIGH and long >= WORDS_WIDE:
                            try:
                                mark = sha256(bytes(obj.get_data()))
                            except Exception:  # an image that cannot be decoded still counts as one
                                mark = f'{locator} {left:.0f} {bottom:.0f}'
                            fresh += mark not in shown
                            shown.add(mark)
                letters = len(re.sub(r'\s', '', text))
                reason = None
                if letters < THIN and objects:
                    reason = 'little or no text layer'
                elif odd_share(text.replace('[?]', '\ufffd')) > ODD_SHARE:
                    reason = 'text layer has broken characters'
                elif covered > PICTURE_SHARE * width * height:
                    reason = 'a picture covers much of the page'
                said, marks = pdf_notes(pdf, page, locator, raw)
                if reason or fresh or marks:
                    name = f'{sid}-{locator}.png'
                    page.render(scale=RENDER_SCALE).to_pil().save(images / name)
                if reason:
                    units.append(unit(locator, text, 'look', reason=reason, image=f'images/{name}'))
                else:
                    units.append(unit(locator, text, 'text' if letters else 'empty'))
                    if fresh:  # a condition can sit in a small picture beside normal text
                        units.append(unit(f'{locator}.img', '', 'look', reason=f'{fresh} new picture(s) on a text page',
                                          image=f'images/{name}'))
                units += said
                if marks:
                    units.append(unit(f'{locator}.marks', '', 'look', image=f'images/{name}',
                                      reason=f'marked by hand: {", ".join(sorted(set(marks)))}'))
            except Exception as exc:  # one bad page must not hide the others
                units.append(unit(locator, '', 'failed', reason=f'{type(exc).__name__}: {exc}'))
        for number in range(pdf.count_attachments()):
            inside = pdf.get_attachment(number)
            units.append(file_inside(inside.get_name(), lambda: bytes(inside.get_data()), number + 1, sid, images))
    finally:
        pdf.close()
    return units, notes + sorted(lost)


def file_inside(name, data, number, sid, images):
    """A file inside a document is another document: kept beside the originals when there is a reader for it."""
    suffix = Path(name).suffix.lower()
    try:
        body = data() if suffix in READERS else b''
    except Exception:
        body = b''
    if not body or len(body) > MAX_PICTURE:
        return unit(f'file{number}', '', 'failed', reason=f'{name} is a file inside the file: open the original')
    target = f'originals/{sid}-file{number}{suffix}'
    (images.parent / target).write_bytes(body)
    return unit(f'file{number}', '', 'look', file=target, reason=f'{name} is a file inside the file, saved as private/{target}: '
                                                                 'run extract.py on it, then list this one in "viewed"')


def on(node, tag):
    """Whether a Word switch such as <w:strike/> is on."""
    found = node.find(f'{W}rPr/{W}{tag}')
    return found is not None and found.get(f'{W}val', '1') not in ('0', 'false', 'none')


def symbols(text, font, lost, first='\x21'):
    """Characters of a symbol font, which Word stores as codes without a meaning of their own, or as ordinary characters
    from `first` on."""
    font = re.sub(r'mt$|regular$|[\s-]', '', font.lower())  # SymbolMT, Wingdings-Regular. Wingdings 2 is another font
    table = FONTS.get(font, {} if font else SYMBOL)
    if font and font in FONTS or re.fullmatch(r'\w+dings\d?', font):  # the same codes, kept as letters
        text = ''.join(chr(0xF000 + ord(c)) if first <= c <= '\xff' else c for c in text)
    text = text.translate(OLD_THAI).translate(table)
    clean = re.sub('[\ue000-\uf8ff]', '[?]', text)
    if clean != text:
        lost.add('has symbols that could not be read, shown as [?]: open the original')
    return clean


def word_text(node, lost):
    """Visible text under a node. Keeps tracked insertions and text boxes, drops deletions and fallback copies. What cannot
    be told apart in plain text is marked, and named in `lost`."""
    def inside(parent):
        return ''.join(word_text(child, lost) for child in parent if isinstance(child.tag, str))

    def part(name):
        found = node.find(f'{M}{name}')
        return inside(found) if found is not None else ''

    if node.tag in (f'{MC}Fallback', f'{W}del', f'{W}moveFrom'):
        return ''
    if node.tag in (f'{W}t', f'{M}t'):
        font = node.getparent().find(f'{W}rPr/{W}rFonts') if node.getparent() is not None else None
        return symbols(node.text or '', font.get(f'{W}ascii', '') if font is not None else '', lost)
    if node.tag == f'{W}sym':
        code = int(node.get(f'{W}char', '0'), 16)
        font = node.get(f'{W}font', '')
        return symbols(chr(code if code >= 0xF000 else code + 0xF000), font or 'unknown', lost)
    if node.tag == f'{W}checkBox':  # a form field from before content controls
        state = node.find(f'{W}checked')
        state = node.find(f'{W}default') if state is None else state
        return '☑' if state is not None and state.get(f'{W}val', '1') not in ('0', 'false') else '☐'
    if node.tag == f'{W}ddList':
        entries, chosen = node.findall(f'{W}listEntry'), node.find(f'{W}result')
        chosen = node.find(f'{W}default') if chosen is None else chosen
        at = int(chosen.get(f'{W}val', 0)) if chosen is not None else 0
        return entries[at].get(f'{W}val', '') if at < len(entries) else ''
    if node.tag == f'{W}noBreakHyphen':
        return '-'
    if node.tag == f'{W}tab':
        return '\t'
    if node.tag in (f'{W}br', f'{W}cr'):
        return '\n'
    if node.tag == f'{M}f':
        return f'({part("num")})/({part("den")})'
    if node.tag in (f'{M}sSup', f'{M}sSub', f'{M}sSubSup'):
        low, high = part('sub'), part('sup')
        return part('e') + (f'_({low})' if low else '') + (f'^({high})' if high else '')
    body = inside(node)
    if node.tag == f'{M}oMath':
        lost.add('has a formula: its words were read, its layout was not, so compare it with the original')
    if node.tag == f'{W}r' and body.strip():
        raised = node.find(f'{W}rPr/{W}vertAlign')
        if raised is not None and raised.get(f'{W}val') == 'superscript' and re.fullmatch(r'\s*[-−]?\d+\s*', body):
            body = f'^{body.strip()}'
        if on(node, 'strike') or on(node, 'dstrike'):
            lost.add('has struck out text, shown as ~~text~~: it probably no longer counts')
            body = f'~~{body}~~'
    return body + '\n' if node.tag == f'{W}p' else body


def word_units(body, lost, prefix=''):
    units, count = [], {'para': 0, 't': 0}

    def walk(parent):
        for child in parent:
            if child.tag == f'{W}p':
                count['para'] += 1
                text = word_text(child, lost).strip()
                if text:
                    units.append(unit(f'{prefix}para{count["para"]}', text))
            elif child.tag == f'{W}tbl':
                count['t'] += 1
                rows = [row for row in child.iter(f'{W}tr') if next(row.iterancestors(f'{W}tbl')) is child]
                for r, row in enumerate(rows, 1):
                    column = 1
                    cells = [cell for cell in row.iter(f'{W}tc') if next(cell.iterancestors(f'{W}tr')) is row]
                    for cell in cells:
                        text = word_text(cell, lost).strip()
                        if text:
                            units.append(unit(f'{prefix}t{count["t"]}.r{r}.c{column}', text))
                        span = cell.find(f'{W}tcPr/{W}gridSpan')
                        column += int(span.get(f'{W}val', 1)) if span is not None else 1
            elif child.tag in (f'{W}sdt', f'{W}sdtContent', f'{W}customXml', f'{W}ins'):
                walk(child)

    walk(body)
    return units


def read_docx(path, sid, images):
    import docx
    from lxml import etree

    document = docx.Document(str(path))
    lost, seen = set(), set()
    units, notes = word_units(document.element.body, lost), []
    for number, section in enumerate(document.sections, 1):
        parts = [('hdr', '', section.header), ('ftr', '', section.footer)]
        if section.different_first_page_header_footer:
            parts += [('hdr', '-first', section.first_page_header), ('ftr', '-first', section.first_page_footer)]
        if document.settings.odd_and_even_pages_header_footer:
            parts += [('hdr', '-even', section.even_page_header), ('ftr', '-even', section.even_page_footer)]
        for prefix, kind, part in parts:
            if not part.is_linked_to_previous and part.part.partname not in seen:
                seen.add(part.part.partname)
                units += word_units(part._element, lost, f'{prefix}{number}{kind}.')
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        for name, tag, prefix in (('word/footnotes.xml', 'footnote', 'fn'), ('word/endnotes.xml', 'endnote', 'en'),
                                  ('word/comments.xml', 'comment', 'cm')):
            if name in names:
                for node in etree.fromstring(archive.read(name), parser).iter(f'{W}{tag}'):
                    text = word_text(node, lost).strip()
                    if text:
                        units.append(unit(f'{prefix}{node.get(f"{W}id")}', text))
    if any(True for _ in document.element.body.iter(f'{W}del', f'{W}ins')):
        notes.append('has tracked changes: insertions were read as text, deletions were dropped')
    return units, notes + sorted(lost)


def with_percent(value, kind):
    """A number as its format shows it. A percent sign multiplies by 100, except one in quotes or after a backslash."""
    parts = re.findall(r'"[^"]*"|\\.|[_*].|\[[^\]]*\]|;|[^;]', str(kind))
    sections = [[]]
    for part in parts:
        sections.append([]) if part == ';' else sections[-1].append(part)
    sections = [s for s in sections if '@' not in s] or [[]]  # that one is for text

    def fits(section):
        """Whether the condition of a section, such as [<1], holds. None when it has none."""
        found = next(filter(None, (re.fullmatch(r'\[(<=|>=|<>|<|>|=)(-?[\d.]+)\]', part) for part in section)), None)
        if not found:
            return None
        limit = float(found.group(2))
        return {'<': value < limit, '<=': value <= limit, '>': value > limit, '>=': value >= limit, '=': value == limit,
                '<>': value != limit}[found.group(1)]

    first = [fits(s) for s in sections[:2]]
    if any(f is not None for f in first):  # without a condition that holds: the one of the two without any, or the third
        used = sections[first.index(True if True in first else None)] if {True, None} & set(first) else (sections[2:] or [[]])[0]
    else:
        at = 1 if value < 0 else 2 if value == 0 and len(sections) > 2 else 0
        used = sections[at] if at < len(sections) else sections[0]
    if '%' in used:
        return f'{round(value * 100, 6):.10g}%'
    return f'{value}%' if any('%' in part and part[0] in '"\\' for part in used) else value


def read_xlsx(path, sid, images):
    import openpyxl
    from openpyxl.cell.rich_text import CellRichText

    def struck(font):
        return font is not None and bool(font.strike)

    def piece(value, font):
        name = next((x for x in (getattr(font, 'rFont', ''), getattr(font, 'name', '')) if x and isinstance(x, str)), '')
        text = symbols(str(value), name if SYMBOL_FONT.search(name) else '', lost)
        if getattr(font, 'vertAlign', None) == 'superscript' and re.fullmatch(r'[-−]?\d+', text):
            text = f'^{text}'
        return f'~~{text}~~' if struck(font) else text

    units, notes, crossed, lost = [], [], [], set()
    shown = openpyxl.load_workbook(path, data_only=True)
    typed = openpyxl.load_workbook(path, rich_text=True)
    for sheet in typed.worksheets:
        if sheet.sheet_state != 'visible':
            notes.append(f'sheet "{sheet.title}" is hidden')
        for name, sizes in (('rows', sheet.row_dimensions), ('columns', sheet.column_dimensions)):
            if any(size.hidden for size in sizes.values()):
                notes.append(f'sheet "{sheet.title}" has hidden {name}, which were read as well')
        for row in sheet.iter_rows():
            for cell in row:
                locator = f'{sheet.title}!{cell.coordinate}'
                if cell.value is not None:
                    value = shown[sheet.title][cell.coordinate].value
                    text = cell.value if value is None else value
                    if isinstance(text, (int, float)) and not isinstance(text, bool):
                        text = with_percent(text, cell.number_format)
                    if isinstance(cell.value, CellRichText) and not struck(cell.font):
                        text = ''.join(piece(x, getattr(x, 'font', None)) for x in cell.value)
                    else:
                        text = piece(text, cell.font)
                    if '~~' in text:
                        crossed.append(locator)
                    units.append(unit(locator, text, **({'reason': 'formula without a saved result'} if value is None else {})))
                if cell.comment:
                    units.append(unit(f'{locator}#comment', cell.comment.text))
    if crossed:
        notes.append(f'has struck out text, shown as ~~text~~ ({", ".join(crossed[:5])}): it probably no longer counts')
    return units, notes + sorted(lost)


def read_pptx(path, sid, images):
    import pptx

    units, notes, lost = [], [], set()

    def words(box):
        """All text in a shape, a table cell or a note, with what plain text cannot show marked in it."""
        lines = []
        for paragraph in box.iter(f'{A}p'):
            line = ''
            for child in paragraph:
                if child.tag == f'{A}br':
                    line += '\n'
                elif child.tag in (f'{A}r', f'{A}fld'):
                    look = child.find(f'{A}rPr')
                    look = look if look is not None else {}
                    faces = {name: child.find(f'{A}rPr/{A}{name}') for name in ('latin', 'sym')}
                    faces = {name: f.get('typeface', '') for name, f in faces.items() if f is not None}
                    face = next((name for name in faces if SYMBOL_FONT.search(faces[name])), '')
                    # `sym` is only the font of symbols: the words after an arrow often keep it, and are still words
                    text = symbols(child.findtext(f'{A}t') or '', faces.get(face, ''), lost, '\x80' if face == 'sym' else '\x21')
                    if int(re.sub(r'\D', '', look.get('baseline', '0').split('.')[0]) or 0) and look.get('baseline')[0] != '-' \
                            and re.fullmatch(r'\s*[-−]?\d+\s*', text):
                        text = f'^{text.strip()}'
                    if text.strip() and look.get('strike', 'noStrike') != 'noStrike':
                        lost.add('has struck out text, shown as ~~text~~: it probably no longer counts')
                        text = f'~~{text}~~'
                    line += text
                elif isinstance(child.tag, str):  # a formula
                    line += word_text(child, lost)
            lines.append(line)
        return '\n'.join(lines)

    def shapes(items, prefix):
        for number, shape in enumerate(items, 1):
            locator = f'{prefix}{number}'
            if getattr(shape, 'shapes', None) is not None:
                shapes(shape.shapes, f'{locator}.')
            elif getattr(shape, 'has_table', False) and shape.has_table:
                for r, row in enumerate(shape.table.rows, 1):
                    for c, cell in enumerate(row.cells, 1):
                        if words(cell._tc).strip():
                            units.append(unit(f'{locator}.r{r}.c{c}', words(cell._tc)))
            elif shape.has_text_frame and words(shape.text_frame._txBody).strip():
                units.append(unit(locator, words(shape.text_frame._txBody)))

    for number, slide in enumerate(pptx.Presentation(str(path)).slides, 1):
        shapes(slide.shapes, f's{number}.sh')
        others = [x.find(f'{MC}Choice') for x in slide._element.iter(f'{MC}AlternateContent')
                  if next(x.iterancestors(f'{A}p'), None) is None]  # python-pptx leaves these shapes out
        for count, text in enumerate(filter(str.strip, (words(x) for x in others if x is not None)), 1):
            units.append(unit(f's{number}.alt{count}', text))
        if slide._element.get('show') == '0':
            notes.append(f's{number} is hidden')
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            text = words(slide.notes_slide.notes_text_frame._txBody)
            if text.strip():
                units.append(unit(f's{number}.notes', text))
    return units, notes + sorted(lost)


def read_text(path, sid, images):
    data = path.read_bytes()
    for encoding in ('utf-8-sig', 'cp874'):  # cp874: older Thai files saved on Windows
        try:
            lines = data.decode(encoding).splitlines()
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('not UTF-8 or Thai Windows text')
    notes = [] if encoding == 'utf-8-sig' else ['decoded as cp874: check that the Thai reads correctly']
    return [unit(f'L{n}', line) for n, line in enumerate(lines, 1) if line.strip()], notes


def part_text(data):
    """The words and saved numbers in a chart, a diagram, a drawing or a comment. Their layout is lost."""
    from lxml import etree

    lines = []
    for node in etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True)).iter():
        name = etree.QName(node).localname if isinstance(node.tag, str) else ''
        if node.tag == f'{A}p':
            lines.append(''.join(t.text or '' for t in node.iter(f'{A}t')))
        elif name in ('v', 'text') and node.text:
            lines.append(node.text)
    return '\n'.join(line for line in lines if line.strip())


def office_parts(path, sid, images):
    """What the readers above do not see in an Office file: pictures, charts, diagrams, drawings, and files inside it."""
    units, count = [], {}

    def add(kind, *facts, **extra):
        count[kind] = count.get(kind, 0) + 1
        units.append(unit(f'{kind}{count[kind]}', *facts, **extra))

    with zipfile.ZipFile(path) as archive:
        infos = sorted(archive.infolist(), key=lambda i: i.filename)
        charts = b' '.join(archive.read(i) for i in infos if '/charts/_rels/' in i.filename).decode('utf-8', 'replace')
        for info in infos:
            name, suffix = info.filename, Path(info.filename).suffix.lower()
            kind = next((k for part, k in OFFICE_PARTS if part in name and suffix == '.xml' and '/_rels/' not in name), None)
            if '/media/' in name and suffix in PICTURES:
                target = f'{sid}-img{count.get("img", 0) + 1}{suffix}'
                if info.file_size > MAX_PICTURE:
                    add('img', '', 'failed', reason=f'{name} is larger than 50 MB')
                    continue
                (images / target).write_bytes(archive.read(info))
                add('img', '', 'look', reason=f'embedded picture {name}', image=f'images/{target}')
            elif '/media/' in name and not info.is_dir():
                add('media', '', 'failed', reason=f'{name} is a recording or another file nobody could read: open the original')
            elif kind and not (kind == 'comment' and not name.startswith('ppt/')):  # Word and Excel comments have a reader
                text = part_text(archive.read(info))
                if text:
                    add(kind, text, reason=f'words of {name}, without the layout')
                elif kind != 'drawing':  # a drawing without words only places a picture or a chart
                    add(kind, '', 'failed', reason=f'{name} has no words that could be read: open the original')
            elif '/embeddings/' in name and Path(name).name not in charts:  # a chart keeps its numbers in a workbook
                count['file'] = count.get('file', 0) + 1
                units.append(file_inside(name, lambda: archive.read(info), count['file'], sid, images))
    return units


READERS = {'.pdf': read_pdf, '.docx': read_docx, '.xlsx': read_xlsx, '.pptx': read_pptx,
           '.txt': read_text, '.md': read_text, '.csv': read_text}


def extract(run, files):
    private = run / 'private'
    for name in ('originals', 'text', 'images'):
        (private / name).mkdir(parents=True, exist_ok=True)
    (private / '.gitignore').write_text('*\n', encoding='utf-8')
    inventory = private / 'sources.json'
    sources = json.loads(inventory.read_text(encoding='utf-8')) if inventory.exists() else []
    broken = 0
    for path in files:
        try:
            data = path.read_bytes()
        except OSError as exc:
            print(f'FAILED {path}: {exc}')
            broken += 1
            continue
        known = next((s for s in sources if s['sha256'] == sha256(data)), None)
        if known:
            print(f'{known["id"]} {path.name}: already read')
            broken += known['status'] == 'failed'
            continue
        sid = f'D{len(sources) + 1}'
        suffix = path.suffix.lower()
        copy = f'originals/{sid}{suffix}'
        shutil.copyfile(path, private / copy)
        try:
            if suffix not in READERS:
                raise ValueError(f'{suffix or "no suffix"} is not supported: save it as PDF or a current Office format')
            units, notes = READERS[suffix](private / copy, sid, private / 'images')
            if suffix in ('.docx', '.xlsx', '.pptx'):
                units += office_parts(private / copy, sid, private / 'images')
            status = 'read'
            if not any(u['status'] != 'empty' for u in units):
                units.append(unit('all', '', 'failed', reason='nothing readable was found'))
        except Exception as exc:  # a bad file is reported, never skipped
            units, notes, status = [unit('all', '', 'failed', reason=f'{type(exc).__name__}: {exc}')], [], 'failed'
            broken += 1
        body = json.dumps(units, ensure_ascii=False, indent=1)
        (private / 'text' / f'{sid}.json').write_text(body, encoding='utf-8')
        (private / 'text' / f'{sid}.txt').write_text(''.join(
            f'[{u["locator"]}] {"(" + u["reason"] + ") " if ".note" in u["locator"] and u.get("reason") else ""}'
            f'{u["text"] or u["status"]}\n' for u in units), encoding='utf-8')
        sources.append({'id': sid, 'name': path.name, 'status': status, 'original': copy, 'sha256': sha256(data),
                        'text': f'text/{sid}.json', 'text_sha256': sha256(body.encode('utf-8')), 'notes': notes})
        inventory.write_text(json.dumps(sources, ensure_ascii=False, indent=1), encoding='utf-8')
        tally = {}
        for u in units:
            tally[u['status']] = tally.get(u['status'], 0) + 1
        print(f'{sid} {path.name}: ' + ', '.join(f'{n} {s}' for s, n in sorted(tally.items())))
        for note in notes:
            print(f'  NOTE {note}')
        for u in units:
            if u['status'] in ('look', 'failed'):
                print(f'  {u["status"].upper()} {sid} {u["locator"]}: {u["reason"]}')
    return broken


def make_mixed_pdf(path):
    import ctypes

    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    from PIL import Image, ImageDraw

    def picture(text, colour):
        image = Image.new('RGB', (400, 100), colour)
        ImageDraw.Draw(image).text((20, 40), text, fill='black')
        return image

    pdf = pdfium.PdfDocument.new()
    font = raw.FPDFText_LoadStandardFont(pdf.raw, b'Helvetica')
    for number in range(1, 4):
        page = pdf.new_page(600, 800)
        text = raw.FPDFPageObj_CreateTextObj(pdf.raw, font, 14)
        line = f'Ordinary text on page number {number} of this document'
        encoded = (line + '\0').encode('utf-16-le')
        raw.FPDFText_SetText(text, ctypes.cast(ctypes.create_string_buffer(encoded), raw.FPDF_WIDESTRING))
        raw.FPDFPageObj_Transform(text, 1, 0, 0, 1, 50, 700)
        raw.FPDFPage_InsertObject(page.raw, text)
        shown = [('LOGO', 'white', (60, 40, 500, 740))]
        if number == 2:
            shown.append(('DELIVER WITHIN 30 DAYS', 'yellow', (400, 100, 50, 300)))
        if number == 3:
            shown.append(('PENALTY 0.1 PERCENT A DAY', 'white', (117.5, 11, 50, 300)))
        for words, colour, (width, height, left, bottom) in shown:
            bitmap = pdfium.PdfBitmap.from_pil(picture(words, colour))
            image = pdfium.PdfImage.new(pdf)
            image.set_bitmap(bitmap)
            image.set_matrix(pdfium.PdfMatrix().scale(width, height).translate(left, bottom))
            page.insert_obj(image)
        page.gen_content()
    pdf.save(str(path))


def make_marked_pdf(path):
    """Someone wrote on this page: comments, a box with text, strike-outs with and without words, a line, filled and empty
    fields, ticked and unticked boxes, one choice of two. It also has a symbol without a meaning, and a file inside it."""
    def words(text):
        return '<' + ('\ufeff' + text).encode('utf-16-be').hex() + '>'

    line = 'BT /F 14 Tf 50 700 Td (Delivery takes place within thirty days) Tj /S 14 Tf (A) Tj /F 14 Tf (95) Tj ET'
    cmap = ('/CIDInit/ProcSet findresource begin begincmap 1 begincodespacerange <00> <FF> endcodespacerange '
            '1 beginbfchar <41> <F0B3> endbfchar endcmap end')

    def box(kind, more):
        return f'<</Type/Annot/Subtype/Widget/Rect[10 {kind} 20 {kind + 10}]/FT/Btn{more}>>'

    look = '/AP<</N<</Yes 21 0 R/B 21 0 R/Off 21 0 R>>>>'
    parts = [
        '<</Type/Catalog/Pages 2 0 R/AcroForm<</Fields[8 0 R 9 0 R 15 0 R 16 0 R 17 0 R 25 0 R 26 0 R 27 0 R]/DA(/F 12 Tf)/DR<</Font<</F 5 0 R>>>>>>'
        '/Names<</EmbeddedFiles<</Names[(annex.txt) 23 0 R]>>>>>>',
        '<</Type/Pages/Kids[3 0 R]/Count 1>>',
        '<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F 5 0 R/S 20 0 R>>>>'
        '/Annots[6 0 R 7 0 R 8 0 R 9 0 R 10 0 R 11 0 R 12 0 R 13 0 R 14 0 R 15 0 R 16 0 R 18 0 R 19 0 R 25 0 R 26 0 R 27 0 R]>>',
        f'<</Length {len(line)}>>stream\n{line}\nendstream',
        '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>',
        f'<</Type/Annot/Subtype/Text/Rect[10 10 30 30]/Contents{words("เปลี่ยนเป็น 45 วัน")}>>',
        '<</Type/Annot/Subtype/FreeText/Rect[10 50 200 80]/DA(/F 12 Tf)/Contents(Not in phase one)>>',
        '<</Type/Annot/Subtype/Widget/FT/Tx/T(budget)/V(4500000)/Rect[10 90 200 120]>>',
        '<</Type/Annot/Subtype/Widget/FT/Tx/T(name)/Rect[10 130 200 150]>>',
        '<</Type/Annot/Subtype/StrikeOut/Rect[50 690 200 715]/QuadPoints[50 715 200 715 50 690 200 690]>>',
        '<</Type/Annot/Subtype/Link/Rect[0 0 5 5]>>',
        '<</Type/Annot/Subtype/Popup/Rect[0 0 5 5]/Contents(only the window of the comment)>>',
        '<</Type/Annot/Subtype/StrikeOut/Rect[50 690 200 715]/QuadPoints[50 715 200 715 50 690 200 690]/Contents(thirty days)>>',
        '<</Type/Annot/Subtype/Line/Rect[50 690 200 715]/L[50 700 200 700]>>',
        box(200, f'/T(hosting included)/V/Yes/AS/Yes{look}'), box(220, f'/T(training included)/V/Off/AS/Off{look}'),
        '<</FT/Btn/Ff 32768/T(plan)/V/B/Kids[18 0 R 19 0 R]>>',
        f'<</Type/Annot/Subtype/Widget/Parent 17 0 R/Rect[10 240 20 250]/AS/Off/AP<</N<</A 21 0 R/Off 21 0 R>>>>>>',
        f'<</Type/Annot/Subtype/Widget/Parent 17 0 R/Rect[30 240 40 250]/AS/B/AP<</N<</B 21 0 R/Off 21 0 R>>>>>>',
        '<</Type/Font/Subtype/Type1/BaseFont/Symbol/ToUnicode 22 0 R>>',
        '<</Type/XObject/Subtype/Form/BBox[0 0 10 10]/Length 0>>stream\n\nendstream',
        f'<</Length {len(cmap)}>>stream\n{cmap}\nendstream',
        '<</Type/Filespec/F(annex.txt)/UF(annex.txt)/EF<</F 24 0 R>>>>',
        '<</Type/EmbeddedFile/Length 12>>stream\nPay 45 days.\nendstream',
        '<</Type/Annot/Subtype/Widget/FT/Ch/Ff 2097152/T(days)/Opt[(Mon)(Tue)(Wed)]/V[(Mon)(Wed)]/I[0 2]/Rect[10 260 90 300]>>',
        '<</Type/Annot/Subtype/Widget/FT/Ch/Ff 131072/T(host)/Opt[[(a)(Cloud)][(b)(Own server)]]/V(b)/Rect[10 310 90 330]>>',
        '<</Type/Annot/Subtype/Widget/FT/Ch/Ff 393216/T(city)/Opt[(Rome)]/V(Oslo)/Rect[10 340 90 360]>>',
    ]
    data, starts = b'%PDF-1.7\n', []
    for number, part in enumerate(parts, 1):
        starts.append(len(data))
        data += f'{number} 0 obj\n{part}\nendobj\n'.encode('latin-1')
    table = f'xref\n0 {len(parts) + 1}\n0000000000 65535 f \n' + ''.join(f'{at:010} 00000 n \n' for at in starts)
    path.write_bytes(data + f'{table}trailer<</Size {len(parts) + 1}/Root 1 0 R>>\nstartxref\n{len(data)}\n%%EOF'.encode())


def add_parts(path, parts):
    with zipfile.ZipFile(path, 'a') as archive:
        for name, body in parts.items():
            archive.writestr(name, body)


def self_test():
    """Build one small file per format, read it back, and check that nothing in it went missing."""
    import docx
    import openpyxl
    import pptx
    from docx.oxml import parse_xml
    from openpyxl.cell.rich_text import CellRichText, TextBlock
    from openpyxl.cell.text import InlineFont
    from openpyxl.styles import Font
    from PIL import Image, ImageDraw
    from pptx.oxml import parse_xml as pptx_xml
    from pptx.util import Inches

    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    thai = 'ผู้รับจ้างต้องจัดทำระบบ น้ำหนัก ที่ปรึกษา'
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        picture = root / 'scan.png'
        image = Image.new('RGB', (600, 800), 'white')
        ImageDraw.Draw(image).rectangle((50, 50, 400, 300), fill='black')
        image.save(picture)
        image.save(root / 'scan.pdf')  # a page that is only a picture

        make_mixed_pdf(root / 'mixed.pdf')  # normal text, one small picture that carries a condition, one repeated logo

        word = docx.Document()
        word.add_paragraph(thai)
        table = word.add_table(rows=2, cols=2)
        table.cell(1, 1).text = 'รองรับ 500 คน'
        word.element.body.insert(1, parse_xml(
            f'<w:p {ns}><w:ins w:id="1" w:author="a"><w:r><w:t>เพิ่มทีหลัง</w:t></w:r></w:ins>'
            f'<w:del w:id="2" w:author="a"><w:r><w:delText>ถูกลบ</w:delText></w:r></w:del></w:p>'))
        word.element.body.insert(2, parse_xml(
            f'<w:sdt {ns}><w:sdtContent><w:p><w:r><w:t>ในกล่องควบคุม</w:t></w:r></w:p></w:sdtContent></w:sdt>'))
        word.sections[0].header.paragraphs[0].text = 'ฉบับร่าง 2'
        word.sections[0].different_first_page_header_footer = True
        word.sections[0].first_page_header.paragraphs[0].text = 'ยกเลิกฉบับก่อนหน้า'
        word.sections[0].first_page_footer.paragraphs[0].text = 'ส่งมอบใน 30 วัน'
        word.settings.odd_and_even_pages_header_footer = True
        word.sections[0].even_page_footer.paragraphs[0].text = 'หน้าคู่'
        word.add_picture(str(picture))
        m = 'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
        for number, body in enumerate((
                '<w:r><w:t>ISO 27001</w:t><w:noBreakHyphen/><w:t>2 ฉบับ</w:t><w:softHyphen/><w:t>ใหม่</w:t></w:r>',
                '<w:r><w:t>ถูกต้อง </w:t><w:sym w:font="Symbol" w:char="F0B3"/><w:t> 95 </w:t>'
                '<w:sym w:font="Wingdings" w:char="F0FE"/><w:sym w:font="Webdings" w:char="F021"/></w:r>',
                '<w:r><w:t>ส่งใน </w:t></w:r><w:r><w:rPr><w:strike/></w:rPr><w:t>30</w:t></w:r><w:r><w:rPr><w:strike w:val="0"/>'
                '</w:rPr><w:t> 45 วัน</w:t></w:r>',
                '<w:r><w:t>จำนวน 10</w:t></w:r><w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>6</w:t></w:r>',
                '<m:oMath><m:r><m:t>F</m:t></m:r><m:r><m:t>=</m:t></m:r><m:f><m:num><m:r><m:t>2P</m:t></m:r></m:num>'
                '<m:den><m:r><m:t>P+R</m:t></m:r></m:den></m:f></m:oMath>',
                '<w:r><w:sym w:font="Wingdings 2" w:char="F06C"/></w:r>'
                '<w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox><w:default w:val="0"/><w:checked/></w:checkBox></w:ffData>'
                '</w:fldChar></w:r><w:r><w:t> รวมอบรม </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:checkBox>'
                '<w:default w:val="0"/></w:checkBox></w:ffData></w:fldChar></w:r><w:r><w:t> รวมเครื่อง</w:t></w:r>',
                '<w:r><w:rPr><w:rFonts w:ascii="Wingdings"/></w:rPr><w:t>o x</w:t></w:r><w:r><w:rPr><w:rFonts w:ascii="Symbol"/>'
                '</w:rPr><w:t> a 10</w:t></w:r><w:r><w:fldChar w:fldCharType="begin"><w:ffData><w:ddList><w:default w:val="1"/>'
                '<w:listEntry w:val="30 วัน"/><w:listEntry w:val=" 45 วัน"/></w:ddList></w:ffData></w:fldChar></w:r>'), 4):
            word.element.body.insert(number, parse_xml(f'<w:p {ns} {m}>{body}</w:p>'))
        word.save(root / 'a.docx')
        art = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'
        add_parts(root / 'a.docx', {
            'word/diagrams/data1.xml': f'<d {art}><a:p><a:r><a:t>ยื่น</a:t></a:r><a:r><a:t>คำขอ</a:t></a:r></a:p><a:p><a:r><a:t>'
                                       'อนุมัติ</a:t></a:r></a:p></d>',
            'word/charts/chart1.xml': f'<c {art} xmlns:c="urn:c"><a:p><a:r><a:t>คำขอต่อปี</a:t></a:r></a:p><c:v>634</c:v></c>',
            'word/charts/_rels/chart1.xml.rels': '<r Target="../embeddings/chart.xlsx"/>',
            'word/charts/chart2.xml': '<c/>', 'word/embeddings/chart.xlsx': 'x',
            'word/embeddings/annex.xlsx': 'x', 'word/embeddings/oleObject1.bin': 'x'})

        book = openpyxl.Workbook()
        book.active.title = 'ราคา'
        book.active['B4'] = 'ค่าบริการ'
        book.active['B5'] = '=1+1'
        book.active['B6'] = 500
        book.active['B6'].font = Font(strike=True)
        book.active['B7'] = CellRichText('รับประกัน ', TextBlock(InlineFont(strike=True), '1'), ' 2 ปี')
        book.active['B8'] = 0.1
        book.active['B8'].number_format = '0.00%'
        book.active['B9'] = CellRichText('จำนวน 10', TextBlock(InlineFont(vertAlign='superscript'), '6'))
        book.active['B10'] = 'ถูกต้อง \uf0b3 95'
        for place, value, kind in (('C1', 10, '0"%"'), ('C2', 7.5, '0.0\\%'), ('C3', -0.07, '0;-0%'), ('C4', 0.07, '0;-0%'),
                                   ('D1', 0.07, '[=0]"-";0%'), ('D2', 0.25, '[>=1]0.0;0%'), ('D3', 5, '[<1]0%;0.0'),
                                   ('D4', 3, '0"% ต่อปี"'), ('D5', -0.5, '0%;@'), ('D6', 0.5, '[Red][<0]0;[<1]0%;0.0')):
            book.active[place], book.active[place].number_format = value, kind
        for place, value, name in (('C5', 'P R £ k', 'Wingdings 2'), ('C6', 'o x', 'Wingdings'), ('C7', 'a', 'Webdings'),
                                   ('C8', '[10] {a|b}', 'Symbol'), ('C9', 'a', 'Marlett')):
            book.active[place], book.active[place].font = value, Font(name=name)
        book.active.row_dimensions[8].hidden = True
        book.create_sheet('ซ่อน').sheet_state = 'hidden'
        book.save(root / 'a.xlsx')
        add_parts(root / 'a.xlsx', {'xl/drawings/drawing9.xml': f'<d {art}><a:p><a:r><a:t>ราคานี้ไม่รวมภาษี</a:t></a:r></a:p></d>'})

        deck = pptx.Presentation()
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = thai
        group = slide.shapes.add_group_shape()
        group.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame.text = 'ในกลุ่ม'
        frame = slide.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame
        for words, mark in (('ส่งงวดที่ ', None), ('3', 'sngStrike'), ('4', 'noStrike')):
            run = frame.paragraphs[0].add_run()
            run.text = words
            if mark:
                run._r.get_or_add_rPr().set('strike', mark)
        frame = slide.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text_frame
        a = 'http://schemas.openxmlformats.org/drawingml/2006/main'
        frame.paragraphs[0]._p.append(pptx_xml(
            f'<a:r xmlns:a="{a}"><a:rPr strike="sngStrike"/><a:t>จ่าย 30</a:t></a:r>'))
        for body in ('<a:br xmlns:a="{}"/>', '<a:r xmlns:a="{}"><a:t>45 วัน 10</a:t></a:r>',
                     '<a:r xmlns:a="{}"><a:rPr baseline="30000"/><a:t>6</a:t></a:r>',
                     '<a:r xmlns:a="{}"><a:rPr><a:sym typeface="Symbol"/></a:rPr><a:t> \uf0b3</a:t></a:r>',
                     # PowerPoint leaves this mark on the words after an arrow. It is only the font of symbols
                     '<a:r xmlns:a="{}"><a:rPr><a:sym typeface="Wingdings"/></a:rPr><a:t>\uf0e0 deliver in 45 days, no overtime\xe0</a:t></a:r>',
                     '<a:r xmlns:a="{}"><a:rPr><a:latin typeface="Wingdings"/><a:sym typeface="Wingdings"/></a:rPr><a:t>o</a:t></a:r>'):
            frame.paragraphs[0]._p.append(pptx_xml(body.format(a)))
        slide.shapes._spTree.append(pptx_xml(
            f'<mc:AlternateContent xmlns:mc="{MC[1:-1]}" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            f'xmlns:a="{a}" xmlns:m="{M[1:-1]}"><mc:Choice Requires="a14"><p:sp><p:txBody><a:p><a:r><a:t>สูตร </a:t></a:r>'
            '<m:oMath><m:r><m:t>x=2</m:t></m:r></m:oMath></a:p></p:txBody></p:sp></mc:Choice><mc:Fallback/></mc:AlternateContent>'))
        slide.notes_slide.notes_text_frame.text = 'โน้ตผู้พูด'
        deck.save(root / 'a.pptx')
        add_parts(root / 'a.pptx', {'ppt/media/media1.mp4': 'x', 'ppt/comments/comment1.xml': '<p:c xmlns:p="urn:p"><p:text>ตัดออกจากเฟสแรก</p:text></p:c>'})
        docx.Document().save(root / 'blank.docx')
        make_marked_pdf(root / 'marked.pdf')

        (root / 'chat.md').write_text(f'หัวข้อ\n\n{thai}\n', encoding='utf-8')
        (root / 'old.txt').write_bytes('ภาษาไทยเก่า'.encode('cp874'))
        (root / 'bad.pdf').write_bytes(b'not a pdf')
        (root / 'old.doc').write_bytes(b'\xd0\xcf')

        run = root / 'run'
        names = ['a.docx', 'a.xlsx', 'a.pptx', 'chat.md', 'old.txt', 'scan.pdf', 'bad.pdf', 'old.doc', 'mixed.pdf',
                 'marked.pdf', 'blank.docx']
        broken = extract(run, [root / n for n in names])
        again = extract(run, [root / 'a.docx'])
        sources = json.loads((run / 'private/sources.json').read_text(encoding='utf-8'))
        got = {}
        for source, name in zip(sources, names):
            for u in json.loads((run / 'private' / source['text']).read_text(encoding='utf-8')):
                got[name, u['locator']] = u
        want = {
            ('a.docx', 'para1'): thai, ('a.docx', 'para2'): 'เพิ่มทีหลัง', ('a.docx', 'para3'): 'ในกล่องควบคุม',
            ('a.docx', 't1.r2.c2'): 'รองรับ 500 คน', ('a.docx', 'hdr1.para1'): 'ฉบับร่าง 2',
            ('a.docx', 'hdr1-first.para1'): 'ยกเลิกฉบับก่อนหน้า', ('a.docx', 'ftr1-first.para1'): 'ส่งมอบใน 30 วัน',
            ('a.docx', 'ftr1-even.para1'): 'หน้าคู่',
            ('a.xlsx', 'ราคา!B4'): 'ค่าบริการ', ('a.xlsx', 'ราคา!B5'): '=1+1',
            ('a.pptx', 's1.sh1'): thai, ('a.pptx', 's1.sh2.1'): 'ในกลุ่ม', ('a.pptx', 's1.notes'): 'โน้ตผู้พูด',
            ('chat.md', 'L3'): thai, ('old.txt', 'L1'): 'ภาษาไทยเก่า',
            ('a.docx', 'para4'): 'ISO 27001-2 ฉบับใหม่', ('a.docx', 'para5'): 'ถูกต้อง ≥ 95 ☑[?]',
            ('a.docx', 'para6'): 'ส่งใน ~~30~~ 45 วัน', ('a.docx', 'para7'): 'จำนวน 10^6',
            ('a.docx', 'para8'): 'F=(2P)/(P+R)', ('a.xlsx', 'ราคา!B6'): '~~500~~',
            ('a.xlsx', 'ราคา!B7'): 'รับประกัน ~~1~~ 2 ปี', ('a.pptx', 's1.sh3'): 'ส่งงวดที่ ~~3~~4',
            ('a.docx', 'diagram1'): 'ยื่นคำขอ\nอนุมัติ', ('a.docx', 'chart1'): 'คำขอต่อปี\n634',
            ('a.xlsx', 'drawing1'): 'ราคานี้ไม่รวมภาษี', ('a.pptx', 'comment1'): 'ตัดออกจากเฟสแรก',
            ('marked.pdf', 'p1.note1'): 'เปลี่ยนเป็น 45 วัน', ('marked.pdf', 'p1.note2'): 'Not in phase one',
            ('marked.pdf', 'p1.note3'): 'budget: 4500000', ('marked.pdf', 'p1.note4'): 'thirty days',
            ('marked.pdf', 'p1.note5'): '☑ hosting included', ('marked.pdf', 'p1.note6'): '☐ training included',
            ('marked.pdf', 'p1.note7'): 'days: Mon, Wed', ('marked.pdf', 'p1.note8'): 'host: Own server',
            ('marked.pdf', 'p1.note9'): 'city: Oslo', ('marked.pdf', 'p1.note10'): 'plan: B', ('marked.pdf', 'p1'): 'Delivery takes place within thirty days≥95',
            ('a.docx', 'para10'): '☐ ☒ α 10 45 วัน', ('a.xlsx', 'ราคา!C1'): '10%', ('a.xlsx', 'ราคา!C2'): '7.5%',
            ('a.xlsx', 'ราคา!C3'): '-7%', ('a.xlsx', 'ราคา!C4'): '0.07', ('a.xlsx', 'ราคา!C5'): '✓ ☑ ☐ [?]',
            ('a.xlsx', 'ราคา!C6'): '☐ ☒', ('a.xlsx', 'ราคา!C7'): '✓', ('a.xlsx', 'ราคา!C8'): '[10] {α|β}', ('a.xlsx', 'ราคา!C9'): '✓',
            ('a.xlsx', 'ราคา!D1'): '7%', ('a.xlsx', 'ราคา!D2'): '25%', ('a.xlsx', 'ราคา!D3'): '5', ('a.xlsx', 'ราคา!D4'): '3%',
            ('a.xlsx', 'ราคา!D5'): '-50%', ('a.xlsx', 'ราคา!D6'): '50%',
            ('a.docx', 'para9'): '[?]☑ รวมอบรม ☐ รวมเครื่อง', ('a.xlsx', 'ราคา!B8'): '10%',
            ('a.xlsx', 'ราคา!B9'): 'จำนวน 10^6', ('a.xlsx', 'ราคา!B10'): 'ถูกต้อง ≥ 95',
            ('a.pptx', 's1.sh4'): '~~จ่าย 30~~\n45 วัน 10^6 ≥→ deliver in 45 days, no overtime→☐', ('a.pptx', 's1.alt1'): 'สูตร x=2',
        }
        problems = [f'{key}: got {got.get(key)}' for key, text in want.items() if got.get(key, {}).get('text') != text]
        notes = {name: ' '.join(source['notes']) for source, name in zip(sources, names)}
        for name, word in (('a.docx', 'struck out'), ('a.docx', 'symbol'), ('a.docx', 'formula'), ('a.xlsx', 'struck out'),
                           ('a.pptx', 'struck out'), ('a.xlsx', 'hidden rows'), ('a.pptx', 'formula')):
            if word not in notes[name]:
                problems.append(f'{name}: no note about "{word}", got {notes[name]}')
        if ('marked.pdf', 'p1.note11') in got or len([key for key in got if key[0] == 'a.docx' and 'file' in key[1]]) != 2:
            problems.append('an empty field, a link or the workbook of a chart was reported')
        pictures = [key[1] for key in got if key[0] == 'mixed.pdf' and '.img' in key[1]]
        if pictures != ['p1.img', 'p2.img', 'p3.img']:
            problems.append(f'expected the logo once and each of the two conditions once, got {pictures}')
        marks = got.get(('marked.pdf', 'p1.marks'), {}).get('reason', '')
        if 'strikeout' not in marks or 'line' not in marks.split('hand: ')[-1].replace('strikeout', ''):
            problems.append(f'marks on the page: {marks}')
        if '[p1.note4] (strikeout) thirty days' not in (run / 'private/text/D10.txt').read_text(encoding='utf-8'):
            problems.append('the readable copy does not say that a sentence was struck out')
        filled = (run / 'private' / got['marked.pdf', 'p1.marks']['image']).read_bytes()
        if draw(run, 'D10', ['p1']) or (run / 'private/images/D10-p1.png').read_bytes() != filled:
            problems.append('--page draws a form without what was filled in')
        for key, status in {('scan.pdf', 'p1'): 'look', ('a.docx', 'img1'): 'look',
                            ('mixed.pdf', 'p2'): 'text', ('mixed.pdf', 'p2.img'): 'look',
                            ('marked.pdf', 'p1.marks'): 'look', ('a.docx', 'chart2'): 'failed',
                            ('a.docx', 'file1'): 'look', ('a.docx', 'file2'): 'failed', ('blank.docx', 'all'): 'failed',
                            ('marked.pdf', 'file1'): 'look', ('a.pptx', 'media1'): 'failed',
                            ('bad.pdf', 'all'): 'failed', ('old.doc', 'all'): 'failed'}.items():
            u = got.get(key, {})
            if u.get('status') != status:
                problems.append(f'{key}: expected {status}, got {u}')
            elif status == 'look' and not (run / 'private' / (u.get('image') or u['file'])).stat().st_size:
                problems.append(f'{key}: nothing written to look at')
        if f'[L3] {thai}' not in (run / 'private/text/D4.txt').read_text(encoding='utf-8'):
            problems.append('the readable copy lacks a locator')
        if draw(run, 'D9', ['p3']) or not (run / 'private/images/D9-p3.png').exists() or not draw(run, 'D9', ['p9']):
            problems.append('--page does not draw a text page, or accepts one that does not exist')
        if broken != 2 or again != 0 or len(sources) != len(names):
            problems.append(f'broken={broken} again={again} sources={len(sources)}')
        if odd_share('\ue001\ue002กข') <= ODD_SHARE or odd_share(thai) > ODD_SHARE:
            problems.append('broken characters are not told apart from Thai')
        if 'ผู\uf70bรับจ\uf70bาง ไม\uf70a \uf718\uf71a'.translate(OLD_THAI) != 'ผู้รับจ้าง ไม่ \u0e38\u0e3a':
            problems.append('old Thai font codes are not mapped to normal characters')
    for problem in problems:
        print('PROBLEM', problem)
    print(f'extract self-test: {"FAILED" if problems else "ok"}, {len(want)} texts in {len(names)} files')
    return 1 if problems else 0


def draw(run, sid, locators):
    """Draw text pages too, so that a diagram on them can be seen and cited as a picture."""
    import pypdfium2 as pdfium

    private = run / 'private'
    sources = json.loads((private / 'sources.json').read_text(encoding='utf-8'))
    source = next((s for s in sources if s['id'] == sid), None)
    if not source or not source['original'].endswith('.pdf'):
        print(f'FAILED {sid} is not a PDF in this run')
        return 1
    text = private / source['text']
    units, missing = json.loads(text.read_text(encoding='utf-8')), 0
    pdf = pdfium.PdfDocument(str(private / source['original']))
    if pdf.get_formtype():
        pdf.init_forms()  # or the page is drawn without what was filled in
    for locator in locators:
        found = next((u for u in units if u['locator'] == locator and re.fullmatch(r'p\d+', locator)), None)
        if not found:
            print(f'FAILED {sid} has no page {locator}')
            missing += 1
            continue
        found['image'] = f'images/{sid}-{locator}.png'
        pdf[int(locator[1:]) - 1].render(scale=RENDER_SCALE).to_pil().save(private / found['image'])
        print(private / found['image'])
    pdf.close()
    body = json.dumps(units, ensure_ascii=False, indent=1)
    text.write_text(body, encoding='utf-8')
    source['text_sha256'] = sha256(body.encode('utf-8'))
    (private / 'sources.json').write_text(json.dumps(sources, ensure_ascii=False, indent=1), encoding='utf-8')
    return 1 if missing else 0


def main(argv):
    if argv == ['--self-test']:
        return self_test()
    if len(argv) >= 4 and argv[0] == '--page':
        return draw(Path(argv[1]), argv[2], argv[3:])
    if len(argv) < 2 or argv[0].startswith('-'):
        print(__doc__)
        return 2
    return 1 if extract(Path(argv[0]), [Path(a) for a in argv[1:]]) else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
