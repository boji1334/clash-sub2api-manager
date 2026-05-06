# Clash Sub2API Manager

English | [中文](#中文)

Clash Sub2API Manager is a production-oriented web console for managing the Clash/Mihomo outbound node used by a Sub2API deployment.

It lets you upload a candidate Clash YAML, inspect and benchmark real proxy nodes, choose a primary and fallback node, and activate the new scheme only after validation succeeds.

## Features

- Upload candidate Clash/Mihomo YAML without overwriting the active runtime config.
- Parse `proxies` and `proxy-groups`, filtering common subscription-info pseudo-nodes.
- Benchmark active nodes through the existing External Controller.
- Benchmark candidate nodes through an isolated temporary Mihomo instance.
- Configure a primary node and an optional fallback chain.
- Validate with `mihomo -t` before activation.
- Backup the previous active config before writing a new one.
- Refresh and verify Controller runtime state after activation.
- Light and dark themes with a code-platform style interface.
- Optional Bearer token protection for public-server deployments.

## Safety Model

Candidate uploads are stored separately from the active config. The running Clash/Mihomo config is affected only when the user clicks **Activate Scheme** and the candidate passes validation.

For deployments that already have a safe restart script, set `CLASH_CANDIDATE_PATH` and `CLASH_RESTART_COMMAND`. The manager writes the validated candidate file, then delegates promotion and restart to that script.

## Quick Start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 9090
```

Open `http://127.0.0.1:9090`.

## Configuration

Copy `.env.example` to `.env` or configure the same values in your systemd service.

| Variable | Default | Description |
| --- | --- | --- |
| `MANAGER_TOKEN` | empty | Enables Bearer token protection when set. |
| `MANAGER_DATA_DIR` | `./data` | Upload, backup, and temporary data directory. |
| `CLASH_CONFIG_PATH` | `./data/active.yaml` | Active Clash/Mihomo config path. |
| `CLASH_WORK_DIR` | config directory | Mihomo working directory. |
| `CLASH_BINARY` | `mihomo` | Mihomo or Clash.Meta executable. |
| `CLASH_CONTROLLER` | `127.0.0.1:6170` | External Controller address. |
| `CLASH_SECRET` | empty | External Controller secret. |
| `CLASH_SELECTOR_GROUP` | `SELECT` | Top-level selector used by Sub2API routing. |
| `CLASH_FAILOVER_GROUP` | `故障转移` | Managed fallback group name. |
| `CLASH_AUTO_GROUP` | `自动选择` | Managed URL-test group name. |
| `CLASH_CANDIDATE_PATH` | `<config>.candidate` | Candidate config path used during activation. |
| `CLASH_RESTART_COMMAND` | empty | Command executed after writing the candidate config. |

## Systemd Deployment

```bash
sudo mkdir -p /opt/clash-sub2api-manager
sudo chown -R "$USER:$USER" /opt/clash-sub2api-manager
python3 -m venv /opt/clash-sub2api-manager/.venv
/opt/clash-sub2api-manager/.venv/bin/pip install -r requirements.txt
```

Copy `deploy/systemd/clash-sub2api-manager.service` to `/etc/systemd/system/`, adjust environment values, then run:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now clash-sub2api-manager
```

## Publish Checklist

- Do not commit `.env`, runtime data, uploaded Clash configs, or backups.
- Use a strong `MANAGER_TOKEN` if exposing the service to the public internet.
- Keep Clash/Mihomo External Controller bound to localhost whenever possible.
- Prefer a restart script that validates `.candidate` before replacing the active config.
- Test upload, benchmark, theme switching, and activation in a staging environment before production use.

## License

MIT

---

## 中文

Clash Sub2API Manager 是一个面向生产部署的 Web 管理控制台，用于管理 Sub2API 所依赖的 Clash/Mihomo 出口代理节点。

它支持上传候选 Clash YAML、解析并测速真实代理节点、选择主节点和备用节点，并且只在配置校验通过后才启用新的节点方案。

## 功能

- 上传候选 Clash/Mihomo YAML，不直接覆盖当前运行配置。
- 解析 `proxies` 和 `proxy-groups`，并过滤常见订阅信息伪节点。
- 通过现有 External Controller 对当前配置节点测速。
- 通过临时 Mihomo 沙盒实例对候选配置节点测速。
- 设置主节点和可选备用故障转移链路。
- 启用前执行 `mihomo -t` 校验。
- 写入新配置前备份旧的 active 配置。
- 启用后自动刷新并校验 Controller 运行状态。
- 支持亮色和暗色主题，界面风格偏代码平台和运维控制台。
- 支持 Bearer Token，适合部署在公网服务器上。

## 安全模型

上传的候选配置会单独保存，不会覆盖 active 配置。只有用户点击 **启用方案**，并且候选配置通过校验后，运行中的 Clash/Mihomo 配置才会被影响。

如果你的部署已经有安全的重启脚本，建议设置 `CLASH_CANDIDATE_PATH` 和 `CLASH_RESTART_COMMAND`。管理器会写入校验后的候选文件，然后把正式替换和重启交给该脚本处理。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 9090
```

打开 `http://127.0.0.1:9090`。

## 配置

复制 `.env.example` 为 `.env`，或者在 systemd service 中配置相同环境变量。

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MANAGER_TOKEN` | 空 | 设置后启用 Bearer Token 保护。 |
| `MANAGER_DATA_DIR` | `./data` | 上传、备份和临时沙盒目录。 |
| `CLASH_CONFIG_PATH` | `./data/active.yaml` | 当前生效的 Clash/Mihomo 配置。 |
| `CLASH_WORK_DIR` | 配置所在目录 | Mihomo 工作目录。 |
| `CLASH_BINARY` | `mihomo` | Mihomo 或 Clash.Meta 可执行文件。 |
| `CLASH_CONTROLLER` | `127.0.0.1:6170` | External Controller 地址。 |
| `CLASH_SECRET` | 空 | External Controller secret。 |
| `CLASH_SELECTOR_GROUP` | `SELECT` | Sub2API 使用的顶层选择组。 |
| `CLASH_FAILOVER_GROUP` | `故障转移` | 管理器维护的故障转移分组。 |
| `CLASH_AUTO_GROUP` | `自动选择` | 管理器维护的自动测速分组。 |
| `CLASH_CANDIDATE_PATH` | `<config>.candidate` | 启用时写入的候选配置路径。 |
| `CLASH_RESTART_COMMAND` | 空 | 写入候选配置后执行的命令。 |

## Systemd 部署

```bash
sudo mkdir -p /opt/clash-sub2api-manager
sudo chown -R "$USER:$USER" /opt/clash-sub2api-manager
python3 -m venv /opt/clash-sub2api-manager/.venv
/opt/clash-sub2api-manager/.venv/bin/pip install -r requirements.txt
```

复制 `deploy/systemd/clash-sub2api-manager.service` 到 `/etc/systemd/system/`，根据自己的 Clash/Mihomo 路径修改环境变量，然后执行：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now clash-sub2api-manager
```

## 发布前检查

- 不要提交 `.env`、运行时数据、上传的 Clash 配置或备份。
- 如果服务暴露到公网，请设置强 `MANAGER_TOKEN`。
- 尽量让 Clash/Mihomo External Controller 只监听 localhost。
- 推荐使用会校验 `.candidate` 后再替换 active 配置的重启脚本。
- 生产使用前，请在测试环境验证上传、测速、主题切换和启用流程。

## 许可证

MIT
