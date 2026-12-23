"""Giao diện web bằng Django template + HTMX (tuần 9).

Quy tắc nghiệp vụ giống hệt API: view chỉ gọi services.py, không tự đổi
trạng thái hay người xử lý. Quyền xem ticket lọc trong get_queryset như API.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.cache import patch_vary_headers
from django.views import View
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.accounts.models import User

from .api.filters import TicketFilter, clean_export_filters
from .attachments import attachment_response
from .forms import AssignForm, AttachmentForm, CommentForm, TicketForm
from .models import Attachment, Category, ExportJob, Ticket, TicketEvent
from .services import (
    InvalidAssigneeError,
    InvalidTransitionError,
    TicketAlreadyClaimedError,
    TicketClosedError,
    TransitionNotAllowedError,
    add_attachment,
    assign_ticket,
    available_transitions,
    claim_ticket,
    dashboard_stats,
    describe_update,
    record_event,
    start_export,
    transition_ticket,
)


def current_user(request: HttpRequest) -> User:
    """User đang đăng nhập. Chỉ gọi trong view đã có LoginRequiredMixin."""
    user = request.user
    if not isinstance(user, User):  # LoginRequiredMixin đã chặn từ trước
        raise PermissionDenied
    return user


def is_htmx(request: HttpRequest) -> bool:
    # Khi bấm Back, HTMX xin lại cả trang (HX-History-Restore-Request): trả trang đầy đủ
    return bool(
        request.headers.get("HX-Request")
        and not request.headers.get("HX-History-Restore-Request")
    )


class RoleRequiredMixin(UserPassesTestMixin):
    """Chỉ cho các vai trò trong allowed_roles; người khác nhận 403."""

    request: HttpRequest
    allowed_roles: tuple[str, ...] = ()

    def test_func(self):
        # Chưa đăng nhập thì user là AnonymousUser (không có role): trả False
        # để chuyển tới trang đăng nhập
        user = self.request.user
        return isinstance(user, User) and user.role in self.allowed_roles


class TicketQuerysetMixin:
    request: HttpRequest

    def get_queryset(self):
        # Quyền xem ticket theo api-spec mục 4, giống TicketViewset.get_queryset
        user = current_user(self.request)
        qs = Ticket.objects.select_related("category", "assignee", "created_by")
        if user.role == User.Role.MANAGER:
            return qs
        if user.role == User.Role.AGENT:
            return qs.filter(Q(assignee=user) | Q(assignee__isnull=True))
        if user.role == User.Role.CUSTOMER:
            return qs.filter(created_by=user)
        return qs.none()


# ------------------------------------------------------------------ Danh sách
class TicketListView(LoginRequiredMixin, TicketQuerysetMixin, ListView):
    paginate_by = 20

    def get_queryset(self):
        visible = super().get_queryset()
        self.visible = visible
        # Dùng lại TicketFilter của API: ?status=&priority=&assignee=&category=...
        qs = TicketFilter(self.request.GET, queryset=visible).qs
        if q := self.request.GET.get("q", "").strip():
            qs = qs.filter(
                Q(title__icontains=q) | Q(description__icontains=q) | Q(code__iexact=q)
            )
        return qs

    def get_template_names(self):
        if is_htmx(self.request):
            return ["tickets/partials/ticket_results.html"]  # chỉ trả phần kết quả
        return ["tickets/ticket_list.html"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Đếm trên ticket người này được xem (chưa áp bộ lọc), mỗi người thấy số của mình
        context["stats"] = self.visible.aggregate(
            total=Count("id"),
            new=Count("id", filter=Q(status=Ticket.Status.NEW)),
            in_progress=Count("id", filter=Q(status=Ticket.Status.IN_PROGRESS)),
            done=Count(
                "id",
                filter=Q(status__in=[Ticket.Status.RESOLVED, Ticket.Status.CLOSED]),
            ),
        )
        get = self.request.GET
        context["current"] = {
            key: get.get(key, "")
            for key in (
                "q",
                "status",
                "priority",
                "category",
                "assignee",
                "sla_breached",
            )
        }
        context["is_filtered"] = any(context["current"].values())
        context["status_choices"] = Ticket.Status.choices
        context["priority_choices"] = Ticket.Priority.choices
        context["categories"] = Category.objects.filter(is_active=True)
        if current_user(self.request).role == User.Role.MANAGER:
            context["agents"] = User.objects.filter(role=User.Role.AGENT).order_by(
                "first_name", "username"
            )
        return context

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        # Cùng URL nhưng trả nội dung khác nhau tuỳ header HX-Request:
        # báo cho trình duyệt không lấy nhầm bản cache khi bấm Back
        patch_vary_headers(response, ["HX-Request"])
        return response


# ------------------------------------------------------------------ Chi tiết
class TicketDetailView(LoginRequiredMixin, TicketQuerysetMixin, DetailView):
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ticket, user = self.object, current_user(self.request)
        is_open = ticket.status != Ticket.Status.CLOSED

        context["transitions"] = available_transitions(ticket, user)
        context["can_assign"] = user.role == User.Role.MANAGER and is_open
        context["can_claim"] = (
            user.role == User.Role.AGENT and is_open and ticket.assignee_id is None
        )
        context["can_edit"] = can_edit(ticket, user)
        context["can_delete"] = user.role == User.Role.MANAGER
        if context["can_assign"]:
            context["assign_form"] = AssignForm(
                initial={"assignee": ticket.assignee_id}
            )
        context.update(comment_context(ticket, user))
        # US10: ai xem được ticket thì xem được lịch sử; mới nhất trước (Meta.ordering)
        context["events"] = ticket.events.select_related("actor")
        # US11
        context["attachments"] = ticket.attachments.select_related("uploaded_by")
        if is_open:
            context["attachment_form"] = AttachmentForm()
        return context


def can_edit(ticket: Ticket, user: User) -> bool:
    # Khách chỉ sửa được nội dung khi ticket còn Mới (chưa ai xử lý)
    return ticket.created_by_id == user.id and ticket.status == Ticket.Status.NEW


def comment_context(ticket: Ticket, user: User, form=None) -> dict:
    comments = ticket.comments.select_related("author")
    if user.role == User.Role.CUSTOMER:
        comments = comments.filter(is_internal=False)  # khách không thấy ghi chú nội bộ
    return {
        "ticket": ticket,
        "comments": comments,
        "comment_form": form or CommentForm(user=user),
    }


# ------------------------------------------------------------------ Tạo / sửa / xoá
class TicketCreateView(LoginRequiredMixin, RoleRequiredMixin, CreateView):
    # Giống API: chỉ khách hàng tạo ticket
    allowed_roles = (User.Role.CUSTOMER,)
    form_class = TicketForm
    object: Ticket  # có giá trị sau form_valid
    template_name = "tickets/ticket_form.html"

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        response = super().form_valid(form)
        messages.success(
            self.request,
            f"Đã gửi yêu cầu {self.object.code}. Bạn sẽ nhận email xác nhận.",
        )
        return response

    def get_success_url(self):
        return reverse("tickets:detail", args=[self.object.pk])


class TicketUpdateView(
    LoginRequiredMixin, TicketQuerysetMixin, UserPassesTestMixin, UpdateView
):
    form_class = TicketForm
    template_name = "tickets/ticket_form.html"

    def test_func(self):
        return can_edit(self.get_object(), current_user(self.request))

    def form_valid(self, form):
        old = Ticket.objects.get(pk=self.object.pk)  # bản trước khi sửa, để ghi lịch sử
        with transaction.atomic():
            response = super().form_valid(form)
            if form.changed_data:
                record_event(
                    self.object,
                    current_user(self.request),
                    TicketEvent.Kind.UPDATED,
                    describe_update(old, self.object, form.changed_data),
                )
        messages.success(self.request, "Đã lưu thay đổi.")
        return response

    def get_success_url(self):
        return reverse("tickets:detail", args=[self.object.pk])


class TicketDeleteView(
    LoginRequiredMixin, RoleRequiredMixin, TicketQuerysetMixin, DeleteView
):
    # Không có trong api-spec: chỉ để quản lý dọn ticket tạo nhầm
    allowed_roles = (User.Role.MANAGER,)
    success_url = reverse_lazy("tickets:list")

    def form_valid(self, form):
        messages.success(self.request, f"Đã xoá ticket {self.object.code}.")
        return super().form_valid(form)


# ------------------------------------------------------------------ Thao tác nghiệp vụ
class TicketActionView(LoginRequiredMixin, TicketQuerysetMixin, View):
    """Khung chung cho các nút trên trang chi tiết: chỉ nhận POST, gọi service,
    báo kết quả bằng messages rồi quay về trang chi tiết."""

    http_method_names = ["post"]

    def post(self, request, pk):
        # Đi qua get_queryset: ticket không được xem thì 404 (chống IDOR)
        ticket = get_object_or_404(self.get_queryset(), pk=pk)
        try:
            message = self.perform(request, ticket)
        except (
            TicketClosedError,
            TicketAlreadyClaimedError,
            InvalidAssigneeError,
            InvalidTransitionError,
            TransitionNotAllowedError,
        ) as exc:
            messages.error(request, str(exc))
        else:
            if message:
                messages.success(request, message)
        return redirect("tickets:detail", pk=ticket.pk)

    def perform(self, request, ticket) -> str:
        raise NotImplementedError


class TicketAssignView(RoleRequiredMixin, TicketActionView):
    allowed_roles = (User.Role.MANAGER,)

    def perform(self, request, ticket):
        form = AssignForm(request.POST)
        if not form.is_valid():
            messages.error(request, "Vui lòng chọn nhân viên hỗ trợ.")
            return ""
        agent = form.cleaned_data["assignee"]
        assign_ticket(ticket.pk, agent, actor=current_user(request))
        return f"Đã giao {ticket.code} cho {agent.get_full_name() or agent.username}."


class TicketClaimView(RoleRequiredMixin, TicketActionView):
    allowed_roles = (User.Role.AGENT,)

    def perform(self, request, ticket):
        claim_ticket(ticket.pk, request.user)
        return f"Bạn đã nhận xử lý {ticket.code}."


class TicketTransitionView(TicketActionView):
    MESSAGES = {
        Ticket.Status.RESOLVED: "Đã đánh dấu xử lý xong. Khách hàng sẽ nhận email xác nhận.",
        Ticket.Status.CLOSED: "Ticket đã được đóng.",
        Ticket.Status.IN_PROGRESS: "Đã mở lại ticket.",
    }

    def perform(self, request, ticket):
        new_status = request.POST.get("status", "")
        if new_status not in Ticket.Status.values:
            messages.error(request, "Trạng thái không hợp lệ.")
            return ""
        transition_ticket(ticket.pk, request.user, new_status)
        return self.MESSAGES[new_status]


class CommentCreateView(LoginRequiredMixin, TicketQuerysetMixin, View):
    """Thêm bình luận. Gọi bằng HTMX thì chỉ trả lại khung bình luận, không tải lại trang."""

    http_method_names = ["post"]

    def post(self, request, pk):
        ticket = get_object_or_404(self.get_queryset(), pk=pk)
        form = CommentForm(request.POST, user=request.user)
        saved = form.is_valid()
        if saved:
            form.instance.ticket = ticket
            form.instance.author = request.user
            form.save()
        if is_htmx(request):
            return render(
                request,
                "tickets/partials/comments.html",
                # Gửi xong thì trả form trống, lỗi thì trả lại form kèm thông báo
                comment_context(ticket, request.user, None if saved else form),
            )
        if not saved:
            messages.error(request, "Nội dung bình luận không được để trống.")
        return HttpResponseRedirect(
            reverse("tickets:detail", args=[ticket.pk]) + "#comments"
        )


class AttachmentCreateView(LoginRequiredMixin, TicketQuerysetMixin, View):
    """Đính kèm tệp vào ticket (US11). Ai xem được ticket chưa đóng thì đính kèm được."""

    http_method_names = ["post"]

    def post(self, request, pk):
        ticket = get_object_or_404(self.get_queryset(), pk=pk)  # chống IDOR
        form = AttachmentForm(request.POST, request.FILES)
        if not form.is_valid():
            messages.error(request, str(form.errors["file"][0]))
        else:
            try:
                attachment = add_attachment(
                    ticket.pk, current_user(request), form.cleaned_data["file"]
                )
            except TicketClosedError as exc:
                messages.error(request, str(exc))
            except (
                ValidationError
            ) as exc:  # service kiểm tra lại, phòng gọi từ chỗ khác
                messages.error(request, exc.messages[0])
            else:
                messages.success(request, f"Đã đính kèm {attachment.original_name}.")
        return HttpResponseRedirect(
            reverse("tickets:detail", args=[ticket.pk]) + "#attachments"
        )


class AttachmentDownloadView(LoginRequiredMixin, TicketQuerysetMixin, View):
    """Tải tệp đính kèm. Tệp của ticket không được xem thì 404 (US11 kịch bản 4)."""

    def get(self, request, pk, attachment_id):
        ticket = get_object_or_404(self.get_queryset(), pk=pk)
        attachment = get_object_or_404(Attachment, pk=attachment_id, ticket=ticket)
        return attachment_response(attachment)


# ------------------------------------------------------------------ Thống kê, xuất Excel
class ManagerOnlyMixin(LoginRequiredMixin, RoleRequiredMixin):
    allowed_roles = (User.Role.MANAGER,)


class TicketStatsView(ManagerOnlyMixin, TemplateView):
    template_name = "tickets/ticket_stats.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # Số liệu lấy từ cache Redis (5 phút), tự xoá khi ticket thay đổi (services.py)
        context.update(dashboard_stats())
        return context


class ExportCreateView(ManagerOnlyMixin, View):
    """Nút "Xuất Excel" ở trang danh sách: xuất đúng các ticket đang lọc (US15)."""

    http_method_names = ["post"]

    def post(self, request):
        filters, errors = clean_export_filters(request.POST)
        if errors:
            return render(
                request,
                "tickets/partials/export_status.html",
                {"error": "Bộ lọc không hợp lệ, vui lòng kiểm tra lại."},
            )
        job = start_export(request.user, filters)
        return render(request, "tickets/partials/export_status.html", {"job": job})


class ExportStatusView(ManagerOnlyMixin, View):
    """HTMX hỏi lại mỗi 2 giây cho tới khi báo cáo xong."""

    def get(self, request, pk):
        job = get_object_or_404(ExportJob, pk=pk, created_by=request.user)
        return render(request, "tickets/partials/export_status.html", {"job": job})
