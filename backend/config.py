"""全局配置加载。

所有可配置项均通过环境变量 / .env 文件覆盖,提供默认值。
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# 项目根目录(backend 的上一级)
BASE_DIR = Path(__file__).resolve().parent.parent
# 优先加载 backend/.env,其次项目根 .env
load_dotenv(BASE_DIR / "backend" / ".env")
load_dotenv(BASE_DIR / ".env")


def _get(key: str, default: str = "") -> str:
    return os.getenv(key, default)


def _get_float(key: str, default: float) -> float:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _get_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Settings:
    # ---- 站点与认证 ----
    # 以下项均无默认值,必须在 .env / 环境变量中提供(见文件末尾的启动校验)
    BASE_URL: str = _get("BASE_URL", "")
    # oauth/token 使用的 Basic 认证,内容为 base64("<client_id>:<client_secret>")
    OAUTH_BASIC: str = _get("OAUTH_BASIC", "")
    # charge 接口使用的 Basic 认证,格式同上
    CHARGE_BASIC: str = _get("CHARGE_BASIC", "")
    # 可选:登录后抓包得到的 token,也可以先留空,之后在「设置」页手动粘贴
    ACCESS_TOKEN: str = _get("ACCESS_TOKEN", "")
    REFRESH_TOKEN: str = _get("REFRESH_TOKEN", "")

    # ---- 缴费项参数(电表) ----
    # 格式均为 "<id>&<名称>",名称仅供展示,按自己的表填写
    FEEITEM_ID: str = _get("FEEITEM_ID", "")
    XIAOQU_ID: str = _get("XIAOQU_ID", "")
    LOUDONG_ID: str = _get("LOUDONG_ID", "")
    LOUCENG_ID: str = _get("LOUCENG_ID", "")
    ROOM_ID: str = _get("ROOM_ID", "")
    TYPE: str = _get("TYPE", "IEC")
    LEVEL: str = _get("LEVEL", "4")

    # ---- 缴费项参数(水表,留空表示不采集水费) ----
    WATER_FEEITEM_ID: str = _get("WATER_FEEITEM_ID", "")
    WATER_ROOM_ID: str = _get("WATER_ROOM_ID", "")

    # ---- 计价与采集 ----
    # 电价,元/度
    PRICE_PER_KWH: float = _get_float("PRICE_PER_KWH", 0.56)
    # 水价,元/吨
    PRICE_PER_TON: float = _get_float("PRICE_PER_TON", 4.40)
    # 采集间隔,分钟(电表)
    COLLECT_INTERVAL_MINUTES: int = _get_int("COLLECT_INTERVAL_MINUTES", 60)
    # 采集间隔,分钟(水表)。水表读数只精确到 0.1 吨,一天采一次即可
    WATER_COLLECT_INTERVAL_MINUTES: int = _get_int("WATER_COLLECT_INTERVAL_MINUTES", 24 * 60)
    # token 提前多久(秒)判定为"需要刷新",默认 3 天
    TOKEN_REFRESH_AHEAD_SECONDS: int = _get_int("TOKEN_REFRESH_AHEAD_SECONDS", 3 * 24 * 3600)
    # 单次用电量异常阈值(度),超过则告警但仍记录
    USAGE_ANOMALY_KWH: float = _get_float("USAGE_ANOMALY_KWH", 200.0)
    # 单次用水量异常阈值(吨),超过则告警但仍记录
    USAGE_ANOMALY_TON: float = _get_float("USAGE_ANOMALY_TON", 20.0)
    # 余量告警线:剩余电量低于该值(度)→ 上报 status=down 提示充值
    LOW_SURPLUS_ELEC: float = _get_float("LOW_SURPLUS_ELEC", 50.0)
    # 余量告警线:剩余水量低于该值(吨)→ 上报 status=down 提示充值
    LOW_SURPLUS_WATER: float = _get_float("LOW_SURPLUS_WATER", 2.0)

    # ---- 数据库 ----
    DB_PATH: str = _get("DB_PATH", str(BASE_DIR / "data" / "dianfei.db"))

    # ---- 采集结果上报(Uptime Kuma push) ----
    # 留空表示不上报。格式:
    #   https://<host>/api/push/<token>?status=up&msg=OK&ping=
    # 上报时本程序会覆盖 status / msg / ping 参数。
    PUSH_URL_ELEC: str = _get("PUSH_URL_ELEC", "")
    PUSH_URL_WATER: str = _get("PUSH_URL_WATER", "")
    # 上报请求超时(秒),失败只记日志,不影响采集
    PUSH_TIMEOUT_SECONDS: int = _get_int("PUSH_TIMEOUT_SECONDS", 10)
    # 单条 msg 的最大长度(Uptime Kuma 侧也会截断)
    PUSH_MSG_MAX_LEN: int = _get_int("PUSH_MSG_MAX_LEN", 150)

    # 必填项:缺失时启动直接失败,避免带着空凭据去请求接口而静默 401
    REQUIRED_KEYS = (
        "BASE_URL",
        "OAUTH_BASIC",
        "CHARGE_BASIC",
        "FEEITEM_ID",
        "XIAOQU_ID",
        "LOUDONG_ID",
        "LOUCENG_ID",
        "ROOM_ID",
    )

    def validate(self) -> None:
        """校验必填配置,缺失则抛出带明确提示的异常。"""
        missing = [k for k in self.REQUIRED_KEYS if not getattr(self, k).strip()]
        if missing:
            raise RuntimeError(
                "缺少必要配置: "
                + ", ".join(missing)
                + ";请在 backend/.env 中填写(可参考 backend/.env.example)"
            )


settings = Settings()
settings.validate()


@dataclass(frozen=True)
class MeterSpec:
    """一类计量表(电表/水表)的采集、计价与展示参数。

    两类表在上游用的是同一套接口,只是 room_id / feeitemid / 单价不同,
    因此用同一份代码按 kind 区分即可。
    """

    kind: str          # 内部标识,同时是数据库里的 kind 列:elec / water
    scope: str         # 对外 API 路径标识:electricity / water
    title: str         # 费用名:电费 / 水费
    quantity: str      # 计量对象:用电量 / 用水量
    unit: str          # 单位:度 / 吨
    price: float       # 单价,元/单位
    anomaly_limit: float  # 单次用量异常阈值
    collect_interval_minutes: int  # 自动采集间隔(分钟)
    periods: tuple[str, ...]       # 前端可选的统计粒度:hourly/daily/monthly
    push_url: str                  # 采集后上报的 push 地址,空则不报
    low_surplus: float             # 余量告警线,剩余量低于它则上报 down
    feeitem_id: str
    room_id: str
    xiaoqu_id: str
    loudong_id: str
    louceng_id: str
    type: str
    level: str

    @property
    def enabled(self) -> bool:
        """缴费项参数齐全才启用,避免用空参数去请求接口。"""
        return bool(self.feeitem_id and self.room_id)

    @property
    def collects_hourly(self) -> bool:
        """采集间隔短于一天时,按小时聚合才有意义。"""
        return self.collect_interval_minutes < 24 * 60

    @property
    def push_enabled(self) -> bool:
        """是否配置了上报地址。"""
        return bool(self.push_url)


def _build_meters() -> dict[str, MeterSpec]:
    common = {
        "xiaoqu_id": settings.XIAOQU_ID,
        "loudong_id": settings.LOUDONG_ID,
        "louceng_id": settings.LOUCENG_ID,
        "type": settings.TYPE,
        "level": settings.LEVEL,
    }
    meters = [
        MeterSpec(
            kind="elec", scope="electricity", title="电费",
            quantity="用电量", unit="度",
            price=settings.PRICE_PER_KWH, anomaly_limit=settings.USAGE_ANOMALY_KWH,
            collect_interval_minutes=settings.COLLECT_INTERVAL_MINUTES,
            periods=("hourly", "daily", "monthly"),
            push_url=settings.PUSH_URL_ELEC,
            low_surplus=settings.LOW_SURPLUS_ELEC,
            feeitem_id=settings.FEEITEM_ID, room_id=settings.ROOM_ID, **common,
        ),
        MeterSpec(
            kind="water", scope="water", title="水费",
            quantity="用水量", unit="吨",
            price=settings.PRICE_PER_TON, anomaly_limit=settings.USAGE_ANOMALY_TON,
            collect_interval_minutes=settings.WATER_COLLECT_INTERVAL_MINUTES,
            periods=("daily", "monthly"),
            push_url=settings.PUSH_URL_WATER,
            low_surplus=settings.LOW_SURPLUS_WATER,
            feeitem_id=settings.WATER_FEEITEM_ID, room_id=settings.WATER_ROOM_ID,
            **common,
        ),
    ]
    return {m.kind: m for m in meters}


#: kind -> MeterSpec;默认关注电表,水表未配置时 enabled=False
METERS: dict[str, MeterSpec] = _build_meters()

#: scope(electricity/water) -> kind(elec/water)
SCOPE_TO_KIND: dict[str, str] = {m.scope: m.kind for m in METERS.values()}


def get_meter(name: str) -> MeterSpec:
    """按 kind 或 scope 取计量表配置,未知名称抛 KeyError。"""
    key = (name or "").strip().lower()
    if key in METERS:
        return METERS[key]
    if key in SCOPE_TO_KIND:
        return METERS[SCOPE_TO_KIND[key]]
    raise KeyError(name)

