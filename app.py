from __future__ import annotations

import asyncio
import contextlib
import copy
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import yaml
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


APP_NAME = "Clash Sub2API Manager"
APP_VERSION = "0.1.0"

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("MANAGER_DATA_DIR", BASE_DIR / "data")).expanduser()
UPLOAD_DIR = DATA_DIR / "uploads"
BACKUP_DIR = DATA_DIR / "backups"
TMP_DIR = DATA_DIR / "tmp"

ACTIVE_CONFIG_PATH = Path(os.getenv("CLASH_CONFIG_PATH", DATA_DIR / "active.yaml")).expanduser()
CLASH_WORK_DIR = Path(os.getenv("CLASH_WORK_DIR", ACTIVE_CONFIG_PATH.parent)).expanduser()
CLASH_BINARY = os.getenv("CLASH_BINARY", "mihomo")
CLASH_CONTROLLER = os.getenv("CLASH_CONTROLLER", "127.0.0.1:6170")
CLASH_SECRET = os.getenv("CLASH_SECRET", "")
CLASH_RESTART_COMMAND = os.getenv("CLASH_RESTART_COMMAND", "")
CLASH_CANDIDATE_PATH = os.getenv("CLASH_CANDIDATE_PATH", "")

SELECTOR_GROUP = os.getenv("CLASH_SELECTOR_GROUP", "SELECT")
FAILOVER_GROUP = os.getenv("CLASH_FAILOVER_GROUP", "故障转移")
AUTO_GROUP = os.getenv("CLASH_AUTO_GROUP", "自动选择")
TEST_URL = os.getenv("CLASH_TEST_URL", "https://www.gstatic.com/generate_204")
TEST_TIMEOUT_MS = int(os.getenv("CLASH_TEST_TIMEOUT_MS", "5000"))
BENCHMARK_CONCURRENCY = int(os.getenv("BENCHMARK_CONCURRENCY", "8"))
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(6 * 1024 * 1024)))
MANAGER_TOKEN = os.getenv("MANAGER_TOKEN", "")

RESERVED_NAMES = {"DIRECT", "REJECT", "REJECT-DROP", "PASS", "COMPATIBLE", "GLOBAL"}
INFO_NODE_PREFIXES = (
    "剩余流量",
    "距离下次",
    "套餐到期",
    "过期时间",
    "到期时间",
    "官网",
    "•",
    "●",
    "Traffic",
    "Expire",
    "Subscription",
)
SAFE_ID_RE = re.compile(r"^[0-9A-Za-z_.-]{8,96}$")

app = FastAPI(title=APP_NAME, version=APP_VERSION)


class BenchmarkRequest(BaseModel):
    source: str = Field(pattern="^(active|candidate)$")
    candidate_id: str | None = None
    names: list[str] | None = None
    url: str = TEST_URL
    timeout_ms: int = Field(TEST_TIMEOUT_MS, ge=500, le=30000)
    limit: int = Field(200, ge=1, le=600)


class ActivateRequest(BaseModel):
    source: str = Field(pattern="^(active|candidate)$")
    candidate_id: str | None = None
    primary: str
    backup: str | None = None


class SwitchRequest(BaseModel):
    group: str = SELECTOR_GROUP
    name: str


class ApiError(Exception):
    def __init__(self, status_code: int, message: str, detail: Any | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.detail = detail


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"ok": False, "error": exc.message, "detail": exc.detail},
    )


def ensure_dirs() -> None:
    for path in (DATA_DIR, UPLOAD_DIR, BACKUP_DIR, TMP_DIR):
        path.mkdir(parents=True, exist_ok=True)


ensure_dirs()


def require_auth(request: Request) -> None:
    if not MANAGER_TOKEN:
        return
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer").strip()
    if secrets.compare_digest(token, MANAGER_TOKEN):
        return
    raise HTTPException(status_code=401, detail="Unauthorized")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def controller_base() -> str:
    if CLASH_CONTROLLER.startswith(("http://", "https://")):
        return CLASH_CONTROLLER.rstrip("/")
    return f"http://{CLASH_CONTROLLER}".rstrip("/")


