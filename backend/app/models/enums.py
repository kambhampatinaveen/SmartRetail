from enum import Enum


class UserRole(str, Enum):
    """Roles supported across the three SmartRetail AI portals."""

    MANAGER = "manager"
    EMPLOYEE = "employee"
    CUSTOMER = "customer"


class StockMovementType(str, Enum):
    """Inventory movement classifications for stock_movements."""

    PURCHASE_IN = "purchase_in"
    SALE_OUT = "sale_out"
    ORDER_RESERVE = "order_reserve"
    ORDER_RELEASE = "order_release"
    ORDER_FULFILL = "order_fulfill"
    RETURN_IN = "return_in"
    ADJUSTMENT = "adjustment"
    EXPIRED_OUT = "expired_out"


class SaleStatus(str, Enum):
    """Lifecycle status for in-store POS sales."""

    COMPLETED = "completed"
    VOIDED = "voided"
    REFUNDED = "refunded"


class CartStatus(str, Enum):
    """Lifecycle status for customer shopping carts."""

    ACTIVE = "active"
    CHECKED_OUT = "checked_out"
    ABANDONED = "abandoned"


class OrderStatus(str, Enum):
    """Lifecycle status for online customer orders."""

    PENDING = "pending"
    CONFIRMED = "confirmed"
    PACKING = "packing"
    PACKED = "packed"
    SHIPPED = "shipped"
    OUT_FOR_DELIVERY = "out_for_delivery"
    READY_FOR_PICKUP = "ready_for_pickup"
    DELIVERED = "delivered"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    REFUNDED = "refunded"


class PaymentMethod(str, Enum):
    """Accepted payment methods for in-store and online checkout."""

    CASH = "cash"
    CARD = "card"
    UPI = "upi"
    BANK_TRANSFER = "bank_transfer"
    WALLET = "wallet"


class PaymentStatus(str, Enum):
    """Lifecycle status for payment records."""

    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    REFUNDED = "refunded"


class PurchaseOrderStatus(str, Enum):
    """Lifecycle status for supplier purchase orders."""

    DRAFT = "draft"
    ORDERED = "ordered"
    PARTIALLY_RECEIVED = "partially_received"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class ProductStatus(str, Enum):
    """Lifecycle status for products in the catalog."""

    ACTIVE = "active"
    PAST = "past"


class CatalogSource(str, Enum):
    """Origin of a reference product catalog entry."""

    IMPORT = "import"
    EXTERNAL_API = "external_api"
    MANUAL = "manual"


class BarcodeType(str, Enum):
    """Supported symbology classifications for product & catalog barcodes."""

    INTERNAL_CODE128 = "INTERNAL_CODE128"
    EAN13 = "EAN13"
    EAN8 = "EAN8"
    UPCA = "UPCA"
    OTHER = "OTHER"


class AlertType(str, Enum):
    """Categories of operational and AI-triggered alerts."""

    LOW_STOCK = "low_stock"
    OUT_OF_STOCK = "out_of_stock"
    PAST_PRODUCT = "past_product"
    EXPIRING_SOON = "expiring_soon"
    EXPIRED = "expired"
    OVERSTOCK = "overstock"
    ANOMALY = "anomaly"
    SYSTEM = "system"


class AlertSeverity(str, Enum):
    """Severity levels for alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class ReportStatus(str, Enum):
    """Lifecycle status for generated AI reports."""

    GENERATED = "generated"
    ARCHIVED = "archived"
