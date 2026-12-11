"""One-time, non-destructive migration of existing Lendora PostgreSQL aggregates."""

import base64
import json
import re
import uuid
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from lending.domain import LIVE_ID, digest
from lending.models import (
    Workspace,
    Membership,
    PrivateDocument,
    AuditEvent,
    PaymentOrder,
    LegacyImport,
)


class Command(BaseCommand):
    help = "Import previous loan workspaces without moving sessions, tokens, or plaintext credentials."

    def add_arguments(self, p):
        p.add_argument(
            "--dry-run",
            action="store_true",
            help="Report source counts; do not write anything.",
        )
        p.add_argument(
            "--include-demo",
            action="store_true",
            help="Also retain older isolated demonstration workspaces.",
        )

    def handle(self, *args, **opts):
        tables = set(connection.introspection.table_names())
        if "lendora_workspaces" not in tables:
            self.stdout.write("No previous lending schema found. Nothing to import.")
            return
        with connection.cursor() as c:
            c.execute(
                "SELECT id,demo,data,created_at FROM lendora_workspaces ORDER BY created_at"
            )
            source = c.fetchall()
        done = 0
        skipped = 0
        for old_id, demo, raw, created in source:
            if demo and not opts["include_demo"]:
                continue
            if LegacyImport.objects.filter(source=old_id).exists():
                skipped += 1
                continue
            data = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(data, dict) or not all(
                k in data for k in ("profiles", "applications", "payments", "products")
            ):
                raise CommandError(
                    "Source workspace is not a compatible lending aggregate."
                )
            if opts["dry_run"]:
                self.stdout.write(
                    f"Would import {old_id}: {len(data['profiles'])} profiles, {len(data['applications'])} applications, {len(data['payments'])} receipts."
                )
                continue
            target = (
                uuid.UUID(LIVE_ID)
                if old_id == "lendora-live"
                else uuid.uuid5(uuid.NAMESPACE_URL, "lendora-import:" + old_id)
            )
            with transaction.atomic():
                # Never merge or overwrite a separately initialized institution silently.
                if Workspace.objects.filter(pk=target).exists():
                    raise CommandError(
                        "A target institution already exists. Back up both databases and reconcile them before importing."
                    )
                w = Workspace.objects.create(pk=target, demo=demo, data=data)
                with connection.cursor() as c:
                    if "lendora_accounts" in tables and not demo:
                        c.execute(
                            "SELECT id,email,password_hash,recovery_hash,failures,locked_until FROM lendora_accounts WHERE workspace=%s",
                            [old_id],
                        )
                        for (
                            actor,
                            email,
                            pwh,
                            recovery,
                            failures,
                            locked,
                        ) in c.fetchall():
                            if (
                                get_user_model()
                                .objects.filter(username=email.lower())
                                .exists()
                            ):
                                raise CommandError(
                                    "Existing account email conflicts with a source account. No partial records were imported."
                                )
                            if not re.fullmatch(r"[0-9a-f]{32}:[0-9a-f]{128}", pwh):
                                raise CommandError(
                                    "Unrecognized source password hash; refusing an unsafe account conversion."
                                )
                            salt, h = pwh.split(":")
                            u = get_user_model().objects.create(
                                username=email.lower(),
                                email=email.lower(),
                                password="lendora_scrypt$" + salt + "$" + h,
                            )
                            Membership.objects.create(
                                user=u,
                                workspace=w,
                                actor=actor,
                                recovery_hash="imported_sha256$" + recovery,
                                failures=failures,
                                locked_until=locked,
                            )
                    if "lendora_files" in tables:
                        c.execute(
                            "SELECT id,owner,name,mime,content FROM lendora_files WHERE workspace=%s",
                            [old_id],
                        )
                        for fid, owner, name, mime, content in c.fetchall():
                            PrivateDocument.objects.create(
                                workspace=w,
                                reference=fid,
                                owner=owner,
                                filename=name,
                                content_type=mime,
                                content=base64.b64decode(content, validate=True),
                            )
                    if "lendora_payment_orders" in tables:
                        c.execute(
                            "SELECT id,owner,loan,due,amount,principal,interest,balance_before,provider_payment,receipt,state FROM lendora_payment_orders WHERE workspace=%s",
                            [old_id],
                        )
                        for (
                            oid,
                            owner,
                            loan,
                            due,
                            amount,
                            principal,
                            interest,
                            balance,
                            provider,
                            receipt,
                            state,
                        ) in c.fetchall():
                            PaymentOrder.objects.create(
                                id=oid,
                                workspace=w,
                                owner=owner,
                                loan=loan,
                                due=due,
                                amount=amount,
                                principal=principal,
                                interest=interest,
                                balance_before=balance,
                                provider_payment=provider,
                                receipt=receipt or "",
                                state=state,
                            )
                    if "lendora_audit_events" in tables:
                        c.execute(
                            "SELECT id,actor,action,target,before_hash,after_hash,created_at FROM lendora_audit_events WHERE workspace=%s",
                            [old_id],
                        )
                        for eid, actor, act, ref, before, after, when in c.fetchall():
                            row = AuditEvent.objects.create(
                                id=uuid.uuid5(target, str(eid)),
                                workspace=w,
                                actor=actor,
                                action=act,
                                target=ref,
                                before_hash=before,
                                after_hash=after,
                            )
                            AuditEvent.objects.filter(pk=row.pk).update(created_at=when)
                LegacyImport.objects.create(
                    source=old_id, workspace=w, source_digest=digest(data)
                )
                done += 1
        self.stdout.write(
            self.style.SUCCESS(
                f"Imported {done} workspaces; {skipped} already imported. Source records and balances were not modified."
            )
        )
