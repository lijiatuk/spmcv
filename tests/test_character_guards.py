"""单图文本场景护栏：无框场景核对、车牌紧框重读、need_review 口径。"""
from __future__ import annotations

from app.api import analyze as A

PNG = b"\x89PNG"


class FakeVision:
    """VISION 桩：detect 给框，scene 只在「无框」路径才会被调用。"""

    def __init__(self, boxes=None, scene=None):
        self.boxes = boxes or []
        self._scene = scene
        self.detect_calls = 0
        self.scene_calls = 0

    def detect(self, data, filename, text, conf=None):
        self.detect_calls += 1
        return {"boxes": self.boxes}

    def scene(self, data, filename):
        self.scene_calls += 1
        if self._scene is None:
            raise AssertionError("有目标框时不应再跑 12 类场景头")
        return self._scene


class FakeOCR:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def extract(self, data, filename, keep, box=None, require_vin_label=False):
        self.calls.append({"keep": keep, "box": box,
                           "require_vin_label": require_vin_label})
        assert self.results, "测试用例的 OCR 调用次数比预期多"
        return self.results.pop(0)


def _box(label, box):
    return {"label": label, "score": 0.9, "box": box}


def test_gate_returns_mismatch_when_box_missing_and_scene_disagrees(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "arrival_plate", "confidence": 1.0})
    ocr = FakeOCR([])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("odometer", PNG, "a.jpg")

    assert res["scene_mismatch"] == {"got": "arrival_plate", "confidence": 1.0}
    assert res["need_review"] is True
    assert "车头及车牌号" in res["review_reasons"][0]
    assert vis.scene_calls == 1
    assert ocr.calls == []  # 明显不是该场景，不再浪费 OCR 预算


