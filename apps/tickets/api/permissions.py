from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.accounts.models import User


class IsStaffOrOwnerReadOnly(BasePermission):
    """Nhân viên quản lý toàn quyền còn khách chỉ đọc và sửa ticket của mình"""

    def has_permission(self, request, view):
        if view.action == "create":
            return request.user.role == User.Role.CUSTOMER
        return True

    def has_object_permission(self, request, view, obj):
        if request.user.role in (User.Role.AGENT, User.Role.MANAGER):
            return True
        return obj.created_by_id == request.user.id and (
            request.method in SAFE_METHODS or request.method == "PATCH"
        )


class IsManager(BasePermission):
    def has_permission(self, request, view):
        return request.user.role == User.Role.MANAGER


class IsAgent(BasePermission):
    def has_permission(self, request, view):
        return request.user.role == User.Role.AGENT
