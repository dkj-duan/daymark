"""完整工作区配置迁移包：导出/导入不含明文密钥的可校验 JSON。

覆盖范围：脱敏设置、监控站点、抓包规则、自动化任务（默认停用）、
SSH 主机（不含密码/私钥）、SSH 快捷命令、倒数日。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time

from .secrets import SECRET_KEYS

log = logging.getLogger("vigil.workspace_bundle")

BUNDLE_FORMAT = "daymark-workspace-v1"
_SECRET_KEYS = SECRET_KEYS | {
    "pass", "private_key",
    "ui_password_hash", "ui_password", "translate_app_secret", "translate_secret_key",
    "key",
}
# 这些字段决定本机凭据的使用对象。地址或账号变化时保留整组本机配置。
_DESTINATION_KEYS = (
    "provider", "base_url", "webdav_url", "webdav_user", "region", "bucket",
    "prefix", "space_id", "host", "port", "user", "ssl", "app_id", "app_key",
)
# 导入时不碰的本机项：设备标识 / 机器名跟着机器走，换机后照搬过去只会撞车
_MACHINE_KEY_RE = re.compile(r"device|machine|hostname", re.I)


def _strip_secrets(obj):
    if isinstance(obj, dict):
        return {
            k: _strip_secrets(v)
            for k, v in obj.items()
            if str(k).lower() not in _SECRET_KEYS
        }
    if isinstance(obj, list):
        return [_strip_secrets(x) for x in obj]
    return obj


def _id_list(value) -> bool:
    """元素都带 id 的字典列表（模型连接、提示词……）：可以按 id 对齐而不是整列替换。"""
    return (isinstance(value, list) and bool(value)
            and all(isinstance(x, dict) and x.get("id") not in (None, "") for x in value))


def _merge_settings(local, incoming):
    """把迁移包里的设置合并到本机现值上：包里的值覆盖，包里没有的键保留。

    包里的密钥字段已被 _strip_secrets 摘掉，所以从本机现值起做深合并，已填的
    api_key / token 原样留着；带 id 的列表按 id 对齐（同一连接改了名字就改名，
    不会因为整列替换把本机的 key 弄丢）。键名含 device / machine / hostname 的
    任何域都不导。
    """
    if isinstance(incoming, dict):
        local = local if isinstance(local, dict) else {}
        if (any(local.get(k) for k in _SECRET_KEYS)
                and any(k in incoming and incoming[k] != local.get(k) for k in _DESTINATION_KEYS)):
            log.warning("迁移包中的服务地址或账号与本机凭据不匹配，保留本机配置")
            return local
        out = dict(local)
        for key, value in incoming.items():
            if _MACHINE_KEY_RE.search(str(key)) or key.lower() in _SECRET_KEYS:
                continue
            if key == "connections" and not _id_list(value):
                # 空列表不能清掉本机连接，缺 id 的列表也不能整列替换。
                if value != []:
                    log.warning("跳过迁移包中格式错误的模型连接列表")
                continue
            out[key] = _merge_settings(local.get(key), value)
        return out
    if _id_list(incoming) or (_id_list(local) and incoming == []):
        by_id = {str(x["id"]): x for x in local} if _id_list(local) else {}
        for item in incoming:
            cid = str(item["id"])
            by_id[cid] = _merge_settings(by_id.get(cid), item)
        return list(by_id.values())
    if isinstance(incoming, list):
        return [_merge_settings(None, item) for item in incoming]
    return incoming


def _checksum(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def export_bundle(storage) -> dict:
    settings_domains = (
        "app", "report", "devlog", "clipboard", "memory", "lan",
        "github", "notify", "sync", "llm", "ai", "ai_prompts",
    )
    settings = {}
    for dom in settings_domains:
        val = storage.get_setting(dom)
        if val is not None:
            settings[dom] = _strip_secrets(val)

    monitors = []
    for m in (storage.list_monitors() or []):
        monitors.append({
            "name": m.get("name", ""),
            "type": m.get("type", "http"),
            "target": m.get("target", ""),
            "interval_sec": m.get("interval_sec", 60),
            "active": bool(m.get("active", True)),
            "config": _strip_secrets(m.get("config") or {}),
        })

    proxy_rules = [
        {k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at")}
        for r in (storage.list_proxy_rules() or [])
    ]

    auto_tasks = []
    for t in (storage.list_auto_tasks() if hasattr(storage, "list_auto_tasks") else []):
        auto_tasks.append({
            "name": t.get("name", ""),
            "goal": t.get("goal", ""),
            "schedule": t.get("schedule") or {"kind": "daily", "time": "09:00"},
            "graph": t.get("graph") or {"nodes": [], "edges": []},
        })

    ssh_hosts = []
    for h in (storage.list_ssh_hosts() or []):
        ssh_hosts.append({
            "name": h.get("name", ""),
            "host": h.get("host", ""),
            "port": h.get("port", 22),
            "username": h.get("username", ""),
            "group_name": h.get("group_name", ""),
        })

    ssh_snips = [
        {"name": s.get("name", ""), "command": s.get("command", "")}
        for s in (storage.list_ssh_snips() or [])
    ]

    countdowns = [
        {
            "title": c.get("title", ""),
            "day": c.get("day", ""),
            "kind": c.get("kind", "countdown"),
            "note": c.get("note", ""),
            "repeat": c.get("repeat", "none"),
        }
        for c in (storage.list_countdowns() or [])
    ]

    note_groups = []
    if hasattr(storage, "list_note_groups"):
        try:
            note_groups = [str(g) for g in (storage.list_note_groups() or []) if str(g).strip()]
        except Exception as exc:
            log.debug("导出笔记分组跳过：%s", exc)

    payload = {
        "settings": settings,
        "monitors": monitors,
        "proxy_rules": proxy_rules,
        "auto_tasks": auto_tasks,
        "ssh_hosts": ssh_hosts,
        "ssh_snips": ssh_snips,
        "countdowns": countdowns,
        "note_groups": note_groups,
    }
    return {
        "format": BUNDLE_FORMAT,
        "exported_at": int(time.time() * 1000),
        "sha256": _checksum(payload),
        "payload": payload,
    }


def import_bundle(storage, bundle: dict) -> dict:
    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
        raise ValueError("不支持的工作区迁移包格式")
    payload = bundle.get("payload")
    if not isinstance(payload, dict):
        raise ValueError("迁移包缺少 payload")
    want = str(bundle.get("sha256") or "").strip().lower()
    if want and _checksum(payload) != want:
        raise ValueError("迁移包校验和（SHA-256）不匹配，文件可能已损坏或被篡改")

    counts = {
        "monitors": 0, "proxy_rules": 0, "auto_tasks": 0,
        "ssh_hosts": 0, "ssh_snips": 0, "countdowns": 0, "settings": 0,
    }

    # 监控站点（按 target 去重；add_monitor 接收 config["interval"]，无 interval_sec 形参）
    existing_mon = {m.get("target") for m in (storage.list_monitors() or [])}
    with storage.transaction():
        for m in (payload.get("monitors") or []):
            target = str(m.get("target") or "").strip()
            if not target or target in existing_mon:
                continue
            cfg = dict(m.get("config") or {})
            if "interval" not in cfg and m.get("interval_sec"):
                cfg["interval"] = int(m.get("interval_sec") or 60)
            storage.add_monitor(
                name=m.get("name") or target,
                mtype=m.get("type") or "http",
                target=target,
                config=cfg,
                notify=bool(m.get("notify", True)),
                active=bool(m.get("active", True)),
            )
            existing_mon.add(target)
            counts["monitors"] += 1

        # 抓包规则（按 name+rule_type+pattern 去重；兼容旧迁移包的 kind 键）
        existing_rules = {
            (r.get("name"), r.get("rule_type") or r.get("kind"), r.get("pattern"))
            for r in (storage.list_proxy_rules() or [])
        }
        for r in (payload.get("proxy_rules") or []):
            rtype = r.get("rule_type") or r.get("kind") or ""
            key = (r.get("name"), rtype, r.get("pattern"))
            if key in existing_rules:
                continue
            rule_in = dict(r)
            if rtype and not rule_in.get("rule_type"):
                rule_in["rule_type"] = rtype
            storage.add_proxy_rule(rule_in)
            existing_rules.add(key)
            counts["proxy_rules"] += 1

        # 自动化任务（导入默认停用，避免意外自动跑）
        if hasattr(storage, "list_auto_tasks") and hasattr(storage, "add_auto_task"):
            existing_tasks = {t.get("name") for t in (storage.list_auto_tasks() or [])}
            for t in (payload.get("auto_tasks") or []):
                name = str(t.get("name") or "").strip()
                if not name or name in existing_tasks:
                    continue
                storage.add_auto_task(
                    name=name,
                    goal=t.get("goal") or "",
                    schedule=t.get("schedule") or {"kind": "daily", "time": "09:00"},
                    graph=t.get("graph") or {"nodes": [], "edges": []},
                    enabled=False,
                )
                existing_tasks.add(name)
                counts["auto_tasks"] += 1

        # SSH 主机元信息（不含密码/私钥；关键字参数防止位置错位）
        existing_hosts = {(h.get("host"), int(h.get("port") or 22), h.get("username") or "")
                          for h in (storage.list_ssh_hosts() or [])}
        for h in (payload.get("ssh_hosts") or []):
            key = (h.get("host"), int(h.get("port") or 22), h.get("username") or "")
            if not key[0] or key in existing_hosts:
                continue
            storage.add_ssh_host(
                name=h.get("name") or key[0],
                host=key[0],
                port=key[1],
                username=key[2],
                auth_type=h.get("auth_type") or "password",
                password="",
                key_path="",
                key_passphrase="",
                group_name=h.get("group_name") or "",
            )
            existing_hosts.add(key)
            counts["ssh_hosts"] += 1

        # SSH 快捷命令
        existing_snips = {(s.get("name"), s.get("command")) for s in (storage.list_ssh_snips() or [])}
        for s in (payload.get("ssh_snips") or []):
            key = (s.get("name"), s.get("command"))
            if not key[0] or not key[1] or key in existing_snips:
                continue
            storage.add_ssh_snip(key[0], key[1])
            existing_snips.add(key)
            counts["ssh_snips"] += 1

        # 倒数日
        existing_cds = {(c.get("title"), c.get("day")) for c in (storage.list_countdowns() or [])}
        for c in (payload.get("countdowns") or []):
            key = (c.get("title"), c.get("day"))
            if not key[0] or not key[1] or key in existing_cds:
                continue
            storage.add_countdown(
                title=key[0], day=key[1],
                kind=c.get("kind") or "countdown",
                note=c.get("note") or "",
                repeat=c.get("repeat") or "none",
            )
            existing_cds.add(key)
            counts["countdowns"] += 1

        # 笔记分组 & Prompt 片段库（按标题去重合并，不覆盖已有项）
        if hasattr(storage, "add_note_group"):
            for g in (payload.get("note_groups") or []):
                gname = str(g or "").strip()
                if gname:
                    try:
                        storage.add_note_group(gname)
                    except Exception as exc:
                        log.debug("导入笔记分组 %s 跳过：%s", gname, exc)
        # 脱敏设置：模块说明和前端都写着「迁移脱敏设置」，但以前这里只消费
        # ai_prompts，导出的另外 11 个域被静默丢弃。合并规则见 _merge_settings；
        # lan 整域不导（设备标识 / 配对码 / 收件目录都是本机的）
        for dom, incoming in (payload.get("settings") or {}).items():
            if dom in ("ai_prompts", "lan") or not isinstance(incoming, dict):
                continue
            local = storage.get_setting(dom)
            merged = _merge_settings(local if isinstance(local, dict) else {}, incoming)
            if dom == "sync":
                # 启停自动同步是本机决定，不能由配置包触发第一次上传。
                if isinstance(local, dict) and "auto_sync" in local:
                    merged["auto_sync"] = local["auto_sync"]
                else:
                    merged.pop("auto_sync", None)
            if merged != local:
                storage.set_setting(dom, merged)
                counts["settings"] += 1
        prompts_in = ((payload.get("settings") or {}).get("ai_prompts"))
        if isinstance(prompts_in, list) and prompts_in:
            cur_prompts = storage.get_setting("ai_prompts", []) or []
            if not isinstance(cur_prompts, list):
                cur_prompts = []
            seen_p = {(str(p.get("scene") or ""), str(p.get("title") or "")) for p in cur_prompts if isinstance(p, dict)}
            merged_p = list(cur_prompts)
            for p in prompts_in:
                if not isinstance(p, dict):
                    continue
                pk = (str(p.get("scene") or ""), str(p.get("title") or ""))
                if pk[1] and pk not in seen_p:
                    merged_p.append(p)
                    seen_p.add(pk)
            if len(merged_p) > len(cur_prompts):
                storage.set_setting("ai_prompts", merged_p)

    log.info("工作区迁移包导入完成：%s", counts)
    return counts
