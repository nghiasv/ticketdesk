from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import User
from apps.tickets.attachments import attachment_response
from apps.tickets.models import Attachment, Category, ExportJob, Ticket
from apps.tickets.services import (
    InvalidAssigneeError,
    InvalidTransitionError,
    TicketAlreadyClaimedError,
    TicketClosedError,
    TransitionNotAllowedError,
    add_attachment,
    assign_ticket,
    claim_ticket,
    start_export,
    transition_ticket,
)

from .filters import TicketFilter, clean_export_filters
from .permissions import IsAgent, IsManager, IsStaffOrOwnerReadOnly
from .serializers import (
    AssignSerializer,
    AttachmentSerializer,
    AttachmentUploadSerializer,
    CategorySerializer,
    CommentSerializer,
    ExportJobSerializer,
    ExportRequestSerializer,
    TicketEventSerializer,
    TicketSerializer,
    TransitionSerializer,
)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    """Danh mục đang dùng, để client hiển thị lựa chọn khi tạo ticket."""

    queryset = Category.objects.filter(is_active=True)
    serializer_class = CategorySerializer
    permission_classes = [IsAuthenticated]
    # Danh sách ngắn, dùng cho dropdown: trả hết một lần, không phân trang
    pagination_class = None


class TicketViewset(viewsets.ModelViewSet):
    serializer_class = TicketSerializer
    permission_classes = [IsAuthenticated, IsStaffOrOwnerReadOnly]
    # Spec chỉ có GET và POST (tạo + các action); không cho PUT/PATCH/DELETE.
    # Đổi status/assignee phải đi qua assign, claim, transition.
    http_method_names = ["get", "post", "head", "options"]
    filterset_class = TicketFilter
    search_fields = ["title", "description"]
    ordering_fields = ["created_at", "priority"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Ticket.objects.none()

        user = self.request.user
        qs = Ticket.objects.select_related("created_by", "assignee", "category")
        if not isinstance(user, User):  # IsAuthenticated đã chặn, chỉ để rõ kiểu
            return qs.none()
        if user.role == User.Role.MANAGER:
            return qs
        if user.role == User.Role.CUSTOMER:
            return qs.filter(created_by=user)
        if user.role == User.Role.AGENT:
            return qs.filter(Q(assignee=user) | Q(assignee__isnull=True))
        return qs.none()

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(request=AssignSerializer, responses=TicketSerializer)
    @action(
        detail=True, methods=["post"], permission_classes=[IsAuthenticated, IsManager]
    )
    def assign(self, request, pk=None):
        ticket = self.get_object()
        body = AssignSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            ticket = assign_ticket(
                ticket.pk, body.validated_data["assignee"], actor=request.user
            )
        except TicketClosedError as exc:
            return Response(
                {"detail": str(exc), "code": "ticket_closed"},
                status=status.HTTP_409_CONFLICT,
            )
        except InvalidAssigneeError as exc:
            return Response(
                {"detail": str(exc), "code": "invalid_assignee"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(self.get_serializer(ticket).data)

    @extend_schema(request=None, responses=TicketSerializer)
    @action(
        detail=True, methods=["post"], permission_classes=[IsAuthenticated, IsAgent]
    )
    def claim(self, request, pk=None):
        ticket = self.get_object()
        try:
            ticket = claim_ticket(ticket.pk, request.user)
        except TicketAlreadyClaimedError as exc:
            return Response(
                {"detail": str(exc), "code": "ticket_already_claimed"},
                status=status.HTTP_409_CONFLICT,
            )
        except TicketClosedError as exc:
            return Response(
                {"detail": str(exc), "code": "ticket_closed"},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(self.get_serializer(ticket).data)

    @extend_schema(request=TransitionSerializer, responses=TicketSerializer)
    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def transition(self, request, pk=None):
        ticket = self.get_object()
        body = TransitionSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            ticket = transition_ticket(
                ticket.pk, request.user, body.validated_data["status"]
            )
        except TicketClosedError as exc:
            return Response(
                {"detail": str(exc), "code": "ticket_closed"},
                status=status.HTTP_409_CONFLICT,
            )
        except InvalidTransitionError as exc:
            return Response(
                {"detail": str(exc), "code": "invalid_transition"},
                status=status.HTTP_409_CONFLICT,
            )
        except TransitionNotAllowedError as exc:
            return Response(
                {"detail": str(exc), "code": "transition_not_allowed"},
                status=status.HTTP_403_FORBIDDEN,
            )
        return Response(self.get_serializer(ticket).data)

    @extend_schema(methods=["GET"], responses=CommentSerializer(many=True))
    @extend_schema(
        methods=["POST"], request=CommentSerializer, responses={201: CommentSerializer}
    )
    @action(detail=True, methods=["get", "post"], permission_classes=[IsAuthenticated])
    def comments(self, request, pk=None):
        # get_object() đi qua get_queryset đã lọc theo vai trò: không xem được
        # ticket thì cũng không xem/thêm được bình luận của nó (404, chống IDOR)
        ticket = self.get_object()
        is_customer = request.user.role == User.Role.CUSTOMER

        if request.method == "GET":
            qs = ticket.comments.select_related("author")
            if is_customer:
                qs = qs.filter(is_internal=False)
            page = self.paginate_queryset(qs)
            return self.get_paginated_response(CommentSerializer(page, many=True).data)

        serializer = CommentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if is_customer and serializer.validated_data.get("is_internal"):
            return Response(
                {
                    "detail": "Chỉ nhân viên và quản lý được tạo ghi chú nội bộ",
                    "code": "internal_comment_forbidden",
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer.save(ticket=ticket, author=request.user)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(responses=TicketEventSerializer(many=True))
    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated])
    def history(self, request, pk=None):
        """Lịch sử hoạt động, mới nhất trước (US10). Không có API sửa/xoá lịch sử."""
        ticket = self.get_object()  # không xem được ticket thì 404
        page = self.paginate_queryset(ticket.events.select_related("actor"))
        return self.get_paginated_response(TicketEventSerializer(page, many=True).data)

    @extend_schema(methods=["GET"], responses=AttachmentSerializer(many=True))
    @extend_schema(
        methods=["POST"],
        request={"multipart/form-data": AttachmentUploadSerializer},
        responses={201: AttachmentSerializer},
    )
    @action(
        detail=True,
        methods=["get", "post"],
        permission_classes=[IsAuthenticated],
        parser_classes=[MultiPartParser],
    )
    def attachments(self, request, pk=None):
        """Danh sách và đính kèm tệp (US11): PNG, JPG, PDF, Word, tối đa 10 MB."""
        ticket = self.get_object()  # chống IDOR: chỉ người xem được ticket
        if request.method == "GET":
            qs = ticket.attachments.select_related("uploaded_by")
            return Response(
                AttachmentSerializer(qs, many=True, context={"request": request}).data
            )

        body = AttachmentUploadSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        try:
            attachment = add_attachment(
                ticket.pk, request.user, body.validated_data["file"]
            )
        except TicketClosedError as exc:
            return Response(
                {"detail": str(exc), "code": "ticket_closed"},
                status=status.HTTP_409_CONFLICT,
            )
        except DjangoValidationError as exc:
            # api-spec 1.2: tệp quá lớn là 413, sai loại tệp là 400
            too_large = exc.code == "file_too_large"
            return Response(
                {"file": exc.messages, "code": exc.code},
                status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
                if too_large
                else status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            AttachmentSerializer(attachment, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )

    @extend_schema(responses={(200, "application/octet-stream"): OpenApiTypes.BINARY})
    @action(
        detail=True,
        methods=["get"],
        permission_classes=[IsAuthenticated],
        url_path=r"attachments/(?P<attachment_id>\d+)/download",
        url_name="attachment-download",
    )
    def attachment_download(self, request, pk=None, attachment_id=None):
        # Tệp thuộc ticket người khác -> 404 (US11 kịch bản 4)
        ticket = self.get_object()
        attachment = get_object_or_404(Attachment, pk=attachment_id, ticket=ticket)
        return attachment_response(attachment)


class ExportJobViewSet(
    mixins.CreateModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet
):
    """Xuất danh sách ticket ra Excel chạy nền (US15).

    POST nhận các bộ lọc giống danh sách ticket (status, priority, assignee,
    category, sla_breached, start_date, end_date), trả 202 ngay, Celery tạo tệp sau.
    """

    serializer_class = ExportJobSerializer
    permission_classes = [IsAuthenticated, IsManager]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):  # lúc sinh Swagger chưa có user
            return ExportJob.objects.none()
        # Chỉ xem báo cáo của chính mình; của người khác -> 404
        user = self.request.user
        if not isinstance(user, User):
            return ExportJob.objects.none()
        return ExportJob.objects.filter(created_by=user)

    @extend_schema(
        request=ExportRequestSerializer,
        responses={202: ExportJobSerializer},
    )
    def create(self, request, *args, **kwargs):
        filters, errors = clean_export_filters(request.data)
        if errors:
            return Response(errors, status=status.HTTP_400_BAD_REQUEST)
        job = start_export(request.user, filters)
        return Response(self.get_serializer(job).data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(
        responses={
            (
                200,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ): (OpenApiTypes.BINARY),
            409: OpenApiResponse(description="Báo cáo chưa tạo xong hoặc bị lỗi"),
            410: OpenApiResponse(description="Báo cáo đã hết hạn (quá 24 giờ)"),
        }
    )
    @action(detail=True, methods=["get"])
    def download(self, request, pk=None):
        job = self.get_object()
        if job.is_expired or (job.status == ExportJob.Status.SUCCESS and not job.file):
            return Response(
                {
                    "detail": "Báo cáo đã hết hạn, vui lòng xuất lại.",
                    "code": "export_expired",
                },
                status=status.HTTP_410_GONE,
            )
        if job.status != ExportJob.Status.SUCCESS:
            return Response(
                {
                    "detail": "Báo cáo chưa tạo xong hoặc đã bị lỗi.",
                    "code": "export_not_ready",
                    "status": job.status,
                },
                status=status.HTTP_409_CONFLICT,
            )
        return FileResponse(
            job.file.open("rb"),
            as_attachment=True,
            filename=job.file.name.rsplit("/", 1)[-1],
        )
