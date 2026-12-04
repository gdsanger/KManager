"""
Utility functions for auftragsverwaltung app.
"""

import html
import re

import bleach
import markdown


def sanitize_html(html_content):
    """
    Sanitize HTML content using allowlist approach for Textbausteine.
    
    Allowed tags: p, br, strong, em, u, ul, ol, li, a, h1, h2, h3,
                  table, thead, tbody, tfoot, tr, th, td
    Allowed attributes: a[href, target, rel], td/th[colspan, rowspan]
    
    Args:
        html_content (str): Raw HTML content to sanitize
        
    Returns:
        str: Sanitized HTML content
    """
    # Define allowed HTML tags (MVP allowlist)
    allowed_tags = [
        'p', 'br', 'strong', 'em', 'u',
        'ul', 'ol', 'li', 'a', 'h1', 'h2', 'h3',
        'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td',
    ]
    
    # Define allowed attributes for specific tags
    allowed_attributes = {
        'a': ['href', 'target', 'rel'],
        'td': ['colspan', 'rowspan'],
        'th': ['colspan', 'rowspan'],
    }
    
    # Sanitize the HTML content
    sanitized = bleach.clean(
        html_content,
        tags=allowed_tags,
        attributes=allowed_attributes,
        strip=True  # Remove disallowed tags instead of escaping
    )
    
    return sanitized


# ---------------------------------------------------------------------------
# Kopf-/Fußtexte: eingefügten HTML- bzw. Markdown-Quelltext rendern
# ---------------------------------------------------------------------------

# Tags, die der Quill-Editor für reinen (unformatierten) Text erzeugt.
_PLAIN_QUILL_TAG_RE = re.compile(r'</?(?:p|br)\b[^<>]*>', re.IGNORECASE)
_ANY_TAG_RE = re.compile(r'<[^<>]+>')

# Ein echter HTML-Tag im (entschlüsselten) Quelltext.
_HTML_SOURCE_RE = re.compile(
    r'</?(?:p|br|b|strong|i|em|u|ul|ol|li|a|h[1-6]|div|span'
    r'|table|thead|tbody|tfoot|tr|th|td)\b[^<>]*>',
    re.IGNORECASE,
)

# Typische Markdown-Konstrukte (bewusst konservativ).
_MARKDOWN_RES = [
    re.compile(r'^\s{0,3}#{1,6}\s+\S', re.MULTILINE),          # # Überschrift
    re.compile(r'\*\*[^*\n]+\*\*'),                            # **fett**
    re.compile(r'__[^_\n]+__'),                                  # __fett__
    re.compile(r'\[[^\]\n]+\]\([^)\s]+\)'),                   # [Link](url)
    re.compile(r'^\s*[-*+]\s+\S', re.MULTILINE),                # - Aufzählung
    re.compile(r'^\s*\d+\.\s+\S', re.MULTILINE),               # 1. Aufzählung
    re.compile(r'^ {0,3}\|?[ :]*-{3,}[ :]*\|', re.MULTILINE),     # |---|---| Tabelle
]

# Obergrenze für die Quelltext-Erkennung (Schutz vor teuren Regex-Läufen).
MAX_RICH_TEXT_LENGTH = 50_000

# Script-/Style-Blöcke samt Inhalt entfernen (bleach würde den Inhalt als
# Text stehen lassen). Bewusst ohne Regex, damit die Laufzeit linear bleibt.
_DANGEROUS_BLOCK_TAGS = ('script', 'style')


def _remove_dangerous_blocks(text):
    """Entfernt ``<script>…</script>`` und ``<style>…</style>`` inkl. Inhalt."""
    lower = text.lower()
    parts = []
    pos = 0
    while True:
        # Nächsten öffnenden script/style-Tag suchen
        candidates = [
            (idx, tag) for tag in _DANGEROUS_BLOCK_TAGS
            if (idx := lower.find('<' + tag, pos)) != -1
        ]
        if not candidates:
            parts.append(text[pos:])
            break
        idx, tag = min(candidates)
        parts.append(text[pos:idx])
        close = lower.find('</' + tag, idx)
        if close == -1:
            # Nicht geschlossen: Rest verwerfen
            break
        close_end = lower.find('>', close)
        pos = len(text) if close_end == -1 else close_end + 1
    return ''.join(parts)


# Quill-/Browser-Varianten auf die erlaubten Tags abbilden.
_TAG_ALIASES = [
    (re.compile(r'<(/?)b(\s[^<>]*)?>', re.IGNORECASE), r'<\1strong>'),
    (re.compile(r'<(/?)i(\s[^<>]*)?>', re.IGNORECASE), r'<\1em>'),
    (re.compile(r'<(/?)h[4-6](\s[^<>]*)?>', re.IGNORECASE), r'<\1h3>'),
]


# Tabellen auf die Struktur bringen, die der Quill-Editor (Table-Modul) erhält:
# nur table > tbody > tr > td. thead/tfoot entfallen, th wird zu fettem td.
_TABLE_SECTION_RE = re.compile(r'</?(?:thead|tbody|tfoot)\b[^<>]*>', re.IGNORECASE)
_TH_OPEN_RE = re.compile(r'<th(\s[^<>]*)?>', re.IGNORECASE)
_TH_CLOSE_RE = re.compile(r'</th\s*>', re.IGNORECASE)
_TABLE_OPEN_RE = re.compile(r'<table\b[^<>]*>', re.IGNORECASE)
_TABLE_CLOSE_RE = re.compile(r'</table\s*>', re.IGNORECASE)
_TABLE_WS_RE = re.compile(
    r'>\s+<(?=/?(?:table|tbody|tr|td)\b)', re.IGNORECASE
)


