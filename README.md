# 家属区水电费监控

自动采集校园一卡通站点的电表 / 水表读数,存储到 SQLite,并提供可视化趋势图(每小时/每日/每月用量 + 费用,单价可配置)。

## 架构

- **后端**: FastAPI + APScheduler,每小时(可配置)定时采集,自动刷新 token
- **数据库**: SQLite(零部署)
- **前端**: Vue3 + Vite + ECharts

## 目录结构

```
dianfei/
├── backend/            # FastAPI 后端
│   ├── app.py          # 入口 + 调度器
│   ├── config.py       # 配置(读 .env)
│   ├── database.py     # SQLite 访问层
│   ├── token_manager.py# token 校验/刷新
│   ├── collector.py    # 采集任务
│   ├── routers/        # API 路由
│   ├── requirements.txt
│   └── .env            # 实际配置(含 token,勿提交)
├── frontend/           # Vue3 前端
├── data/               # SQLite 数据库落盘
└── scripts/            # 启动脚本
```

## 快速开始

### 1. 配置

```bash
cd backend
cp .env.example .env
# 编辑 .env,填入 BASE_URL、凭据与缴费项参数(见下表)
```

关键配置项(标 ✅ 的为必填,缺失会导致启动失败):

| 变量 | 说明 | 必填 | 默认 |
|---|---|---|---|
| `BASE_URL` | 一卡通站点地址 | ✅ | 无 |
| `OAUTH_BASIC` | oauth/token 的 Basic 凭据,base64(`client_id:client_secret`) | ✅ | 无 |
| `CHARGE_BASIC` | charge 接口的 Basic 凭据,格式同上 | ✅ | 无 |
| `FEEITEM_ID` / `XIAOQU_ID` / `LOUDONG_ID` / `LOUCENG_ID` / `ROOM_ID` | 电表缴费项定位参数,格式 `<id>&<名称>` | ✅ | 无 |
| `WATER_FEEITEM_ID` / `WATER_ROOM_ID` | 水表缴费项定位参数,留空则不采集水费 | ❌ | 空 |
| `ACCESS_TOKEN` | 登录后抓包得到的 bearer token | ❌ | 空 |
| `REFRESH_TOKEN` | 刷新 token | ❌ | 空 |
| `PRICE_PER_KWH` | 电价(元/度) | ❌ | 0.56 |
| `PRICE_PER_TON` | 水价(元/吨) | ❌ | 4.40 |
| `COLLECT_INTERVAL_MINUTES` | 电表采集间隔(分钟) | ❌ | 60 |
| `WATER_COLLECT_INTERVAL_MINUTES` | 水表采集间隔(分钟) | ❌ | 1440 |
| `PUSH_URL_ELEC` / `PUSH_URL_WATER` | 采集结果上报地址(Uptime Kuma push),留空则不上报 | ❌ | 空 |
| `LOW_SURPLUS_ELEC` / `LOW_SURPLUS_WATER` | 余量告警线,低于该值以 `status=down` 上报提示充值 | ❌ | 50 度 / 2 吨 |

### 2. 启动后端

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```

### 3. 启动前端

```bash
cd frontend
npm install
npm run dev   # http://localhost:5173
```

前端通过 Vite 代理把 `/api` 转发到后端 8000 端口。

## API 概览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/auth/status` | token 状态 |
| POST | `/api/auth/token` | 手动导入 token |
| GET | `/api/auth/logs` | 采集日志 |
| GET | `/api/meters` | 计量表列表(电/水,含单价与是否启用) |
| GET | `/api/electricity/current` | 电表当前读数 |
| GET | `/api/water/current` | 水表当前读数 |
| GET | `/api/usage/hourly?day=YYYY-MM-DD&kind=elec` | 每小时用量 |
| GET | `/api/usage/daily?month=YYYY-MM&kind=elec` | 每日用量 |
| GET | `/api/usage/monthly?kind=elec` | 每月用量 |
| GET | `/api/summary?kind=elec` | 汇总卡片数据 |
| POST | `/api/collect?kind=elec` | 手动触发采集(不传 kind 则采集所有表) |

`kind` 支持 `elec`(或 `electricity`)与 `water`,默认 `elec`。

## 说明

- 用量 = 相邻两次采集的 `usedAmp` 差值;费用 = 用量 × 单价(电:元/度,水:元/吨)
- 采集频率按表配置:电表每 60 分钟,水表每 1440 分钟(一天一次);水表读数只到 0.1 吨,
  因此前端在水费页不提供「每小时」粒度
- 采集间隔必须小于监控端的「心跳超时」,否则会被判为掉线(当前电费 3600s < 4000s,水费 86400s < 87400s)
- 采集前会校验读数合理性(总读数、已用量、剩余量三者自洽),上游返回矛盾读数时整次采集作废,不会污染基准值
- 每次采集后主动向 Uptime Kuma 上报:
  - 成功且余量充足 → `status=up&msg=剩余 X 度/吨&ping=<耗时ms>`
  - 成功但余量低于告警线 → `status=down&msg=余量过少,请充值(剩余 X 度/吨,告警线 Y)`
  - 采集失败 → `status=down&msg=采集失败: <错误> (最后剩余 X 度/吨)`

  上报失败只记日志,不影响采集
- token 到期前 3 天会自动用 refresh_token 续期;若 refresh_token 也失效,需在「设置」页手动粘贴新 token
