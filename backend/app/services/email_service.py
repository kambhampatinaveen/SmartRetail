"""Background SMTP email service for Sai SmartRetail.

Features:
- Uses Python standard-library `smtplib` + `email.message.EmailMessage` (STARTTLS on port 587).
- Clean HTML templates with a plain-text fallback, branded "Sai SmartRetail".
- Strict deduplication via `email_delivery_logs(event_key, recipient_email)`.
- NEVER logs passwords, SMTP_APP_PASSWORD, or temporary credentials.
- Failures are logged and never crash the calling request (employee create / order checkout).
- If an employee invite email fails in the background, creates a manager `Alert` notification.
"""

from __future__ import annotations

import html
import logging
import smtplib
import ssl
from datetime import datetime, timezone
from decimal import Decimal
from email.message import EmailMessage
from typing import Any, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.db.session import SessionLocal
from app.models.analytics import Alert, EmailDeliveryLog
from app.models.ecommerce import Order, OrderItem, ReturnRequest, ReturnRequestItem, StockNotification
from app.models.enums import AlertSeverity, AlertType, UserRole
from app.models.shop import Shop
from app.models.user import User
from app.services.event_bus import event_bus

logger = logging.getLogger(__name__)


def _smtp_password() -> str:
    """Return SMTP app password with whitespace stripped (Gmail shows spaces in 16-char codes)."""
    return "".join((settings.SMTP_APP_PASSWORD or "").split())


def is_smtp_configured() -> bool:
    return bool(
        (settings.SMTP_HOST or "").strip()
        and (settings.SMTP_USERNAME or "").strip()
        and _smtp_password()
    )


def _frontend_base() -> str:
    return (settings.FRONTEND_URL or "http://localhost:5173").rstrip("/")


def _fmt_inr(value: Decimal | float | str | None) -> str:
    num = float(value or 0)
    return f"₹{num:,.2f}"


def _fmt_ist(dt: Optional[datetime]) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    return dt.astimezone(tz).strftime("%d %b %Y, %I:%M %p IST")


def _wrap_html(title: str, body_html: str) -> str:
    safe_title = html.escape(title)
    brand = html.escape(settings.MAIL_FROM_NAME or "Sai SmartRetail")
    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{safe_title}</title></head>
<body style="margin:0;padding:0;background:#f4f5f7;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#111111;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:28px 12px;">
    <tr>
      <td align="center">
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:580px;background:#ffffff;border:1px solid #d9dbe0;">
          <tr>
            <td style="padding:20px 28px;border-bottom:2px solid #2f63ff;background:#ffffff;">
              <span style="font-size:18px;font-weight:800;letter-spacing:0.06em;text-transform:uppercase;color:#111111;">{brand}</span>
            </td>
          </tr>
          <tr>
            <td style="padding:26px 28px;font-size:14px;line-height:1.55;color:#222222;">
              {body_html}
            </td>
          </tr>
          <tr>
            <td style="padding:16px 28px;border-top:1px solid #e5e7eb;font-size:11px;color:#6b6f78;background:#fafbfc;">
              This is an automated email from {brand}. Please do not reply with your password.
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def _send_smtp(to_email: str, subject: str, html_body: str, text_body: str) -> None:
    """Perform actual SMTP send over STARTTLS (or SSL on port 465)."""
    from_addr = (settings.SMTP_USERNAME or "").strip()
    from_name = (settings.MAIL_FROM_NAME or "Sai SmartRetail").strip()
    password = _smtp_password()
    host = (settings.SMTP_HOST or "smtp.gmail.com").strip()
    port = int(settings.SMTP_PORT or 587)

    msg = EmailMessage()
    msg["From"] = f"{from_name} <{from_addr}>"
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=15, context=context) as server:
            server.login(from_addr, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host, port, timeout=15) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(from_addr, password)
            server.send_message(msg)


