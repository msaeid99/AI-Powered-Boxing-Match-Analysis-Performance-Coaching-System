"""Starts the API. The endpoints themselves are in the routers folder."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import CORS_ORIGINS
from errors import Problem, install_error_handlers
from routers import (
    athletes,
    auth,
    clips,
    contact,
    corrections,
    health,
    jobs,
    matches,
    payments,
    pictures,
    results,
    scoring,
    sharing,
    uploads,
    videos,
)

app = FastAPI(title="Boxing Analysis Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"],
)
install_error_handlers(app)

app.include_router(health.router)
for router in (
    auth.router,
    athletes.router,  # before matches: /matches/compare is not a match id
    matches.router,
    uploads.router,
    videos.router,
    jobs.router,
    results.router,
    scoring.router,
    corrections.router,
    clips.router,
    sharing.router,
    contact.router,
    payments.router,
    pictures.router,
):
    app.include_router(router, prefix="/api/v1", responses={422: {"model": Problem}})
