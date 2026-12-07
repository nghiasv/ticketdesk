from django.db import transaction
from django.db.models import Q
from django.http import FileResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import User
from apps.tickets.models import Category, ExportJob, Ticket
from apps.tickets.services import (
    InvalidAssigneeError,
    InvalidTransitionError,
    TicketAlreadyClaimedError,
    TicketClosedError,
    TransitionNotAllowedError,
    assign_ticket,
    claim_ticket,
    transition_ticket,
)
from apps.tickets.tasks import export_tickets

from .filters import TicketFilter
from .permissions import IsAgent, IsManager, IsStaffOrOwnerReadOnly
from .serializers import (
    AssignSerializer,
    CategorySerializer,
    CommentSerializer,
    ExportJobSerializer,
    ExportRequestSerializer,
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
        if user.role == User.Role.MANAGER:
            return qs
        if user.role == User.Role.CUSTOMER:
            return qs.filter(created_by=self.request.user)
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
            ticket = assign_ticket(ticket.pk, body.validated_data["assignee"])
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
        return ExportJob.objects.filter(created_by=self.request.user)

    @extend_schema(
        request=ExportRequestSerializer,
        responses={202: ExportJobSerializer},
    )
    def create(self, request, *args, **kwargs):
        # Dùng chính TicketFilter để kiểm tra bộ lọc: sai kiểu / sai ngày -> 400
        filterset = TicketFilter(request.data, queryset=Ticket.objects.none())
        if not filterset.is_valid():
            return Response(filterset.errors, status=status.HTTP_400_BAD_REQUEST)
        start, end = (
            filterset.form.cleaned_data.get(k) for k in ("start_date", "end_date")
        )
        if start and end and start > end:
            return Response(
                {"end_date": ["Ngày kết thúc phải sau hoặc bằng ngày bắt đầu."]},
                status=status.HTTP_400_BAD_REQUEST,
            )
        filters = {
            name: str(request.data[name])
            for name in TicketFilter.base_filters
            if request.data.get(name) not in (None, "")
        }
        job = ExportJob.objects.create(created_by=request.user, filters=filters)
        # Worker chỉ chạy khi job đã thật sự nằm trong database
        transaction.on_commit(lambda: export_tickets.delay(str(job.pk)))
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