def send_email_once(
    db: Session,
    *,
    event_key: str,
    recipient_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    shop_id: Optional[int] = None,
) -> tuple[bool, Optional[str]]:
    """Send an email at most once per `(event_key, recipient_email)`.

    Returns `(sent_ok, error_message_if_failed)`.
    """
    clean_email = recipient_email.strip().lower()
    if not clean_email:
        return False, "Missing recipient email."

    existing = db.scalar(
        select(EmailDeliveryLog).where(
            EmailDeliveryLog.event_key == event_key,
            EmailDeliveryLog.recipient_email == clean_email,
        )
    )
    if existing is not None and existing.status == "SENT":
        return True, None  # Deduplicated

    if not is_smtp_configured():
        err = "SMTP credentials are not configured in backend .env."
        logger.warning("[email_service] Skipping email (%s -> %s): %s", event_key, clean_email, err)
        if existing is None:
            db.add(
                EmailDeliveryLog(
                    shop_id=shop_id,
                    event_key=event_key,
                    recipient_email=clean_email,
                    subject=subject,
                    status="SKIPPED",
                    error_message=err,
                )
            )
            db.commit()
        return False, err

    try:
        _send_smtp(clean_email, subject, html_body, text_body)
        now = datetime.now(timezone.utc)
        if existing is None:
            db.add(
                EmailDeliveryLog(
                    shop_id=shop_id,
                    event_key=event_key,
                    recipient_email=clean_email,
                    subject=subject,
                    status="SENT",
                    sent_at=now,
                )
            )
        else:
            existing.status = "SENT"
            existing.error_message = None
            existing.sent_at = now
        db.commit()
        logger.info("[email_service] Sent '%s' (%s) to %s", subject, event_key, clean_email)
        return True, None
    except Exception as exc:
        err = f"{type(exc).__name__}: {exc}"
        logger.error("[email_service] Failed '%s' (%s) to %s: %s", subject, event_key, clean_email, err)
        if existing is None:
            db.add(
                EmailDeliveryLog(
                    shop_id=shop_id,
                    event_key=event_key,
                    recipient_email=clean_email,
                    subject=subject,
                    status="FAILED",
                    error_message=err,
                )
            )
        else:
            existing.status = "FAILED"
            existing.error_message = err
        db.commit()
        return False, err


# --- Template Builders ---
def build_employee_invite_email(
    *,
    employee_name: str,
    employee_email: str,
    employee_id: int,
    temporary_password: str,
    login_url: str,
) -> tuple[str, str, str]:
    subject = "You've been added as an employee at Sai SmartRetail"
    safe_name = html.escape(employee_name)
    safe_email = html.escape(employee_email)
    safe_pw = html.escape(temporary_password)
    safe_url = html.escape(login_url)

    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 12px;font-size:20px;color:#111111;">Welcome to Sai SmartRetail, {safe_name}!</h2>
        <p style="margin:0 0 16px;">Your manager has created an employee account for you. Use the temporary credentials below to sign in:</p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f7f8fa;border:1px solid #d9dbe0;margin-bottom:18px;">
          <tr><td style="padding:10px 14px;border-bottom:1px solid #e5e7eb;"><strong>Employee ID:</strong> #{employee_id}</td></tr>
          <tr><td style="padding:10px 14px;border-bottom:1px solid #e5e7eb;"><strong>Login Email:</strong> {safe_email}</td></tr>
          <tr><td style="padding:10px 14px;"><strong>Temporary Password:</strong> <code style="font-size:14px;background:#eef2ff;padding:2px 6px;color:#2f63ff;">{safe_pw}</code></td></tr>
        </table>
        <p style="margin:0 0 18px;">
          <a href="{safe_url}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:12px 24px;font-size:14px;">Log In to Sai SmartRetail</a>
        </p>
        <p style="margin:0;padding:12px 14px;background:#fff8eb;border:1px solid #f5d08a;font-size:13px;color:#7a4f01;">
          <strong>Security reminder:</strong> You will be required to change this temporary password immediately after your first login.
        </p>
        """,
    )
    text_body = (
        f"Welcome to Sai SmartRetail, {employee_name}!\n\n"
        f"Your manager has added you as an employee.\n"
        f"Employee ID: #{employee_id}\n"
        f"Login Email: {employee_email}\n"
        f"Temporary Password: {temporary_password}\n\n"
        f"Login here: {login_url}\n\n"
        f"Important: You will be asked to change your temporary password on your first login."
    )
    return subject, html_body, text_body


def build_customer_order_placed_email(order: Order, payment_status: str) -> tuple[str, str, str]:
    subject = f"Your order #{order.order_number} is placed"
    customer_name = order.customer.full_name if order.customer else "Customer"
    placed_str = _fmt_ist(order.placed_at)
    fulfill_label = "Store Pickup" if order.fulfillment_type == "pickup" else "Home Delivery"
    address_text = order.shipping_address or fulfill_label

    rows_html = []
    rows_text = []
    for item in order.items:
        pname = item.product.name if item.product else f"Product #{item.product_id}"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e5e7eb;'>{html.escape(pname)}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e5e7eb;text-align:center;'>{item.quantity}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e5e7eb;text-align:right;'>{_fmt_inr(item.unit_price)}</td>"
            f"<td style='padding:8px 10px;border-bottom:1px solid #e5e7eb;text-align:right;'>{_fmt_inr(item.line_total)}</td>"
            f"</tr>"
        )
        rows_text.append(
            f"- {pname} x {item.quantity} @ {_fmt_inr(item.unit_price)} = {_fmt_inr(item.line_total)}"
        )

    order_url = f"{_frontend_base()}/shop/orders/{order.id}"
    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 8px;font-size:20px;">Thank you, {html.escape(customer_name)}!</h2>
        <p style="margin:0 0 16px;">Your order <strong>#{html.escape(order.order_number)}</strong> has been placed on {html.escape(placed_str)}.</p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;margin-bottom:14px;border:1px solid #d9dbe0;">
          <thead>
            <tr style="background:#f7f8fa;font-size:12px;text-transform:uppercase;color:#6b6f78;">
              <th style="padding:8px 10px;text-align:left;">Item</th>
              <th style="padding:8px 10px;text-align:center;">Qty</th>
              <th style="padding:8px 10px;text-align:right;">Price</th>
              <th style="padding:8px 10px;text-align:right;">Total</th>
            </tr>
          </thead>
          <tbody>{''.join(rows_html)}</tbody>
        </table>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin-bottom:16px;font-size:13px;">
          <tr><td style="padding:4px 0;color:#6b6f78;">Subtotal</td><td style="padding:4px 0;text-align:right;">{_fmt_inr(order.subtotal)}</td></tr>
          <tr><td style="padding:4px 0;color:#6b6f78;">Delivery Fee</td><td style="padding:4px 0;text-align:right;">{'FREE' if Decimal(str(order.shipping_fee)) == 0 else _fmt_inr(order.shipping_fee)}</td></tr>
          <tr><td style="padding:8px 0 4px;font-weight:700;border-top:1px solid #d9dbe0;">Order Total</td><td style="padding:8px 0 4px;text-align:right;font-weight:700;color:#2f63ff;border-top:1px solid #d9dbe0;">{_fmt_inr(order.total_amount)}</td></tr>
        </table>
        <p style="margin:0 0 8px;font-size:13px;"><strong>Payment:</strong> {html.escape(order.payment_method.upper())} ({html.escape(payment_status.upper())})</p>
        <p style="margin:0 0 18px;font-size:13px;"><strong>{html.escape(fulfill_label)}:</strong> {html.escape(address_text)}</p>
        <p style="margin:0;"><a href="{html.escape(order_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">Track Your Order</a></p>
        """,
    )
    text_body = (
        f"Thank you, {customer_name}!\n\n"
        f"Your order #{order.order_number} is placed ({placed_str}).\n\n"
        f"Items:\n" + "\n".join(rows_text) + "\n\n"
        f"Subtotal: {_fmt_inr(order.subtotal)}\n"
        f"Delivery Fee: {'FREE' if Decimal(str(order.shipping_fee)) == 0 else _fmt_inr(order.shipping_fee)}\n"
        f"Total: {_fmt_inr(order.total_amount)}\n"
        f"Payment: {order.payment_method.upper()} ({payment_status.upper()})\n"
        f"{fulfill_label}: {address_text}\n\n"
        f"Track order: {order_url}"
    )
    return subject, html_body, text_body


