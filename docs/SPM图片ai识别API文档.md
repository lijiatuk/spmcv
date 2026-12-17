# SPM图片ai识别API文档

## 1. 接口概述

```text
POST /v1/recognize

```

## 2. 请求

```http
POST http://10.51.13.7:8020/v1/recognize
Content-Type: multipart/form-data

```

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `scene` | string | 是 | 13 个场景之一（12 个基础场景 + `vin` 聚合），见第 3 节 |
| `expected_doc_type` | string | 否 | 仅 `scene=vin` 使用；`license` 或 `frame`，用于限定证件类型 |
| `image` | file | 二选一 | 图片文件，jpeg / png / webp / tiff，≤15MB |
| `image_url` | string | 二选一 | 图片 URL，服务端拉取；≤15MB，下载超时 3s |

## 3. 13 个场景与返回字段

| `scene` | 含义 | 200（识别成功）条件 | `data` 字段 |
| --- | --- | --- | --- |
| `arrival_plate` | 车头及车牌号 | 检测到车头且读到车牌 | `plate` |
| `license_vin` | 行驶证 VIN | 读到 17 位 VIN | `vin` |
| `frame_vin` | 车架贴牌 VIN | 读到 17 位 VIN | `vin` |
| `vin` | 行驶证/车架 VIN（聚合） | 读到 17 位 VIN | `vin`, `doc_type`, `vin_checksum_ok` |
| `odometer` | 里程表 | 读到总里程数字 | `odometer`（number） |
| `bridge_drain` | 桥放油 | 判定为放油 | `action` = `"drain"` |
| `bridge_fill` | 桥加油 | 判定为加油 | `action` = `"fill"` |
| `tire_drain` | 轮胎放油 | 判定为放油 | `action` = `"drain"` |
| `tire_fill` | 轮胎加油 | 判定为加油 | `action` = `"fill"` |
| `filter_none` | 无滤芯 | 判定为无滤芯 | `filter_state` = `"none"` |
| `filter_has` | 有滤芯 | 判定为有滤芯 | `filter_state` = `"has"` |
| `service_front` | 服务单首页 | 判定为服务单首页（不是末页/其它页） | `is_front` |
| `service_sign` | 服务单末页（签字+盖章） | 客户签字与服务站盖章**都**检测到 | `signature`, `stamp` |

### 3.1 `vin` 聚合场景

- 一张图可以是行驶证，也可以是车架贴牌；读到完整 17 位 VIN 即成功。
- `doc_type` 返回 `license`（行驶证）、`frame`（车架贴牌）或 `null`（无法确认）。
- `expected_doc_type=license|frame` 可选；类型不符或无法确认时返回 422。
- 旧的 `license_vin` / `frame_vin` 保持原行为，老调用方不受影响。

| 调用方式 | 适用场景 | 说明 |
| --- | --- | --- |
| `scene=vin` | 混合上传口、无法预知证件类型 | 推荐；返回 `doc_type` 便于追溯 |
| `scene=license_vin` | 明确只传行驶证 | 保持旧行为 |
| `scene=frame_vin` | 明确只传车架贴牌 | 保持旧行为 |

### 3.2 响应示例

识别成功（HTTP 200）：

```json
{
  "scene": "arrival_plate",
  "message": "识别成功",
  "data": {"plate": "晋D08906D"}
}

```
```json
{
  "scene": "bridge_fill",
  "message": "识别成功",
  "data": {"action": "fill"}
}

```
```json
{
  "scene": "service_sign",
  "message": "识别成功",
  "data": {"signature": true, "stamp": true}
}

```
```json
{
  "scene": "vin",
  "message": "识别成功",
  "data": {
    "vin": "HLC3J2VF9TA606099",
    "doc_type": "license",
    "vin_checksum_ok": true
  }
}

```

识别不成功（HTTP 422）：

```json
{
  "scene": "arrival_plate",
  "message": "未识别到车牌，请重拍",
  "data": {"plate": null}
}

```
```json
{
  "scene": "service_sign",
  "message": "未检测到服务站盖章",
  "data": {"signature": true, "stamp": false}
}

```
```json
{
  "scene": "odometer",
  "message": "识别超时（>5s），请重拍或重试",
  "data": {"odometer": null}
}

```
```json
{
  "scene": "vin",
  "message": "未识别到 VIN，请对准行驶证或车架铭牌重拍",
  "data": {"vin": null, "doc_type": null, "vin_checksum_ok": false}
}

```

### 3.3 字段说明

| 字段 | 说明 |
| --- | --- |
| `scene` | 回显请求的场景 |
| `message` | 一句话结论，可直接展示给现场/业务 |
| `data` | 按场景返回；识别不到的值为 `null` / `false` |

## 4. 调用示例

### 4.1 文件上传

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=arrival_plate" \
  -F "image=@plate.jpg"

```

聚合 VIN（可选限定证件类型）：

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=vin" \
  -F "expected_doc_type=license" \
  -F "image=@license_or_frame.jpg"

```

### 4.2 图片 URL

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=license_vin" \
  -F "image_url=https://your-oss.example.com/2026/11/20/xxx.jpg"

```

## 5. 错误响应

所有错误同一结构：

```json
{"scene": "odometer", "message": "识别超时（>5s），请重拍或重试", "data": {"odometer": null}}

```

| HTTP | 含义 | 上层动作 |
| --- | --- | --- |
| 200 | 本场景识别成功 | 使用 `data` |
| 422 | 识别不成功（未识别到目标字段 / 超时） | 提示重拍，展示 `message` |
| 400 | 请求错误（缺 `scene`、缺图、格式不支持、URL 无法下载） | 修请求 |
| 413 | 图片超过 15MB | 压缩后重传 |
| 500 | 服务异常 | 重试 |
