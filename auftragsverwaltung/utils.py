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
    
    Allowed tags: p, br, strong, em, u, ul, ol, li, a, h1, h2, h3
    Allowed attributes: a[href, target, rel]
    
    Args:
        html_content (str): Raw HTML content to sanitize
        
    Returns:
        str: Sanitized HTML content
    """
    # Define allowed HTML tags (MVP allowlist)
    allowed_tags = [
        'p', 'br', 'strong', 'em', 'u',
        'ul', 'ol', 'li', 'a', 'h1', 'h2', 'h3'
    ]
    
    # Define allowed attributes for specific tags
    allowed_attributes = {
        'a': ['href', 'target', 'rel']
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
    r'</?(?:p|br|b|strong|i|em|u|ul|ol|li|a|h[1-6]|div|span)\b[^<>]*>',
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
        return sanitize_html(content).strip()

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
            plain,
            extensions=['nl2br', 'sane_lists'],
            output_format='html',
        )
    else:
        # Reiner Text: Quill-HTML unverändert lassen.
        source = content

    return sanitize_html(_remove_dangerous_blocks(source)).strip()
