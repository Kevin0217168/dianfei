"""采集任务:调用 getThirdData 获取电表/水表读数,计算用量并入库。"""
from __future__ import annotations

import time
from typing import Optional

import requests

from config import METERS, MeterSpec, get_meter, settings
import database as db
import reporter
import token_manager


class CollectError(Exception):
    """采集失败。"""


def _fetch_meter(token: str, spec: MeterSpec) -> dict:
    """调用 charge/feeitem/getThirdData 返回原始 JSON。"""
    url = settings.BASE_URL + "/charge/feeitem/getThirdData"
    headers = {
        "Authorization": "Basic " + settings.CHARGE_BASIC,
        "synjones-auth": "bearer " + token,
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json, text/plain, */*",
        "User-Agent": "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36",
        "Origin": settings.BASE_URL,
        "Referer": settings.BASE_URL + "/charge-app/",
    }
    data = {
        "xiaoqu_id": spec.xiaoqu_id,
        "loudong_id": spec.loudong_id,
        "louceng_id": spec.louceng_id,
        "room_id": spec.room_id,
        "type": spec.type,
        "level": spec.level,
        "feeitemid": spec.feeitem_id,
    }
    resp = requests.post(url, data=data, headers=headers, timeout=20)
    resp.raise_for_status()
    return resp.json()



def _parse_meter(raw: dict) -> dict:
    """从原始 JSON 中解析关键读数。"""
    mp = raw.get("map") or {}
    data = mp.get("data") or {}
    try:
        all_amp = float(data.get("allAmp", 0))
        used_amp = float(data.get("usedAmp", 0))
        surplus = float(mp.get("surplusCharge", 0))
    except (TypeError, ValueError) as exc:
        raise CollectError(f"读数解析失败: {exc}") from exc
    return {"all_amp": all_amp, "used_amp": used_amp, "surplus": surplus}


# 剩余量与(总读数-已用量)之间允许的误差。
# 正常数据实测偏差 < 0.001,留 0.1 以容忍上游对 surplusCharge 的两位小数取整。
_SURPLUS_TOLERANCE = 0.1


def _validate_meter(meter: dict, spec: MeterSpec, has_history: bool) -> None:
    """校验读数的合理性,不合格则整次采集作废(不入库)。

    上游偶尔会返回自相矛盾的读数(code 仍为 200),例如:
        allAmp=9842.34, usedAmp=0.0, surplusCharge=9842.34
    这类读数一旦入库,下一次采集会把 0 当作基准,算出上万度的用量。

    校验项:
      1. 总读数必须为正;
      2. 已用量不得为负,且不能大于总读数;
      3. 剩余量应与 (总读数 - 已用量) 基本一致,即三者自洽;
      4. 已有历史数据时,已用量不得为 0(空读数)。
    """
    all_amp = meter["all_amp"]
    used_amp = meter["used_amp"]
    surplus = meter["surplus"]

    detail = f"allAmp={all_amp}, usedAmp={used_amp}, surplusCharge={surplus} ({spec.title})"

    if all_amp <= 0:
        raise CollectError(f"读数异常(总读数非正数): {detail}")
    if used_amp < 0:
        raise CollectError(f"读数异常(已用量为负数): {detail}")
    if used_amp > all_amp:
        raise CollectError(f"读数异常(已用量大于总读数): {detail}")
    if used_amp == 0 and has_history:
        raise CollectError(f"读数异常(已用量为 0,疑似上游返回空读数): {detail}")

    expected_surplus = all_amp - used_amp
    if abs(surplus - expected_surplus) > _SURPLUS_TOLERANCE:
        raise CollectError(
            f"读数异常(剩余量与总读数不自洽,期望约 {expected_surplus:.2f}): {detail}"
        )


def collect_once(kind: str = "elec", now: Optional[float] = None) -> dict:
    """按计量类型执行一次采集,并向 Uptime Kuma 上报结果。返回本次采集结果摘要。"""
    spec = get_meter(kind)
    now = now if now is not None else time.time()
    ts = int(now)
    started = time.perf_counter()

    def _elapsed_ms() -> int:
        return int((time.perf_counter() - started) * 1000)

    try:
        token_state = token_manager.get_valid_token(now)

        raw = _fetch_meter(token_state.access_token, spec)
        if raw.get("code") != 200:
            raise CollectError(f"接口返回异常: {raw}")

        meter = _parse_meter(raw)
        prev = db.latest_snapshot_prev(spec.kind, ts)
        # 上游偶发返回自相矛盾读数,先校验再入库,避免污染基准值
        _validate_meter(meter, spec, has_history=prev is not None)
        db.insert_snapshot(spec.kind, ts, meter["all_amp"], meter["used_amp"],
                           meter["surplus"], raw)

        result = {
            "ts": ts,
            "kind": spec.kind,
            "price": spec.price,
            "surplus": meter["surplus"],
            "used_amp": meter["used_amp"],
            "usage": None,
            "cost": None,
            "anomaly": False,
        }

        if prev is not None:
            usage = round(meter["used_amp"] - prev["used_amp"], 3)
            anomaly = usage < 0 or usage > spec.anomaly_limit
            if usage < 0:
                # 读数回退(可能是换表/对时),不写入负数用量
                usage = 0.0
            cost = round(usage * spec.price, 3)
            db.insert_usage(spec.kind, ts, usage, cost)
            result["usage"] = usage
            result["cost"] = cost
            result["anomaly"] = anomaly

        db.log_collect(
            spec.kind,
            ts,
            "ok",
            "采集成功",
            surplus=result["surplus"],
            used_amp=result["used_amp"],
            usage=result["usage"],
            cost=result["cost"],
        )
        # 采集成功 → status=up, msg=OK, ping=本次耗时
        reporter.report_success(spec, result["surplus"], ping_ms=_elapsed_ms())
        return result

    except Exception as exc:  # noqa: BLE001
        db.log_collect(spec.kind, ts, "error", str(exc))
        # 采集失败 → status=down, msg 带上错误信息与最后一次已知剩余量
        last = None
        try:
            last = db.latest_snapshot(spec.kind)
        except Exception:  # noqa: BLE001
            pass
        reporter.report_failure(
            spec,
            str(exc),
            last_surplus=last["surplus"] if last is not None else None,
            ping_ms=_elapsed_ms(),
        )
        raise CollectError(str(exc)) from exc


def collect_all(now: Optional[float] = None) -> dict[str, dict]:
    """采集所有已启用的计量表。

    返回 {kind: 结果};单个表失败不影响其他表,失败项为 {"error": 说明}。
    """
    results: dict[str, dict] = {}
    for spec in METERS.values():
        if not spec.enabled:
            continue
        try:
            results[spec.kind] = collect_once(spec.kind, now)
        except CollectError as exc:
            results[spec.kind] = {"kind": spec.kind, "error": str(exc)}
    return results

