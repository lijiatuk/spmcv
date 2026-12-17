"""场景识别判定（纯逻辑，模型全部 mock）。"""
from __future__ import annotations

import asyncio

import pytest

from app.services import recognizer as R


def run(coro):
    return asyncio.run(coro)


class FakeVision:
    def __init__(self, klass):
        self.klass = klass

    def scene(self, data, filename):
        return {"class": self.klass, "confidence": 0.9}


def test_oil_scene_matching(monkeypatch):
    monkeypatch.setattr(R, "VISION", FakeVision("bridge_fill"))
    out = run(R.recognize(b"x", "a.png", "bridge_fill"))
    assert out["ok"] is True
    assert out["data"] == {"action": "fill"}


def test_oil_scene_opposite_direction_is_422(monkeypatch):
    monkeypatch.setattr(R, "VISION", FakeVision("bridge_drain"))
    out = run(R.recognize(b"x", "a.png", "bridge_fill"))
    assert out["ok"] is False
    assert out["data"] == {"action": "drain"}
    assert "桥放油" in out["message"]


def test_oil_scene_unrelated_class(monkeypatch):
    monkeypatch.setattr(R, "VISION", FakeVision("filter_none"))
    out = run(R.recognize(b"x", "a.png", "bridge_drain"))
    assert out["ok"] is False
    assert out["data"] == {"action": None}
    assert "未识别到" in out["message"]


def test_filter_scene(monkeypatch):
    monkeypatch.setattr(R, "VISION", FakeVision("filter_has"))
    out = run(R.recognize(b"x", "a.png", "filter_has"))
    assert out["ok"] is True
    assert out["data"] == {"filter_state": "has"}

    out = run(R.recognize(b"x", "a.png", "filter_none"))
    assert out["ok"] is False
    assert out["data"] == {"filter_state": "has"}


def _patch_character(monkeypatch, fields):
    def fake_character(scene, data, filename, alt_data=None, deadline=None):
        return {"scene": scene, "fields": fields}
    monkeypatch.setattr(R, "_character", fake_character)


def test_plate_success_and_failure(monkeypatch):
    _patch_character(monkeypatch, {"plate": "晋D08906D"})
    out = run(R.recognize(b"x", "a.png", "arrival_plate"))
    assert out["ok"] is True
    assert out["data"] == {"plate": "晋D08906D"}

    # 末位 D 被读成 0（O02 案例）：格式不合法 → 422，不再静默返回 200
    _patch_character(monkeypatch, {"plate": "晋D089060"})
    out = run(R.recognize(b"x", "a.png", "arrival_plate"))
    assert out["ok"] is False
    assert out["data"] == {"plate": "晋D089060"}
    assert "未识别到合法车牌" in out["message"]


def test_vin_success_checksum_failure_is_still_200(monkeypatch):
    # 识别成功只看是否读到完整 VIN；校验位不通过不改变 200（本车队 VIN 本身可能不合校验）
    _patch_character(monkeypatch, {"vin": "HLC312VE3SA603066",
                                   "vin_checksum_ok": False})
    out = run(R.recognize(b"x", "a.png", "license_vin"))
    assert out["ok"] is True
    assert out["data"] == {"vin": "HLC312VE3SA603066"}


def test_vin_partial_only_is_failure(monkeypatch):
    _patch_character(monkeypatch, {"vin": None, "vin_partial": "603182"})
    out = run(R.recognize(b"x", "a.png", "frame_vin"))
    assert out["ok"] is False
    assert "尾段" in out["message"]
    assert out["data"] == {"vin": None}


def test_vin_aggregated_license_success(monkeypatch):
    _patch_character(monkeypatch, {"vin": "HLC3J2VF9TA606099",
                                   "doc_type": "license",
                                   "vin_checksum_ok": True})
    out = run(R.recognize(b"x", "a.png", "vin"))
    assert out["ok"] is True
    assert out["data"] == {"vin": "HLC3J2VF9TA606099",
                           "doc_type": "license",
                           "vin_checksum_ok": True}


def test_vin_aggregated_expected_type_mismatch(monkeypatch):
    _patch_character(monkeypatch, {"vin": "HLC3J2VF9TA606099",
                                   "doc_type": "license",
                                   "vin_checksum_ok": True})
    out = run(R.recognize(b"x", "a.png", "vin", expected_doc_type="frame"))
    assert out["ok"] is False
    assert "证件类型" in out["message"]
    assert out["data"] == {"vin": None, "doc_type": None,
                           "vin_checksum_ok": False}