def build_employee_new_order_email(order: Order) -> tuple[str, str, str]:
    subject = f"New order #{order.order_number} - please prepare"
    customer_name = order.customer.full_name if order.customer else "Customer"
    customer_phone = (order.customer.phone if order.customer else None) or "Not provided"
    placed_str = _fmt_ist(order.placed_at)
    fulfill_label = "Store Pickup" if order.fulfillment_type == "pickup" else "Home Delivery"

    rows_html = []
    rows_text = []
    for item in order.items:
        pname = item.product.name if item.product else f"Product #{item.product_id}"
        rows_html.append(
            f"<tr><td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;'>{html.escape(pname)}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;text-align:right;font-weight:700;'>{item.quantity}</td></tr>"
        )
        rows_text.append(f"- {pname}: {item.quantity}")

    orders_url = f"{_frontend_base()}/employee/orders?order_id={order.id}"
    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 8px;font-size:20px;">New Online Order — Please Prepare</h2>
        <p style="margin:0 0 14px;">Order <strong>#{html.escape(order.order_number)}</strong> placed at {html.escape(placed_str)} ({html.escape(fulfill_label)}).</p>
        <p style="margin:0 0 14px;font-size:13px;">
          <strong>Customer:</strong> {html.escape(customer_name)}<br>
          <strong>Phone:</strong> {html.escape(customer_phone)}<br>
          <strong>Total:</strong> <strong style="color:#2f63ff;">{_fmt_inr(order.total_amount)}</strong> ({html.escape(order.payment_method.upper())})
        </p>
        <table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="border-collapse:collapse;border:1px solid #d9dbe0;margin-bottom:18px;">
          <thead>
            <tr style="background:#f7f8fa;font-size:12px;text-transform:uppercase;color:#6b6f78;">
              <th style="padding:7px 10px;text-align:left;">Product</th>
              <th style="padding:7px 10px;text-align:right;">Qty</th>
            </tr>
          </thead>
          <tbody>{''.join(rows_html)}</tbody>
        </table>
        <p style="margin:0;"><a href="{html.escape(orders_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">Open Order in Portal</a></p>
        """,
    )
    text_body = (
        f"New order #{order.order_number} - please prepare\n\n"
        f"Time: {placed_str}\n"
        f"Type: {fulfill_label}\n"
        f"Customer: {customer_name} ({customer_phone})\n"
        f"Total: {_fmt_inr(order.total_amount)} ({order.payment_method.upper()})\n\n"
        f"Items:\n" + "\n".join(rows_text) + "\n\n"
        f"Open order: {orders_url}"
    )
    return subject, html_body, text_body


def build_customer_order_ready_email(order: Order, shop: Optional[Shop]) -> tuple[str, str, str]:
    subject = f"Your order #{order.order_number} is ready"
    customer_name = order.customer.full_name if order.customer else "Customer"
    is_pickup = order.fulfillment_type == "pickup"
    headline = "Ready for Pickup!" if is_pickup else "Packed & Ready for Delivery!"
    details = (
        f"Your order is packed and ready to pick up at <strong>{html.escape(shop.name if shop else 'Sai SmartRetail')}</strong>"
        + (f", {html.escape(shop.address_line1)}, {html.escape(shop.city)}" if shop else "")
        + (f" (Open: {html.escape(shop.opening_hours)})" if shop and shop.opening_hours else "")
        + "."
        if is_pickup
        else f"Your order is packed and ready to go out for delivery to: {html.escape(order.shipping_address or 'your saved address')}."
    )
    order_url = f"{_frontend_base()}/shop/orders/{order.id}"

    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 10px;font-size:20px;color:#2f63ff;">{headline}</h2>
        <p style="margin:0 0 12px;">Hi {html.escape(customer_name)}, order <strong>#{html.escape(order.order_number)}</strong> is ready.</p>
        <p style="margin:0 0 16px;">{details}</p>
        <p style="margin:0 0 18px;"><strong>Order Total:</strong> {_fmt_inr(order.total_amount)} ({html.escape(order.payment_method.upper())})</p>
        <p style="margin:0;"><a href="{html.escape(order_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">View Order Status</a></p>
        """,
    )
    text_body = (
        f"Hi {customer_name},\n\n"
        f"Your order #{order.order_number} is ready ({'pickup' if is_pickup else 'delivery'}).\n"
        f"Total: {_fmt_inr(order.total_amount)} ({order.payment_method.upper()})\n\n"
        f"View order: {order_url}"
    )
    return subject, html_body, text_body


