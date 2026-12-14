import factory
from django.utils import timezone

from apps.accounts.models import User
from apps.tickets.models import Category, Comment, Ticket

PASSWORD = "matkhau123"


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda o: f"{o.username}@example.com")
    role = User.Role.CUSTOMER
    # Băm mật khẩu như khi đăng ký thật, để test được đăng nhập lấy JWT
    password = factory.django.Password(PASSWORD)


class AgentFactory(UserFactory):
    username = factory.Sequence(lambda n: f"nhanvien{n}")
    role = User.Role.AGENT


class ManagerFactory(UserFactory):
    username = factory.Sequence(lambda n: f"quanly{n}")
    role = User.Role.MANAGER


class CategoryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Category
        django_get_or_create = ["name"]

    name = "Phần mềm"


class TicketFactory(factory.django.DjangoModelFactory):
    """Mặc định là ticket Mới, chưa có người xử lý.

    Dùng trait để tạo ticket ở trạng thái khác cho đúng ràng buộc dữ liệu:
        TicketFactory(in_progress=True)  # có sẵn nhân viên phụ trách
        TicketFactory(resolved=True)     # có resolved_at
        TicketFactory(closed=True)
    """

    class Meta:
        model = Ticket

    title = factory.Faker("sentence", nb_words=5, locale="vi_VN")
    description = factory.Faker("paragraph", locale="vi_VN")
    category = factory.SubFactory(CategoryFactory)
    created_by = factory.SubFactory(UserFactory)

    class Params:
        in_progress = factory.Trait(
            status=Ticket.Status.IN_PROGRESS,
            assignee=factory.SubFactory(AgentFactory),
        )
        resolved = factory.Trait(
            status=Ticket.Status.RESOLVED,
            assignee=factory.SubFactory(AgentFactory),
            resolved_at=factory.LazyFunction(timezone.now),
        )
        closed = factory.Trait(
            status=Ticket.Status.CLOSED,
            assignee=factory.SubFactory(AgentFactory),
            resolved_at=factory.LazyFunction(timezone.now),
        )


class CommentFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Comment

    ticket = factory.SubFactory(TicketFactory)
    author = factory.SelfAttribute("ticket.created_by")
    content = factory.Faker("sentence", locale="vi_VN")
