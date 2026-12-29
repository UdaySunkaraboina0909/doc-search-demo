from django.db import models


class Document(models.Model):
    """One uploaded file. Only its text is kept, never the file itself."""

    name = models.CharField(max_length=255)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at", "-id"]

    def __str__(self):
        return self.name


class Passage(models.Model):
    """A short piece of a document: the unit that is searched and quoted."""

    document = models.ForeignKey(Document, related_name="passages", on_delete=models.CASCADE)
    position = models.PositiveIntegerField()  # 1 = first passage in the document
    text = models.TextField()

    class Meta:
        ordering = ["document_id", "position"]
        constraints = [
            models.UniqueConstraint(fields=["document", "position"], name="one_passage_per_position")
        ]