def build_back_in_stock_email(
    *,
    customer_name: str,
    product_id: int,
    product_name: str,
    unit_price: Decimal | float | str,
    product_url: str,
) -> tuple[str, str, str]:
    subject = f"{product_name} is back in stock at Sai SmartRetail"
    safe_name = html.escape(customer_name or "Customer")
    safe_product = html.escape(product_name)
    safe_url = html.escape(product_url)
    price_str = _fmt_inr(unit_price)

    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 10px;font-size:20px;color:#2f63ff;">Back in Stock!</h2>
        <p style="margin:0 0 12px;">Hi {safe_name}, good news — <strong>{safe_product}</strong> is available again.</p>
        <p style="margin:0 0 18px;font-size:14px;"><strong>Price:</strong> {html.escape(price_str)}</p>
        <p style="margin:0;"><a href="{safe_url}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:11px 22px;font-size:14px;">View Product</a></p>
        """,
    )
    text_body = (
        f"Hi {customer_name or 'Customer'},\n\n"
        f"{product_name} is back in stock at Sai SmartRetail ({price_str}).\n"
        f"View and order it here: {product_url}\n"
    )
    return subject, html_body, text_body


def bg_send_back_in_stock_emails(product_id: int, db: Optional[Session] = None) -> None:
    """Email waiting customers ONCE when a product goes from 0 stock to >0."""
    from app.models.catalog import Product

    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        product = session.get(Product, product_id)
        if product is None:
            return
        pending = session.scalars(
            select(StockNotification)
            .options(joinedload(StockNotification.customer))
            .where(
                StockNotification.product_id == product_id,
                StockNotification.notified_at.is_(None),
            )
            .order_by(StockNotification.id.asc())
        ).all()
        if not pending:
            return

        product_url = f"{_frontend_base()}/shop/products/{product.id}"
        now = datetime.now(timezone.utc)
        for req in pending:
            recipient = (req.email or (req.customer.email if req.customer else "")).strip()
            cust_name = req.customer.full_name if req.customer else "Customer"
            if not recipient:
                req.notified_at = now
                session.commit()
                continue
            subj, h_body, t_body = build_back_in_stock_email(
                customer_name=cust_name,
                product_id=product.id,
                product_name=product.name,
                unit_price=product.price,
                product_url=product_url,
            )
            send_email_once(
                session,
                event_key=f"back_in_stock:{req.id}",
                recipient_email=recipient,
                subject=subj,
                html_body=h_body,
                text_body=t_body,
                shop_id=req.shop_id,
            )
            req.notified_at = now
            session.commit()
    except Exception as exc:
        if owns_session:
            session.rollback()
        logger.error("[email_service] bg_send_back_in_stock_emails failed for product #%s: %s", product_id, exc)
    finally:
        if owns_session:
            session.close()


def _order_items_tables(order: Order) -> tuple[str, str]:
    rows_html = []
    rows_text = []
    for item in order.items:
        pname = item.product.name if item.product else f"Product #{item.product_id}"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;'>{html.escape(pname)}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;text-align:center;'>{item.quantity}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;text-align:right;'>{_fmt_inr(item.line_total)}</td>"
            f"</tr>"
        )
        rows_text.append(f"- {pname} x {item.quantity} = {_fmt_inr(item.line_total)}")
    table_html = (
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='border-collapse:collapse;border:1px solid #d9dbe0;margin-bottom:14px;'>"
        "<thead><tr style='background:#f7f8fa;font-size:12px;text-transform:uppercase;color:#6b6f78;'>"
        "<th style='padding:7px 10px;text-align:left;'>Item</th>"
        "<th style='padding:7px 10px;text-align:center;'>Qty</th>"
        "<th style='padding:7px 10px;text-align:right;'>Amount</th>"
        "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table>"
    )
    return table_html, "\n".join(rows_text)


def build_order_cancelled_email(order: Order, *, for_staff: bool) -> tuple[str, str, str]:
    subject = (
        f"Order #{order.order_number} was cancelled by customer"
        if for_staff
        else f"Your order #{order.order_number} has been cancelled"
    )
    customer_name = order.customer.full_name if order.customer else "Customer"
    reason = order.cancel_reason or "No reason provided"
    table_html, table_text = _order_items_tables(order)
    target_url = (
        f"{_frontend_base()}/employee/orders?order_id={order.id}"
        if for_staff
        else f"{_frontend_base()}/shop/orders/{order.id}"
    )
    cta = "Open Order in Portal" if for_staff else "View Order"
    lead = (
        f"Customer <strong>{html.escape(customer_name)}</strong> cancelled order <strong>#{html.escape(order.order_number)}</strong>."
        if for_staff
        else f"Hi {html.escape(customer_name)}, your order <strong>#{html.escape(order.order_number)}</strong> has been cancelled."
    )
    refund_note = (
        "<p style='margin:0 0 14px;padding:10px 12px;background:#fff8eb;border:1px solid #f5d08a;font-size:13px;'>"
        "Since this order was paid online, it has been flagged for a refund review.</p>"
        if order.refund_required
        else ""
    )

    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 10px;font-size:20px;">Order Cancelled</h2>
        <p style="margin:0 0 12px;">{lead}</p>
        <p style="margin:0 0 12px;font-size:13px;">
          <strong>Status:</strong> Cancelled<br>
          <strong>Reason:</strong> {html.escape(reason)}<br>
          <strong>Total:</strong> {_fmt_inr(order.total_amount)}
        </p>
        {refund_note}
        {table_html}
        <p style="margin:0;"><a href="{html.escape(target_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">{cta}</a></p>
        """,
    )
    text_body = (
        f"{subject}\n\n"
        f"Order: #{order.order_number}\n"
        f"Status: Cancelled\n"
        f"Reason: {reason}\n"
        f"Total: {_fmt_inr(order.total_amount)}\n\n"
        f"Items:\n{table_text}\n\n"
        f"{cta}: {target_url}"
    )
    return subject, html_body, text_body


