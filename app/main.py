"""The web server.

    python -m app.main

The interactive documentation is then at http://127.0.0.1:8001/docs
"""

import logging

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.api.routes import router
from app.api.upload_routes import router as upload_router
from app.config import settings

logger = logging.getLogger(__name__)

app = FastAPI(title=settings.app_name)
app.include_router(router)
app.include_router(upload_router)


@app.exception_handler(SQLAlchemyError)
def database_error(request: Request, error: SQLAlchemyError) -> JSONResponse:
    """Give a short answer. The details can be sensitive, so they go only to the log."""
    logger.error("Database error in %s: %s", request.url.path, error)
    if isinstance(error, OperationalError):  # for example, PostgreSQL is not running
        return JSONResponse({"detail": "The database is unavailable"}, status_code=503)
    return JSONResponse({"detail": "Database error"}, status_code=500)


if __name__ == "__main__":
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)
