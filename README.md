# Codex 重置监控

AstrBot 插件 `astrbot_plugin_codex_reset` `0.1.0`。只读请求 [codex-reset.com](https://codex-reset.com) 的时间线和预测，把已宣布的额度重置推到 WebUI 里开启的会话。

使用 AstrBot 4.30.3 或更新版本。订阅只在插件页面管理，不提供聊天口令。

## 现在会做什么

- 按配置间隔轮询 `/api/timeline` 和 `/api/forecast`。两个接口都成功才判定。
- 已宣布的新重置，或 `last_reset_at` 向前移动，推送到已开启的会话。
- 第一次成功拉取只记下当前最新位置，不推历史。
- 插件页面 `pages/monitor/` 有两个 Tab：订阅管理、轮询状态。可以新增、修改、删除订阅，并查看最近一轮轮询。
- 开启或关闭时会在对应会话发一条确认通知。只改备注不发。

## 用到的字段

请求都是 GET，不需要 API Key。

| 路径 | 用到的字段 |
|---|---|
| `/api/timeline` | `events[].id`、`group`、`announcement_state`、`summary`、`url`、`announced_at` |
| `/api/forecast` | `last_reset_at`。`probabilities.rounded_24h`、`rounded_48h` 只在页面展示 |

推送条件：

- `group == "reset"` 且 `announcement_state == "announced"` 的新事件
- `last_reset_at` 比已记下的时间更晚，且没有对应的新宣布事件

概率升高不算重置。缺 `announcement_state` 也不算。已见位置用 `last_seen_id`、宣布时间和 `last_reset_at` 去重，先落库再推送。推送失败不回滚，避免下一轮重复推。

## 轮询和署名

最快每分钟 1 次。配置小于 60 秒也按 60 秒执行，并遵守响应头 `Cache-Control: max-age` 和 429 的 `Retry-After`。

请求带可识别的 User-Agent。默认是 `astrbot_plugin_codex_reset/0.1 (github.com/w1ndys)`，可在插件配置里改。

重置推送、开关通知和页面状态都署名 `Data: codex-reset.com`，并带上 `https://codex-reset.com`。

## 会话与升级

在「订阅管理」粘贴完整 AstrBot 会话 ID，例如 `snowluma:GroupMessage:123456` 或 `work:FriendMessage:ou_123`。支持 GroupMessage、FriendMessage、OtherMessage。相同群号在不同平台实例下分别配置。平台实例名和会话标识都可以含冒号。主动推送能力取决于对应适配器。

升级前停用插件并备份 `data/plugin_data/astrbot_plugin_codex_reset/codex_reset.db`（含 SQLite WAL）。首次启动把 `monitor_group.group_id` 转成 `snowluma:GroupMessage:群号`，忽略旧缓存的 umo 和全局 platform_id，保留备注、开关和 seen_state。已有同名目标时保留其配置，旧表归档为 `monitor_group_legacy`。迁移不发消息，重启不会重新导入。遇到无效旧群号会回滚，请核对原表后重试。

升级后检查会话地址和开关。若实际实例名不同，在页面编辑目标。回退时停用插件，同时恢复旧版插件和升级前数据库。

## 插件页面

源码在 `dashboard/`，React 19 + antd 6 + Vite 8 + TypeScript 6（不引 Tailwind）。打包成一份 IIFE 输出到 `pages/monitor/`，宿主只加载产物，运行时不需要 Node。构建用 Node 24 LTS。

- 订阅管理在同一列显示宿主别名和可复制的完整会话 ID。备注仅在新增和编辑时显示。开关立即保存，通知失败会在页面提示。
- 轮询状态：只读最近一轮的结果，不额外请求来源。

主题跟随宿主注入的 `<html data-theme>`，用 antd 的明暗算法；时间按访问者本地时区显示并标出偏移，悬停可以看到后端 UTC 原值。

改前端后执行 `cd dashboard && npm install && npm run build`，把 `pages/monitor/` 一并提交。`build` 先跑 `tsc --noEmit`；打包插件会把 `type="module"` 改写成 `defer` 并去掉 `crossorigin`。

## 安装

放到 `AstrBot/data/plugins/astrbot_plugin_codex_reset`，在 WebUI 重载。依赖见 `requirements.txt`。

```bash
python3 -m unittest discover -s tests -t .
```
