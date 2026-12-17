"""场景 slug → 中文名。

recognizer 依赖 analyze，analyze 的无框场景核对也要给现场看得懂的中文名，
放在这里避免循环 import，也避免两处标签漂移。
"""
from __future__ import annotations

SCENE_LABEL = {
    "arrival_plate": "车头及车牌号",
    "license_vin": "行驶证 VIN",
    "frame_vin": "车架贴牌 VIN",
    "vin": "行驶证/车架 VIN",
    "odometer": "里程表",
    "bridge_drain": "桥放油",
    "bridge_fill": "桥加油",
    "tire_drain": "轮胎放油",
    "tire_fill": "轮胎加油",
    "filter_none": "无滤芯",
    "filter_has": "有滤芯",
    "service_front": "服务单首页 VIN",
    "service_sign": "服务单末页（签字+盖章）",
}
