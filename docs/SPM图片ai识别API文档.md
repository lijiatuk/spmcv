# SPM 图片 AI 识别 API 文档

## 1. 接口概述

- 一个接口、一张图、一个场景：`POST /v1/recognize`。
- 只做单张识别；工单比对、四件套完整性由业务系统组合。
- 判定只看 HTTP 状态码：`200 = 可用结果`，`422 = 不可用`。
- 响应只有 `scene` / `message` / `data`；**不再返回内部复核字段**（`need_review`、`review_reasons`、`vin_checksum_ok`）。

## 2. 请求

```http
POST http://10.51.13.7:8020/v1/recognize
Content-Type: multipart/form-data
```

| 参数          | 类型   | 必填   | 说明                                       |
| ------------- | ------ | ------ | ------------------------------------------ |
| `scene`     | string | 是     | 12 个场景之一，见第 3 节                   |
| `image`     | file   | 二选一 | 图片文件：jpeg / png / webp / tiff，≤15MB |
| `image_url` | string | 二选一 | 图片 URL；服务端拉取，≤15MB，下载超时 3s  |

`image` 与 `image_url` 必须且只能传一个。

## 3. 12 个场景与返回字段

| `scene`         | 含义                         | 200（可用）条件                   | `data` 字段                       |
| ----------------- | ---------------------------- | --------------------------------- | ----------------------------------- |
| `arrival_plate` | 车头及车牌号                 | 检测到车头且车牌格式合法          | `plate`（string）                 |
| `license_vin`   | 行驶证 VIN                   | 读到完整 17 位 VIN（双读一致）    | `vin`（string）                   |
| `frame_vin`     | 车架贴牌 VIN                 | 读到完整 17 位 VIN（双读一致）    | `vin`（string）                   |
| `odometer`      | 里程表                       | 读到总里程数字                    | `odometer`（number）              |
| `bridge_drain`  | 桥放油                       | 判定为放油                        | `action` = `"drain"`            |
| `bridge_fill`   | 桥加油                       | 判定为加油                        | `action` = `"fill"`             |
| `tire_drain`    | 轮胎放油                     | 判定为放油                        | `action` = `"drain"`            |
| `tire_fill`     | 轮胎加油                     | 判定为加油                        | `action` = `"fill"`             |
| `filter_none`   | 无滤芯                       | 判定为无滤芯                      | `filter_state` = `"none"`       |
| `filter_has`    | 有滤芯                       | 判定为有滤芯                      | `filter_state` = `"has"`        |
| `service_front` | 服务单首页（只判定是否首页） | 判定为服务单首页，不是末页/其它页 | `is_front`（boolean）             |
| `service_sign`  | 服务单末页（签字+盖章）      | 客户签字与服务站盖章都检测到      | `signature`、`stamp`（boolean） |

### 3.1 规则说明

- **service_front 不返回 VIN**：现场服务单首页 VIN 是手写尾段，业务只需要判断“是不是首页”；传末页/其它页返回 422。
- **license_vin / frame_vin 双读**：卡片框 OCR + 整图 OCR；两次不一致 → 422（“识别不出来”），不返回错值。
- **车牌格式**：7 位普通车牌，或末位为 D/F 的 8 位新能源车牌；车牌非法时用紧框复读一次，仍非法 → 422。
- **场景门禁**：图片内容与请求 `scene` 明显不符（目标检测不到且场景头置信度 ≥0.85 指向其它场景）→ 422。
- 本车队 VIN 校验位可能不合规，ISO 3779 校验位**不作为**上下线判定依据。

## 3.2 响应示例

识别成功（HTTP 200）：

```json
{"scene": "arrival_plate", "message": "识别成功", "data": {"plate": "晋D08906D"}}
```

```json
{"scene": "service_front", "message": "识别成功", "data": {"is_front": true}}
```

识别不成功（HTTP 422）：

```json
{"scene": "license_vin", "message": "未识别到 VIN，请对准证件/铭牌重拍", "data": {"vin": null}}
```

```json
{"scene": "service_front", "message": "图片是服务单末页，不是首页", "data": {"is_front": false}}
```

```json
{"scene": "odometer", "message": "图片内容不是「里程表」，请核对 scene 或重拍", "data": {"odometer": null}}
```

## 4. 调用示例

### 4.1 文件上传

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=arrival_plate" \
  -F "image=@plate.jpg"
```

### 4.2 图片 URL

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=license_vin" \
  -F "image_url=https://your-oss.example.com/2026/11/20/xxx.jpg"
```

### 4.3 服务单首页（只判页）

```bash
curl -X POST http://10.51.13.7:8020/v1/recognize \
  -F "scene=service_front" \
  -F "image=@service_front.jpg"
# 200: {"scene":"service_front","message":"识别成功","data":{"is_front":true}}
# 422: {"scene":"service_front","message":"图片是服务单末页，不是首页","data":{"is_front":false}}
```

## 5. 错误响应

所有错误同一结构：

```json
{"scene": "odometer", "message": "识别超时（>5s），请重拍或重试", "data": {"odometer": null}}
```

| HTTP | 含义                                                                               | 上层动作                               |
| ---- | ---------------------------------------------------------------------------------- | -------------------------------------- |
| 200  | 本场景识别成功，`data` 可用                                                      | 使用 `data`                          |
| 422  | 识别不成功（未识别到目标字段 / 超时 / 场景不符 / 车牌格式不合法 / VIN 双读不一致） | 提示重拍或核对 scene，展示 `message` |
| 400  | 请求错误（缺 `scene`、缺图、格式不支持、URL 无法下载）                           | 修请求                                 |
| 413  | 图片超过 15MB                                                                      | 压缩后重传                             |
| 429  | 并发/限流拒绝                                                                      | 稍后重试                               |
| 500  | 服务异常                                                                           | 重试                                   |

## 6. 服务端日志（v3.2.2 起）

每次 `/v1/recognize` 会输出一条 `spm.recognize` INFO 日志，默认写入容器 stdout：

```text
2026-12-16 ... INFO spm.recognize recognize scene=frame_vin status=200 elapsed_ms=1439.2 rid=... source=file image_url=https://oss/.../afterSale/161628512418000.png filename=... bytes=150204 sha256=... result={"vin":"LJ1ER4CU4T3307557"} message=识别成功
```

- `rid` 来自请求头 `X-Request-Id`，未传则服务端生成；
- `source=file` 时记录 `filename` / `bytes` / `sha256`；`source=url` 时记录去掉签名 query 的 `image_url`；
- 文件上传如果通过 `X-Image-Url` 带了来源 URL，会一起记录；
- `result` 是接口返回的 `data`（可能包含 VIN/车牌，日志按内部敏感数据管理）；
- 日志级别由 `SPM_LOG_LEVEL` 控制，默认 `INFO`。

可选请求头（仅用于日志关联，不参与识别）：

| Header | 说明 |
|---|---|
| `X-Request-Id` | 调用方 traceId；服务端会沿用到响应和日志里的 `rid` |
| `X-Image-Url` | 上传 `image` 文件时附带的来源 URL；只记录、不下载、不校验 |

> 只上传文件、又不传 `X-Image-Url` 时，服务端客观上拿不到来源 URL，只能记录文件名和内容 SHA256；
> 需要按图片 URL 定位时，请在请求里传 `image_url` 或 `X-Image-Url`。
