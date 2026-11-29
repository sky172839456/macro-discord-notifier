"""Complete private-source excerpts, never a character-cut release/CLI fragment."""
from html.parser import HTMLParser
import html
import re

VERSION = 6
RELEASE_SOURCES = {'Claude Code Releases', 'Claude Platform Updates'}
# Exchange lead/footer lines repeated on every announcement are not this event's
# content (2026-11-20/11-24 Binance cards showed only the first two; 11-25 bStocks
# card still led with "Terms and conditions apply."). A legal "Disclaimer:" section
# ends the scan; event-specific limits stay in the content.
BOILERPLATE = re.compile(
    r'This is a general announcement\.?'
    r'|Products and services referred to here may not be available in your region\.?'
    r'|(?:Terms (?:and|&) conditions|T&Cs?) apply\.?'
    r'|There may be discrepancies between this original content in English and any translated versions\.?'
    r'|Please refer to the original English version for the most accurate information\b.*'
    r'|Thank you for your support[.!]?'
    r'|[\w.&-]+ Team(?: \d{4}-\d{2}-\d{2})?'
    r'|This information should not be construed as financial or investment advice\.?', re.I)
DISCLAIMER = re.compile(r'(?:[\w.&-]+ Team(?: \d{4}-\d{2}-\d{2})? )?(?:Disclaimers?|Risk Warning):', re.I)
# A service claim stated without exception ("fully lifted", "restored all withdrawals",
# "completes withdrawal recovery") versus the limit that belongs to it (2026-11-27:
# "a small number of networks remain paused for unrelated maintenance").
ABSOLUTE_SCOPE = re.compile(
    r'\b(?:restor\w*|resum\w*|reopen\w*|lift\w*)\s+(?:\S+\s+){0,2}?(?:all|every)\s+(?:\S+\s+){0,2}?(?:withdrawals?|deposits?|services?|networks?|chains?|trading)\b'
    r'|\b(?:all|every)\s+(?:\S+\s+){0,2}?(?:withdrawals?|deposits?|services?|networks?|chains?|trading)\s+(?:\S+\s+){0,3}?(?:restor\w*|resum\w*|reopen\w*|lifted|back online)'
    r'|\b(?:fully|completely|entirely)\s+(?:\S+\s+){0,2}?(?:lift\w*|restor\w*|resum\w*|reopen\w*)'
    r'|\bcomplet\w*\s+(?:its\s+|the\s+)?(?:withdrawal|deposit|service)s?\s+recovery\b'
    r'|\b(?:withdrawal|deposit|service)s?\s+recovery\s+(?:work\s+)?(?:is\s+|has been\s+)?complet\w*'
    r'|\b(?:suspensions?|halts?|pauses?)\s+(?:is|are)\s+(?:now\s+)?over\b', re.I)
SCOPE_QUALIFIER = re.compile(
    r'\b(?:though|although|except|excluding|apart from|other than|with the exception of|nearly all|almost all|separately'
    r'|a (?:small |limited |very small )?(?:number|handful) of|a few (?:networks?|chains?|tokens?|assets?|services?)'
    r'|(?:remain(?:s|ed|ing)?|still)\s+(?:temporarily\s+)?(?:paused|suspended|halted|closed|unavailable|offline|affected)'
    r'|temporarily (?:paused|suspended|halted|unavailable))\b', re.I)