def _normalize_tables(html_content):
    """
    Vereinfacht Tabellen so, dass Quill sie beim erneuten Laden nicht verwirft.

    Quill kennt keine ``thead``/``th``; Kopfzeilen würden sonst beim nächsten
    Speichern verloren gehen. Sie werden daher zu normalen Zeilen mit fettem
    Inhalt.
    """
    if '<table' not in html_content.lower():
        return html_content
    result = _TABLE_SECTION_RE.sub('', html_content)
    result = _TH_OPEN_RE.sub(lambda m: '<td%s><strong>' % (m.group(1) or ''), result)
    result = _TH_CLOSE_RE.sub('</strong></td>', result)
    result = _TABLE_OPEN_RE.sub('<table><tbody>', result)
    result = _TABLE_CLOSE_RE.sub('</tbody></table>', result)
    result = _TABLE_WS_RE.sub('><', result)
    result = re.sub(r'</table>[ \t\r\n]+<', '</table><', result)
    return _add_quill_row_ids(result)


def _add_quill_row_ids(html_content):
    """
    Ergänzt ``data-row`` an jeder Zelle. Das Quill-Table-Modul erkennt Zeilen
    ausschließlich darüber; ohne das Attribut fasst es alle Zellen in einer
    Zeile zusammen. Erwartet bereits sanitiztes HTML (``<tr>`` ohne Attribute).
    """
    parts = html_content.split('<tr>')
    for index in range(1, len(parts)):
        row, sep, rest = parts[index].partition('</tr>')
        row = re.sub(r'<td(?=[\s>])', '<td data-row="row-%d"' % index, row)
        parts[index] = row + sep + rest
    return '<tr>'.join(parts)


def _quill_plain_text(html_content):
    """
    Liefert den Klartext eines Quill-Inhalts, sofern dieser nur aus
    unformatierten Absätzen besteht (``<p>``/``<br>``). Andernfalls ``None``.

    Quill legt eingefügten Quelltext als Text ab, d. h. ``<strong>`` wird zu
    ``&lt;strong&gt;`` und jede Zeile zu einem eigenen ``<p>``.
    """
    without_plain_tags = _PLAIN_QUILL_TAG_RE.sub('', html_content)
    if _ANY_TAG_RE.search(without_plain_tags):
        # Enthält bereits echte Formatierung (fett, Listen, Links, ...).
        return None

    text = re.sub(r'<p\b[^<>]*>\s*<br\s*/?>\s*</p>', '\n', html_content,
                  flags=re.IGNORECASE)  # leere Quill-Zeile
    text = re.sub(r'<br\s*/?>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'</p\s*>', '\n', text, flags=re.IGNORECASE)
    text = re.sub(r'<p\b[^<>]*>', '', text, flags=re.IGNORECASE)
    text = html.unescape(text).replace('\xa0', ' ')
    return text.strip('\n')


_MD_TABLE_SEPARATOR_RE = re.compile(r'^ {0,3}\|?[ :]*-{3,}[ :]*\|')


def _separate_markdown_tables(text):
    """
    Fügt vor Markdown-Tabellen eine Leerzeile ein, falls keine vorhanden ist.
    Python-Markdown erkennt Tabellen sonst nicht (z. B. direkt nach einer
    Überschriftszeile wie „Bankverbindung:“).
    """
    lines = text.split('\n')
    result = []
    for index, line in enumerate(lines):
        is_header = (
            '|' in line
            and index + 1 < len(lines)
            and _MD_TABLE_SEPARATOR_RE.match(lines[index + 1])
        )
        if is_header and result and result[-1].strip():
            result.append('')
        result.append(line)
    return '\n'.join(result)


def looks_like_markdown(text):
    """Heuristik: enthält der Text typische Markdown-Syntax?"""
    return any(pattern.search(text) for pattern in _MARKDOWN_RES)


def render_rich_text(content):
    """
    Bereitet Kopf-/Fußtexte und Textbausteine für Anzeige und Druck auf.

    - Bereits formatierter Quill-Inhalt bleibt unverändert (nur sanitized).
    - Wurde HTML-Quelltext als Text eingefügt, wird er als HTML interpretiert.
    - Wurde Markdown eingefügt, wird es nach HTML konvertiert.
    - Reiner Text bleibt reiner Text (Zeilenumbrüche bleiben erhalten).

    Das Ergebnis ist immer über :func:`sanitize_html` abgesichert.
    """
    if not content or not content.strip():
        return ''

    if len(content) > MAX_RICH_TEXT_LENGTH:
        # Ungewöhnlich lang: keine Quelltext-Erkennung, nur absichern.
        return _normalize_tables(sanitize_html(content)).strip()

    plain = _quill_plain_text(content)
    if plain is None:
        # Bereits HTML aus dem Editor (formatiert) oder Roh-HTML ohne Quill.
        source = content
    elif _HTML_SOURCE_RE.search(plain):
        # Eingefügter HTML-Quelltext.
        source = _remove_dangerous_blocks(plain)
        for pattern, replacement in _TAG_ALIASES:
            source = pattern.sub(replacement, source)
    elif looks_like_markdown(plain):
        source = markdown.markdown(
            _separate_markdown_tables(plain),
            extensions=['nl2br', 'sane_lists', 'tables'],
            output_format='html',
        )
    else:
        # Reiner Text: Quill-HTML unverändert lassen.
        source = content

    sanitized = sanitize_html(_remove_dangerous_blocks(source))
    return _normalize_tables(sanitized).strip()
