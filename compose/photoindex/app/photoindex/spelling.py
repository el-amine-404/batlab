"""Names compared the way people type them: a place is found however it is spelled.

"Firdaoussia", "Firdaousia", "Al Firdaws", "El-Firdaous" and الفردوس are one name. Compared:
- plain: small letters, no accents, signs as spaces (Téstville = testville);
- the article left out, or joined to its word (al, el, ال: "al firdaous" = "alfirdaous" = "firdaous");
- a key: doubled letters as one and a few sounds written one way (ou = u, ph = f, qu = k, c = k before a, o, u,
  ck = k, y = i, final e and s left out): firdaoussia = firdaousia, testaqosta = testagosta is one letter apart;
- Arabic on its consonants, as Latin is too (Arabic writes no short vowels): الفردوس = frds = firdaws;
- one or two letters apart in a long word (a typo): tastville = testville.

A word typed matches a word of a name from its start too (anda: Firdaous). Nothing here asks another server."""

import re
import unicodedata

# Words that say nothing of which place it is, left out of the match (what it is is matched apart, as its kind).
FILLER = {"de", "du", "des", "la", "le", "les", "the", "of", "a", "et", "and", "y", "di", "da", "do", "von", "van",
          "al", "el", "ال"}
# Arabic letters as Latin consonants (short vowels unwritten; long vowels and hamza left out like vowels).
AR = {"ب": "b", "ت": "t", "ث": "t", "ج": "j", "ح": "h", "خ": "k", "د": "d", "ذ": "d", "ر": "r", "ز": "z", "س": "s",
      "ش": "s", "ص": "s", "ض": "d", "ط": "t", "ظ": "d", "ع": "", "غ": "g", "ف": "f", "ق": "k", "ك": "k", "ل": "l",
      "م": "m", "ن": "n", "ه": "h", "ة": "", "و": "", "ي": "", "ء": "", "أ": "", "إ": "", "آ": "", "ا": "", "ى": "",
      "ئ": "", "ؤ": "", "پ": "b", "ڤ": "f", "گ": "g", "ڭ": "g", "چ": "j"}
_SIGNS = re.compile(r"[^\w\u0600-\u06ff]+")
_ARABIC = re.compile(r"[\u0600-\u06ff]")
# Latin sounds written one way before the consonants are kept (kh, ch, sh as one sound, as Arabic has them).
_SOUNDS = (("sch", "s"), ("tch", "j"), ("dj", "j"), ("kh", "k"), ("gh", "g"), ("ch", "s"), ("sh", "s"), ("ph", "f"),
           ("th", "t"), ("dh", "d"), ("ck", "k"), ("qu", "k"), ("q", "k"), ("ou", "u"), ("oo", "u"), ("w", "u"),
           ("y", "i"), ("x", "ks"), ("z", "s"))


def plain(text):
    """Small letters without accents, every sign a space (Arabic kept, without its short-vowel marks)."""
    text = unicodedata.normalize("NFKD", str(text or "")).lower()
    text = "".join(c for c in text if not unicodedata.combining(c) and c not in "\u0640")
    return " ".join(_SIGNS.sub(" ", text.replace("_", " ")).split())


def arabic(word):
    return bool(_ARABIC.search(word))


def _unarticled(word):
    """The word without its article: alfirdaous → firdaous, annakhil → nakhil, الفردوس → أندلس (a short word is
    left as it is)."""
    if arabic(word):
        return word[2:] if word.startswith("ال") and len(word) > 3 else word
    if word[:2] in ("al", "el") and len(word) >= 6:
        return word[2:]
    # The article joined to a word of a "sun" letter doubles it: an-nakhil, as-salam, ez-zahra.
    if len(word) >= 6 and word[0] in "ae" and word[1] == word[2] and word[1] in "ndrstz":
        return word[2:]
    return word


def key(word):
    """The word as it sounds, roughly: doubled letters as one, a few sounds written one way, a final e or s left
    out. firdaoussia → firdawsia, testaqosta → testakosta, Téstville → testvil."""
    word = _unarticled(plain(word).replace(" ", ""))
    if arabic(word):
        return bones(word)
    for a, b in _SOUNDS:
        word = word.replace(a, b)
    word = re.sub(r"c(?=[aou]|$)", "k", word)
    word = re.sub(r"(.)\1+", r"\1", word)
    if len(word) > 4 and word[-1] in "es":
        word = word[:-1]
    return word


def bones(word):
    """A word's consonants, Arabic or Latin the same way: firdaous → frds, الفردوس → frds, nour → nr."""
    word = _unarticled(plain(word).replace(" ", ""))
    if arabic(word):
        return "".join(AR.get(c, "") for c in word)
    for a, b in _SOUNDS:
        word = word.replace(a, b)
    word = re.sub(r"c(?=[aou]|$)", "k", word)
    out = "".join(c for c in word if c.isalpha() and c not in "aeiouh")
    return re.sub(r"(.)\1+", r"\1", out)


def apart(a, b, most):
    """Whether a and b are at most `most` letters apart (changed, added or left out), quickly."""
    if abs(len(a) - len(b)) > most:
        return False
    if a == b:
        return True
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        now = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            now[j] = min(previous[j] + 1, now[j - 1] + 1, previous[j - 1] + (ca != cb))
        if min(now) > most:
            return False
        previous = now
    return previous[-1] <= most


def words(text):
    """The words of what was typed that say which place it is: plain, the filler left out."""
    return [w for w in plain(text).split() if w not in FILLER and _unarticled(w) not in FILLER]


class Name:
    """A name made ready to be compared with what is typed, once."""

    __slots__ = ("text", "tokens", "keys", "bones", "joined")

    def __init__(self, *texts):
        self.text = " ".join(str(t) for t in texts if t)
        toks = [w for w in plain(self.text).split() if w not in FILLER]
        self.tokens = toks + [_unarticled(w) for w in toks if _unarticled(w) != w]
        self.keys = [key(w) for w in self.tokens]
        self.bones = [bones(w) for w in self.tokens]
        self.joined = "".join(self.keys)


def word_score(word, name):
    """How well one typed word is in a name: 4 one of its words, 3 the start of one or the same sound, 2 the
    same consonants or a letter apart, 0 not there."""
    w = _unarticled(word)
    if w in name.tokens or word in name.tokens:
        return 4
    if len(w) >= 2 and any(t.startswith(w) for t in name.tokens):
        return 3
    k = key(w)
    if k and k in name.keys:
        return 3
    if len(k) >= 3 and any(x.startswith(k) for x in name.keys):
        return 3
    b = bones(w)
    if len(b) >= 3 and b in name.bones:
        return 2
    if len(k) >= 5 and any(apart(k, x, 1 if len(k) < 8 else 2) for x in name.keys if abs(len(x) - len(k)) <= 2):
        return 2
    if len(k) >= 6 and k in name.joined:  # written as one word: "saniaramel" for Sania Ramel
        return 2
    return 0


def score(typed, name):
    """What was typed (its words) in a name: the sum of the words' scores, 0 when a word is not in it."""
    total = 0
    for w in typed:
        s = word_score(w, name)
        if not s:
            return 0
        total += s
    return total
