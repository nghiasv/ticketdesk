"""Kiểm tra tệp đính kèm (US11). Form web và API cùng gọi để có chung luật, chung thông báo."""

from pathlib import Path
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.http import FileResponse

if TYPE_CHECKING:
    from .models import Attachment

MAX_SIZE = 10 * 1024 * 1024  # 10 MB
UNSUPPORTED_TYPE = "Loại tệp không được hỗ trợ"
TOO_LARGE = "Tệp vượt quá 10 MB"

# Đuôi tệp được phép -> (content type, các chữ ký byte đầu tệp hợp lệ).
# Kiểm tra cả nội dung thật: tệp setup.exe đổi tên thành anh.png vẫn bị chặn.
OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # định dạng Word 97-2003 (.doc)
ZIP = b"PK\x03\x04"  # .docx là tệp zip
ALLOWED: dict[str, tuple[str, tuple[bytes, ...]]] = {
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".doc": ("application/msword", (OLE,)),
    ".docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        (ZIP,),
    ),
}
ACCEPT = ",".join(ALLOWED)  # cho thuộc tính accept của <input type="file">


def validate_attachment(file: UploadedFile) -> str:
    """Trả về content type chuẩn của tệp, hoặc báo ValidationError.

    Không tin content type trình duyệt gửi lên (client tự đặt được), chỉ tin
    đuôi tệp và các byte đầu tệp.
    """
    if file.size is None or file.size > MAX_SIZE:
        raise ValidationError(TOO_LARGE, code="file_too_large")

    rule = ALLOWED.get(Path(file.name or "").suffix.lower())
    if rule is None:
        raise ValidationError(UNSUPPORTED_TYPE, code="unsupported_file_type")
    content_type, signatures = rule

    file.seek(0)
    head = file.read(8)
    file.seek(0)
    if not any(head.startswith(sig) for sig in signatures):
        raise ValidationError(UNSUPPORTED_TYPE, code="unsupported_file_type")
    return content_type


def attachment_response(attachment: "Attachment") -> FileResponse:
    # Luôn tải về (as_attachment), không mở thẳng trong trình duyệt: tệp do người
    # dùng gửi lên, không để trình duyệt chạy nội dung của nó trên tên miền TicketDesk
    return FileResponse(
        attachment.file.open("rb"),
        as_attachment=True,
        filename=attachment.original_name,
        content_type=attachment.content_type,
    )
