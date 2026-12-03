import logging
import re
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.accounting.assets import router as assets_router
from app.accounting.bank import router as bank_router
from app.accounting.financials import router as financials_router
from app.accounting.gst_returns import router as gst_router
from app.accounting.gstr2b import router as gstr2b_router
from app.accounting.invoices import router as invoices_router
from app.accounting.notes import router as notes_router
from app.accounting.platform_api import router as platform_books_router
from app.accounting.purchases import router as purchases_router
from app.accounting.reports import router as acc_reports_router
from app.accounting.router import router as accounting_router
from app.accounting.settlements import router as settlements_router
from app.accounting.tally import router as tally_router
from app.accounting.tds import router as tds_router
from app.api.errors import register_error_handlers
from app.api.health import router as health_router
from app.audit.router import router as audit_router
from app.auth.router import router as auth_router
from app.billing import admin as _billing_tasks  # noqa: F401 - registers billing.sweep
from app.billing.platform import router as platform_router
from app.billing.router import router as billing_router
from app.boms.router import router as boms_router
from app.catalogue.router import router as catalogue_router
from app.core.config import get_settings
from app.core.logging import configure_logging, request_id_var, trace_var
from app.crm.customers import router as customers_router
from app.crm.projects import router as projects_router
from app.crm.sites import router as sites_router
from app.dashboard.router import router as dashboard_router
from app.design.router import router as design_router
from app.documents.router import router as documents_router
from app.engineering.router import router as engineering_router
from app.imports.router import router as imports_router
from app.inventory.router import router as inventory_router
from app.leads.public import router as lead_forms_router
from app.leads.router import router as leads_router
from app.market.buyer_router import router as market_router
from app.market.platform_router import router as market_platform_router
from app.market.supplier_router import router as market_supplier_router
from app.platform.router import router as platform_ops_router
from app.procurement.router import router as procurement_router
from app.sourcing.router import router as sourcing_router
from app.storage.blobs import router as blobs_router
from app.storage.router import router as files_router
from app.tenancy.router import router as tenancy_router
from app.tsd.router import router as tsd_router

_TRACE_RE = re.compile(r"^([0-9a-f]{32})")
_SAFE_ID = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.gcp_project_id)

    app = FastAPI(
        title="Tanish Solar Design Cloud API",
        version=__version__,
        docs_url=None if settings.app_env == "production" else "/api/docs",
        openapi_url=None if settings.app_env == "production" else "/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-Request-ID", "Idempotency-Key", "X-CSRF-Token"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if _SAFE_ID.match(incoming) else str(uuid.uuid4())
        m = _TRACE_RE.match(request.headers.get("x-cloud-trace-context", ""))
        rid_token = request_id_var.set(rid)
        trace_token = trace_var.set(m.group(1) if m else None)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(rid_token)
            trace_var.reset(trace_token)
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        return response

    register_error_handlers(app)
    app.include_router(health_router)
    app.include_router(accounting_router)
    app.include_router(invoices_router)
    app.include_router(purchases_router)
    app.include_router(settlements_router)
    app.include_router(acc_reports_router)
    app.include_router(notes_router)
    app.include_router(financials_router)
    app.include_router(gstr2b_router)
    app.include_router(platform_books_router)
    app.include_router(assets_router)
    app.include_router(tally_router)
    app.include_router(bank_router)
    app.include_router(tds_router)
    app.include_router(gst_router)
    app.include_router(auth_router)
    app.include_router(tenancy_router)
    app.include_router(audit_router)
    app.include_router(dashboard_router)
    app.include_router(files_router)
    app.include_router(blobs_router)
    app.include_router(catalogue_router)
    app.include_router(imports_router)
    app.include_router(sourcing_router)
    app.include_router(customers_router)
    app.include_router(sites_router)
    app.include_router(projects_router)
    app.include_router(leads_router)
    app.include_router(lead_forms_router)
    app.include_router(design_router)
    app.include_router(engineering_router)
    app.include_router(boms_router)
    app.include_router(documents_router)
    app.include_router(billing_router)
    app.include_router(platform_router)
    app.include_router(platform_ops_router)
    app.include_router(inventory_router)
    app.include_router(procurement_router)
    app.include_router(tsd_router)
    app.include_router(market_router)
    app.include_router(market_supplier_router)
    app.include_router(market_platform_router)
    logging.getLogger(__name__).info("api started", extra={"fields": {"env": settings.app_env}})
    return app


app = create_app()
