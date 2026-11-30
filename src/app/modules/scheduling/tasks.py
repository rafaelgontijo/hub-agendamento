import logging
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload
from taskiq import TaskiqDepends

from app.config import Settings
from app.modules.scheduling.domain.models import Appointment, Reminder
from app.modules.tenants.adapters.sqlalchemy_repo import (
    SqlAlchemyCustomerRepository,
    SqlAlchemyTenantChannelRepository,
    SqlAlchemyTenantRepository,
)
from app.shared.broker import broker
from app.shared.schemas import ChannelRegistryPort, RespostaRica, TemplatePayload
from app.shared.security import resolve_channel_credentials

logger = logging.getLogger(__name__)


async def process_due_reminders(
    *,
    session: AsyncSession,
    settings: Settings,
    channel_registry: ChannelRegistryPort,
    now: datetime | None = None,
    batch_size: int = 50,
) -> dict[str, int]:
    """Process due reminders using FOR UPDATE SKIP LOCKED and send channel templates."""
    resolved_now = now or datetime.now(tz=UTC)
    stmt = (
        select(Reminder)
        .options(selectinload(Reminder.appointment).selectinload(Appointment.items))
        .where(
            Reminder.status == "pending",
            Reminder.scheduled_for <= resolved_now,
        )
        .order_by(Reminder.scheduled_for)
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    due_reminders = list((await session.execute(stmt)).scalars().all())

    tenant_repo = SqlAlchemyTenantRepository(session)
    customer_repo = SqlAlchemyCustomerRepository(session)
    channel_repo = SqlAlchemyTenantChannelRepository(session)

    counts = {"sent": 0, "cancelled": 0, "failed": 0}

    for reminder in due_reminders:
        appointment = reminder.appointment
        if appointment is None or appointment.status not in {"scheduled", "confirmed"}:
            reminder.status = "cancelled"
            counts["cancelled"] += 1
            continue

        tenant = await tenant_repo.get_by_id(reminder.tenant_id)
        customer = await customer_repo.get_by_id(reminder.tenant_id, appointment.customer_id)
        channels = await channel_repo.list_by_tenant(reminder.tenant_id)
        whatsapp_channel = next(
            (ch for ch in channels if ch.channel_type == "whatsapp" and ch.is_active),
            None,
        )

        if tenant is None or customer is None or whatsapp_channel is None:
            reminder.status = "failed"
            reminder.error_message = "Missing active tenant, customer, or WhatsApp channel"
            counts["failed"] += 1
            continue

        tz = ZoneInfo(tenant.timezone)
        when_str = appointment.starts_at.astimezone(tz).strftime("%d/%m/%Y às %H:%M")
        template_response = RespostaRica(
            kind="template",
            template=TemplatePayload(
                name=settings.whatsapp_reminder_template_name,
                language_code=settings.whatsapp_reminder_template_lang,
                body_parameters=[
                    customer.name or "Cliente",
                    tenant.name,
                    when_str,
                ],
                button_payloads=[
                    f"CONFIRM_APPT:{appointment.id}",
                    f"RESCHEDULE_APPT:{appointment.id}",
                    f"CANCEL_APPT:{appointment.id}",
                ],
            ),
        )

        credentials = resolve_channel_credentials(
            channel_type="whatsapp",
            external_account_id=whatsapp_channel.external_account_id,
            access_token_encrypted=whatsapp_channel.access_token_encrypted,
            whatsapp_flow_id=whatsapp_channel.whatsapp_flow_id,
            settings=settings,
        )

        try:
            sender = channel_registry.get("whatsapp")
            sent_id = await sender.send_response(
                recipient_phone=customer.phone,
                response=template_response,
                credentials=credentials,
            )
            reminder.status = "sent"
            reminder.sent_at = resolved_now
            reminder.external_message_id = sent_id
            reminder.error_message = None
            counts["sent"] += 1
        except Exception as exc:
            logger.exception("Failed to send reminder %s", reminder.id)
            reminder.status = "failed"
            reminder.error_message = str(exc)[:500]
            counts["failed"] += 1

    await session.commit()
    return counts


@broker.task(
    task_name="scheduling.dispatch_due_reminders",
    schedule=[{"cron": "*/1 * * * *"}],
)
async def dispatch_due_reminders_task(
    request: Request = TaskiqDepends(),
) -> dict[str, int]:
    """Scheduled Taskiq cron job that dispatches due appointment reminders every minute."""
    settings: Settings = request.app.state.settings
    registry: ChannelRegistryPort = request.app.state.channel_registry
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory

    async with session_factory() as session:
        return await process_due_reminders(
            session=session,
            settings=settings,
            channel_registry=registry,
        )
