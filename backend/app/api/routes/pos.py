import math
import threading
import time as monotonic_time
from collections import defaultdict, deque
from datetime import date, datetime, time, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Depends,
    File,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.agents.inventory_agent import check_product
from app.api.deps import get_current_shop_id, require_roles
from app.core.audit import log_audit
from app.core.barcode import barcode_lookup_candidates
from app.core.config import settings
from app.db.session import get_db
from app.models.catalog import Product, ProductBarcode
from app.models.ecommerce import Payment
from app.models.enums import (
    PaymentMethod,
    PaymentStatus,
    ProductStatus,
    SaleStatus,
    StockMovementType,
    UserRole,
)
from app.models.inventory import Inventory, StockMovement
from app.models.sales import Sale, SaleItem
from app.models.shop import Shop
from app.models.user import User
from app.schemas.pos import (
    CheckoutRequest,
    DailyHistoryBillItem,
    DailyHistoryBillRow,
    DailyHistoryProductSummary,
    DailyHistoryResponse,
    EmployeeDashboardResponse,
    InvoiceItemResponse,
    InvoicePaymentResponse,
    InvoiceResponse,
    POSProductResponse,
    ReturnLineSummary,
    ReturnResponse,
    ReturnSaleRequest,
    SaleListResponse,
    SaleSummaryResponse,
    ScanImageCode,
    ScanImageResponse,
)
from app.services.barcode_scanner import (
    BarcodeScannerError,
    OpenCVUnavailableError,
    decode_image,
)
from app.services.event_bus import schedule_event
from app.services.product_service import find_product_by_barcode

# Simple per-user sliding-window rate limiter for POST /api/pos/scan-image
_SCAN_RATE_LOCK = threading.Lock()
_SCAN_TIMESTAMPS: dict[int, deque[float]] = defaultdict(deque)
_SCAN_MAX_PER_SECOND = 10


def _check_scan_rate_limit(user_id: int) -> None:
    now = monotonic_time.monotonic()
    with _SCAN_RATE_LOCK:
        dq = _SCAN_TIMESTAMPS[user_id]
        while dq and now - dq[0] > 1.0:
            dq.popleft()
        if len(dq) >= _SCAN_MAX_PER_SECOND:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many scan requests. Please wait a moment.",
            )
        dq.append(now)


def _store_today_bounds_utc() -> tuple[date, datetime, datetime]:
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    today_local = datetime.now(tz).date()
    start_utc = datetime.combine(today_local, time.min, tzinfo=tz).astimezone(timezone.utc)
    end_utc = datetime.combine(today_local, time.max, tzinfo=tz).astimezone(timezone.utc)
    return today_local, start_utc, end_utc

router = APIRouter(prefix="/pos", tags=["pos"])


def _q(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _to_pos_product(product: Product) -> POSProductResponse:
    if product.inventory:
        available = max(0, product.inventory.available_quantity - product.inventory.reserved_quantity)
    else:
        available = 0
    return POSProductResponse(
        id=product.id,
        name=product.name,
        barcode=product.barcode,
        category_name=product.category.name if product.category else "",
        unit=product.unit,
        price=_q(product.price),
        available_quantity=available,
        image_url=product.image_url,
    )


def _generate_invoice_number(db: Session) -> str:
    today = datetime.now(timezone.utc).date()
    date_part = today.strftime("%Y%m%d")
    prefix = f"INV-{date_part}-"
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int(date_part)})

    last_number = db.scalar(
        select(Sale.receipt_number)
        .where(Sale.receipt_number.like(f"{prefix}%"))
        .order_by(Sale.receipt_number.desc())
        .limit(1)
    )
    next_seq = 1
    if last_number:
        try:
            next_seq = int(last_number.rsplit("-", 1)[-1]) + 1
        except ValueError:
            next_seq = 1
    return f"{prefix}{next_seq:04d}"


