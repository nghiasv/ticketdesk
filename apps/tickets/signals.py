"""Phản ứng khi ticket thay đổi, áp dụng cho mọi đường vào: API, form HTML, admin.

Lưu ý: bulk_create / update() không phát signal. seed_tickets dùng bulk_create nên
không gửi 10.000 email; update_sla_breaches tự xoá cache vì dùng update().
"""

from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Ticket, TicketEvent
from .services import invalidate_stats, queue_ticket_email, record_event


@receiver(post_save, sender=Ticket)
def ticket_saved(sender, instance, created, raw=False, **kwargs):
    if raw:  # đang loaddata fixture: không gửi mail, không đụng cache
        return
    transaction.on_commit(invalidate_stats)
    if created:
        record_event(instance, instance.created_by, TicketEvent.Kind.CREATED)  # US10
        queue_ticket_email(instance.pk, "created")  # US12 kịch bản 1


@receiver(post_delete, sender=Ticket)
def ticket_deleted(sender, instance, **kwargs):
    transaction.on_commit(invalidate_stats)
