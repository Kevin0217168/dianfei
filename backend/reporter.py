"""采集结果上报:向 Uptime Kuma 的 push 接口主动汇报健康状态。

push 地址形如:
    https://monitor.mintlab.top/api/push/<token>?status=up&msg=OK&ping=

上报时会覆盖 URL 里的 status / msg / ping 参数:
  - 采集成功 → status=up,   msg=OK|剩余量,  ping=本次耗时(毫秒)
  - 采集失败 → status=down, msg=<错误信息 / 最后一次已知剩余量>

上报本身永远不抛异常:监控挂了不能把采集流程也带崩。
"""
from __future__ import annotations

import logging
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests

from config import MeterSpec, settings

logger = logging.getLogger("dianfei.push")


def _build_url(raw_url: str, status: str, msg: str, ping_ms: Optional[int]) -> str:
    """把 status / msg / ping 合并进已有 URL 的 query(同名参数覆盖)。"""
    parsed = urlparse(raw_url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params["status"] = status
    params["msg"] = msg
    if ping_ms is not None:
        params["ping"] = str(max(int(ping_ms), 0))
    else:
        # 保留原有的空 ping 参数,但不要塞入无效值
        params.setdefault("ping", "")
    return urlunparse(parsed._replace(query=urlencode(params)))


def _truncate(text: str) -> str:
    limit = max(settings.PUSH_MSG_MAX_LEN, 20)
    text = " ".join(str(text).split())  # 压掉换行/多余空白,避免 URL 过长
    if len(text) <= limit:
        return text
    return text[: limit - 1] + "…"


def report(spec: MeterSpec, ok: bool, msg: str = "", ping_ms: Optional[int] = None) -> bool:
    """上报一次采集结果。返回是否上报成功(未配置或失败都返回 False)。"""
    if not spec.push_enabled:
        return False

    status = "up" if ok else "down"
    text = _truncate(msg or ("OK" if ok else "采集失败"))
    url = _build_url(spec.push_url, status, text, ping_ms)

    try:
        resp = requests.get(url, timeout=settings.PUSH_TIMEOUT_SECONDS)
        if resp.status_code >= 400:
            logger.warning(
                "上报失败[%s] HTTP %s: %s (msg=%s)",
                spec.title, resp.status_code, resp.text[:200], text,
            )
            return False
        logger.info("上报成功[%s] status=%s msg=%s", spec.title, status, text)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("上报异常[%s]: %s", spec.title, exc)
        return False


def report_success(spec: MeterSpec, surplus: Optional[float] = None,
                   ping_ms: Optional[int] = None) -> bool:
    """采集成功:msg 带上剩余量;剩余量低于告警线时按 down 上报提示充值。"""
    if surplus is None:
        return report(spec, True, "OK", ping_ms)

    # 余量不足按"服务降级"处理,让看板直接变红提醒充值
    if surplus < spec.low_surplus:
        msg = (
            f"余量过少,请充值(剩余 {surplus:g} {spec.unit},"
            f"告警线 {spec.low_surplus:g} {spec.unit})"
        )
        return report(spec, False, msg, ping_ms)

    return report(spec, True, f"剩余 {surplus:g} {spec.unit}", ping_ms)


def report_failure(spec: MeterSpec, error: str, last_surplus: Optional[float] = None,
                   ping_ms: Optional[int] = None) -> bool:
    """采集失败:msg 里带上错误信息,若已知剩余量则一并带上。"""
    parts = [f"采集失败: {error}"]
    if last_surplus is not None:
        parts.append(f"(最后剩余 {last_surplus:g} {spec.unit})")
    return report(spec, False, " ".join(parts), ping_ms)