def _load_sale_full(db: Session, shop_id: int, sale_id: int) -> Sale:
    sale = db.scalar(
        select(Sale)
        .options(
            joinedload(Sale.cashier),
            joinedload(Sale.items).joinedload(SaleItem.product),
            joinedload(Sale.payments),
        )
        .where(Sale.id == sale_id, Sale.shop_id == shop_id)
    )
    if sale is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Sale not found.",
        )
    return sale


def _check_sale_access(sale: Sale, user: User) -> None:
    if user.role == UserRole.MANAGER:
        return
    if sale.cashier_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access your own sales.",
        )


def _to_invoice_response(sale: Sale, store_name: str) -> InvoiceResponse:
    completed_payment = next(
        (p for p in sale.payments if p.status == PaymentStatus.COMPLETED),
        sale.payments[0] if sale.payments else None,
    )
    total_refunded = sum(
        (_q(p.amount) for p in sale.payments if p.status == PaymentStatus.REFUNDED),
        Decimal("0.00"),
    )
    return InvoiceResponse(
        store_name=store_name,
        sale_id=sale.id,
        invoice_number=sale.receipt_number,
        sold_at=sale.sold_at,
        status=sale.status,
        cashier_id=sale.cashier_id,
        cashier_name=sale.cashier.full_name if sale.cashier else "Unknown",
        customer_name=sale.customer_name,
        customer_phone=sale.customer_phone,
        subtotal=_q(sale.subtotal),
        discount_amount=_q(sale.discount_amount),
        tax_amount=_q(sale.tax_amount),
        total_amount=_q(sale.total_amount),
        payment_method=completed_payment.method if completed_payment else None,
        amount_received=_q(sale.amount_received) if sale.amount_received is not None else None,
        change_returned=_q(sale.change_returned) if sale.change_returned is not None else None,
        total_refunded=_q(total_refunded),
        items=[
            InvoiceItemResponse(
                sale_item_id=item.id,
                product_id=item.product_id,
                product_name=item.product.name if item.product else "",
                barcode=item.product.barcode if item.product else "",
                unit=item.product.unit if item.product else "unit",
                quantity=item.quantity,
                returned_quantity=item.returned_quantity,
                returnable_quantity=item.quantity - item.returned_quantity,
                unit_price=_q(item.unit_price),
                line_total=_q(item.line_total),
            )
            for item in sale.items
        ],
        payments=[
            InvoicePaymentResponse(
                id=p.id,
                amount=_q(p.amount),
                currency=p.currency,
                method=p.method,
                status=p.status,
                paid_at=p.paid_at,
            )
            for p in sale.payments
        ],
    )


def _to_sale_summary(sale: Sale) -> SaleSummaryResponse:
    completed_payment = next(
        (p for p in sale.payments if p.status == PaymentStatus.COMPLETED),
        sale.payments[0] if sale.payments else None,
    )
    total_refunded = sum(
        (_q(p.amount) for p in sale.payments if p.status == PaymentStatus.REFUNDED),
        Decimal("0.00"),
    )
    return SaleSummaryResponse(
        id=sale.id,
        invoice_number=sale.receipt_number,
        sold_at=sale.sold_at,
        status=sale.status,
        cashier_id=sale.cashier_id,
        cashier_name=sale.cashier.full_name if sale.cashier else "Unknown",
        customer_name=sale.customer_name,
        item_count=sum(item.quantity for item in sale.items),
        total_amount=_q(sale.total_amount),
        payment_method=completed_payment.method if completed_payment else None,
        total_refunded=_q(total_refunded),
    )


def _shop_name(db: Session, shop_id: int) -> str:
    shop = db.get(Shop, shop_id)
    return shop.name if shop else settings.APP_NAME


