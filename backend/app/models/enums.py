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
    WEEKLY_REPORT = "weekly_report"
    FESTIVAL_ALERT = "festival_alert"
    STOCK_PLAN_DUE = "stock_plan_due"


class AlertSeverity(str, Enum):
    """Severity levels for alerts."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class ReportStatus(str, Enum):
    """Lifecycle status for generated AI reports."""

    GENERATED = "generated"
    ARCHIVED = "archived"


class AgentRunTrigger(str, Enum):
    """How an agent run was triggered."""

    SCHEDULE = "SCHEDULE"
    MANUAL = "MANUAL"
    EVENT = "EVENT"


class AgentRunStatus(str, Enum):
    """Outcome status of an agent run."""

    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class RecommendationType(str, Enum):
    """Advisory recommendation action categories."""

    STOCK_UP = "STOCK_UP"
    WATCH = "WATCH"
    REDUCE = "REDUCE"
    FESTIVAL_STOCK = "FESTIVAL_STOCK"
    INFO = "INFO"


class RecommendationStatus(str, Enum):
    """Manager decision status on an AI recommendation."""

    NEW = "NEW"
    ACCEPTED = "ACCEPTED"
    DISMISSED = "DISMISSED"


class ConfidenceLevel(str, Enum):
    """Data-backed confidence rating shown on every AI report and recommendation."""

    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class FestivalTagSource(str, Enum):
    """Who created a product/category festival tag."""

    MANAGER = "MANAGER"
    AGENT_LEARNED = "AGENT_LEARNED"
