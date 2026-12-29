from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/documents/", views.documents, name="documents"),
    path("api/documents/<int:document_id>/", views.document_detail, name="document-detail"),
    path("api/ask/", views.ask, name="ask"),
]