@router.get("/products/barcode/{barcode}", response_model=POSProductResponse)
def lookup_product_by_barcode(
    barcode: str,
    response: Response,
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
):
    """Look up a product by normalized barcode (exact first, then UPC-A/EAN-13 equiv).

    Distinguishes: found (200), out_of_stock (409), past_product (409), not_found (404).
    """
    response.headers["Cache-Control"] = "no-store"
    product, norm = find_product_by_barcode(db, shop_id, barcode)
    if product is None:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "detail": f"Barcode {norm or barcode} is not linked to any product.",
                "code": "not_found",
                "barcode": norm or barcode,
            },
        )
    if product.status != ProductStatus.ACTIVE or not product.is_active:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": f"{product.name} is a past product. Ask the manager to restock it.",
                "code": "past_product",
                "barcode": product.barcode,
                "product_name": product.name,
            },
        )
    pos_product = _to_pos_product(product)
    if pos_product.available_quantity <= 0:
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": f"{product.name} is out of stock.",
                "code": "out_of_stock",
                "barcode": product.barcode,
                "product_name": product.name,
            },
        )
    return pos_product


@router.get("/products/search", response_model=list[POSProductResponse])
def search_pos_products(
    q: str = Query(default="", max_length=100),
    _: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> list[POSProductResponse]:
    cleaned = q.strip()
    if not cleaned:
        return []
    pattern = f"%{cleaned}%"
    norm_cands = barcode_lookup_candidates(cleaned)
    pb_sub = select(ProductBarcode.product_id).where(
        ProductBarcode.shop_id == shop_id,
        ProductBarcode.barcode.ilike(pattern),
    )
    match_clauses = [
        Product.name.ilike(pattern),
        Product.barcode.ilike(pattern),
        Product.id.in_(pb_sub),
    ]
    if norm_cands:
        match_clauses.append(func.upper(Product.barcode).in_(norm_cands))
        pb_exact = select(ProductBarcode.product_id).where(
            ProductBarcode.shop_id == shop_id,
            func.upper(ProductBarcode.barcode).in_(norm_cands),
        )
        match_clauses.append(Product.id.in_(pb_exact))
    products = db.scalars(
        select(Product)
        .options(joinedload(Product.category), joinedload(Product.inventory))
        .where(
            Product.shop_id == shop_id,
            Product.is_active.is_(True),
            Product.status == ProductStatus.ACTIVE,
            or_(*match_clauses),
        )
        .order_by(Product.name.asc())
        .limit(20)
    ).all()
    return [_to_pos_product(p) for p in products]


@router.post("/checkout", response_model=InvoiceResponse)
def checkout(
    payload: CheckoutRequest,
    request: Request,
    idempotency_header: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    cashier: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InvoiceResponse:
    idem_key = (payload.idempotency_key or idempotency_header or "").strip() or None
    store_name = _shop_name(db, shop_id)

    if idem_key is not None:
        existing_sale = db.scalar(
            select(Sale).where(Sale.idempotency_key == idem_key, Sale.shop_id == shop_id)
        )
        if existing_sale is not None:
            return _to_invoice_response(_load_sale_full(db, shop_id, existing_sale.id), store_name)

    qty_by_product: dict[int, int] = {}
    for line in payload.items:
        qty_by_product[line.product_id] = qty_by_product.get(line.product_id, 0) + line.quantity

    sorted_product_ids = sorted(qty_by_product.keys())

    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(
                Inventory.shop_id == shop_id,
                Inventory.product_id.in_(sorted_product_ids),
            )
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }
    products = {
        p.id: p
        for p in db.scalars(
            select(Product).where(
                Product.shop_id == shop_id,
                Product.id.in_(sorted_product_ids),
            )
        ).all()
    }

    shortages: list[str] = []
    for product_id in sorted_product_ids:
        product = products.get(product_id)
        if product is None or not product.is_active or product.status != ProductStatus.ACTIVE:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"'{product.name}' is a past product and cannot be sold."
                    if product is not None and product.status == ProductStatus.PAST
                    else f"Product ID {product_id} is not available in your shop."
                ),
            )
        inv = locked_inventories.get(product_id)
        available = max(0, inv.available_quantity - inv.reserved_quantity) if inv else 0
        requested = qty_by_product[product_id]
        if available < requested:
            shortages.append(
                f"{product.name} (requested {requested}, available {available})"
            )

    if shortages:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Insufficient stock: " + "; ".join(shortages),
        )

    subtotal = Decimal("0.00")
    line_specs: list[tuple[Product, int, Decimal, Decimal]] = []
    for product_id in sorted_product_ids:
        product = products[product_id]
        qty = qty_by_product[product_id]
        unit_price = _q(product.price)
        line_total = _q(unit_price * qty)
        subtotal += line_total
        line_specs.append((product, qty, unit_price, line_total))

    subtotal = _q(subtotal)
    total_amount = subtotal

    if payload.payment_method == PaymentMethod.CASH:
        if payload.amount_received is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Amount received is required for cash payments.",
            )
        amount_received = _q(payload.amount_received)
        if amount_received < total_amount:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Insufficient cash received (total: {total_amount}, "
                    f"received: {amount_received})."
                ),
            )
        change_returned = _q(amount_received - total_amount)
    else:
        amount_received = total_amount
        change_returned = Decimal("0.00")

    invoice_number = _generate_invoice_number(db)
    now = datetime.now(timezone.utc)

    sale = Sale(
        shop_id=shop_id,
        receipt_number=invoice_number,
        idempotency_key=idem_key,
        cashier_id=cashier.id,
        customer_name=(payload.customer_name or "").strip() or None,
        customer_phone=(payload.customer_phone or "").strip() or None,
        status=SaleStatus.COMPLETED,
        subtotal=subtotal,
        discount_amount=Decimal("0.00"),
        tax_amount=Decimal("0.00"),
        total_amount=total_amount,
        amount_received=amount_received,
        change_returned=change_returned,
        sold_at=now,
        notes=payload.notes,
    )
    db.add(sale)

    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        if idem_key is not None:
            existing_sale = db.scalar(
                select(Sale).where(Sale.idempotency_key == idem_key, Sale.shop_id == shop_id)
            )
            if existing_sale is not None:
                return _to_invoice_response(_load_sale_full(db, shop_id, existing_sale.id), store_name)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Checkout conflict detected. Please retry.",
        )

    for product, qty, unit_price, line_total in line_specs:
        db.add(
            SaleItem(
                shop_id=shop_id,
                sale_id=sale.id,
                product_id=product.id,
                quantity=qty,
                returned_quantity=0,
                unit_price=unit_price,
                discount_amount=Decimal("0.00"),
                line_total=line_total,
            )
        )
        inv = locked_inventories[product.id]
        inv.available_quantity -= qty
        db.add(
            StockMovement(
                shop_id=shop_id,
                product_id=product.id,
                movement_type=StockMovementType.SALE_OUT,
                quantity_change=-qty,
                reference_type="sale",
                reference_id=sale.id,
                performed_by_id=cashier.id,
                notes=f"POS sale {invoice_number}",
            )
        )

    db.add(
        Payment(
            sale_id=sale.id,
            amount=total_amount,
            currency="INR",
            method=payload.payment_method,
            status=PaymentStatus.COMPLETED,
            paid_at=now,
        )
    )

    log_audit(
        db,
        actor_id=cashier.id,
        shop_id=shop_id,
        action="pos.checkout",
        entity_type="sale",
        entity_id=sale.id,
        new_values={
            "invoice_number": invoice_number,
            "total_amount": str(total_amount),
            "payment_method": payload.payment_method.value,
            "item_count": sum(qty for _, qty, _, _ in line_specs),
        },
        request=request,
    )

    db.flush()
    for product_id in sorted_product_ids:
        check_product(product_id, db=db)
        schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=product_id)

    db.commit()
    return _to_invoice_response(_load_sale_full(db, shop_id, sale.id), store_name)


