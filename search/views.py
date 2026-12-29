from django.conf import settings
from django.db import transaction
from django.shortcuts import render
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .answer import AnswerUnavailable, SourcePassage, write_answer
from .chunking import split_into_passages
from .extract import UnreadableFile, extract_text
from .models import Document, Passage
from .ranking import rank

MAX_QUESTION_CHARS = 500


def index(request):
    return render(request, "search/index.html")


def _document_json(document, passage_count):
    return {
        "id": document.id,
        "name": document.name,
        "passages": passage_count,
        "uploaded_at": document.uploaded_at.isoformat(),
    }


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


@api_view(["GET", "POST"])
def documents(request):
    if request.method == "GET":
        found = Document.objects.prefetch_related("passages")
        return Response([_document_json(d, len(d.passages.all())) for d in found])

    upload = request.FILES.get("file")
    if upload is None:
        return _error("Send a file in the 'file' field.")
    if upload.size > settings.MAX_UPLOAD_BYTES:
        return _error("The file is larger than 5 MB.", status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    try:
        text = extract_text(upload.name, upload.read())
    except UnreadableFile as problem:
        return _error(str(problem))

    passages = split_into_passages(text)
    if not passages:
        return _error("No text was found in this file. A scanned PDF has no text to search.")

    # Both tables change together, so a failure cannot leave a document with no passages.
    with transaction.atomic():
        document = Document.objects.create(name=upload.name[:255])
        Passage.objects.bulk_create(
            Passage(document=document, position=number, text=body)
            for number, body in enumerate(passages, start=1)
        )
    return Response(_document_json(document, len(passages)), status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
def document_detail(request, document_id):
    deleted, _ = Document.objects.filter(id=document_id).delete()
    if not deleted:
        return _error("No such document.", status.HTTP_404_NOT_FOUND)
    return Response(status=status.HTTP_204_NO_CONTENT)


@api_view(["POST"])
def ask(request):
    question = request.data.get("question")
    if not isinstance(question, str) or not question.strip():
        return _error("Send a 'question'.")
    question = question.strip()
    if len(question) > MAX_QUESTION_CHARS:
        return _error(f"Keep the question under {MAX_QUESTION_CHARS} characters.")

    passages = list(Passage.objects.select_related("document"))
    best = rank(question, [p.text for p in passages], settings.PASSAGES_PER_QUESTION)
    sources = [
        {
            "number": number,
            "document": passages[index].document.name,
            "position": passages[index].position,
            "text": passages[index].text,
            "score": round(score, 3),
        }
        for number, (index, score) in enumerate(best, start=1)
    ]

    # "passages" = search results only. "ai" = an answer written from them.
    result = {"question": question, "mode": "passages", "answer": None, "note": None, "sources": sources}
    if not sources:
        result["note"] = "Nothing in the uploaded documents matches this question."
    elif not settings.ANTHROPIC_API_KEY:
        result["note"] = "No API key is set, so these are the matching passages without a written answer."
    else:
        try:
            result["answer"] = write_answer(
                question, [SourcePassage(s["number"], s["document"], s["text"]) for s in sources]
            )
            result["mode"] = "ai"
        except AnswerUnavailable:
            # Search still worked, so the passages are returned instead of an error.
            result["note"] = "The answer service did not respond. These are the matching passages."
    return Response(result)
