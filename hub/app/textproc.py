"""Words, query syntax and passages. Ported from infinity-research-library-v2 (tools/libcore.py and index.html) so the Hub
reads searches the same way the Research Library does: words are ANDed; "exact phrase"; OR; -word or NOT word; word* = prefix."""
import datetime, math, re, unicodedata

STOP = set("""
a about above after again against all also am an and any are as at be because been before being below between both but by
can could did do does doing down during each else etc even ever every few for from further get gets got had has have having he
her here hers herself him himself his how however i if in into is it its itself just let like made make makes many may me might
more most much must my myself no nor not now of off on once one only or other our ours ourselves out over own per really same
see she should since so some still such than that the their theirs them themselves then there these they this those through thus
to too under until up upon us use used using very via was way we well were what when where which while who whom why will with
within without would yet you your yours yourself yourselves www http https com org html htm pdf
""".split())
# filler words in questions: not required as exact words in Smart mode
FILLER = STOP | set("find show looking want need good great best tell give list document documents doc docs file files latest "
                    "current currently please summarize summarise summary explain describe".split())
WORD_RE = re.compile(r"[^\W_]+")
MONTHS = "january february march april may june july august september october november december".split()


def stem(w):
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def index_tokens(text):
    out = []
    for w in WORD_RE.findall(unicodedata.normalize("NFKC", text).lower()):
        if len(w) < 2 or len(w) > 40 or w in STOP:
            continue
        w = stem(w)
        if w not in STOP:
            out.append(w)
    return out


# ---------------------------------------------------------------- dates: one date, many spellings
_MON = "|".join(m[:3] for m in MONTHS)
DATE_RE = re.compile(rf"""\b(?:(?P<y>20\d\d)-(?P<m>\d\d)-(?P<d>\d\d)|(?P<m2>\d\d?)[-/](?P<d2>\d\d?)[-/](?P<y2>\d{{4}}|\d\d)
    |(?P<mon>{_MON})[a-z]*\.?\s+(?P<d3>\d\d?)(?:st|nd|rd|th)?,?\s+(?P<y3>20\d\d))\b""", re.I | re.X)


def find_date(text):
    """First valid date in the text as YYYY-MM-DD (month first, as in the team's file names), or ''."""
    for m in DATE_RE.finditer(text or ""):
        g = m.groupdict()
        try:
            if g["y"]:
                d = datetime.date(int(g["y"]), int(g["m"]), int(g["d"]))
            elif g["m2"]:
                y = int(g["y2"]); d = datetime.date(y + 2000 if y < 100 else y, int(g["m2"]), int(g["d2"]))
            else:
                d = datetime.date(int(g["y3"]), [x[:3] for x in MONTHS].index(g["mon"].lower()) + 1, int(g["d3"]))
            return d.isoformat()
        except ValueError:
            continue
    return ""


def date_pattern(iso):
    y, m, d = map(int, iso.split("-"))
    mon = MONTHS[m - 1]
    return (rf"(?<!\w)(?:{y}-{m:02d}-{d:02d}|0?{m}[-/]0?{d}[-/](?:{y}|{y % 100:02d})|{mon[:3]}(?:{mon[3:]}|t)?\.?\s+0?{d}(?:st|nd|rd|th)?"
            rf"(?:,?\s+{y})?)(?!\w)")


# ---------------------------------------------------------------- query parsing
class Term:
    def __init__(self, text, phrase=False, neg=False, date=""):
        self.text, self.phrase, self.neg, self.date = text, phrase, neg, date
        self.prefix = not phrase and len(text) > 1 and text.endswith("*")
        body = text[:-1] if self.prefix else text
        if date:
            self.re = re.compile(date_pattern(date), re.I)
            return
        words = body.split()
        parts = []
        for w in words:
            s = stem(w.lower())
            # single words also match their plural/singular; phrases match exactly as typed
            if not phrase and not self.prefix and w.isalpha() and len(w) > 2:
                parts.append(rf"(?:{re.escape(w)}|{re.escape(s)}(?:s|es)?" + (rf"|{re.escape(s[:-1])}ies" if s.endswith("y") else "") + ")")
            else:
                parts.append(re.escape(w))
        head = r"(?<!\w)" if re.match(r"\w", body) else ""
        tail = r"\w*" if self.prefix else (r"(?!\w)" if re.search(r"\w$", body) else "")
        self.re = re.compile(head + r"\s+".join(parts) + tail, re.I)