class ReleaseList(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.parts = []
        self.current = []
        self.feed(value)
    def handle_starttag(self, tag, attrs):
        if tag == 'li':
            if self.depth == 0:
                self.current = []
            self.depth += 1
        elif self.depth and tag == 'code':
            # Keep source code boundaries for the shared literal-copy contract.
            self.current.append('`')
        elif self.depth and tag in ('p', 'br'):
            self.current.append(' ')
    def handle_endtag(self, tag):
        if tag == 'code' and self.depth:
            self.current.append('`')
        elif tag == 'li' and self.depth:
            self.depth -= 1
            if not self.depth:
                # CLI metavariables are text, not HTML tags or member mentions.
                text = ''.join(self.current).replace('<', '〈').replace('>', '〉')
                text = re.sub(r'\s+', ' ', text).strip()
                if text:
                    self.parts.append(text)
    def handle_data(self, value):
        if self.depth:
            self.current.append(value)


def release_parts(value):
    return ReleaseList(value).parts[:12]


def release_title(row):
    title = str(row.get('title') or '')
    match = re.fullmatch(r'Claude Code\s+(v\d+\.\d+\.\d+(?:[-.][A-Za-z0-9]+)*)',title)
    if row.get('source')=='Claude Code Releases' and match:
        return 'Claude Code 版本更新 '+match[1]
    return None


def excerpt_parts(row):
    from news_auto_recovery import source_sentences
    parts = row.get('summary_parts')
    if not isinstance(parts, list):
        parts = [str(row.get('summary') or '')]
    found = []
    for part in parts:
        # The provider limit is in UTF-8 bytes. Split only at whole sentences;
        # never trim a negation, unit, command or another release bullet.
        # Scan a bounded number of sentences so generic boilerplate cannot
        # take both slots; boilerplate-only text yields nothing (held).
        for sentence in source_sentences(str(part), count=12):
            if DISCLAIMER.match(sentence):
                break
            if BOILERPLATE.fullmatch(sentence):
                continue
            if sentence and len(sentence.encode('utf-8')) <= 450:
                found.append(sentence)
    return keep_scope_limit(found[:2], found[2:5])


def keep_scope_limit(selected, following):
    """Keep the limit sentence that follows an unqualified service claim.

    The official 2026-11-26 Binance notice reads "...fully lifted." / "Thank you..." /
    "Withdrawals for a small number of networks are temporarily paused...": the
    first two alone would state the recovery without its exception.
    """
    claims = [s for s in selected if ABSOLUTE_SCOPE.search(s)]
    if not claims or any(SCOPE_QUALIFIER.search(s) for s in selected):
        return selected
    limit = next((s for s in following if SCOPE_QUALIFIER.search(s)), None)
    return [claims[0], limit] if limit else selected


def scope_caveat(row):
    """Check note for a 'fully/all restored' claim whose shown excerpt lists no exception.

    RSS teasers can omit the article's limit (Decrypt 2026-11-27 dek: "restored all
    withdrawals"; body: a small number of networks remain paused). Nothing is invented:
    the card only says the exception is unverified.
    """
    title, shown = str(row.get('title') or ''), ' '.join(excerpt_parts(row))
    if not (ABSOLUTE_SCOPE.search(title) or ABSOLUTE_SCOPE.search(shown)):
        return ''
    if SCOPE_QUALIFIER.search(title) or SCOPE_QUALIFIER.search(shown):
        return ''
    return '來源寫成全面／全部恢復，摘錄未列例外；製作前須以當事方公告核對是否仍有部分網路或服務另行暫停，不寫成全部無例外開放。'


def display_points(points, budget=900):
    rows = []
    for value in points[:2]:
        value = re.sub(r'\s+', ' ', html.unescape(str(value))).strip()
        # Preserve CLI syntax safely in Discord without treating it as HTML.
        value = value.replace('<', '〈').replace('>', '〉')
        part = '• '+value
        if len('\n'.join(rows+[part])) <= budget:
            rows.append(part)
    return '\n'.join(rows) or '來源段落較長，尚無可完整呈現的短摘要；請開啟原文核對。'


def release_features(row):
    if row.get('source') not in RELEASE_SOURCES:
        return None
    parts = row.get('summary_parts') or [str(row.get('summary') or '')]
    value = ' '.join(parts)
    return {
        'model': bool(re.search(r'\bAdded\b.{0,45}\bClaude\b|default .{0,20}model',value,re.I)),
        'settings': bool(re.search(r'Added\s+--settings\b',value,re.I)),
        'fixes': bool(re.search(r'\bFixed\b',value)),
    }


def new_connection(title, summary):
    """An incident/patch mentioning MCP is not a newly added connection."""
    from content_interpretation import connection_claim
    return connection_claim(title,summary)
