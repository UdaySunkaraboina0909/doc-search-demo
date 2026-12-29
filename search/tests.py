from pathlib import Path
from types import SimpleNamespace

import anthropic
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings

from . import answer, views
from .answer import AnswerUnavailable, SourcePassage, build_prompt, write_answer
from .chunking import MAX_CHARS, split_into_passages
from .extract import UnreadableFile, extract_text
from .models import Document, Passage
from .ranking import rank, tokenize

SAMPLES = Path(settings.BASE_DIR) / "sample_docs"


def make_pdf(text: str) -> bytes:
    """Build a one-page PDF by hand, so the tests need no PDF-writing library."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


class FakeClient:
    """Stands in for the Anthropic client so no test calls the real service."""

    def __init__(self, text="Answer [1].", stop_reason="end_turn", error=None):
        self.calls = []
        self._reply = SimpleNamespace(
            stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)]
        )
        self._error = error
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        return self._reply


class ChunkingTests(SimpleTestCase):
    def test_short_text_is_one_passage(self):
        self.assertEqual(split_into_passages("One.\n\nTwo."), ["One.\nTwo."])

    def test_empty_text_gives_nothing(self):
        self.assertEqual(split_into_passages(" \n\n \n"), [])

    def test_no_passage_is_longer_than_the_limit(self):
        text = "\n\n".join("Sentence number %d is here. " % n * 30 for n in range(6))
        passages = split_into_passages(text)
        self.assertGreater(len(passages), 1)
        self.assertTrue(all(len(p) <= MAX_CHARS for p in passages))

    def test_text_without_sentence_ends_is_still_cut(self):
        passages = split_into_passages("x" * (MAX_CHARS * 2 + 10))
        self.assertEqual([len(p) for p in passages], [MAX_CHARS, MAX_CHARS, 10])

    def test_a_heading_starts_a_new_passage(self):
        text = "# Title\n\nIntro.\n\n## Sick leave\n\nTen days.\n\n## Annual leave\n\nTwenty-four days."
        self.assertEqual(
            split_into_passages(text),
            ["# Title\nIntro.", "## Sick leave\nTen days.", "## Annual leave\nTwenty-four days."],
        )

    def test_no_words_are_lost(self):
        text = "\n\n".join(f"Paragraph {n} " + "word " * 120 for n in range(5))
        self.assertEqual(" ".join(split_into_passages(text)).split(), text.split())


class RankingTests(SimpleTestCase):
    PASSAGES = [
        "Employees get 24 days of annual leave per year.",
        "Meals are refunded up to 1,200 rupees per day while travelling.",
        "Sick leave needs a doctor's note after 2 days.",
    ]

    def test_tokenize_drops_common_words_and_case(self):
        self.assertEqual(tokenize("What is the Annual LEAVE?"), ["annual", "leave"])

    def test_plural_and_singular_match(self):
        self.assertEqual(tokenize("days gets class"), ["day", "get", "class"])
        self.assertEqual(rank("refund for a meal", self.PASSAGES, 3)[0][0], 1)

    def test_best_match_comes_first(self):
        self.assertEqual(rank("how much are meals refunded", self.PASSAGES, 3)[0][0], 1)

    def test_rarer_word_wins(self):
        # "leave" is in two passages, "sick" in one, so the sick-leave passage ranks first.
        self.assertEqual([i for i, _ in rank("sick leave", self.PASSAGES, 3)], [2, 0])

    def test_unrelated_question_matches_nothing(self):
        self.assertEqual(rank("parking garage", self.PASSAGES, 3), [])

    def test_question_of_only_common_words_matches_nothing(self):
        self.assertEqual(rank("what is the", self.PASSAGES, 3), [])

    def test_limit_is_respected(self):
        self.assertEqual(len(rank("leave days", self.PASSAGES, 1)), 1)


class ExtractTests(SimpleTestCase):
    def test_text_file(self):
        self.assertEqual(extract_text("a.TXT", "héllo".encode()), "héllo")

    def test_pdf(self):
        self.assertIn("Refunds take 7 days", extract_text("a.pdf", make_pdf("Refunds take 7 days")))

    def test_broken_pdf(self):
        with self.assertRaises(UnreadableFile):
            extract_text("a.pdf", b"this is not a pdf")

    def test_text_that_is_not_utf8(self):
        with self.assertRaises(UnreadableFile):
            extract_text("a.txt", b"\xff\xfe\x00bad")

    def test_unsupported_type(self):
        with self.assertRaises(UnreadableFile):
            extract_text("a.exe", b"data")


class AnswerTests(SimpleTestCase):
    SOURCES = [SourcePassage(1, "policy.md", "Leave is 24 days."), SourcePassage(2, "b.txt", "Other.")]

    def test_prompt_numbers_each_passage_and_ends_with_the_question(self):
        prompt = build_prompt("How many days?", self.SOURCES)
        self.assertIn("[1] (from policy.md)\nLeave is 24 days.", prompt)
        self.assertIn("[2] (from b.txt)", prompt)
        self.assertTrue(prompt.endswith("Question: How many days?"))

    def test_answer_text_is_returned_and_the_request_is_grounded(self):
        client = FakeClient("24 days [1].")
        self.assertEqual(write_answer("How many days?", self.SOURCES, client), "24 days [1].")
        sent = client.calls[0]
        self.assertEqual(sent["model"], settings.ANSWER_MODEL)
        self.assertIn("only the numbered passages", sent["system"])
        self.assertIn("Leave is 24 days.", sent["messages"][0]["content"])

    def test_reply_that_did_not_finish_normally_is_rejected(self):
        for reason in ("max_tokens", "refusal"):
            with self.assertRaises(AnswerUnavailable):
                write_answer("q", self.SOURCES, FakeClient(stop_reason=reason))

    def test_empty_reply_is_rejected(self):
        with self.assertRaises(AnswerUnavailable):
            write_answer("q", self.SOURCES, FakeClient(text="  "))

    def test_service_error_is_reported_as_unavailable(self):
        # Built without its constructor, so the test does not depend on the SDK's HTTP library.
        error = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)
        with self.assertRaises(AnswerUnavailable):
            write_answer("q", self.SOURCES, FakeClient(error=error))


@override_settings(ANTHROPIC_API_KEY="")
class ApiTests(TestCase):
    def upload(self, name, data):
        return self.client.post("/api/documents/", {"file": SimpleUploadedFile(name, data)})

    def upload_samples(self):
        for path in sorted(SAMPLES.iterdir()):
            self.assertEqual(self.upload(path.name, path.read_bytes()).status_code, 201)

    def ask(self, question):
        return self.client.post("/api/ask/", {"question": question}, content_type="application/json")

    def test_page_loads(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="root"')

    def test_upload_list_and_delete(self):
        created = self.upload("notes.txt", b"First paragraph.\n\nSecond paragraph.")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["passages"], 1)
        listed = self.client.get("/api/documents/").json()
        self.assertEqual([d["name"] for d in listed], ["notes.txt"])

        self.assertEqual(self.client.delete(f"/api/documents/{listed[0]['id']}/").status_code, 204)
        self.assertEqual(Document.objects.count(), 0)
        self.assertEqual(Passage.objects.count(), 0)  # passages go with their document

    def test_delete_unknown_document(self):
        self.assertEqual(self.client.delete("/api/documents/999/").status_code, 404)

    def test_upload_pdf(self):
        self.assertEqual(self.upload("a.pdf", make_pdf("Refunds take 7 days")).status_code, 201)
        self.assertEqual(self.ask("refunds").json()["sources"][0]["document"], "a.pdf")

    def test_bad_uploads_are_refused_and_nothing_is_saved(self):
        cases = {
            "no file": self.client.post("/api/documents/", {}),
            "wrong type": self.upload("a.exe", b"data"),
            "broken pdf": self.upload("a.pdf", b"not a pdf"),
            "no text": self.upload("a.txt", b"   \n\n  "),
        }
        for label, response in cases.items():
            with self.subTest(label):
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.json()["error"])
        self.assertEqual(Document.objects.count(), 0)

    @override_settings(MAX_UPLOAD_BYTES=10)
    def test_oversized_upload_is_refused(self):
        self.assertEqual(self.upload("a.txt", b"more than ten bytes").status_code, 413)

    def test_question_is_required_and_limited(self):
        for body in ({}, {"question": "  "}, {"question": 5}, {"question": "x" * 501}):
            with self.subTest(body):
                response = self.client.post("/api/ask/", body, content_type="application/json")
                self.assertEqual(response.status_code, 400)

    def test_questions_find_the_right_sample_passage(self):
        self.upload_samples()
        expected = {
            "How many days of annual leave do I get?": ("leave-policy.md", "24 days of paid annual leave"),
            "Is a taxi refunded?": ("expenses.txt", "A taxi is refunded only when"),
            "When do I need a doctor's note?": ("leave-policy.md", "doctor's note is needed"),
            "What is the meal limit per day?": ("expenses.txt", "1,200 rupees per day"),
            "How much can I claim for a chair or monitor?": ("expenses.txt", "15,000 rupees"),
        }
        for question, (document, phrase) in expected.items():
            with self.subTest(question):
                top = self.ask(question).json()["sources"][0]
                self.assertEqual(top["document"], document)
                self.assertIn(phrase, top["text"])

    def test_without_a_key_the_passages_are_returned_alone(self):
        self.upload_samples()
        body = self.ask("annual leave").json()
        self.assertEqual(body["mode"], "passages")
        self.assertIsNone(body["answer"])
        self.assertIn("No API key", body["note"])
        self.assertEqual([s["number"] for s in body["sources"]], list(range(1, len(body["sources"]) + 1)))

    def test_question_with_no_match(self):
        self.upload_samples()
        body = self.ask("submarine warranty").json()
        self.assertEqual(body["sources"], [])
        self.assertIn("Nothing in the uploaded documents", body["note"])

    @override_settings(ANTHROPIC_API_KEY="test-key")
    def test_with_a_key_the_answer_is_written_from_the_found_passages(self):
        self.upload_samples()
        seen = {}

        def fake_write_answer(question, sources):
            seen["sources"] = sources
            return "You get 24 days [1]."

        original, views.write_answer = views.write_answer, fake_write_answer
        self.addCleanup(setattr, views, "write_answer", original)

        body = self.ask("How many days of annual leave do I get?").json()
        self.assertEqual((body["mode"], body["answer"]), ("ai", "You get 24 days [1]."))
        self.assertIn("24 days of paid annual leave", seen["sources"][0].text)

    @override_settings(ANTHROPIC_API_KEY="test-key")
    def test_when_the_answer_service_fails_the_passages_are_still_returned(self):
        self.upload_samples()

        def failing(question, sources):
            raise AnswerUnavailable("down")

        original, views.write_answer = views.write_answer, failing
        self.addCleanup(setattr, views, "write_answer", original)

        response = self.ask("annual leave")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["mode"], "passages")
        self.assertTrue(body["sources"])
        self.assertIn("did not respond", body["note"])

    def test_no_question_ever_calls_the_model_without_a_key(self):
        self.upload_samples()

        def must_not_run(*args, **kwargs):
            raise AssertionError("the model was called without a key")

        original, answer.anthropic.Anthropic = answer.anthropic.Anthropic, must_not_run
        self.addCleanup(setattr, answer.anthropic, "Anthropic", original)
        self.assertEqual(self.ask("annual leave").status_code, 200)