def bg_send_order_cancelled_emails(order_id: int, db: Optional[Session] = None) -> None:
    """Email customer AND every active employee separately when an order is cancelled."""
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        order = session.scalar(
            select(Order)
            .options(
                joinedload(Order.customer),
                joinedload(Order.items).joinedload(OrderItem.product),
            )
            .where(Order.id == order_id)
        )
        if order is None:
            return

        if order.customer and order.customer.email:
            subj, h_body, t_body = build_order_cancelled_email(order, for_staff=False)
            send_email_once(
                session,
                event_key=f"order_cancelled_customer:{order.id}",
                recipient_email=order.customer.email,
                subject=subj,
                html_body=h_body,
                text_body=t_body,
                shop_id=order.shop_id,
            )

        employees = session.scalars(
            select(User).where(
                User.shop_id == order.shop_id,
                User.role == UserRole.EMPLOYEE,
                User.is_active.is_(True),
            )
        ).all()
        if employees:
            e_subj, e_html, e_text = build_order_cancelled_email(order, for_staff=True)
            for emp in employees:
                if emp.email:
                    send_email_once(
                        session,
                        event_key=f"order_cancelled_employee:{order.id}",
                        recipient_email=emp.email,
                        subject=e_subj,
                        html_body=e_html,
                        text_body=e_text,
                        shop_id=order.shop_id,
                    )
    except Exception as exc:
        if owns_session:
            session.rollback()
        logger.error("[email_service] bg_send_order_cancelled_emails failed for order #%s: %s", order_id, exc)
    finally:
        if owns_session:
            session.close()


