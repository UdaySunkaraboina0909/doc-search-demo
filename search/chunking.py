"""Split a document into passages.

Passages follow paragraph breaks where they can, because a passage that
starts mid-sentence is hard to read when it is shown as a source.
"""
import re

TARGET_CHARS = 300   # a passage is closed once it reaches this size
MAX_CHARS = 800      # one paragraph longer than this is cut at sentence ends


def _split_long(paragraph: str) -> list[str]:
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", paragraph):
        while len(sentence) > MAX_CHARS:  # no sentence ends at all: cut hard
            pieces.append(sentence[:MAX_CHARS])
            sentence = sentence[MAX_CHARS:]
        if current and len(current) + len(sentence) + 1 > MAX_CHARS:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def split_into_passages(text: str) -> list[str]:
    paragraphs = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n")):
        block = re.sub(r"\s+", " ", block).strip()
        if not block:
            continue
        paragraphs.extend(_split_long(block) if len(block) > MAX_CHARS else [block])

    passages, current = [], ""
    for paragraph in paragraphs:
        # A Markdown heading starts a new topic, so it also starts a new passage.
        # Without this, two sections share a passage and search mixes them up.
        starts_section = paragraph.startswith("#")
        if current and (starts_section or len(current) + len(paragraph) + 1 > MAX_CHARS):
            passages.append(current)
            current = paragraph
        else:
            current = f"{current}\n{paragraph}".strip()
        if len(current) >= TARGET_CHARS:
            passages.append(current)
            current = ""
    if current:
        passages.append(current)
    return passages
