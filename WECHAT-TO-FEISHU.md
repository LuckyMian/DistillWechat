# 微信聊天记录推送至章北海机器人（WeiXin-bot 侧设计文档）

本文档说明如何从 `WeiXin-bot`（Windows 本机）将已采集并去重的微信聊天记录，通过局域网 HTTP 接口增量推送到 N1 上的「章北海 · MianStudio」飞书机器人。

对应接收端文档：`D:\Src\MianResourcePlanning\feishu-bot\WECHAT-INGEST.md`。

---

## 1. 总体架构

```text
微信主窗口
  ↓ (OCR / 列表摘要)
ledger.py (Store.ingest → local.db: entries + visible_entries)
  ↓ (后台增量轮询 / 入库事件触发)
feishu_push.py (筛选、批量打包、Bearer Token 鉴权、失败重试)
  ↓ (局域网 HTTP POST)
http://192.168.1.168:3080/api/wechat/ingest  (N1 · mianstudio-bot)
```

设计原则：
- **绝不阻塞采集主循环**：推送在独立后台线程（或异步队列）中执行，网络超时、N1 重启均不影响微信监控和本地 `local.db` 写入。
- **只推去重后的有效记录**：从 `visible_entries` 视图读取，跳过 `duplicate_images`、`duplicate_text`、`scan_duplicates` 及 `不监控` 会话。
- **幂等与断点续传**：按 `entries.id` 递增游标推进；接收端同时按 `account + ":" + entry_id` 去重，重发安全。
- **密钥不落库**：推送 Token 不写入 `local.db`（避免被明文备份导出），复用 `%LOCALAPPDATA%\DistillWechatCredentials` 加密保存或通过环境变量 `ZHANG_BEIHAI_TOKEN` 读取。

---

## 2. 约定接口协议（与章北海侧对齐）

### 2.1 健康检查
- **URL**：`GET http://192.168.1.168:3080/api/wechat/health`
- **Header**：`Authorization: Bearer <token>`
- **返回**：`200 OK`
  ```json
  { "ok": true, "service": "mianstudio-bot", "wechat_ingest": true }
  ```

### 2.2 批量推送聊天记录
- **URL**：`POST http://192.168.1.168:3080/api/wechat/ingest`
- **Header**：
  - `Content-Type: application/json; charset=utf-8`
  - `Authorization: Bearer <token>`
- **Request Body**：
  ```json
  {
    "account": "default",
    "sent_at": "2026-12-24T23:20:00+08:00",
    "items": [
      {
        "entry_id": 1024,
        "chat_id": 12,
        "chat_name": "某某项目内部群",
        "cat": "内部项目群",
        "domain": "公司",
        "stamp": "2026-12-24 23:18:05",
        "author": "小陈",
        "body": "施工图已更新到 v3，明天上午 10 点前确认",
        "tags": "进度、待办",
        "due": "明天上午 10 点",
        "source": "窗口 OCR · 微信分组时间"
      }
    ]
  }
  ```
- **Response Body**（`200 OK`）：
  ```json
  {
    "ok": true,
    "accepted": 1,
    "duplicated": 0,
    "forwarded": 1
  }
  ```
- **错误码约定**：
  - `401 Unauthorized`：Token 缺失或错误（停止自动重试并提示用户检查密钥）。
  - `400 Bad Request`：Payload 格式非法（记录错误日志，不无限重试）。
  - `5xx` / 网络超时：按指数退避重试（如 5s → 15s → 60s），游标不推进。

---

## 3. WeiXin-bot 侧模块规划

### 3.1 新增模块：`feishu_push.py`
职责：
1. **增量查询**：
   - 使用独立只读连接（或通过 `Store`）查询：
     ```sql
     SELECT e.id AS entry_id, e.chat AS chat_id, c.name AS chat_name,
            c.cat, c.domain, e.stamp, e.author, e.body, e.tags, e.due, e.source
     FROM visible_entries e
     JOIN chats c ON c.id = e.chat
     WHERE e.id > ?
       AND c.cat != '不监控'
     ORDER BY e.id ASC
     LIMIT 50
     ```
   - 首次开启推送时，默认将游标初始化为当前 `MAX(id)`，**不回推历史旧消息**（避免一次性刷爆飞书）；如需补推历史，由用户手动触发。
2. **本地过滤规则**（存储在 `prefs` 表，按账号隔离）：
   - `feishu_push:enabled`：`'0'` / `'1'`（默认关闭）
   - `feishu_push:url`：例如 `http://192.168.1.168:3080/api/wechat/ingest`
   - `feishu_push:cats`：JSON 数组，允许推送的分类（如 `["重要私聊", "内部项目群"]`，为空表示全部已监控分类）
   - `feishu_push:domains`：JSON 数组，允许推送的归属（如 `["公司", "个人"]`，为空表示全部）
   - `feishu_push:skip_self`：`'1'` 时跳过 `author == '我'` 的消息（可选）
   - `feishu_push:last_id`：已确认推送成功的最大 `entries.id`
3. **发送与退避**：
   - 使用 Python 标准库 `urllib.request`（无需新增第三方依赖），单次请求超时设为 `5s`。
   - 仅当 HTTP 200 且响应 `ok == true` 时，更新 `feishu_push:last_id`。
   - 支持单批最多 50 条，减少 HTTP 往返。

### 3.2 密钥管理（复用 `cloud_key.py` 思路）
- 环境变量优先：`ZHANG_BEIHAI_TOKEN`。
- 本机加密存储：复用 Windows DPAPI（与 DeepSeek 密钥同样存放在 `%LOCALAPPDATA%\DistillWechatCredentials`，不进入 `local.db` 和备份 ZIP）。

### 3.3 触发时机与 UI 入口
- **触发时机**：
  - 在 `app.py` 监控循环中，每轮 `Store.ingest()` 返回 `n > 0` 时唤醒后台推送线程；
  - 同时保留低频兜底轮询（如每 15 秒检查一次 `last_id`），处理上一轮网络失败的积压。
- **UI 设置（可选，放在设置/诊断菜单）**：
  - 填写目标 URL 与 Token；
  - 点击「测试连接」调用 `/api/wechat/health`；
  - 勾选启用推送、选择分类/归属范围；
  - 状态栏或设置页显示最近推送时间、已推条数与最近一次错误。

---

## 4. 数据安全与边界

- 仅限局域网（`192.168.x.x`）通信，不暴露到公网。
- 跳过明显敏感文本（如验证码、银行卡/密码类，可复用 `wx_memory.py` 已有敏感词过滤逻辑）。
- 列表摘要（`source LIKE '列表摘要%'`）可能被截断；若后续几秒内 OCR 补全了正文，`visible_entries` 会自动隐藏摘要，因此推送端可对「列表摘要」延迟 5 秒再发送，减少重复感。

---

## 5. 测试清单（实现后验证）

在 `WeiXin-bot` 中新增 `test_feishu_push.py`，并纳入 `pwsh -NoProfile -File .\tests.ps1`：
1. 首次启用时游标对齐到当前 `MAX(id)`，不误推旧历史。
2. `不监控` 会话和 `scan_duplicates` 重复记录不会被推送。
3. 分类/归属过滤生效，`skip_self` 过滤生效。
4. 模拟 `200 OK` 时推进 `last_id`；模拟 `500` 或超时时 `last_id` 不推进且下次可续传。
5. 模拟 `401` 时停止重试并记录鉴权错误。
