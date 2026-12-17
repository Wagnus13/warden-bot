# handles the usual dodges: f.u.c.k, sh1t, caps, accents, fuuuck
import functools
import re
import unicodedata

LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i", "|": "i"})
SPLIT = re.compile(r"[^a-z0-9@$!|]+")


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def normalize_word(word: str) -> str:
    word = _strip_accents(word.lower()).translate(LEET)
    word = re.sub(r"[^a-z*]", "", word)
    return word.replace("*", "") + ("*" if word.endswith("*") else "")


@functools.lru_cache(maxsize=2048)
def _pattern(stem: str) -> re.Pattern:
    """
    Letters can be stretched but not shortened:
    "badword" -> b+a+d+w+o+r+d+ catches "baaadwooord", "ass" -> a+s{2,} skips "as".
    """
    parts = []
    for m in re.finditer(r"(.)\1*", stem):
        c, n = re.escape(m.group(1)), len(m.group(0))
        parts.append(f"{c}+" if n == 1 else f"{c}{{{n},}}")
    return re.compile("".join(parts))


def tokenize(text: str):
    # also joins "runs" of single letters, like f u c k or f.u.c.k
    text = _strip_accents(text.lower())
    tokens, runs, run = [], [], []
    for t in SPLIT.split(text):
        t = re.sub(r"[^a-z]", "", t.strip("!|").translate(LEET))  # "trash!!" is punctuation, "sh!t" is leet
        if not t:
            continue
        if len(t) == 1:
            run.append(t)
            tokens.append(t)
            continue
        if len(run) > 1:
            runs.append("".join(run))
        run = []
        tokens.append(t)
    if len(run) > 1:
        runs.append("".join(run))
    return tokens, runs


def find_blocked(text: str, words: list):
    # returns the entry that matched, or None. "idiot*" also catches "idiots"
    if not text or not words:
        return None
    tokens, runs = tokenize(text)
    for entry in words:
        norm = normalize_word(entry)
        stem = norm.rstrip("*")
        if not stem:
            continue
        pat = _pattern(stem)
        if norm.endswith("*"):
            if any(pat.match(t) for t in tokens):
                return entry
        elif any(pat.fullmatch(t) for t in tokens):
            return entry
        if len(stem) >= 3 and any(pat.search(r) for r in runs):
            return entry
    return None
