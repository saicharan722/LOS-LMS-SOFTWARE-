"""Short-lived bearer access, rotating HttpOnly refresh, and immediate device revocation."""

import hashlib
import ipaddress
import secrets
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.exceptions import TokenError
from ..models import AccessEvent, ApiGrant


def audit(request, event, membership=None, grant=None):
    try:
        ip = str(ipaddress.ip_address(request.META.get("REMOTE_ADDR", "")))
    except ValueError:
        ip = None
    AccessEvent.objects.create(
        workspace_id=membership.workspace_id if membership else None,
        actor=membership.actor if membership else "",
        event=event,
        ip_address=ip,
        session_reference=str(grant.id) if grant else "",
    )


def active_member(m):
    p = next((p for p in m.workspace.data["profiles"] if p["id"] == m.actor), None)
    if not p or not p["active"] or not m.user.is_active:
        raise AuthenticationFailed("Account unavailable. Contact an administrator.")
    return p


def legal_grant(grant, token):
    if not grant or grant.revoked or grant.expires <= timezone.now():
        raise AuthenticationFailed("Your session has expired. Sign in again.")
    m = grant.membership
    if (
        str(m.user_id) != str(token.get("user_id"))
        or m.session_version != grant.session_version
        or token.get("version") != m.session_version
    ):
        raise AuthenticationFailed("Sign in again to use the updated account.")
    active_member(m)
    return m


class WorkspaceJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if not result:
            return None
        user, token = result
        try:
            grant = (
                ApiGrant.objects.select_related(
                    "membership__workspace", "membership__user"
                )
                .filter(pk=token.get("sid"))
                .first()
            )
        except (ValueError, TypeError):
            raise AuthenticationFailed("Invalid session reference.")
        m = legal_grant(grant, token)
        request.lending_identity = (m.workspace_id, m.actor)
        request._request.lending_identity = request.lending_identity
        request.lending_grant = grant
        request.lending_member = m
        return user, token


def token_digest(jti):
    return hashlib.sha256(str(jti).encode()).hexdigest()


def bind(response, grant):
    m = grant.membership
    active_member(m)
    refresh = RefreshToken.for_user(m.user)
    refresh["sid"] = str(grant.id)
    refresh["version"] = m.session_version
    refresh.set_exp(lifetime=min(timedelta(hours=12), grant.expires - timezone.now()))
    grant.refresh_digest = token_digest(refresh["jti"])
    grant.save(update_fields=["refresh_digest"])
    response.data["access"] = str(refresh.access_token)
    response.data["token_type"] = "Bearer"
    response.data["expires_in"] = 300
    response.set_cookie(
        settings.REFRESH_COOKIE,
        str(refresh),
        max_age=max(0, int((grant.expires - timezone.now()).total_seconds())),
        httponly=True,
        secure=settings.JWT_COOKIE_SECURE,
        samesite="Lax",
        path="/api/v1/auth/",
    )
    response["Cache-Control"] = "no-store"
    return response


def start(response, m, request):
    active_member(m)
    g = ApiGrant.objects.create(
        membership=m,
        session_version=m.session_version,
        expires=timezone.now() + timedelta(hours=12),
    )
    audit(request, "Sign-in successful", m, g)
    return bind(response, g)


def decode(raw):
    try:
        return RefreshToken(raw)
    except (TokenError, TypeError, ValueError):
        raise AuthenticationFailed("Refresh token is no longer valid.")


@transaction.atomic
def rotate(response, request):
    raw = request.COOKIES.get(settings.REFRESH_COOKIE)
    if not raw:
        raise AuthenticationFailed("Sign in to continue.")
    t = decode(raw)
    g = (
        ApiGrant.objects.select_for_update()
        .select_related("membership__workspace", "membership__user")
        .filter(pk=t.get("sid"))
        .first()
    )
    m = legal_grant(g, t)
    if not secrets.compare_digest(g.refresh_digest, token_digest(t["jti"])):
        raise AuthenticationFailed("This refresh token has already been rotated.")
    t.blacklist()
    return bind(response, g)


def retire_cookie(request):
    raw = request.COOKIES.get(settings.REFRESH_COOKIE)
    if not raw:
        return
    try:
        t = RefreshToken(raw)
        ApiGrant.objects.filter(pk=t.get("sid")).update(revoked=True)
        t.blacklist()
    except (TokenError, ValueError, TypeError):
        pass
