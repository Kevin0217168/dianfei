"""FastAPI 应用入口:挂载路由 + 启动 APScheduler 定时采集。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from config import METERS
import database as db
import collector
from routers import auth, meters

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("dianfei")

scheduler: BackgroundScheduler | None = None


def _log_results(prefix: str, results: dict[str, dict]) -> None:
    for kind, result in results.items():
        spec = METERS.get(kind)
        title = spec.title if spec else kind
        if "error" in result:
            logger.error("%s采集失败[%s]: %s", prefix, title, result["error"])
        elif result.get("usage") is None:
            logger.info("%s采集成功[%s]: 剩余 %s,已建立基准", prefix, title, result["surplus"])
        else:
            logger.info("%s采集成功[%s]: 剩余 %s,本时段 %s %s",
                        prefix, title, result["surplus"], result["usage"],
                        spec.unit if spec else "")


def _scheduled_collect(kind: str):
    try:
        result = collector.collect_once(kind)
    except collector.CollectError as exc:
        result = {"kind": kind, "error": str(exc)}
    _log_results("定时", {kind: result})


@asynccontextmanager
async def lifespan(app: FastAPI):
    global scheduler
    db.init_db()

    # 首次启动立即采集一次(无数据时先打一个基准点)
    _log_results("启动首采", collector.collect_all())

    scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
    # 每类表按自己的间隔采集:电表默认 60 分钟,水表默认 1 天
    for spec in METERS.values():
        if not spec.enabled:
            continue
        scheduler.add_job(
            _scheduled_collect,
            "interval",
            minutes=spec.collect_interval_minutes,
            args=[spec.kind],
            id=f"collect_{spec.kind}",
            max_instances=1,
            coalesce=True,
        )
        logger.info("调度任务[%s]: 每 %d 分钟采集一次",
                    spec.title, spec.collect_interval_minutes)
    scheduler.start()
    logger.info("调度器已启动")

    yield

    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="家属区水电费监控", version="1.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(meters.router)


@app.get("/api/health")
def health():
    return {
        "code": 200,
        "msg": "ok",
        "data": {
            "meters": {
                spec.kind: {
                    "title": spec.title,
                    "unit": spec.unit,
                    "price": spec.price,
                    "enabled": spec.enabled,
                }
                for spec in METERS.values()
            },
        },
    }

