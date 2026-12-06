import enum
from datetime import datetime
from sqlalchemy import Column, Integer, String, Boolean, DateTime, ForeignKey, JSON, TypeDecorator, or_
from sqlalchemy.orm import relationship
from app.database import Base


class UserRole(str, enum.Enum):
    SYSADMIN = "SYSADMIN"
    EXECUTIVE = "EXECUTIVE"
    TFM = "TFM"
    STUDY_DIRECTOR = "STUDY_DIRECTOR"
    PLANNING_COORDINATOR = "PLANNING_COORDINATOR"
    QA = "QA"
    ANALYST = "ANALYST"
    TECHNICIAN = "TECHNICIAN"
    ADMIN = "ADMIN"


class DynamicRole(str):
    """SYSADMIN tarafından çalışma zamanında eklenen özel roller için UserRole uyumlu sarmalayıcı."""

    @property
    def value(self) -> str:
        return str(self)


class FlexibleRoleType(TypeDecorator):
    """Hem standart UserRole enum değerlerini hem de dinamik oluşturulan özel rol kodlarını saklar."""

    impl = String(64)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, enum.Enum):
            return value.value
        return str(value).strip().upper()

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        val_str = str(value).strip().upper()
        try:
            return UserRole(val_str)
        except ValueError:
            return DynamicRole(val_str)


class UserRoleMembership(Base):
    __tablename__ = "user_role_memberships"

    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role_code = Column(FlexibleRoleType(), primary_key=True, index=True)


def role_code(value) -> str:
    return value.value if isinstance(value, UserRole) else str(value or "").strip().upper()


def user_role_codes(user) -> list[str]:
    primary = role_code(getattr(user, "role", None))
    extras = (role_code(member.role_code) for member in getattr(user, "role_memberships", ()))
    return list(dict.fromkeys(code for code in (primary, *extras) if code))


def has_role(user, *roles) -> bool:
    return not set(user_role_codes(user)).isdisjoint(role_code(role) for role in roles)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, index=True, nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=True)
    phone = Column(String(60), nullable=True)
    hashed_password = Column(String(255), nullable=True)
    full_name = Column(String(255), nullable=False)
    role = Column(FlexibleRoleType(), default=UserRole.ANALYST, nullable=False)
    department = Column(String(120), nullable=True)
    is_active = Column(Boolean, default=True)

    qualifications = Column(JSON, default=list)

    custom_screen_permissions = Column(JSON, default=dict, nullable=True)

    max_daily_hours = Column(Integer, default=9)

    odoo_instance_uuid = Column(String(128), nullable=True, index=True)
    odoo_db = Column(String(128), nullable=True, index=True)
    odoo_user_id = Column(Integer, nullable=True, index=True)
    odoo_login_hint = Column(String(255), nullable=True)
    sso_enabled = Column(Boolean, default=False, nullable=True)
    token_version = Column(Integer, default=1, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    role_memberships = relationship(
        UserRoleMembership,
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by=UserRoleMembership.role_code,
    )

    @property
    def roles(self) -> list[str]:
        return user_role_codes(self)

    def replace_roles(self, codes: list[str]) -> None:
        self.role = codes[0]
        self.role_memberships = [
            member for member in self.role_memberships if role_code(member.role_code) in codes[1:]
        ]
        existing = {role_code(member.role_code) for member in self.role_memberships}
        self.role_memberships.extend(
            UserRoleMembership(role_code=code) for code in codes[1:] if code not in existing
        )

    @classmethod
    def with_role(cls, role):
        return or_(cls.role == role, cls.role_memberships.any(UserRoleMembership.role_code == role))

    directed_studies = relationship("Study", foreign_keys="[Study.study_director_id]", back_populates="study_director")
    qa_studies = relationship("Study", foreign_keys="[Study.qa_officer_id]", back_populates="qa_officer")
    assigned_steps = relationship("StudyStep", secondary="study_step_assignees", back_populates="assignees")
