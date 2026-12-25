"""FastAPI application entry point with lifespan orchestration and WebSocket live stream."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.routes import router as api_router
from backend.app.config import get_settings
from backend.app.database.models import ModelRunRecord
from backend.app.database.session import init_db, session_scope
from backend.app.features.store import InMemoryFeatureStore, RedisFeatureStore
from backend.app.fraud_rules.engine import FraudRuleEngine
from backend.app.logging_config import configure_logging
from backend.app.services.metrics_tracker import MetricsTracker
from backend.app.services.model_service import FraudModelService
from backend.app.services.scoring_pipeline import FraudScoringPipeline
from backend.app.services.simulator_service import SimulatorService
from backend.app.services.ws_manager import WebSocketManager
from backend.app.streaming.kafka_client import KafkaBus
from backend.app.streaming.processor import StreamProcessorWorker

logger = logging.getLogger(__name__)


async def _telemetry_ticker(app: FastAPI) -> None:
    """Periodically broadcast real measured telemetry snapshots to WebSocket subscribers."""
    while True:
        await asyncio.sleep(2.5)
        try:
            if app.state.ws_manager.client_count > 0:
                await app.state.ws_manager.broadcast(
                    {
                        "type": "telemetry",
                        "data": {
                            "metrics": app.state.metrics.snapshot(),
                            "simulator": app.state.simulator.status(),
                        },
                    }
                )
        except Exception as exc:
            logger.debug("Telemetry ticker notice: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)

    app.state.settings = settings
    app.state.metrics = MetricsTracker()
    app.state.ws_manager = WebSocketManager()
    app.state.ws_manager.set_loop(asyncio.get_running_loop())

    # 1. Database initialization + default rule/threshold seed
    init_db()

    # 2. Online Feature Store (Redis in distributed mode, InMemory only if explicitly requested or Redis unreachable in dev)
    feature_store: RedisFeatureStore | InMemoryFeatureStore
    if settings.stream_backend == "memory":
        feature_store = InMemoryFeatureStore()
    else:
        rstore = RedisFeatureStore(settings.redis_url, settings.redis_feature_ttl_sec)
        if rstore.health()["status"] == "healthy":
            feature_store = rstore
            logger.info("Using Redis online feature store at %s", settings.redis_url)
        else:
            logger.warning("Redis unavailable; falling back to InMemoryFeatureStore for dev resilience.")
            feature_store = InMemoryFeatureStore()
    app.state.feature_store = feature_store

    # 3. ML Model Service
    model_service = FraudModelService(settings.active_model_path, settings.model_metadata_path)
    loaded = model_service.load()
    if loaded:
        try:
            meta = model_service.get_metadata()
            with session_scope() as db:
                if not db.query(ModelRunRecord).filter(ModelRunRecord.version == model_service.version).first():
                    db.query(ModelRunRecord).update({ModelRunRecord.is_active: False})
                    db.add(
                        ModelRunRecord(
                            version=model_service.version,
                            model_name=model_service.model_name,
                            is_active=True,
                            metrics=meta.get("metrics", {}),
                        )
                    )
        except Exception as exc:
            logger.warning("Could not record model run in DB: %s", exc)
    app.state.model_service = model_service

    # 4. Kafka/Redpanda Bus
    kafka_bus: KafkaBus | None = None
    if settings.stream_backend == "kafka":
        bus = KafkaBus(
            settings.kafka_bootstrap_servers,
            settings.kafka_topic_raw,
            settings.kafka_topic_scored,
            settings.kafka_topic_dlq,
        )
        if bus.connect():
            bus.ensure_topics()
            kafka_bus = bus
    app.state.kafka_bus = kafka_bus

    # 5. Scoring Pipeline & Simulator
    pipeline = FraudScoringPipeline(
        settings=settings,
        feature_store=feature_store,
        model_service=model_service,
        rule_engine=FraudRuleEngine(),
        metrics=app.state.metrics,
        ws_manager=app.state.ws_manager,
        kafka_bus=kafka_bus,
    )
    pipeline.refresh_config(force=True)
    app.state.pipeline = pipeline
    app.state.simulator = SimulatorService(
        settings=settings,
        pipeline=pipeline,
        kafka_bus=kafka_bus,
        metrics=app.state.metrics,
    )

    # 6. Optional embedded stream processor (for single-process local runs)
    embedded_enabled = os.getenv("EMBED_STREAM_WORKER", "true").lower() in ("true", "1", "yes")
    stream_worker = None
    if embedded_enabled and kafka_bus is not None and kafka_bus._available:
        stream_worker = StreamProcessorWorker(
            settings=settings,
            pipeline=pipeline,
            kafka_bus=kafka_bus,
            worker_id="embedded-worker-1",
        )
        stream_worker.start_background()
    app.state.stream_worker = stream_worker

    ticker_task = asyncio.create_task(_telemetry_ticker(app))
    logger.info("Real-Time Fraud Detection API ready (stream_backend=%s).", settings.stream_backend)

    try:
        yield
    finally:
        ticker_task.cancel()
        app.state.simulator.stop()
        if stream_worker is not None:
            stream_worker.stop()
        if kafka_bus is not None:
            kafka_bus.flush(2.0)
        logger.info("Shutdown complete.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="SentinelPay — Real-Time FinTech Fraud & Anomaly Scoring API",
        description="Production-inspired real-time UPI & card fraud detection pipeline with XGBoost, Redis features, Kafka/Redpanda streaming, and explainable hybrid decisions.",
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    app.include_router(api_router)

    @app.get("/")
    def root():
        return {
            "service": "SentinelPay Fraud & Anomaly Scoring Pipeline",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/api/v1/system/health",
        }

    @app.websocket("/ws/transactions")
    async def websocket_transactions(ws: WebSocket):
        manager: WebSocketManager = app.state.ws_manager
        await manager.connect(ws)
        try:
            # Send immediate initial snapshot
            await ws.send_json(
                {
                    "type": "connected",
                    "data": {
                        "metrics": app.state.metrics.snapshot(),
                        "simulator": app.state.simulator.status(),
                    },
                }
            )
            while True:
                # Keep socket alive; ignore client pings or respond to simple ping text
                msg = await ws.receive_text()
                if msg.strip().lower() == "ping":
                    await ws.send_json({"type": "pong"})
        except WebSocketDisconnect:
            await manager.disconnect(ws)
        except Exception:
            await manager.disconnect(ws)

    return app


app = create_app()