def controller_headers(secret: str | None = None) -> dict[str, str]:
    token = CLASH_SECRET if secret is None else secret
    return {"Authorization": f"Bearer {token}"} if token else {}


def resolve_binary() -> str | None:
    if not CLASH_BINARY:
        return None
    expanded = Path(CLASH_BINARY).expanduser()
    if expanded.exists():
        return str(expanded)
    return shutil.which(CLASH_BINARY)


def read_yaml_bytes(raw: bytes) -> dict[str, Any]:
    try:
        data = yaml.safe_load(raw.decode("utf-8-sig"))
    except UnicodeDecodeError:
        data = yaml.safe_load(raw.decode("utf-8", errors="replace"))
    except yaml.YAMLError as exc:
        raise ApiError(400, "YAML 解析失败", str(exc)) from exc
    if not isinstance(data, dict):
        raise ApiError(400, "配置文件不是有效的 Clash YAML")
    return data


def read_yaml_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise ApiError(404, f"配置文件不存在: {path}")
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            data = yaml.safe_load(handle)
    except yaml.YAMLError as exc:
        raise ApiError(400, "YAML 解析失败", str(exc)) from exc
    if not isinstance(data, dict):
        raise ApiError(400, "配置文件不是有效的 Clash YAML")
    return data


def dump_yaml(data: dict[str, Any]) -> str:
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def atomic_write_bytes(path: Path, raw: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{time.time_ns()}.tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def validate_structure(data: dict[str, Any]) -> list[dict[str, Any]]:
    proxies = data.get("proxies")
    if not isinstance(proxies, list) or not proxies:
        raise ApiError(400, "没有找到 proxies 节点列表")
    nodes = extract_nodes(data, include_reserved=False)
    if not nodes:
        raise ApiError(400, "没有可用代理节点")
    return nodes


def extract_nodes(data: dict[str, Any], include_reserved: bool = False) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in data.get("proxies") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        if not name or name in seen:
            continue
        if not include_reserved and name in RESERVED_NAMES:
            continue
        if not include_reserved and looks_like_info_node(name):
            continue
        seen.add(name)
        result.append(
            {
                "name": name,
                "type": item.get("type", "unknown"),
                "server": item.get("server", ""),
                "port": item.get("port", ""),
            }
        )
    return result


def looks_like_info_node(name: str) -> bool:
    compact = name.strip()
    if compact.startswith(INFO_NODE_PREFIXES):
        return True
    lowered = compact.lower()
    return any(word in lowered for word in ("官网", "流量", "重置", "到期", "剩余"))


def extract_groups(data: dict[str, Any]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for group in data.get("proxy-groups") or []:
        if not isinstance(group, dict):
            continue
        groups.append(
            {
                "name": group.get("name", ""),
                "type": group.get("type", ""),
                "proxies": group.get("proxies") or [],
                "count": len(group.get("proxies") or []),
            }
        )
    return groups


def summarize_config(data: dict[str, Any]) -> dict[str, Any]:
    nodes = extract_nodes(data)
    groups = extract_groups(data)
    return {
        "nodes": nodes,
        "groups": groups,
        "node_count": len(nodes),
        "group_count": len(groups),
        "ports": {
            "port": data.get("port"),
            "socks-port": data.get("socks-port"),
            "mixed-port": data.get("mixed-port"),
        },
        "mode": data.get("mode"),
    }


def candidate_dir(candidate_id: str) -> Path:
    if not SAFE_ID_RE.match(candidate_id):
        raise ApiError(400, "候选配置 ID 无效")
    return UPLOAD_DIR / candidate_id


def candidate_config_path(candidate_id: str) -> Path:
    return candidate_dir(candidate_id) / "config.yaml"


def candidate_meta_path(candidate_id: str) -> Path:
    return candidate_dir(candidate_id) / "meta.json"


def list_candidates() -> list[dict[str, Any]]:
    candidates = []
    for meta_path in sorted(UPLOAD_DIR.glob("*/meta.json"), reverse=True):
        try:
            candidates.append(json.loads(meta_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return candidates


def make_candidate_id(raw: bytes) -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    digest = hashlib.sha256(raw).hexdigest()[:12]
    return f"{stamp}-{digest}"


def run_config_test(config_path: Path) -> dict[str, Any]:
    binary = resolve_binary()
    if not binary:
        return {
            "ok": True,
            "available": False,
            "message": "未配置 mihomo/clash 二进制，已完成结构校验",
        }
    cmd = [binary, "-t", "-d", str(CLASH_WORK_DIR), "-f", str(config_path)]
    try:
        completed = subprocess.run(
            cmd,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=45,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {"ok": False, "available": True, "message": "配置测试超时", "output": str(exc)}
    output = (completed.stdout or "").strip()
    return {
        "ok": completed.returncode == 0,
        "available": True,
        "message": "配置测试通过" if completed.returncode == 0 else "配置测试失败",
        "output": output[-6000:],
    }


def unique(values: list[str | None]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        if not value:
            continue
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def upsert_group(groups: list[dict[str, Any]], name: str, patch: dict[str, Any]) -> None:
    for group in groups:
        if group.get("name") == name:
            group.update(patch)
            group["name"] = name
            return
    group = {"name": name}
    group.update(patch)
    groups.append(group)


def build_managed_config(source: dict[str, Any], primary: str, backup: str | None) -> dict[str, Any]:
    data = copy.deepcopy(source)
    nodes = [node["name"] for node in extract_nodes(data)]
    if primary not in nodes:
        raise ApiError(400, "主节点不在当前配置中", primary)
    if backup == primary:
        backup = None
    if backup and backup not in nodes:
        raise ApiError(400, "备用节点不在当前配置中", backup)

    groups = data.get("proxy-groups")
    if not isinstance(groups, list):
        groups = []
        data["proxy-groups"] = groups

    fallback_chain = unique([primary, backup])
    upsert_group(
        groups,
        FAILOVER_GROUP,
        {
            "type": "fallback",
            "proxies": fallback_chain,
            "url": TEST_URL,
            "interval": 300,
            "lazy": True,
        },
    )

    upsert_group(
        groups,
        AUTO_GROUP,
        {
            "type": "url-test",
            "proxies": nodes,
            "url": TEST_URL,
            "interval": 300,
            "lazy": True,
        },
    )

    current_selector = next((g for g in groups if g.get("name") == SELECTOR_GROUP), {})
    current_selector_items = current_selector.get("proxies") if isinstance(current_selector.get("proxies"), list) else []
    target = FAILOVER_GROUP if backup else primary
    selector_items = unique([target, FAILOVER_GROUP, AUTO_GROUP, *current_selector_items, *nodes, "DIRECT"])
    upsert_group(groups, SELECTOR_GROUP, {"type": "select", "proxies": selector_items})

    if not data.get("rules"):
        data["rules"] = [f"MATCH,{SELECTOR_GROUP}"]
    if not data.get("mode"):
        data["mode"] = "Rule"
    return data


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def build_sandbox_config(source: dict[str, Any], controller_port: int) -> dict[str, Any]:
    data = copy.deepcopy(source)
    data["port"] = find_free_port()
    data["mixed-port"] = find_free_port()
    data["socks-port"] = 0
    data["redir-port"] = 0
    data["tproxy-port"] = 0
    data["allow-lan"] = False
    data["external-controller"] = f"127.0.0.1:{controller_port}"
    data["secret"] = "sandbox"
    dns = data.get("dns")
    if isinstance(dns, dict) and dns.get("enable"):
        dns = copy.deepcopy(dns)
        dns["listen"] = f"127.0.0.1:{find_free_port()}"
        data["dns"] = dns
    return data


async def wait_for_controller(base: str, secret: str, timeout_s: float = 20) -> None:
    deadline = time.monotonic() + timeout_s
    last_error = ""
    headers = {"Authorization": f"Bearer {secret}"} if secret else {}
    async with httpx.AsyncClient(timeout=2) as client:
        while time.monotonic() < deadline:
            try:
                response = await client.get(f"{base}/proxies", headers=headers)
                if response.status_code < 500:
                    return
                last_error = response.text[:300]
            except httpx.HTTPError as exc:
                last_error = str(exc)
            await asyncio.sleep(0.4)
    raise ApiError(502, "控制端口未就绪", last_error)


async def delay_one(base: str, secret: str, name: str, url: str, timeout_ms: int) -> dict[str, Any]:
    encoded = quote(name, safe="")
    endpoint = f"{base}/proxies/{encoded}/delay"
    params = {"url": url, "timeout": str(timeout_ms)}
    headers = {"Authorization": f"Bearer {secret}"} if secret else {}
    timeout = httpx.Timeout((timeout_ms / 1000) + 3)
    started = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.get(endpoint, params=params, headers=headers)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if response.status_code >= 400:
            return {"name": name, "ok": False, "delay": None, "elapsed_ms": elapsed_ms, "message": response.text[:300]}
        payload = response.json()
        return {
            "name": name,
            "ok": True,
            "delay": payload.get("delay"),
            "elapsed_ms": elapsed_ms,
            "message": "",
        }
    except Exception as exc:  # noqa: BLE001 - return per-node errors to the UI
        return {"name": name, "ok": False, "delay": None, "elapsed_ms": None, "message": str(exc)[:300]}


async def benchmark_controller(base: str, secret: str, names: list[str], url: str, timeout_ms: int) -> list[dict[str, Any]]:
    semaphore = asyncio.Semaphore(max(1, BENCHMARK_CONCURRENCY))

    async def run(name: str) -> dict[str, Any]:
        async with semaphore:
            return await delay_one(base, secret, name, url, timeout_ms)

    return await asyncio.gather(*(run(name) for name in names))


def terminate_process(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    with contextlib.suppress(Exception):
        if os.name == "posix":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(Exception):
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()


async def benchmark_candidate(data: dict[str, Any], names: list[str], url: str, timeout_ms: int) -> list[dict[str, Any]]:
    binary = resolve_binary()
    if not binary:
        raise ApiError(400, "未配置 mihomo/clash 二进制，无法沙盒测速")

    controller_port = find_free_port()
    sandbox_secret = "sandbox"
    base = f"http://127.0.0.1:{controller_port}"
    with tempfile.TemporaryDirectory(prefix="sandbox-", dir=TMP_DIR) as tmp_name:
        tmp_dir = Path(tmp_name)
        sandbox_config = build_sandbox_config(data, controller_port)
        config_path = tmp_dir / "config.yaml"
        config_path.write_text(dump_yaml(sandbox_config), encoding="utf-8")
        cmd = [
            binary,
            "-f",
            str(config_path),
            "-d",
            str(CLASH_WORK_DIR),
            "-ext-ctl",
            f"127.0.0.1:{controller_port}",
            "-secret",
            sandbox_secret,
        ]
        popen_kwargs: dict[str, Any] = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
        }
        if os.name == "posix":
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
        try:
            await wait_for_controller(base, sandbox_secret, timeout_s=25)
            return await benchmark_controller(base, sandbox_secret, names, url, timeout_ms)
        except ApiError:
            output = ""
            with contextlib.suppress(Exception):
                output = (proc.stdout.read() if proc.stdout else "")[-2000:]
            raise ApiError(502, "沙盒 Mihomo 启动失败", output)
        finally:
            terminate_process(proc)


async def controller_state() -> dict[str, Any]:
    base = controller_base()
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            response = await client.get(f"{base}/proxies", headers=controller_headers())
        response.raise_for_status()
        proxies = response.json().get("proxies", {})
        groups = {}
        for name, item in proxies.items():
            if item.get("all"):
                groups[name] = {
                    "type": item.get("type"),
                    "now": item.get("now"),
                    "count": len(item.get("all") or []),
                    "all": item.get("all") or [],
                }
        return {"online": True, "groups": groups, "error": ""}
    except Exception as exc:  # noqa: BLE001 - status should be resilient
        return {"online": False, "groups": {}, "error": str(exc)}


async def switch_controller_group(group: str, name: str) -> dict[str, Any]:
    base = controller_base()
    encoded = quote(group, safe="")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.put(
                f"{base}/proxies/{encoded}",
                headers={**controller_headers(), "Content-Type": "application/json"},
                json={"name": name},
            )
        if response.status_code >= 400:
            raise ApiError(502, "控制 API 切换失败", response.text[:500])
        return {"group": group, "name": name}
    except ApiError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ApiError(502, "控制 API 不可用", str(exc)) from exc


def run_restart_command() -> dict[str, Any]:
    if not CLASH_RESTART_COMMAND:
        return {"ran": False, "message": "未配置重启命令，已写入配置文件但运行中的 Clash 未重启"}
    completed = subprocess.run(
        CLASH_RESTART_COMMAND,
        shell=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=90,
        check=False,
    )
    output = (completed.stdout or "").strip()
    if completed.returncode != 0:
        raise ApiError(502, "重启命令执行失败", output[-6000:])
    return {"ran": True, "message": "重启命令执行成功", "output": output[-3000:]}


def copy_active_backup() -> Path | None:
    if not ACTIVE_CONFIG_PATH.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_path = BACKUP_DIR / f"{ACTIVE_CONFIG_PATH.name}.{stamp}.bak"
    shutil.copy2(ACTIVE_CONFIG_PATH, backup_path)
    return backup_path


def configured_candidate_path() -> Path:
    if CLASH_CANDIDATE_PATH:
        return Path(CLASH_CANDIDATE_PATH).expanduser()
    return ACTIVE_CONFIG_PATH.with_name(f"{ACTIVE_CONFIG_PATH.name}.candidate")


@app.get("/api/bootstrap")
async def bootstrap() -> dict[str, Any]:
    return {
        "ok": True,
        "app": APP_NAME,
        "version": APP_VERSION,
        "auth_required": bool(MANAGER_TOKEN),
        "selector_group": SELECTOR_GROUP,
        "failover_group": FAILOVER_GROUP,
        "auto_group": AUTO_GROUP,
        "test_url": TEST_URL,
        "timeout_ms": TEST_TIMEOUT_MS,
    }


@app.get("/api/status", dependencies=[Depends(require_auth)])
async def status() -> dict[str, Any]:
    active_summary: dict[str, Any] | None = None
    active_error = ""
    if ACTIVE_CONFIG_PATH.exists():
        try:
            active_summary = summarize_config(read_yaml_file(ACTIVE_CONFIG_PATH))
        except ApiError as exc:
            active_error = exc.message
    state = await controller_state()
    return {
        "ok": True,
        "active_config": str(ACTIVE_CONFIG_PATH),
        "work_dir": str(CLASH_WORK_DIR),
        "binary_configured": bool(resolve_binary()),
        "restart_configured": bool(CLASH_RESTART_COMMAND),
        "candidate_path": str(configured_candidate_path()),
        "active": active_summary,
        "active_error": active_error,
        "controller": state,
        "candidates": list_candidates(),
    }


@app.get("/api/config/{source}", dependencies=[Depends(require_auth)])
async def get_config(source: str, candidate_id: str | None = None) -> dict[str, Any]:
    if source == "active":
        data = read_yaml_file(ACTIVE_CONFIG_PATH)
        return {"ok": True, "source": source, **summarize_config(data)}
    if source == "candidate":
        if not candidate_id:
            raise ApiError(400, "缺少候选配置 ID")
        data = read_yaml_file(candidate_config_path(candidate_id))
        return {"ok": True, "source": source, "candidate_id": candidate_id, **summarize_config(data)}
    raise ApiError(404, "未知配置来源")


@app.post("/api/upload", dependencies=[Depends(require_auth)])
async def upload_config(file: UploadFile = File(...)) -> dict[str, Any]:
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ApiError(413, "配置文件过大")
    data = read_yaml_bytes(raw)
    nodes = validate_structure(data)
    candidate_id = make_candidate_id(raw)
    target_dir = candidate_dir(candidate_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    config_path = target_dir / "config.yaml"
    atomic_write_bytes(config_path, raw)
    test_result = run_config_test(config_path)
    meta = {
        "id": candidate_id,
        "filename": file.filename,
        "created_at": now_iso(),
        "node_count": len(nodes),
        "group_count": len(extract_groups(data)),
        "test": test_result,
    }
    atomic_write_text(target_dir / "meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    return {"ok": True, "candidate": meta, **summarize_config(data)}


@app.post("/api/benchmark", dependencies=[Depends(require_auth)])
async def benchmark(request: BenchmarkRequest) -> dict[str, Any]:
    if request.source == "active":
        data = read_yaml_file(ACTIVE_CONFIG_PATH)
    else:
        if not request.candidate_id:
            raise ApiError(400, "缺少候选配置 ID")
        data = read_yaml_file(candidate_config_path(request.candidate_id))

    nodes = extract_nodes(data)
    available = {node["name"] for node in nodes}
    names = request.names or [node["name"] for node in nodes]
    names = [name for name in names if name in available][: request.limit]
    if not names:
        raise ApiError(400, "没有可测速的节点")

    started = time.monotonic()
    if request.source == "active":
        results = await benchmark_controller(controller_base(), CLASH_SECRET, names, request.url, request.timeout_ms)
    else:
        results = await benchmark_candidate(data, names, request.url, request.timeout_ms)
    duration_ms = int((time.monotonic() - started) * 1000)
    return {"ok": True, "source": request.source, "duration_ms": duration_ms, "results": results}


@app.post("/api/switch", dependencies=[Depends(require_auth)])
async def switch(request: SwitchRequest) -> dict[str, Any]:
    result = await switch_controller_group(request.group, request.name)
    return {"ok": True, "switch": result}


@app.post("/api/activate", dependencies=[Depends(require_auth)])
async def activate(request: ActivateRequest) -> dict[str, Any]:
    if request.source == "active":
        source_data = read_yaml_file(ACTIVE_CONFIG_PATH)
    else:
        if not request.candidate_id:
            raise ApiError(400, "缺少候选配置 ID")
        source_data = read_yaml_file(candidate_config_path(request.candidate_id))

    managed = build_managed_config(source_data, request.primary, request.backup)
    rendered = dump_yaml(managed)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".yaml", dir=TMP_DIR, delete=False) as handle:
        temp_path = Path(handle.name)
        handle.write(rendered)
    try:
        test_result = run_config_test(temp_path)
        if not test_result.get("ok"):
            raise ApiError(400, "启用前配置测试失败", test_result)
        backup_path = copy_active_backup()
        candidate_path = configured_candidate_path()
        atomic_write_text(candidate_path, rendered)
        if not CLASH_RESTART_COMMAND:
            atomic_write_text(ACTIVE_CONFIG_PATH, rendered)
        restart_result = run_restart_command()
        if CLASH_RESTART_COMMAND:
            await wait_for_controller(controller_base(), CLASH_SECRET, timeout_s=30)
        target_name = FAILOVER_GROUP if request.backup else request.primary
        switch_result: dict[str, Any] | None = None
        with contextlib.suppress(Exception):
            switch_result = await switch_controller_group(SELECTOR_GROUP, target_name)
        return {
            "ok": True,
            "primary": request.primary,
            "backup": request.backup,
            "selector_target": target_name,
            "test": test_result,
            "backup_path": str(backup_path) if backup_path else None,
            "candidate_path": str(candidate_path),
            "restart": restart_result,
            "switch": switch_result,
        }
    finally:
        with contextlib.suppress(OSError):
            temp_path.unlink()


app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
