from __future__ import annotations

import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.routers import api_v1, health
from app.schemas import ErrorBody, ErrorDetails, ErrorResponse


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="WCB Sites API", version="0.1.0")

    origins = settings.cors_origin_list
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "PUT", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
        )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        code = "http_error"
        message = "Request failed"
        details = None
        if isinstance(exc.detail, dict):
            code = str(exc.detail.get("code") or code)
            message = str(exc.detail.get("message") or message)
            raw_details = exc.detail.get("details")
            if isinstance(raw_details, dict):
                details = ErrorDetails(
                    expected=raw_details.get("expected"),
                    actual=raw_details.get("actual"),
                    fields=raw_details.get("fields"),
                    count=raw_details.get("count"),
                    products=raw_details.get("products"),
                )
        elif isinstance(exc.detail, str):
            message = exc.detail
        body = ErrorResponse(
            error=ErrorBody(
                code=code,
                message=message,
                request_id=request_id,
                details=details,
            )
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
        body = ErrorResponse(
            error=ErrorBody(
                code="internal_error",
                message="Internal server error",
                request_id=request_id,
            )
        )
        return JSONResponse(status_code=500, content=body.model_dump())

    app.include_router(health.router)
    app.include_router(api_v1.router)
    return app


app = create_app()
