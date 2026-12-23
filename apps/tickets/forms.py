"""Form cho giao diện web (tuần 9). Quy tắc giống API: cùng giới hạn, cùng thông báo."""

from typing import cast

from django import forms

from apps.accounts.models import User

from .attachments import ACCEPT, validate_attachment
from .models import Category, Comment, Ticket


class TicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["title", "description", "category", "priority"]
        labels = {"category": "Danh mục", "priority": "Mức ưu tiên"}
        widgets = {
            "title": forms.TextInput(
                attrs={"placeholder": "Ví dụ: Không đăng nhập được email"}
            ),
            "description": forms.Textarea(
                attrs={
                    "rows": 6,
                    "placeholder": "Mô tả chi tiết vấn đề, các bước đã thử...",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Chỉ cho chọn danh mục đang dùng; ticket cũ vẫn giữ được danh mục đã ẩn
        active = Category.objects.filter(is_active=True)
        if self.instance.pk:
            active = active | Category.objects.filter(pk=self.instance.category_id)
        category = cast(forms.ModelChoiceField, self.fields["category"])
        category.queryset = active.distinct()
        category.empty_label = "Chọn danh mục"

    def clean_title(self):
        # Giống validate_title của API
        title = self.cleaned_data["title"].strip()
        if len(title) < 5:
            raise forms.ValidationError("Tiêu đề tối thiểu 5 kí tự")
        return title


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ["content", "is_internal"]
        labels = {
            "content": "",
            "is_internal": "Ghi chú nội bộ (khách hàng không thấy)",
        }
        widgets = {
            "content": forms.Textarea(
                attrs={"rows": 3, "placeholder": "Viết bình luận..."}
            )
        }
        # Form tự cắt khoảng trắng: "   " thành rỗng và báo lỗi "required"
        error_messages = {
            "content": {"required": "Nội dung bình luận không được để trống"}
        }

    def __init__(self, *args, user: User, **kwargs):
        super().__init__(*args, **kwargs)
        if user.role == User.Role.CUSTOMER:
            # Khách không được tạo ghi chú nội bộ: bỏ hẳn ô này khỏi form
            del self.fields["is_internal"]


class AgentChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj) -> str:
        return obj.get_full_name() or obj.username


class AssignForm(forms.Form):
    assignee = AgentChoiceField(
        label="Giao cho",
        queryset=User.objects.filter(role=User.Role.AGENT, is_active=True).order_by(
            "first_name", "username"
        ),
        empty_label="Chọn nhân viên",
    )


class AttachmentForm(forms.Form):
    """Đính kèm tệp (US11). Luật kiểm tra dùng chung với API (attachments.py)."""

    file = forms.FileField(
        label="Chọn tệp",
        widget=forms.ClearableFileInput(attrs={"accept": ACCEPT}),
        error_messages={"required": "Vui lòng chọn tệp."},
    )

    def clean_file(self):
        file = self.cleaned_data["file"]
        validate_attachment(file)
        return file