def compute_employee_daily_history(
    db: Session,
    shop_id: int,
    user: User,
    *,
    now: datetime | None = None,
) -> DailyHistoryResponse:
    """Compute strictly 'today' in STORE_TIMEZONE for the logged-in employee."""
    tz = ZoneInfo(settings.STORE_TIMEZONE)
    ref = now.astimezone(tz) if now is not None else datetime.now(tz)
    today_local = ref.date()
    start_utc = datetime.combine(today_local, time.min, tzinfo=tz).astimezone(timezone.utc)
    end_utc = datetime.combine(today_local, time.max, tzinfo=tz).astimezone(timezone.utc)

    sales = db.scalars(
        select(Sale)
        .options(
            joinedload(Sale.cashier),
            joinedload(Sale.items).joinedload(SaleItem.product),
            joinedload(Sale.payments),
        )
        .where(
            Sale.shop_id == shop_id,
            Sale.cashier_id == user.id,
            Sale.status.in_([SaleStatus.COMPLETED, SaleStatus.REFUNDED]),
            Sale.sold_at >= start_utc,
            Sale.sold_at <= end_utc,
        )
        .order_by(Sale.sold_at.desc(), Sale.id.desc())
    ).unique().all()

    # Also capture refunds processed TODAY (even for older invoices!) by checking Refund payments paid today.
    refunds_today_payments = db.scalars(
        select(Payment)
        .join(Sale, Sale.id == Payment.sale_id)
        .where(
            Sale.shop_id == shop_id,
            Sale.cashier_id == user.id,
            Payment.status == PaymentStatus.REFUNDED,
            Payment.paid_at >= start_utc,
            Payment.paid_at <= end_utc,
        )
    ).all()
    refunds_today_total = _q(
        sum((p.amount for p in refunds_today_payments), Decimal("0.00"))
    )

    product_agg: dict[int, tuple[str, int, Decimal]] = {}
    bills: list[DailyHistoryBillRow] = []
    gross_today = Decimal("0.00")
    total_items = 0

    for sale in sales:
        gross = _q(sale.total_amount)
        sale_refund = _q(
            sum(
                (p.amount for p in sale.payments if p.status == PaymentStatus.REFUNDED),
                Decimal("0.00"),
            )
        )
        primary_payment = next(
            (p for p in sale.payments if p.status == PaymentStatus.COMPLETED),
            sale.payments[0] if sale.payments else None,
        )
        line_items: list[DailyHistoryBillItem] = []
        bill_qty = 0
        for item in sale.items:
            p_name = item.product.name if item.product else f"Product #{item.product_id}"
            net_qty = max(0, item.quantity - item.returned_quantity)
            bill_qty += net_qty
            if net_qty > 0:
                prev_name, prev_qty, prev_amt = product_agg.get(
                    item.product_id, (p_name, 0, Decimal("0.00"))
                )
                product_agg[item.product_id] = (
                    prev_name,
                    prev_qty + net_qty,
                    _q(prev_amt + item.unit_price * net_qty),
                )
            line_items.append(
                DailyHistoryBillItem(
                    product_id=item.product_id,
                    product_name=p_name,
                    quantity=item.quantity,
                    returned_quantity=item.returned_quantity,
                    unit_price=_q(item.unit_price),
                    line_total=_q(item.line_total),
                )
            )

        gross_today += gross
        total_items += bill_qty
        bills.append(
            DailyHistoryBillRow(
                sale_id=sale.id,
                invoice_number=sale.receipt_number,
                sold_at=sale.sold_at,
                payment_method=(
                    primary_payment.method.value.upper() if primary_payment else "CASH"
                ),
                gross_total=gross,
                refund_amount=sale_refund,
                net_total=_q(gross - sale_refund),
                item_count=bill_qty,
                status=sale.status,
                items=line_items,
            )
        )

    total_sold_net = _q(gross_today - refunds_today_total)
    product_summary = [
        DailyHistoryProductSummary(
            product_id=pid,
            product_name=name,
            quantity_sold=qty,
            amount=_q(amt),
        )
        for pid, (name, qty, amt) in sorted(
            product_agg.items(),
            key=lambda kv: (kv[1][1], kv[1][2]),
            reverse=True,
        )
    ]

    return DailyHistoryResponse(
        today_date=today_local,
        timezone=settings.STORE_TIMEZONE,
        total_sold_today=total_sold_net,
        bill_count=len(sales),
        items_sold=total_items,
        refunds_today=refunds_today_total,
        product_summary=product_summary,
        bills=bills,
    )