def _return_items_tables(ret: ReturnRequest) -> tuple[str, str]:
    rows_html = []
    rows_text = []
    for item in ret.items:
        pname = item.product.name if item.product else f"Product #{item.product_id}"
        cond = ""
        if item.is_sellable is True:
            cond = " (Sellable - restocked)" if item.restocked else " (Sellable)"
        elif item.is_sellable is False:
            cond = " (Damaged - not restocked)"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;'>{html.escape(pname)}{html.escape(cond)}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;text-align:center;'>{item.quantity}</td>"
            f"<td style='padding:7px 10px;border-bottom:1px solid #e5e7eb;text-align:right;'>{_fmt_inr(item.line_total)}</td>"
            f"</tr>"
        )
        rows_text.append(f"- {pname}{cond} x {item.quantity} = {_fmt_inr(item.line_total)}")
    table_html = (
        "<table role='presentation' width='100%' cellspacing='0' cellpadding='0' "
        "style='border-collapse:collapse;border:1px solid #d9dbe0;margin-bottom:14px;'>"
        "<thead><tr style='background:#f7f8fa;font-size:12px;text-transform:uppercase;color:#6b6f78;'>"
        "<th style='padding:7px 10px;text-align:left;'>Item</th>"
        "<th style='padding:7px 10px;text-align:center;'>Qty</th>"
        "<th style='padding:7px 10px;text-align:right;'>Amount</th>"
        "</tr></thead><tbody>"
        + "".join(rows_html)
        + "</tbody></table>"
    )
    return table_html, "\n".join(rows_text)