def test_no_scene_head_when_target_box_found(monkeypatch):
    vis = FakeVision(boxes=[_box("odometer_display", [60, 80, 420, 240])])
    ocr = FakeOCR([{"fields": {"odometer": 12566}, "text": "12566 km"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("odometer", PNG, "a.jpg")

    assert vis.scene_calls == 0
    assert res["fields"]["odometer"] == 12566
    assert res["need_review"] is False


def test_gate_continues_when_scene_head_agrees(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "odometer", "confidence": 0.99})
    ocr = FakeOCR([{"fields": {"odometer": 12566}, "text": "12566 km"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("odometer", PNG, "a.jpg")

    assert "scene_mismatch" not in res
    assert ocr.calls[0]["box"] is None  # 无框走整图严格解析
    assert res["need_review"] is True
    assert res["review_reasons"] == ["里程为整图兜底读取，建议复核"]


def test_gate_continues_on_low_confidence_disagreement(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "license_vin", "confidence": 0.6})
    ocr = FakeOCR([{"fields": {"odometer": 12566}, "text": "12566 km"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("odometer", PNG, "a.jpg")

    assert "scene_mismatch" not in res


def test_gate_does_not_block_on_scene_head_failure(monkeypatch):
    class BoomVision(FakeVision):
        def scene(self, data, filename):
            raise RuntimeError("scene head down")

    vis = BoomVision(boxes=[])
    ocr = FakeOCR([{"fields": {"odometer": 12566}, "text": "12566 km"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("odometer", PNG, "a.jpg")

    assert "scene_mismatch" not in res
    assert res["fields"]["odometer"] == 12566


def test_plate_tight_reread_recovers_last_char(monkeypatch):
    det = [100.0, 100.0, 300.0, 150.0]
    vis = FakeVision(boxes=[_box("license_plate", det)])
    ocr = FakeOCR([
        {"fields": {"plate": "鲁Q150700"}, "text": "鲁Q150700"},
        {"fields": {"plate": "鲁Q15070D"}, "text": "鲁Q15070D"},
    ])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("arrival_plate", PNG, "a.jpg")

    assert res["fields"]["plate"] == "鲁Q15070D"
    assert res["need_review"] is False
    assert len(ocr.calls) == 2
    assert ocr.calls[0]["box"] == A._expand_box(det, 0.12)
    assert ocr.calls[1]["box"] == det  # 紧框 = 未外扩的检测框


def test_plate_valid_first_read_does_not_reread(monkeypatch):
    vis = FakeVision(boxes=[_box("license_plate", [10.0, 10.0, 200.0, 60.0])])
    ocr = FakeOCR([{"fields": {"plate": "鲁Q15070D"}, "text": "鲁Q15070D"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("arrival_plate", PNG, "a.jpg")

    assert res["fields"]["plate"] == "鲁Q15070D"
    assert len(ocr.calls) == 1


def test_vin_checksum_failure_is_need_review_not_failure(monkeypatch):
    vis = FakeVision(boxes=[_box("driving_license", [10, 10, 500, 300])])
    ocr = FakeOCR([{"fields": {"vin": "HLC312VE3SA603066",
                              "vin_checksum_ok": False},
                    "text": "车辆识别代号 HLC312VE3SA603066"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("license_vin", PNG, "a.jpg")

    assert res["fields"]["vin"] == "HLC312VE3SA603066"
    assert res["need_review"] is True
    assert "校验位不通过" in res["review_reasons"][0]


def test_vin_aggregated_license_box_sets_doc_type(monkeypatch):
    det = [10.0, 10.0, 500.0, 300.0]
    vis = FakeVision(boxes=[_box("driving_license", det)])
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "车辆识别代号 HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["scene"] == "vin"
    assert res["fields"]["doc_type"] == "license"
    assert res["fields"]["vin"] == "HLC3J2VF9TA606099"
    assert vis.scene_calls == 0
    assert ocr.calls[0]["box"] == A._expand_box(det, 0.06)


def test_vin_aggregated_frame_box_sets_doc_type(monkeypatch):
    det = [10.0, 10.0, 500.0, 300.0]
    vis = FakeVision(boxes=[_box("vin_plate", det)])
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "VIN HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["fields"]["doc_type"] == "frame"
    assert vis.scene_calls == 0


def test_vin_aggregated_no_box_uses_classifier_doc_type(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "license_vin",
                                      "confidence": 0.99})
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "车辆识别代号 HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["fields"]["doc_type"] == "license"
    assert ocr.calls[0]["box"] is None
    assert vis.scene_calls == 1


def test_vin_aggregated_no_box_rejects_other_scene(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "arrival_plate",
                                      "confidence": 1.0})
    ocr = FakeOCR([])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["scene_mismatch"] == {"got": "arrival_plate",
                                     "confidence": 1.0}
    assert res["fields"]["doc_type"] is None
    assert ocr.calls == []


def test_vin_aggregated_low_confidence_keeps_doc_type_unknown(monkeypatch):
    vis = FakeVision(boxes=[], scene={"class": "license_vin",
                                      "confidence": 0.60})
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "车辆识别代号 HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert "scene_mismatch" not in res
    assert res["fields"]["doc_type"] is None
    assert ocr.calls[0]["box"] is None


def test_vin_aggregated_same_class_duplicate_uses_largest_box(monkeypatch):
    small = [10.0, 10.0, 100.0, 100.0]
    large = [0.0, 0.0, 300.0, 300.0]
    vis = FakeVision(boxes=[
        _box("driving_license", small),
        _box("driving_license", large),
    ])
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "车辆识别代号 HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["fields"]["doc_type"] == "license"
    assert ocr.calls[0]["box"] == A._expand_box(large, 0.06)


def test_vin_aggregated_two_classes_picks_higher_score(monkeypatch):
    license_box = [10.0, 10.0, 300.0, 300.0]
    frame_box = [0.0, 0.0, 500.0, 500.0]
    vis = FakeVision(boxes=[
        {"label": "driving_license", "score": 0.95, "box": license_box},
        {"label": "vin_plate", "score": 0.80, "box": frame_box},
    ])
    ocr = FakeOCR([{"fields": {"vin": "HLC3J2VF9TA606099",
                              "vin_checksum_ok": True},
                    "text": "车辆识别代号 HLC3J2VF9TA606099"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("vin", PNG, "a.jpg")

    assert res["fields"]["doc_type"] == "license"
    assert ocr.calls[0]["box"] == A._expand_box(license_box, 0.06)


def test_service_front_partial_marks_review(monkeypatch):
    vis = FakeVision(boxes=[_box("service_sheet", [10, 10, 700, 900])])
    ocr = FakeOCR([{"fields": {"vin": None, "vin_partial": "SA60306"},
                    "text": "车辆VIN:SA60306"}])
    monkeypatch.setattr(A, "VISION", vis)
    monkeypatch.setattr(A, "OCR", ocr)

    res = A._character("service_front", PNG, "a.jpg")

    assert res["need_review"] is True
    assert res["review_reasons"] == ["VIN 仅识别到尾段 SA60306，需人工补全"]


def test_scene_gate_confidence_threshold(monkeypatch):
    monkeypatch.setattr(A, "VISION", FakeVision(
        scene={"class": "license_vin", "confidence": 0.84}))
    assert A._scene_gate("odometer", PNG, "a.jpg") is None
    monkeypatch.setattr(A, "VISION", FakeVision(
        scene={"class": "license_vin", "confidence": 0.86}))
    got = A._scene_gate("odometer", PNG, "a.jpg")
    assert got == {"got": "license_vin", "confidence": 0.86}
