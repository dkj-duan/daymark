"""SSH 主机配置辅助：~/.ssh/config 解析、环境标签校验与 ProxyJump 跳板链解析。"""
from __future__ import annotations

import logging
import os
import re

log = logging.getLogger("vigil.ssh_config")

ENV_TAGS = ("", "prod", "staging", "test", "dev")
ENV_LABELS = {
    "": "未标注",
    "prod": "生产",
    "staging": "预发",
    "test": "测试",
    "dev": "开发",
}
MAX_JUMP_HOPS = 4

_GIT_FORGE_HOSTS = frozenset({
    "github.com", "gitee.com", "gitlab.com", "bitbucket.org",
    "ssh.github.com", "altssh.gitlab.com",
})


def normalize_env_tag(raw) -> str:
    val = str(raw or "").strip().lower()
    return val if val in ENV_TAGS else ""


def default_ssh_config_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".ssh", "config")


def _strip_quotes(val: str) -> str:
    s = str(val or "").strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        return s[1:-1]
    return s


def _parse_kv(line: str) -> tuple[str, str]:
    s = line.strip()
    if not s or s.startswith("#"):
        return "", ""
    m = re.match(r"^([A-Za-z][A-Za-z0-9]*)\s*(?:=|\s+)\s*(.+)$", s)
    if not m:
        return "", ""
    return m.group(1).lower(), _strip_quotes(m.group(2))


def parse_ssh_config(path: str | None = None, existing_hosts: list[dict] | None = None) -> list[dict]:
    """解析 ~/.ssh/config，返回可供前端勾选导入的主机候选列表。

    自动跳过通配符模式（* / ? / !）；对 github.com/gitee.com 等代码托管域名
    默认标记 suggested=False（仍保留给用户按需勾选），绝不读取私钥文件内容。
    """
    cfg_path = path or default_ssh_config_path()
    if not os.path.isfile(cfg_path):
        return []
    try:
        with open(cfg_path, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as exc:
        log.warning("读取 SSH config 失败（%s）：%s", cfg_path, exc)
        return []

    blocks: list[dict] = []
    cur: dict | None = None
    for raw in lines:
        key, val = _parse_kv(raw)
        if not key:
            continue
        if key == "host":
            if cur is not None:
                blocks.append(cur)
            aliases = [a for a in val.split() if a and not any(ch in a for ch in "*?!")]
            cur = {"aliases": aliases, "opts": {}}
        elif key == "match":
            if cur is not None:
                blocks.append(cur)
            cur = None
        elif cur is not None:
            cur["opts"].setdefault(key, val)
    if cur is not None:
        blocks.append(cur)

    existing_keys = {
        (str(h.get("host") or "").strip().lower(), int(h.get("port") or 22), str(h.get("username") or "").strip())
        for h in (existing_hosts or [])
    }

    results: list[dict] = []
    for blk in blocks:
        opts = blk["opts"]
        for alias in blk["aliases"]:
            host = str(opts.get("hostname") or alias).strip()
            if not host or any(ch in host for ch in "*?"):
                continue
            try:
                port = int(opts.get("port") or 22)
            except ValueError:
                port = 22
            if not 1 <= port <= 65535:
                port = 22
            username = str(opts.get("user") or "root").strip() or "root"
            key_path_raw = str(opts.get("identityfile") or "").strip()
            key_path = os.path.expanduser(key_path_raw) if key_path_raw else ""
            proxy_jump = str(opts.get("proxyjump") or "").strip()
            if proxy_jump.lower() == "none":
                proxy_jump = ""
            # 自动推测环境标签
            label_low = f"{alias} {host}".lower()
            env_tag = ""
            if any(k in label_low for k in ("prod", "prd", "online", "master")):
                env_tag = "prod"
            elif any(k in label_low for k in ("stage", "staging", "pre", "uat")):
                env_tag = "staging"
            elif any(k in label_low for k in ("test", "qa", "sit")):
                env_tag = "test"
            elif any(k in label_low for k in ("dev", "local", "sandbox")):
                env_tag = "dev"
            is_git = host.lower() in _GIT_FORGE_HOSTS or alias.lower() in _GIT_FORGE_HOSTS
            already_exists = (host.lower(), port, username) in existing_keys
            results.append({
                "alias": alias,
                "name": alias,
                "host": host,
                "port": port,
                "username": username,
                "auth_type": "key" if key_path else "password",
                "key_path": key_path,
                "key_exists": bool(key_path and os.path.isfile(key_path)),
                "proxy_jump": proxy_jump,
                "env_tag": env_tag,
                "already_exists": already_exists,
                "suggested": (not is_git) and (not already_exists),
            })
    return results


def resolve_jump_chain(storage, target_profile: dict, *, max_hops: int = MAX_JUMP_HOPS) -> list[dict]:
    """沿 jump_host_id 解析由外到内的跳板机列表 [bastion_outer, ..., bastion_inner]。

    自动检测自环/循环引用与跳数超限，缺配置时抛出清晰中文 ValueError。
    """
    chain: list[dict] = []
    seen: set[int] = set()
    tid = target_profile.get("id")
    if tid:
        seen.add(int(tid))
    cur_jump = target_profile.get("jump_host_id")
    while cur_jump:
        jid = int(cur_jump)
        if jid in seen:
            raise ValueError("跳板机配置存在循环引用，请检查主机的「通过跳板机连接」设置")
        if len(chain) >= max_hops:
            raise ValueError(f"跳板机层级不能超过 {max_hops} 跳")
        jp = storage.get_ssh_host(jid)
        if not jp:
            raise ValueError(f"跳板机配置不存在（id={jid}），可能已被删除")
        vid = str(jp.get("vault_item_id") or "").strip()
        if vid and jp.get("auth_type") == "password":
            from . import passwords as pw_mod
            try:
                entry = pw_mod.get_entry(storage, vid)
            except pw_mod.PasswordError as exc:
                if exc.code == "locked":
                    raise ValueError(
                        f"跳板机「{jp.get('name') or jp.get('host')}」引用了密码库凭据，请先解锁密码库"
                    ) from exc
                raise ValueError(f"跳板机关联的密码库条目不可用：{exc.message}") from exc
            jp["password"] = str(entry.get("password") or "")
        seen.add(jid)
        chain.append(jp)
        cur_jump = jp.get("jump_host_id")
    chain.reverse()
    return chain
