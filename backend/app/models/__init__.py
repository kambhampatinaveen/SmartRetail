"""Export all ORM models so Alembic and SQLAlchemy register every table."""

from app.models.analytics import (
    AIRecommendation,
    AIReport,
    AgentRun,
    AgentSetting,
    Alert,
    AuditLog,
    EmailDeliveryLog,
    EmployeeNotification,
    Festival,
    Forecast,
    ProductFestivalTag,
)
from app.models.catalog import (
    BarcodeLookupCache,
    CatalogBarcode,
    CatalogProduct,
    Category,
    Product,
    ProductBarcode,
    ProductImage,
)
from app.models.ecommerce import (
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
    ReturnRequest,
    ReturnRequestItem,
    StockNotification,
)
from app.models.inventory import Inventory, InventoryBatch, StockMovement
from app.models.procurement import PurchaseOrder, PurchaseOrderItem, Supplier
from app.models.sales import Sale, SaleItem
from app.models.shop import Shop
from app.models.user import OAuthPendingFlow, User

__all__ = [
    "AIRecommendation",
    "AIReport",
    "Address",
    "AgentRun",
    "AgentSetting",
    "Alert",
    "AuditLog",
    "BarcodeLookupCache",
    "Cart",
    "CartItem",
    "CatalogBarcode",
    "CatalogProduct",
    "Category",
    "EmailDeliveryLog",
    "EmployeeNotification",
    "Festival",
    "Forecast",
    "Inventory",
    "InventoryBatch",
    "OAuthPendingFlow",
    "Order",
    "OrderItem",
    "OrderStatusHistory",
    "Payment",
    "Product",
    "ProductBarcode",
    "ProductFestivalTag",
    "ProductImage",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "ReturnRequest",
    "ReturnRequestItem",
    "Sale",
    "SaleItem",
    "Shop",
    "StockMovement",
    "StockNotification",
    "Supplier",
    "User",
]
