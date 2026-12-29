"""Write an answer from the passages that search found.

This step is optional. With no API key the caller shows the passages alone.
The model is told to use only the passages and to say so when they do not
contain the answer, which is what keeps it from making things up.
"""
from dataclasses import dataclass

import anthropic
from django.conf import settings

SYSTEM_PROMPT = (
    "You answer questions using only the numbered passages the user gives you. "
    "After each statement, cite the passage it came from like [1]. "
    "If the passages do not contain the answer, reply exactly: "
    "\"The documents do not answer this.\" Do not use outside knowledge. "
    "Keep the answer under 120 words."
)


class AnswerUnavailable(Exception):
    """The model could not be reached or gave no usable answer."""


@dataclass
class SourcePassage:
    number: int
    document: str
    text: str


def build_prompt(question: str, sources: list[SourcePassage]) -> str:
    blocks = [f"[{s.number}] (from {s.document})\n{s.text}" for s in sources]
    return "Passages:\n\n" + "\n\n".join(blocks) + f"\n\nQuestion: {question}"


def write_answer(question: str, sources: list[SourcePassage], client=None) -> str:
    client = client or anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    try:
        message = client.messages.create(
            model=settings.ANSWER_MODEL,
            max_tokens=1024,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": build_prompt(question, sources)}],
        )
    except anthropic.APIError as error:
        raise AnswerUnavailable(type(error).__name__) from error

    # A reply can also end early (cut off, or declined). Only a normal ending counts.
    if message.stop_reason != "end_turn":
        raise AnswerUnavailable(f"stopped: {message.stop_reason}")
    text = "".join(block.text for block in message.content if block.type == "text").strip()
    if not text:
        raise AnswerUnavailable("empty answer")
    return text