def test_vin_aggregated_missing_and_partial(monkeypatch):
    _patch_character(monkeypatch, {"vin": None, "doc_type": None,
                                   "vin_checksum_ok": False})
    out = run(R.recognize(b"x", "a.png", "vin"))
    assert out["ok"] is False
    assert "行驶证或车架铭牌" in out["message"]

    _patch_character(monkeypatch, {"vin": None, "vin_partial": "603182",
                                   "doc_type": None,
                                   "vin_checksum_ok": False})
    out = run(R.recognize(b"x", "a.png", "vin"))
    assert out["ok"] is False
    assert "尾段" in out["message"]


def test_odometer(monkeypatch):
    _patch_character(monkeypatch, {"odometer": 182})
    out = run(R.recognize(b"x", "a.png", "odometer"))
    assert out["ok"] is True
    assert out["data"] == {"odometer": 182}

    _patch_character(monkeypatch, {"odometer": None})
    out = run(R.recognize(b"x", "a.png", "odometer"))
    assert out["ok"] is False
    assert out["data"] == {"odometer": None}


def test_service_front_only_checks_page(monkeypatch):
    # 首页：只看页面判定，不读 VIN
    monkeypatch.setattr(R, "VISION", FakeVision("service_front"))
    out = run(R.recognize(b"x", "a.png", "service_front"))
    assert out["ok"] is True
    assert out["data"] == {"is_front": True}

    # 末页：不是首页 → 422
    monkeypatch.setattr(R, "VISION", FakeVision("service_sign"))
    out = run(R.recognize(b"x", "a.png", "service_front"))
    assert out["ok"] is False
    assert out["data"] == {"is_front": False}
    assert "末页" in out["message"]

    # 其它场景：422
    monkeypatch.setattr(R, "VISION", FakeVision("license_vin"))
    out = run(R.recognize(b"x", "a.png", "service_front"))
    assert out["ok"] is False
    assert "不是「服务单首页」" in out["message"]


def test_scene_mismatch_is_422(monkeypatch):
    def fake_character(scene, data, filename, alt_data=None, deadline=None):
        return {"scene": scene, "fields": {}, "need_review": True,
                "review_reasons": [("图片内容识别为「车头及车牌号」，"
                                    "与所选场景「里程表」不一致")],
                "scene_mismatch": {"got": "arrival_plate", "confidence": 1.0}}
    monkeypatch.setattr(R, "_character", fake_character)
    out = run(R.recognize(b"x", "a.png", "odometer"))
    assert out["ok"] is False
    assert out["message"].startswith("图片内容不是「里程表」")
    assert out["data"] == {"odometer": None}


def _patch_sign(monkeypatch, labels):
    boxes = [{"label": label, "score": 0.9, "box": [0, 0, 10, 10]} for label in labels]
    monkeypatch.setattr(R, "_service_sign_boxes", lambda *a, **k: (boxes, None))


def test_sign_requires_both(monkeypatch):
    _patch_sign(monkeypatch, ["signature", "stamp"])
    out = run(R.recognize(b"x", "a.png", "service_sign"))
    assert out["ok"] is True
    assert out["data"] == {"signature": True, "stamp": True}

    _patch_sign(monkeypatch, ["signature"])
    out = run(R.recognize(b"x", "a.png", "service_sign"))
    assert out["ok"] is False
    assert out["data"] == {"signature": True, "stamp": False}
    assert "服务站盖章" in out["message"]


def test_unknown_scene_is_not_in_enum():
    assert "unknown" not in R.SCENES
    assert len(R.SCENES) == 13
    assert "vin" in R.SCENES


@pytest.mark.parametrize("scene", list(R.SCENES))
def test_every_scene_returns_four_keys(scene, monkeypatch):
    monkeypatch.setattr(R, "VISION", FakeVision(scene if scene in R.OIL_FILTER else "arrival_plate"))
    _patch_character(monkeypatch, {"plate": "x", "vin": "V", "odometer": 1,
                                   "vin_partial": None})
    _patch_sign(monkeypatch, ["signature", "stamp"])
    out = run(R.recognize(b"x", "a.png", scene))
    assert set(out) == {"ok", "scene", "message", "data"}
    assert out["scene"] == scene