def parse_query(q):
    q = q.replace("“", '"').replace("”", '"')
    groups, neg_next = [[]], False
    # dates are lifted out first so "October 26, 2026" stays together
    pos = 0
    toks = []
    for m in re.finditer(r'(-?)"([^"]*)"?|' + f"(?:{DATE_RE.pattern})" + r"|(\S+)", q, re.I | re.X):
        s = m.group(0)
        if '"' in s and s.lstrip("-").startswith('"'):
            t = m.group(2).strip()
            if t:
                toks.append(Term(t, phrase=True, neg=s.startswith("-")))
            continue
        iso = find_date(s)
        if iso and DATE_RE.fullmatch(s):
            toks.append(Term(s, date=iso)); continue
        if s in ("OR", "|", "||"):
            toks.append("OR"); continue
        if s in ("AND", "&&"):
            continue
        if s == "NOT":
            toks.append("NOT"); continue
        neg = len(s) > 1 and s[0] == "-"
        s = re.sub(r"^[(),;:!?.]+|[(),;:!?.]+$", "", s[1:] if neg else s)
        if s:
            toks.append(Term(s, neg=neg))
    for t in toks:
        if t == "OR":
            if groups[-1]:
                groups.append([])
        elif t == "NOT":
            neg_next = True
        else:
            t.neg = t.neg or neg_next; neg_next = False
            groups[-1].append(t)
    return [g for g in groups if any(not t.neg for t in g)]


def content_groups(groups):
    """Smart mode: leave filler words out of the exact-word part, unless nothing else is left."""
    out = []
    for g in groups:
        k = [t for t in g if t.neg or t.phrase or t.date or t.text.lower() not in FILLER]
        out.append(k if any(not t.neg for t in k) else g)
    return out


# ---------------------------------------------------------------- passages
_SENT = re.compile(r"(?:[.!?][\"”’)\]]?\s+(?=[\"“(\[]?[A-Z0-9])|\n+)")


def sentence_spans(text):
    prev = 0
    for e in [m.end() for m in _SENT.finditer(text)] + [len(text)]:
        if text[prev:e].strip():
            yield prev, e
        prev = e


def windows(text, size=420):
    """Overlapping sentence windows [(start, end)] of about `size` characters."""
    ends, prev = [], 0
    for e in [m.end() for m in _SENT.finditer(text)] + [len(text)]:
        while e - prev > size * 1.5:            # a very long run without a sentence end (tables): cut at a space
            cut = text.rfind(" ", prev + size // 2, prev + size)
            prev = cut + 1 if cut > 0 else prev + size
            ends.append(prev)
        ends.append(e); prev = e
    out, start, i = [], 0, 0
    while i < len(ends):
        e = i
        while e + 1 < len(ends) and ends[e + 1] - start <= size:
            e += 1
        b = ends[e]
        if text[start:b].strip():
            out.append((start, b))
        if e == len(ends) - 1:
            break
        # overlap by one sentence when the window holds several
        i = e if e > i else e + 1
        start = ends[i - 1]
    return out


def score_window(s, terms):
    distinct, total, first = 0, 0.0, []
    for t in terms:
        ms = [m.start() for m in t.re.finditer(s)]
        if ms:
            distinct += 1; total += math.log2(1 + len(ms)); first.append(ms[0])
    if not distinct:
        return 0, 0
    score = distinct * 10 + total
    if distinct > 1:
        score += 6 * distinct / (1 + (max(first) - min(first)) / 150)
    return score * (0.7 if len(s) < 60 else 1), distinct


def keyword_passages(text, terms, n=2):
    scored = []
    for a, b in windows(text):
        s, d = score_window(text[a:b], terms)
        if s:
            scored.append((s, a, b))
    scored.sort(key=lambda x: (-x[0], x[1]))
    out = []
    for s, a, b in scored:
        if all(b <= x or a >= y for _, x, y in out):
            out.append((s, a, b))
        if len(out) == n:
            break
    return out


def marks(text, terms):
    """Merged [start, end] ranges to highlight."""
    rs = sorted((m.start(), m.end()) for t in terms for m in t.re.finditer(text) if m.end() > m.start())
    out = []
    for a, b in rs:
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def chunk_spans(text, size=1100):
    """Spans for meaning search: about 250 tokens each, well inside the model's 384-token limit."""
    return windows(text, size)