def build_return_requested_email(ret: ReturnRequest, *, for_staff: bool) -> tuple[str, str, str]:
    order_num = ret.order.order_number if ret.order else f"#{ret.order_id}"
    customer_name = ret.customer.full_name if ret.customer else "Customer"
    subject = (
        f"Return request for order #{order_num}"
        if for_staff
        else f"Your return request for order #{order_num} is received"
    )
    table_html, table_text = _return_items_tables(ret)
    target_url = (
        f"{_frontend_base()}/employee/returns"
        if for_staff
        else f"{_frontend_base()}/shop/orders/{ret.order_id}"
    )
    cta = "Review Return Request" if for_staff else "View Order & Return"
    lead = (
        f"Customer <strong>{html.escape(customer_name)}</strong> submitted a return request for order <strong>#{html.escape(order_num)}</strong>."
        if for_staff
        else f"Hi {html.escape(customer_name)}, we received your return request for order <strong>#{html.escape(order_num)}</strong>."
    )
    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 10px;font-size:20px;">Return Requested</h2>
        <p style="margin:0 0 12px;">{lead}</p>
        <p style="margin:0 0 12px;font-size:13px;">
          <strong>Status:</strong> Requested<br>
          <strong>Reason:</strong> {html.escape(ret.reason)}<br>
          <strong>Returned Amount:</strong> <strong style="color:#2f63ff;">{_fmt_inr(ret.refund_amount)}</strong>
        </p>
        {table_html}
        <p style="margin:0;"><a href="{html.escape(target_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">{cta}</a></p>
        """,
    )
    text_body = (
        f"{subject}\n\n"
        f"Order: #{order_num}\n"
        f"Status: Requested\n"
        f"Reason: {ret.reason}\n"
        f"Returned Amount: {_fmt_inr(ret.refund_amount)}\n\n"
        f"Items:\n{table_text}\n\n"
        f"{cta}: {target_url}"
    )
    return subject, html_body, text_body


def build_return_decision_email(ret: ReturnRequest) -> tuple[str, str, str]:
    order_num = ret.order.order_number if ret.order else f"#{ret.order_id}"
    customer_name = ret.customer.full_name if ret.customer else "Customer"
    confirmed = ret.status == "CONFIRMED"
    status_label = "Confirmed" if confirmed else "Rejected"
    subject = f"Return request for order #{order_num} {status_label.lower()}"
    table_html, table_text = _return_items_tables(ret)
    reason_line = (
        f"<strong>Rejection Reason:</strong> {html.escape(ret.rejection_reason or '')}<br>"
        if not confirmed and ret.rejection_reason
        else f"<strong>Reason:</strong> {html.escape(ret.reason)}<br>"
    )
    note_html = (
        "<p style='margin:0 0 14px;font-size:13px;color:#444;'>Our team has confirmed your return. Note: refund payment is handled separately by the store and is not marked refunded automatically.</p>"
        if confirmed
        else ""
    )
    order_url = f"{_frontend_base()}/shop/orders/{ret.order_id}"

    html_body = _wrap_html(
        subject,
        f"""
        <h2 style="margin:0 0 10px;font-size:20px;color:{'#2f63ff' if confirmed else '#a11616'};">Return {status_label}</h2>
        <p style="margin:0 0 12px;">Hi {html.escape(customer_name)}, your return request for order <strong>#{html.escape(order_num)}</strong> has been <strong>{status_label.lower()}</strong>.</p>
        <p style="margin:0 0 12px;font-size:13px;">
          <strong>Status:</strong> {status_label}<br>
          {reason_line}
          <strong>Returned Amount:</strong> {_fmt_inr(ret.refund_amount)}
        </p>
        {note_html}
        {table_html}
        <p style="margin:0;"><a href="{html.escape(order_url)}" style="display:inline-block;background:#2f63ff;color:#ffffff;text-decoration:none;font-weight:600;padding:10px 20px;font-size:13px;">View Order</a></p>
        """,
    )
    text_body = (
        f"Hi {customer_name},\n\n"
        f"Your return request for order #{order_num} has been {status_label.lower()}.\n"
        f"Status: {status_label}\n"
        f"{('Rejection Reason: ' + (ret.rejection_reason or '')) if not confirmed else ('Reason: ' + ret.reason)}\n"
        f"Returned Amount: {_fmt_inr(ret.refund_amount)}\n\n"
        f"Items:\n{table_text}\n\n"
        f"View order: {order_url}"
    )
    return subject, html_body, text_body


def bg_send_return_requested_emails(return_id: int, db: Optional[Session] = None) -> None:
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        ret = session.scalar(
            select(ReturnRequest)
            .options(
                joinedload(ReturnRequest.order),
                joinedload(ReturnRequest.customer),
                joinedload(ReturnRequest.items).joinedload(ReturnRequestItem.product),
            )
            .where(ReturnRequest.id == return_id)
        )
        if ret is None:
            return

        if ret.customer and ret.customer.email:
            subj, h_body, t_body = build_return_requested_email(ret, for_staff=False)
            send_email_once(
                session,
                event_key=f"return_requested_customer:{ret.id}",
                recipient_email=ret.customer.email,
                subject=subj,
                html_body=h_body,
                text_body=t_body,
                shop_id=ret.shop_id,
            )

        employees = session.scalars(
            select(User).where(
                User.shop_id == ret.shop_id,
                User.role == UserRole.EMPLOYEE,
                User.is_active.is_(True),
            )
        ).all()
        if employees:
            e_subj, e_html, e_text = build_return_requested_email(ret, for_staff=True)
            for emp in employees:
                if emp.email:
                    send_email_once(
                        session,
                        event_key=f"return_requested_employee:{ret.id}",
                        recipient_email=emp.email,
                        subject=e_subj,
                        html_body=e_html,
                        text_body=e_text,
                        shop_id=ret.shop_id,
                    )
    except Exception as exc:
        if owns_session:
            session.rollback()
        logger.error("[email_service] bg_send_return_requested_emails failed for return #%s: %s", return_id, exc)
    finally:
        if owns_session:
            session.close()


def bg_send_return_decision_email(return_id: int, db: Optional[Session] = None) -> None:
    owns_session = db is None
    session = SessionLocal() if owns_session else db
    try:
        ret = session.scalar(
            select(ReturnRequest)
            .options(
                joinedload(ReturnRequest.order),
                joinedload(ReturnRequest.customer),
                joinedload(ReturnRequest.items).joinedload(ReturnRequestItem.product),
            )
            .where(ReturnRequest.id == return_id)
        )
        if ret is None or not ret.customer or not ret.customer.email:
            return
        subj, h_body, t_body = build_return_decision_email(ret)
        send_email_once(
            session,
            event_key=f"return_decision:{ret.id}:{ret.status}",
            recipient_email=ret.customer.email,
            subject=subj,
            html_body=h_body,
            text_body=t_body,
            shop_id=ret.shop_id,
        )
    except Exception as exc:
        if owns_session:
            session.rollback()
        logger.error("[email_service] bg_send_return_decision_email failed for return #%s: %s", return_id, exc)
    finally:
        if owns_session:
            session.close()


# --- Background Task Entrypoints ---
def bg_send_employee_invite(
    *,
    shop_id: int,
    employee_id: int,
    employee_name: str,
    employee_email: str,
    temporary_password: str,
    nonce: str,
) -> None:
    """Send new-employee invite email after commit; alert manager if it fails."""
    db = SessionLocal()
    try:
        login_url = f"{_frontend_base()}/login"
        subject, html_body, text_body = build_employee_invite_email(
            employee_name=employee_name,
            employee_email=employee_email,
            employee_id=employee_id,
            temporary_password=temporary_password,
            login_url=login_url,
        )
        ok, err = send_email_once(
            db,
            event_key=f"employee_invite:{employee_id}:{nonce}",
            recipient_email=employee_email,
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            shop_id=shop_id,
        )
        if not ok:
            db.add(
                Alert(
                    shop_id=shop_id,
                    alert_type=AlertType.SYSTEM,
                    severity=AlertSeverity.WARNING,
                    title=f"Invite email not sent to {employee_name}",
                    message=(
                        f"Could not email login credentials to {employee_email} ({err}). "
                        f"Please share the temporary password manually."
                    ),
                    is_read=False,
                    is_resolved=False,
                )
            )
            db.commit()
            event_bus.publish("notification_created", shop_id=shop_id)
    except Exception as exc:
        db.rollback()
        logger.error("[email_service] bg_send_employee_invite crashed for employee #%s: %s", employee_id, type(exc).__name__)
    finally:
        db.close()


def bg_send_order_placed_emails(order_id: int) -> None:
    """Email the customer AND every active employee separately after order commit."""
    db = SessionLocal()
    try:
        order = db.scalar(
            select(Order)
            .options(
                joinedload(Order.customer),
                joinedload(Order.items).joinedload(OrderItem.product),
                joinedload(Order.payments),
            )
            .where(Order.id == order_id)
        )
        if order is None:
            return
        payment = order.payments[0] if order.payments else None
        payment_status = payment.status.value if payment else "pending"

        # 1. Customer confirmation email (works for both password and Google customers)
        if order.customer and order.customer.email:
            subj, h_body, t_body = build_customer_order_placed_email(order, payment_status)
            send_email_once(
                db,
                event_key=f"order_placed_customer:{order.id}",
                recipient_email=order.customer.email,
                subject=subj,
                html_body=h_body,
                text_body=t_body,
                shop_id=order.shop_id,
            )

        # 2. Active employees — each emailed SEPARATELY (never shared To/CC list)
        employees = db.scalars(
            select(User).where(
                User.shop_id == order.shop_id,
                User.role == UserRole.EMPLOYEE,
                User.is_active.is_(True),
            )
        ).all()
        if employees:
            e_subj, e_html, e_text = build_employee_new_order_email(order)
            for emp in employees:
                if emp.email:
                    send_email_once(
                        db,
                        event_key=f"order_placed_employee:{order.id}",
                        recipient_email=emp.email,
                        subject=e_subj,
                        html_body=e_html,
                        text_body=e_text,
                        shop_id=order.shop_id,
                    )
    except Exception as exc:
        db.rollback()
        logger.error("[email_service] bg_send_order_placed_emails failed for order #%s: %s", order_id, exc)
    finally:
        db.close()


def bg_send_order_ready_email(order_id: int) -> None:
    """Email the customer ONCE when an employee marks the order Ready."""
    db = SessionLocal()
    try:
        order = db.scalar(
            select(Order)
            .options(joinedload(Order.customer))
            .where(Order.id == order_id)
        )
        if order is None or not order.customer or not order.customer.email:
            return
        shop = db.get(Shop, order.shop_id)
        subj, h_body, t_body = build_customer_order_ready_email(order, shop)
        send_email_once(
            db,
            event_key=f"order_ready_customer:{order.id}",
            recipient_email=order.customer.email,
            subject=subj,
            html_body=h_body,
            text_body=t_body,
            shop_id=order.shop_id,
        )
    except Exception as exc:
        db.rollback()
        logger.error("[email_service] bg_send_order_ready_email failed for order #%s: %s", order_id, exc)
    finally:
        db.close()