@router.get("/daily-history", response_model=DailyHistoryResponse)
def get_employee_daily_history(
    response: Response,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> DailyHistoryResponse:
    """Strictly returns TODAY's sales in STORE_TIMEZONE for the logged-in user.

    Any client-supplied date query parameter is intentionally ignored.
    """
    response.headers["Cache-Control"] = "no-store"
    return compute_employee_daily_history(db, shop_id, user)


@router.post("/scan-image", response_model=ScanImageResponse)
async def scan_barcode_image(
    file: UploadFile = File(...),
    lookup: bool = Query(default=False),
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
):
    """Decode barcodes from an uploaded JPEG/PNG frame using OpenCV.

    Never logs raw image content. Returns HTTP 503 with `fallback="zxing"` if
    OpenCV's barcode module is unavailable so the UI falls back automatically.
    """
    _check_scan_rate_limit(user.id)
    image_bytes = await file.read()

    try:
        decoded = decode_image(image_bytes)
    except OpenCVUnavailableError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": str(exc), "fallback": "zxing"},
        )
    except BarcodeScannerError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )

    matched_product: POSProductResponse | None = None
    lookup_status: str | None = None

    if lookup and decoded:
        for item in decoded:
            prod, _ = find_product_by_barcode(db, shop_id, item.code)
            if prod is not None:
                if prod.status != ProductStatus.ACTIVE or not prod.is_active:
                    lookup_status = "past_product"
                else:
                    pos_prod = _to_pos_product(prod)
                    if pos_prod.available_quantity <= 0:
                        lookup_status = "out_of_stock"
                    else:
                        matched_product = pos_prod
                        lookup_status = "found"
                break
        if lookup_status is None:
            lookup_status = "not_found"

    return ScanImageResponse(
        engine="opencv",
        codes=[ScanImageCode(code=c.code, barcode_type=c.barcode_type) for c in decoded],
        product=matched_product,
        lookup_status=lookup_status,
    )


