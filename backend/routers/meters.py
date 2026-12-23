"""水电表相关路由:当前读数 / 分时统计 / 汇总。

所有接口都通过 `kind` 区分计量类型(默认电费):
  kind 取值:elec(或 electricity) / water  —— 两种写法都接受
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException

from config import METERS, MeterSpec, get_meter
import collector
import database as db

router = APIRouter(prefix="/api", tags=["meters"])


# ---------- 工具 ----------

def _spec(name: str) -> MeterSpec:
    try:
        return get_meter(name)
    except KeyError:
        raise HTTPException(
            status_code=400,
            detail=f"未知的计量类型: {name},可选: {', '.join(METERS)}",
        ) from None


def _meter_meta(spec: MeterSpec) -> dict:
    return {
        "kind": spec.kind,
        "scope": spec.scope,
        "title": spec.title,
        "quantity": spec.quantity,
        "unit": spec.unit,
        "price": spec.price,
        "enabled": spec.enabled,
        # 前端据此隐藏无意义的统计粒度(水表不按小时)
        "periods": list(spec.periods),
        "collect_interval_minutes": spec.collect_interval_minutes,
    }


def _current(spec: MeterSpec) -> dict:
    snap = db.latest_snapshot(spec.kind)
    if snap is None:
        return {"code": 200, "msg": "success", "data": None}
    return {
        "code": 200,
        "msg": "success",
        "data": {
            "ts": snap["ts"],
            "all_amp": snap["all_amp"],
            "used_amp": snap["used_amp"],
            "surplus": snap["surplus"],
            "unit": spec.unit,
        },
    }


def _short(spec: MeterSpec) -> str:
    """用电量 -> 电量,用水量 -> 水量。"""
    return {"electricity": "电量", "water": "水量"}.get(spec.scope, spec.quantity)



# ---------- 计量表元信息 ----------

@router.get("/meters")
def meters():
    """前端用于渲染电/水切换 tab。"""
    return {
        "code": 200,
        "msg": "success",
        "data": [_meter_meta(s) for s in METERS.values()],
    }


# ---------- 当前读数 ----------

@router.get("/electricity/current")
def electricity_current():
    return _current(METERS["elec"])


@router.get("/water/current")
def water_current():
    return _current(METERS["water"])


# ---------- 分时统计 ----------

@router.get("/usage/hourly")
def hourly(day: str, kind: str = "elec"):
    spec = _spec(kind)
    _validate_day(day)
    return {"code": 200, "msg": "success", "data": db.usage_hourly(day, spec.kind)}


@router.get("/usage/daily")
def daily(month: str, kind: str = "elec"):
    spec = _spec(kind)
    _validate_month(month)
    return {"code": 200, "msg": "success", "data": db.usage_daily(month, spec.kind)}


@router.get("/usage/monthly")
def monthly(kind: str = "elec"):
    spec = _spec(kind)
    return {"code": 200, "msg": "success", "data": db.usage_monthly(spec.kind)}


@router.get("/usage/range")
def usage_range(start: str, end: str, kind: str = "elec"):
    """读取某个日期区间(含首尾)内已记录的合计用量,供分摊页填入全屋总表。"""
    spec = _spec(kind)
    _validate_day(start)
    _validate_day(end)
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise HTTPException(status_code=400, detail="结束日期不能早于开始日期")
    return {
        "code": 200,
        "msg": "success",
        "data": db.usage_range(start, end, spec.kind),
    }


# ---------- 汇总 ----------

@router.get("/summary")
def summary(kind: str = "elec"):
    spec = _spec(kind)
    snap = db.latest_snapshot(spec.kind)
    return {
        "code": 200,
        "msg": "success",
        "data": {
            **_meter_meta(spec),
            "surplus": snap["surplus"] if snap else None,
            "surplus_label": f"当前剩余{_short(spec)}",
            "today": db.summary_today(spec.kind),
            "month": db.summary_month(spec.kind),
            "total": db.summary_total(spec.kind),
        },
    }


# ---------- 采集 ----------

@router.post("/collect")
def collect_now(kind: str | None = None):
    """手动触发一次采集;不传 kind 则采集所有已启用的表。"""
    if kind:
        spec = _spec(kind)
        if not spec.enabled:
            raise HTTPException(status_code=400, detail=f"{spec.title}未配置采集参数")
        try:
            result = collector.collect_once(spec.kind)
        except collector.CollectError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"code": 200, "msg": "success", "data": result}

    results = collector.collect_all()
    ok = {k: v for k, v in results.items() if "error" not in v}
    if not ok:
        detail = "; ".join(f"{k}: {v['error']}" for k, v in results.items()) or "没有启用的计量表"
        raise HTTPException(status_code=500, detail=detail)
    return {"code": 200, "msg": "success", "data": results}


# ---------- 参数校验 ----------

def _validate_day(day: str) -> None:
    try:
        date.fromisoformat(day)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="day 格式应为 YYYY-MM-DD") from exc


def _validate_month(month: str) -> None:
    try:
        date.fromisoformat(month + "-01")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="month 格式应为 YYYY-MM") from exc
