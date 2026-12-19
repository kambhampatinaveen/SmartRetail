"""Export all ORM models so Alembic and SQLAlchemy register every table."""

from app.models.analytics import AIReport, Alert, AuditLog, Forecast
from app.models.catalog import (
    BarcodeLookupCache,
    CatalogBarcode,
    CatalogProduct,
    Category,
    Product,
    ProductBarcode,
)
from app.models.ecommerce import (
    Address,
    Cart,
    CartItem,
    Order,
    OrderItem,
    OrderStatusHistory,
    Payment,
)
from app.models.inventory import Inventory, InventoryBatch, StockMovement
from app.models.procurement import PurchaseOrder, PurchaseOrderItem, Supplier
from app.models.sales import Sale, SaleItem
from app.models.shop import Shop
from app.models.user import User

__all__ = [
    "AIReport",
    "Address",
    "Alert",
    "AuditLog",
    "BarcodeLookupCache",
    "Cart",
    "CartItem",
    "CatalogBarcode",
    "CatalogProduct",
    "Category",
    "Forecast",
    "Inventory",
    "InventoryBatch",
    "Order",
    "OrderItem",
    "OrderStatusHistory",
    "Payment",
    "Product",
    "ProductBarcode",
    "PurchaseOrder",
    "PurchaseOrderItem",
    "Sale",
    "SaleItem",
    "Shop",
    "StockMovement",
    "Supplier",
    "User",
]
