import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import (
    addresses,
    ai_insights,
    ai_intelligence,
    analytics,
    auth,
    cart,
    catalog,
    categories,
    customer_profile,
    dashboard,
    employees,
    events,
    festival_alerts,
    google_auth,
    health,
    inventory,
    notifications,
    order_returns,
    orders,
    pos,
    product_catalog,
    products,
    sales_history,
    shops,
    staff_notifications,
    staff_orders,
    store,
    suppliers,
)
from app.agents.scheduler import start_scheduler, stop_scheduler
from app.core.bootstrap import bootstrap_default_store_and_manager
from app.core.config import settings
from app.core.perf import RequestTimingMiddleware


def _preload_ml_model_bg() -> None:
    """Warm up the pre-trained XGBoost model once at startup without blocking readiness."""
    try:
        from app.services import ai_intelligence_service

        if ai_intelligence_service.MODEL_PATH.exists():
            ai_intelligence_service.load_model_bundle()
    except Exception:
        # Non-fatal: model will load lazily on first AI Intelligence call if needed
        pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Idempotently ensure the default store, categories, and default manager exist on startup.

    WARNING: Change DEFAULT_MANAGER_PASSWORD before any public deployment.
    """
    bootstrap_default_store_and_manager()
    start_scheduler()
    threading.Thread(target=_preload_ml_model_bg, daemon=True, name="ml-model-preload").start()
    try:
        yield
    finally:
        stop_scheduler()


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title=settings.STORE_NAME,
        version="1.0.0",
        debug=settings.DEBUG,
        lifespan=lifespan,
    )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _: Request, exc: RequestValidationError
    ) -> JSONResponse:
        field_errors: dict[str, str] = {}
        first_message = "Please check your input and try again."
        for err in exc.errors():
            loc = [str(part) for part in err.get("loc", ()) if part != "body"]
            field = loc[-1] if loc else "_form"
            msg = str(err.get("msg", "Invalid value")).replace("Value error, ", "")
            if field not in field_errors:
                field_errors[field] = msg
            if first_message == "Please check your input and try again.":
                first_message = msg
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": first_message, "errors": field_errors},
        )

    application.add_middleware(RequestTimingMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    uploads_dir = Path(settings.UPLOAD_DIR)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    application.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

    prefix = settings.API_V1_PREFIX
    application.include_router(health.router, prefix=prefix)
    application.include_router(auth.router, prefix=prefix)
    application.include_router(google_auth.router, prefix=prefix)
    application.include_router(shops.shop_profile_router, prefix=prefix)
    application.include_router(store.router, prefix=prefix)
    application.include_router(employees.router, prefix=prefix)
    application.include_router(categories.router, prefix=prefix)
    application.include_router(product_catalog.router, prefix=prefix)
    application.include_router(products.router, prefix=prefix)
    application.include_router(inventory.router, prefix=prefix)
    application.include_router(suppliers.router, prefix=prefix)
    application.include_router(dashboard.router, prefix=prefix)
    application.include_router(analytics.router, prefix=prefix)
    application.include_router(festival_alerts.router, prefix=prefix)
    application.include_router(ai_insights.router, prefix=prefix)
    application.include_router(ai_intelligence.router, prefix=prefix)
    application.include_router(events.router, prefix=prefix)
    application.include_router(notifications.router, prefix=prefix)
    application.include_router(sales_history.router, prefix=prefix)
    application.include_router(pos.router, prefix=prefix)
    application.include_router(catalog.router, prefix=prefix)
    application.include_router(cart.router, prefix=prefix)
    application.include_router(addresses.router, prefix=prefix)
    application.include_router(customer_profile.router, prefix=prefix)
    application.include_router(orders.router, prefix=prefix)
    application.include_router(staff_notifications.router, prefix=prefix)
    application.include_router(staff_orders.router, prefix=prefix)
    application.include_router(order_returns.customer_router, prefix=prefix)
    application.include_router(order_returns.staff_router, prefix=prefix)
    return application


app = create_app()
