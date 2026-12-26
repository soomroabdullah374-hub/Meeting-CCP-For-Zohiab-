import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.utils import timezone


class Role(models.TextChoices):
    ADMIN = "admin"
    USER = "user"


class UserManager(BaseUserManager):
    def create_user(self, email, name="", role=Role.USER):
        user = self.model(email=email.strip().lower(), name=name, role=role)
        user.set_unusable_password()
        user.save(using=self._db)
        return user


class User(AbstractBaseUser):
    email = models.EmailField(unique=True)
    name = models.CharField(max_length=80, blank=True)
    role = models.CharField(max_length=10, choices=Role, default=Role.USER)
    is_blocked = models.BooleanField(default=False)
    monthly_minutes_limit = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    USERNAME_FIELD = "email"
    objects = UserManager()

    @property
    def is_active(self):
        return not self.is_blocked

    @property
    def is_admin(self):
        return self.role == Role.ADMIN

    @property
    def display_name(self):
        return self.name or self.email.split("@")[0]


class Invite(models.Model):
    email = models.EmailField()
    role = models.CharField(max_length=10, choices=Role, default=Role.USER)
    token_hash = models.CharField(max_length=64, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-id"]

    @staticmethod
    def hash(token):
        return hashlib.sha256(token.encode()).hexdigest()

    @classmethod
    def issue(cls, email, role=Role.USER, days=7):
        """Return (invite, token). The token is shown once and only its hash is kept."""
        token = secrets.token_urlsafe(32)
        invite = cls.objects.create(
            email=email.strip().lower(),
            role=role,
            token_hash=cls.hash(token),
            expires_at=timezone.now() + timedelta(days=days),
        )
        return invite, token

    @classmethod
    def usable(cls, email, token):
        return cls.objects.filter(
            email=email.strip().lower(),
            token_hash=cls.hash(token or ""),
            used_at=None,
            expires_at__gt=timezone.now(),
        ).first()
