from django.urls import path

from . import views

app_name = "tickets"
urlpatterns = [
    path("", views.TicketListView.as_view(), name="list"),
    path("new/", views.TicketCreateView.as_view(), name="create"),
    path("stats/", views.TicketStatsView.as_view(), name="stats"),
    path("exports/", views.ExportCreateView.as_view(), name="export"),
    path("exports/<uuid:pk>/", views.ExportStatusView.as_view(), name="export-status"),
    path("<int:pk>/", views.TicketDetailView.as_view(), name="detail"),
    path("<int:pk>/edit/", views.TicketUpdateView.as_view(), name="update"),
    path("<int:pk>/delete/", views.TicketDeleteView.as_view(), name="delete"),
    path("<int:pk>/assign/", views.TicketAssignView.as_view(), name="assign"),
    path("<int:pk>/claim/", views.TicketClaimView.as_view(), name="claim"),
    path(
        "<int:pk>/transition/", views.TicketTransitionView.as_view(), name="transition"
    ),
    path("<int:pk>/comments/", views.CommentCreateView.as_view(), name="comment"),
    path(
        "<int:pk>/attachments/",
        views.AttachmentCreateView.as_view(),
        name="attachment-create",
    ),
    path(
        "<int:pk>/attachments/<int:attachment_id>/",
        views.AttachmentDownloadView.as_view(),
        name="attachment-download",
    ),
]