@router.get("/dashboard", response_model=EmployeeDashboardResponse)
def get_employee_dashboard(
    response: Response,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> EmployeeDashboardResponse:
    response.headers["Cache-Control"] = "no-store"
    _, start_dt, end_dt = _store_today_bounds_utc()

    if user.role == UserRole.EMPLOYEE:
        daily = compute_employee_daily_history(db, shop_id, user)
        recent_sales = db.scalars(
            select(Sale)
            .options(joinedload(Sale.cashier), joinedload(Sale.items), joinedload(Sale.payments))
            .where(
                Sale.shop_id == shop_id,
                Sale.cashier_id == user.id,
                Sale.sold_at >= start_dt,
                Sale.sold_at <= end_dt,
            )
            .order_by(Sale.sold_at.desc(), Sale.id.desc())
            .limit(5)
        ).unique().all()
        return EmployeeDashboardResponse(
            today_sales_total=daily.total_sold_today,
            today_bill_count=daily.bill_count,
            recent_sales=[_to_sale_summary(s) for s in recent_sales],
        )

    base_filters = [Sale.shop_id == shop_id, Sale.sold_at >= start_dt, Sale.sold_at <= end_dt]
    stats = db.execute(
        select(
            func.coalesce(func.sum(Sale.total_amount), Decimal("0.00")),
            func.count(Sale.id),
        ).where(*base_filters)
    ).one()

    recent_sales = db.scalars(
        select(Sale)
        .options(joinedload(Sale.cashier), joinedload(Sale.items), joinedload(Sale.payments))
        .where(*base_filters)
        .order_by(Sale.sold_at.desc(), Sale.id.desc())
        .limit(5)
    ).unique().all()

    return EmployeeDashboardResponse(
        today_sales_total=_q(Decimal(str(stats[0] or 0))),
        today_bill_count=int(stats[1] or 0),
        recent_sales=[_to_sale_summary(s) for s in recent_sales],
    )


@router.get("/sales", response_model=SaleListResponse)
def list_sales(
    date_from: Optional[date] = Query(default=None),
    date_to: Optional[date] = Query(default=None),
    invoice_number: Optional[str] = Query(default=None, max_length=64),
    cashier_id: Optional[int] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=15, ge=1, le=100),
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> SaleListResponse:
    filters = [Sale.shop_id == shop_id]
    if user.role == UserRole.EMPLOYEE:
        _, today_start, today_end = _store_today_bounds_utc()
        filters.append(Sale.cashier_id == user.id)
        filters.append(Sale.sold_at >= today_start)
        filters.append(Sale.sold_at <= today_end)
    else:
        if cashier_id is not None:
            filters.append(Sale.cashier_id == cashier_id)
        if date_from is not None:
            filters.append(
                Sale.sold_at >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
            )
        if date_to is not None:
            filters.append(
                Sale.sold_at <= datetime.combine(date_to, time.max, tzinfo=timezone.utc)
            )

    if invoice_number and invoice_number.strip():
        filters.append(Sale.receipt_number.ilike(f"%{invoice_number.strip()}%"))

    total = int(db.scalar(select(func.count(Sale.id)).where(*filters)) or 0)
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1

    sales = db.scalars(
        select(Sale)
        .options(joinedload(Sale.cashier), joinedload(Sale.items), joinedload(Sale.payments))
        .where(*filters)
        .order_by(Sale.sold_at.desc(), Sale.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).unique().all()

    return SaleListResponse(
        items=[_to_sale_summary(s) for s in sales],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/sales/by-invoice/{invoice_number}", response_model=InvoiceResponse)
def get_invoice_by_number(
    invoice_number: str,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InvoiceResponse:
    cleaned = invoice_number.strip().upper()
    sale = db.scalar(
        select(Sale)
        .options(
            joinedload(Sale.cashier),
            joinedload(Sale.items).joinedload(SaleItem.product),
            joinedload(Sale.payments),
        )
        .where(Sale.shop_id == shop_id, func.upper(Sale.receipt_number) == cleaned)
    )
    if sale is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Invoice '{cleaned}' not found.",
        )
    _check_sale_access(sale, user)
    return _to_invoice_response(sale, _shop_name(db, shop_id))


@router.get("/sales/{sale_id}/invoice", response_model=InvoiceResponse)
def get_sale_invoice(
    sale_id: int,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> InvoiceResponse:
    sale = _load_sale_full(db, shop_id, sale_id)
    _check_sale_access(sale, user)
    return _to_invoice_response(sale, _shop_name(db, shop_id))


@router.post("/sales/{sale_id}/return", response_model=ReturnResponse)
def return_sale_items(
    sale_id: int,
    payload: ReturnSaleRequest,
    request: Request,
    user: User = Depends(require_roles(UserRole.EMPLOYEE, UserRole.MANAGER)),
    shop_id: int = Depends(get_current_shop_id),
    db: Session = Depends(get_db),
) -> ReturnResponse:
    sale = db.scalar(
        select(Sale).where(Sale.id == sale_id, Sale.shop_id == shop_id).with_for_update()
    )
    if sale is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sale not found.")
    _check_sale_access(sale, user)

    if sale.status == SaleStatus.VOIDED:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot return items from a voided sale.",
        )

    sale_items = db.scalars(
        select(SaleItem)
        .options(joinedload(SaleItem.product))
        .where(SaleItem.sale_id == sale.id, SaleItem.shop_id == shop_id)
        .with_for_update(of=SaleItem)
    ).all()
    by_item_id = {item.id: item for item in sale_items}
    by_product_id = {item.product_id: item for item in sale_items}

    return_qty_by_item: dict[int, int] = {}
    for req_line in payload.items:
        target: SaleItem | None = None
        if req_line.sale_item_id is not None:
            target = by_item_id.get(req_line.sale_item_id)
        elif req_line.product_id is not None:
            target = by_product_id.get(req_line.product_id)
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more requested return items do not belong to this sale.",
            )
        return_qty_by_item[target.id] = (
            return_qty_by_item.get(target.id, 0) + req_line.quantity
        )

    for item_id, qty in return_qty_by_item.items():
        sale_item = by_item_id[item_id]
        remaining = sale_item.quantity - sale_item.returned_quantity
        if qty > remaining:
            prod_name = sale_item.product.name if sale_item.product else f"#{sale_item.product_id}"
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Cannot return {qty} of '{prod_name}': only {remaining} returnable "
                    f"(sold {sale_item.quantity}, already returned {sale_item.returned_quantity})."
                ),
            )

    product_ids = sorted({by_item_id[iid].product_id for iid in return_qty_by_item})
    locked_inventories = {
        inv.product_id: inv
        for inv in db.scalars(
            select(Inventory)
            .where(Inventory.shop_id == shop_id, Inventory.product_id.in_(product_ids))
            .order_by(Inventory.product_id.asc())
            .with_for_update()
        ).all()
    }

    total_refund = Decimal("0.00")
    return_lines: list[ReturnLineSummary] = []

    for item_id, qty in return_qty_by_item.items():
        sale_item = by_item_id[item_id]
        unit_price = _q(sale_item.unit_price)
        refund_line = _q(unit_price * qty)
        total_refund += refund_line

        sale_item.returned_quantity += qty
        inv = locked_inventories.get(sale_item.product_id)
        if inv is None:
            inv = Inventory(
                shop_id=shop_id,
                product_id=sale_item.product_id,
                available_quantity=qty,
                reserved_quantity=0,
                reorder_point=sale_item.product.min_stock if sale_item.product else 0,
            )
            db.add(inv)
            locked_inventories[sale_item.product_id] = inv
        else:
            inv.available_quantity += qty

        db.add(
            StockMovement(
                shop_id=shop_id,
                product_id=sale_item.product_id,
                movement_type=StockMovementType.RETURN_IN,
                quantity_change=qty,
                reference_type="sale_return",
                reference_id=sale.id,
                performed_by_id=user.id,
                notes=f"Return {sale.receipt_number}: {payload.reason}",
            )
        )
        return_lines.append(
            ReturnLineSummary(
                product_id=sale_item.product_id,
                product_name=sale_item.product.name if sale_item.product else "",
                returned_quantity=qty,
                unit_price=unit_price,
                refund_amount=refund_line,
            )
        )

    total_refund = _q(total_refund)
    orig_payment = db.scalar(
        select(Payment)
        .where(Payment.sale_id == sale.id, Payment.status == PaymentStatus.COMPLETED)
        .limit(1)
    )
    refund_payment = Payment(
        sale_id=sale.id,
        amount=total_refund,
        currency="INR",
        method=orig_payment.method if orig_payment else PaymentMethod.CASH,
        status=PaymentStatus.REFUNDED,
        paid_at=datetime.now(timezone.utc),
    )
    db.add(refund_payment)
    db.flush()

    all_returned = all(item.returned_quantity >= item.quantity for item in sale_items)
    if all_returned:
        sale.status = SaleStatus.REFUNDED

    log_audit(
        db,
        actor_id=user.id,
        shop_id=shop_id,
        action="pos.refund",
        entity_type="sale",
        entity_id=sale.id,
        new_values={
            "invoice_number": sale.receipt_number,
            "refund_amount": str(total_refund),
            "reason": payload.reason,
            "full_refund": all_returned,
        },
        request=request,
    )

    db.flush()
    for line in return_lines:
        check_product(line.product_id, db=db)
        schedule_event(db, "inventory_changed", shop_id=shop_id, entity_id=line.product_id)

    db.commit()
    return ReturnResponse(
        sale_id=sale.id,
        invoice_number=sale.receipt_number,
        sale_status=sale.status,
        refund_payment_id=refund_payment.id,
        refund_amount=total_refund,
        reason=payload.reason,
        items=return_lines,
    )
