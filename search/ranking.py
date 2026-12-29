"""Rank passages against a question with BM25.

BM25 is the standard keyword-ranking formula used by search engines. A
passage scores higher when it contains the question's words, more so when
those words are rare across all passages, and long passages get no unfair
advantage. It needs no model, no GPU and no outside service.
"""
import math
import re
from collections import Counter

K1 = 1.5   # how quickly repeating a word stops adding score
B = 0.75   # how strongly long passages are penalised

# Words too common to say anything about what a passage is about.
STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it my of on or "
    "our that the this to was we what when where which who why will with you your".split()
)


def _stem(word: str) -> str:
    """Treat "days" and "day", or "gets" and "get", as the same word.

    This only removes a final "s". It is crude next to a real stemmer, but it
    fixes the most common mismatch between how a question and a document are
    worded, and it cannot turn a word into a different one.
    """
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [_stem(w) for w in words if w not in STOPWORDS]


def rank(question: str, passages: list[str], limit: int) -> list[tuple[int, float]]:
    """Return (index into passages, score) for the best matches, best first.

    Passages that share no word with the question are left out, so an empty
    list means "nothing relevant was found".
    """
    query = set(tokenize(question))
    if not query or not passages:
        return []

    tokenized = [tokenize(p) for p in passages]
    average_length = sum(len(t) for t in tokenized) / len(tokenized) or 1.0
    containing = Counter(word for tokens in tokenized for word in set(tokens))
    total = len(passages)

    scored = []
    for index, tokens in enumerate(tokenized):
        counts = Counter(tokens)
        score = 0.0
        for word in query:
            frequency = counts.get(word, 0)
            if not frequency:
                continue
            rarity = math.log(1 + (total - containing[word] + 0.5) / (containing[word] + 0.5))
            length_factor = 1 - B + B * len(tokens) / average_length
            score += rarity * frequency * (K1 + 1) / (frequency + K1 * length_factor)
        if score > 0:
            scored.append((index, score))

    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:limit]
