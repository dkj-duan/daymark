"""调度器：按每个监控自己的间隔触发检查，线程池并发执行，维护状态机并触发通知。

状态机（每个监控独立）：
  pending --首次检查--> up / degraded / down
  up/degraded --连续失败达到重试次数--> down（开启故障事件 + 发通知）
  down --任意一次成功--> up（关闭故障事件 + 发恢复通知）
  失败但未达重试次数：界面状态保持不变（防抖），但心跳仍如实记录这次失败。

服务重启后：如有未关闭的故障事件，监控直接以 down 状态恢复运行，
保证恢复通知仍然有效。
"""
import concurrent.futures
import datetime
import json
import logging
import os
import re
import subprocess
import threading
import time

from . import checker, countdowns
from .storage import STATUS_DEGRADED, STATUS_DOWN, STATUS_UP, now_ms

log = logging.getLogger("vigil.scheduler")


def _interval_of(mon: dict) -> float:
    cfg = mon.get("config") or {}
    try:
        return max(5.0, float(cfg.get("interval", 60)))
    except (TypeError, ValueError):
        return 60.0


def _parse_hhmm(value, default_h: int, default_m: int) -> tuple:
    """"HH:MM" -> (h, m)，非法回落默认值。"""
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(value or "").strip())
    if not m:
        return default_h, default_m
    return min(23, int(m.group(1))), min(59, int(m.group(2)))


def _parse_hms(value, default: str = "18:00:00") -> tuple:
    """"HH:MM" / "HH:MM:SS" -> (h, m, s)，非法回落默认值。"""
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", str(value or "").strip())
    if not m:
        return _parse_hms(default)
    return min(23, int(m.group(1))), min(59, int(m.group(2))), min(59, int(m.group(3) or 0))


def _retries_of(mon: dict) -> int:
    cfg = mon.get("config") or {}
    try:
        return max(1, int(cfg.get("retries", 2)))
    except (TypeError, ValueError):
        return 2


def _warn_days_of(mon: dict) -> float:
    """证书/域名提前多少天提醒（用户可按自己的续期流程调大调小）。"""
    cfg = mon.get("config") or {}
    try:
        return max(1.0, float(cfg.get("warn_days", 30)))
    except (TypeError, ValueError):
        return 30.0


def _decode_output(raw: bytes) -> str:
    """命令输出解码：Windows 中文环境下 cmd 吐 GBK，纯 UTF-8 解码会花屏。"""
    for enc in ("utf-8", "gbk"):
        try:
            return (raw or b"").decode(enc)
        except UnicodeDecodeError:
            continue
    return (raw or b"").decode("utf-8", "replace")


def _kill_tree(pid: int):
    """连子进程一起杀：续期脚本常是 shell/bat 包一层，只杀 shell 会留下孤儿。"""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=8,
                           creationflags=0x08000000)  # CREATE_NO_WINDOW
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("结束进程树 %s 失败：%s", pid, e)
        return
    try:
        os.killpg(os.getpgid(pid), 9)
    except OSError as e:
        log.warning("结束进程组 %s 失败：%s", pid, e)


def _clip_output(text: str, limit: int = 8000) -> str:
    """只留尾部：certbot 这类工具的结论在最后几行，前面全是进度点。"""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return f"…（前面还有 {len(text) - limit} 字已省略）\n" + text[-limit:]


def _missed_today(due_ms: int, created_ms: int) -> bool:
    """新建任务不参与补跑：到点时刻**早于任务创建**就是今天已经错过的那一次。

    `created_ms=0`（老库脏数据）当到期处理，宁可补跑也别静默漏掉；老任务正常
    创建在前（`due_ms > created_ms`）→ 照旧补跑，跨重启防重仍靠
    `last_run >= due_ms` 那条。
    """
    return bool(created_ms) and due_ms < created_ms


# 新建的间隔任务要「新建满一个间隔」才首跑，这中间必然跨一次 30 秒扫表——
# 30 秒的余量纯粹是给测试里「建完立刻查」留的，不影响真实调度语义。
_SCHED_CLOCK_SKEW_MS = 30_000


class Runtime:
    """单个监控的运行时状态（与数据库记录分离，重启即重建）。"""

    __slots__ = ("state", "fails", "next_run", "last_check", "latency", "message", "tls_error_host",
                 "queued_at")

    def __init__(self, next_run: float):
        self.state = "pending"      # pending / up / degraded / down / paused
        self.fails = 0
        self.next_run = next_run
        self.last_check = 0
        self.latency = None
        self.message = ""
        self.tls_error_host = None
        self.queued_at = None


from .scheduler_auto import SchedulerAutoMixin


class Scheduler(SchedulerAutoMixin):
    TICK = 0.5          # 主循环步长（秒）
    RELOAD_EVERY = 3.0  # 与数据库配置同步的周期（秒）
    PRUNE_EVERY = 3600  # 心跳保留策略清理周期（秒）
    REPORT_SYNC_EVERY = 300    # git 提交收集周期（秒）
    REPORT_CHECK_EVERY = 60    # 报告自动生成时刻检查周期（秒）
    TODO_CHECK_EVERY = 30      # 待办到期提醒检查周期（秒）
    COUNTDOWN_CHECK_EVERY = 30 # 倒数日/纪念日提醒检查周期（秒）
    DEVLOG_CHECK_EVERY = 30    # 开发日志提醒时刻检查周期（秒）
    AUTO_CHECK_EVERY = 30      # 自动化任务到点检查周期（秒）
    SYNC_CHECK_EVERY = 30      # 云同步收尾检查周期（秒）：补标 missing 小图、跑下载队列；
                               # 开了自动同步时也在这里静默提交 push/pull（_auto_sync_kinds）
    BACKUP_CHECK_EVERY = 3600  # 每小时检查是否需要创建每周数据库备份
    MEMORY_CLEAN_EVERY = 3600  # 屏幕记忆/时间追踪的保留期清理（小时级任务每小时看一眼）
    MEDIA_SCRATCH_EVERY = 3600
    CAL_WARM_EVERY = 6 * 3600   # 日历节假日预热周期：库里没有的年份后台拉取
                                # （已缓存年份零网络；失败走 cal_tools 的 30 分钟退避）
    TRENDING_CHECK_EVERY = 600   # 热榜自动落库的检查周期（每天一轮，失败按退避再来）
    RADAR_CHECK_EVERY = 300     # 寻宝雷达到点检查周期（秒）
    TRENDING_RETRY_AFTER = 1800  # 抓取失败后的退避（秒）——别每 10 分钟重打一次 API
    GH_WATCH_EVERY = 1800        # 个人仓库新 Issue/PR/Star 巡检周期（30 分钟）
    SSH_INSPECT_CHECK_EVERY = 60  # SSH 定时自动批量巡检到点检查周期（秒）
    SSH_INSPECT_RETRY_SEC = 1800  # 巡检失败后的退避：半小时内不再重试
    FILES_INDEX_CHECK_EVERY = 60  # 文件索引增量刷新的检查周期（秒）
    MODEL_IDLE_CHECK_EVERY = 2    # 本地模型会话空闲释放的检查周期（秒）

    def __init__(self, storage, notifier, stop_event: threading.Event, max_workers: int = 12):
        from .media_tasks import MediaTaskRunner

        self.storage = storage
        self.media_tasks = MediaTaskRunner(storage, notifier=notifier)
        self.notifier = notifier
        self.stop_event = stop_event
        self._pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="vigil-background")
        # 慢同步、索引和自动化任务不能阻塞站点检查。
        self._probe_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="vigil-check")
        # 云同步走独立单线程池：快照/分片都是长任务，绝不挤占探测 worker，
        # 单 worker + pending 集合天然就是单飞（同一时刻最多一轮同步）
        self._sync_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="vigil-sync")
        self._sync_pending = set()
        self._sync_lock = threading.Lock()
        # SSH 定时巡检的重入闸：靠内存标记而不是「先写游标」，游标写在前的话
        # 这一轮失败当天就不会再试
        self._ssh_inspect_busy = False
        self.monitors = {}   # id -> monitor dict（数据库缓存）
        self.runtime = {}    # id -> Runtime
        self._inflight = set()
        self._lock = threading.RLock()
        self._last_reload = 0.0
        self._last_prune = time.time()
        self._last_report_sync = time.time()
        self._last_report_check = time.time()
        self._last_todo_check = time.time()
        self._last_countdown_check = time.time()
        self._last_devlog_check = time.time()
        self._last_auto_check = time.time()
        self._last_sync_check = time.time()
        self._last_backup_check = time.time()
        self._last_memory_clean = time.time()
        self._last_media_scratch = 0
        self._last_ssh_inspect_check = time.time()
        self._last_cal_warm = 0.0    # 0 = 启动第一拍就预热一次日历节假日
        self._last_trending_check = time.time()
        self._last_radar_check = 0.0
        self._radar_check_job = None
        self._last_gh_watch_check = time.time()
        self._files_index_retry_at = 0.0   # 增量扫描失败后的退避截止（秒）
        self._files_index_err_sig = None   # 上轮「目录读取失败」的签名：同一批不再重复告警
        self._last_files_index_check = time.time()
        self._last_model_idle_check = time.time()
        self._trending_retry_at = 0.0
        self._trending_fired = set()  # 本次运行已自动落库的日期（防重复打 API）
        self._report_fired = set()   # 本次运行已自动生成的 (kind, period, 触发日)
        self._devlog_fired = set()   # 本次运行已提醒过的日期
        self._auto_fired = set()     # 本次运行已触发的 (task_id, 日期/分钟)
        self._auto_inflight = set()  # 正在执行的自动化任务 id（防并发重入）
        self._auto_run_stops = {}    # run_id -> threading.Event（支持手动停止执行中的任务）
        self._auto_stop_lock = threading.Lock()
        self._event_cooldowns = {}   # (task_id, event_name) -> 上次触发 monotonic 秒数
        self._closeout_fired = set() # 本次运行已发过今日收尾提醒的日期
        self._renewing = set()       # 正在跑续期命令的监控 id（同目标不许并发）
        self._expiry = self._load_expiry_flags()  # 已发过的到期提醒（落库，重启不重发）
        # 上次进程死掉时可能留下 running 的执行记录（job 只在内存）：
        # 启动先收尾，否则界面永远「执行中」、再点运行还会 409
        try:
            self.storage.mark_interrupted_runs()
        except Exception:
            log.exception("收尾中断的自动化执行记录失败")
        # 停用任务留下的历史执行记录只能靠启动期收口（运行中的任务跑完会自己 prune）
        try:
            self.storage.prune_all_auto_runs()
        except Exception:
            log.exception("清理过期的自动化执行记录失败")
        self._thread = None
        self._notice_pool = None
        self.memory = None           # MemoryService（屏幕记忆/时间追踪采集线程）

    # ---------- 生命周期 ----------

    def _load_expiry_flags(self) -> dict:
        """读回已发过的到期提醒——重启进程不该把同一张证书再提醒一遍。"""
        try:
            raw = self.storage.get_setting("expiry_fired", {})
        except Exception:
            log.exception("读取到期提醒状态失败，本次按未发送处理")
            return {}
        return raw if isinstance(raw, dict) else {}

    def start(self):
        self.reload()
        # 通知按入队顺序送出，慢 Webhook 和邮件不占用探测线程。
        self._notice_pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="vigil-notice")
        self._start_memory()
        self._thread = threading.Thread(target=self._loop, name="vigil-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        if self.memory is not None:
            self.memory.stop()
        self._probe_pool.shutdown(wait=False, cancel_futures=True)
        if self._notice_pool is not None:
            self._notice_pool.shutdown(wait=False, cancel_futures=True)
        self._pool.shutdown(wait=False, cancel_futures=True)
        self._sync_pool.shutdown(wait=False, cancel_futures=True)
        self.media_tasks.shutdown()

    def _start_memory(self):
        """屏幕记忆 + 时间追踪采集线程。失败只记日志——不能拖垮监控主路径。"""
        try:
            from . import memory_tools
            self.memory = memory_tools.MemoryService(self.storage)
            self.memory.start()
        except Exception:
            log.exception("屏幕记忆采集服务启动失败")

    def refresh_soon(self):
        """提交后立即同步，避免新增监控后手动检查找不到目标。"""
        self.reload()

    # ---------- 配置同步 ----------

    def reload(self):
        with self._lock:
            rows = self.storage.list_monitors()
            open_incidents = self.storage.open_incident_map()
            seen = set()
            now = time.time()
            for i, mon in enumerate(rows):
                mid = mon["id"]
                seen.add(mid)
                previous = self.monitors.get(mid)
                self.monitors[mid] = mon
                rt = self.runtime.get(mid)
                if rt is None or previous != mon:
                    # 编辑后立即按新规则复查，替换对象以识别旧配置的在途响应。
                    rt = Runtime(next_run=now if previous else now + 0.4 * (i % 20))
                    self.runtime[mid] = rt
                    if not mon["active"]:
                        rt.state = "paused"
                    elif mid in open_incidents:
                        rt.state = "down"
            for mid in list(self.runtime):
                if mid not in seen:
                    self.runtime.pop(mid, None)
                    self.monitors.pop(mid, None)
            self._last_reload = time.time()

    # ---------- 主循环 ----------

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                now = time.time()
                if now - self._last_reload >= self.RELOAD_EVERY:
                    self.reload()
                with self._lock:
                    for mid, rt in self.runtime.items():
                        if rt.state != "paused" and rt.next_run <= now and mid not in self._inflight:
                            self._queue_probe(mid, rt, now)
                if now - self._last_prune >= self.PRUNE_EVERY:
                    self._prune()
                if now - self._last_report_sync >= self.REPORT_SYNC_EVERY:
                    self._last_report_sync = now
                    self._pool.submit(self._sync_report_projects)
                if now - self._last_report_check >= self.REPORT_CHECK_EVERY:
                    self._last_report_check = now
                    self._pool.submit(self._auto_generate_reports)
                if now - self._last_todo_check >= self.TODO_CHECK_EVERY:
                    self._last_todo_check = now
                    self._pool.submit(self._check_todo_reminders)
                if now - self._last_countdown_check >= self.COUNTDOWN_CHECK_EVERY:
                    self._last_countdown_check = now
                    self._pool.submit(self._check_countdown_reminders)
                if now - self._last_devlog_check >= self.DEVLOG_CHECK_EVERY:
                    self._last_devlog_check = now
                    self._pool.submit(self._check_devlog_reminder)
                if now - self._last_ssh_inspect_check >= self.SSH_INSPECT_CHECK_EVERY:
                    self._last_ssh_inspect_check = now
                    self._pool.submit(self._check_ssh_auto_inspect)
                    self._pool.submit(self._check_closeout_reminder)
                if now - self._last_auto_check >= self.AUTO_CHECK_EVERY:
                    self._last_auto_check = now
                    self._pool.submit(self._check_auto_tasks)
                if now - self._last_sync_check >= self.SYNC_CHECK_EVERY:
                    self._last_sync_check = now
                    self._pool.submit(self._check_sync)
                if now - self._last_backup_check >= self.BACKUP_CHECK_EVERY:
                    self._last_backup_check = now
                    self._pool.submit(self._weekly_backup)
                if now - self._last_memory_clean >= self.MEMORY_CLEAN_EVERY:
                    self._last_memory_clean = now
                    self._pool.submit(self._memory_cleanup)
                if now - self._last_media_scratch >= self.MEDIA_SCRATCH_EVERY:
                    self._last_media_scratch = now
                    self._pool.submit(self._clean_media_scratch)
                if now - self._last_cal_warm >= self.CAL_WARM_EVERY:
                    self._last_cal_warm = now
                    self._pool.submit(self._calendar_warmup)
                if now - self._last_trending_check >= self.TRENDING_CHECK_EVERY:
                    self._last_trending_check = now
                    self._pool.submit(self._trending_daily_fetch)
                if now - self._last_radar_check >= self.RADAR_CHECK_EVERY:
                    self._last_radar_check = now
                    if self._radar_check_job is None or self._radar_check_job.done():
                        self._radar_check_job = self._pool.submit(self._radar_due_check)
                if now - self._last_gh_watch_check >= self.GH_WATCH_EVERY:
                    self._last_gh_watch_check = now
                    self._pool.submit(self._github_own_repos_watch)
                if now - self._last_files_index_check >= self.FILES_INDEX_CHECK_EVERY:
                    self._last_files_index_check = now
                    self._pool.submit(self._files_index_incremental)
                if now - self._last_model_idle_check >= self.MODEL_IDLE_CHECK_EVERY:
                    self._last_model_idle_check = now
                    self._release_idle_models()
            except Exception:
                log.exception("调度循环异常")
            self.stop_event.wait(self.TICK)

    def _release_idle_models(self):
        """按各引擎的空闲时限卸载 ONNX 会话，下次使用时重新加载。

        直接在本线程跑：只遍历几个槽，真正释放时才 gc（丢几百 MB 引用后
        回收是毫秒级），不值得再占一个 worker。推理中的会话由槽的 in_use
        计数保护，绝不会被卸载。"""
        try:
            from .tools import model_slot
            model_slot.release_idle_all()
        except Exception:
            log.warning("模型会话空闲释放失败", exc_info=True)

    def _files_index_incremental(self):
        """文件索引的定时增量：间隔到了才扫（间隔 = 设置 files.auto_interval_min，0 关）。

        单飞：手动重建/刷新在跑时 try_begin_scan 拿不到锁，直接跳过本轮。
        失败按 30 分钟退避重试（半盘/half 权限的目录会持续报错，别每分钟重扫）；
        扫描本身是增量口径（size+mtime 比对），没有改动就不产生写放大。
        """
        import time as _time
        from . import file_index
        from .settings_contract import files_settings
        now = _time.time()
        if now < self._files_index_retry_at:
            return
        cfg = files_settings(self.storage)
        interval = int(cfg.get("auto_interval_min") or 0)
        if interval <= 0 or not cfg.get("roots"):
            return
        meta = self.storage.get_setting("files_index_meta", {}) or {}
        last_at = int(meta.get("last_at") or 0)
        if last_at and (now * 1000 - last_at) < interval * 60_000:
            return
        if not file_index.try_begin_scan():
            return
        try:
            # 内容口径必须与手动扫描一致地传进来（按根 + 预算）——不传等于
            # 「设置开着也持续失效」：改动文件的正文被写空、新文件永不回填
            # （2026-10 修复的静默洗正文 bug）。
            stats = file_index.scan(self.storage, cfg["roots"],
                                    cfg.get("custom_excludes") or [],
                                    content_roots=cfg["content_roots"],
                                    content_budget_mb=cfg["content_budget_mb"])
            # 与手动扫描写同一份 meta（含 last_error*）：只写 last_at/last_stats 会把
            # 上次的跳过记录抹掉，前端 tooltip/弹窗口径跟着失真
            self.storage.set_setting("files_index_meta", {
                "last_at": int(_time.time() * 1000),
                # aborted=中途停止：陈旧行没清，弹窗要能看见「本次为中断」
                "last_stats": {k: stats[k] for k in
                               ("scanned", "updated", "removed", "content_capped",
                                "aborted")},
                "last_error": stats["errors"][0] if stats["errors"] else "",
                "last_error_count": len(stats["errors"]),
            })
            if stats["errors"]:
                # 系统目录（Public\My Videos 等）永久不可读：首轮告警一次，之后同一批
                # 只记 debug，别每轮增量都把日志刷满同一条
                sig = (len(stats["errors"]), stats["errors"][0])
                if sig != self._files_index_err_sig:
                    self._files_index_err_sig = sig
                    log.warning("文件索引增量完成，%d 条目录读取失败（首条：%s）",
                                len(stats["errors"]), stats["errors"][0])
                else:
                    log.debug("文件索引增量完成，%d 条目录仍不可读（已告警过，首条：%s）",
                              len(stats["errors"]), stats["errors"][0])
            else:
                log.info("文件索引增量完成：扫 %d 项，更新 %d，清除 %d",
                         stats["scanned"], stats["updated"], stats["removed"])
            self._files_index_retry_at = 0.0
        except Exception:
            self._files_index_retry_at = now + 1800
            log.exception("文件索引增量失败（30 分钟后重试）")
        finally:
            file_index.end_scan()

    def _github_own_repos_watch(self):
        """低频巡检个人仓库新 Issue / PR 与新 Star（需开启 watch_own_repos 且配置 Token）。
        游标存 sync_state 表（gh_watch_seen_at / gh_star_counts），发现新动态写入收件箱、
        弹轻量桌面提醒/喜报卡片，并触发自动化事件（github.watch / github.star）。"""
        try:
            import json as _json
            from .settings_contract import github_token, github_view
            from . import github_repos, github_workspace_ext as ext

            gv = github_view(self.storage.get_setting("github", {}))
            token = github_token(self.storage)
            if not gv.get("watch_own_repos") or not token:
                return

            # 1) 巡检开放 Issue / PR 新动态
            seen_iso = str(self.storage.get_sync_state("gh_watch_seen_at", "") or "").strip()
            snap = ext.dashboard(self.storage, scope="owned")
            combined = list(snap.get("issues") or []) + list(snap.get("pulls") or [])
            newest = seen_iso
            fresh = []
            for item in combined:
                upd = str(item.get("updated_at") or "")
                if upd > newest:
                    newest = upd
                if seen_iso and upd > seen_iso:
                    fresh.append(item)
            if not seen_iso:
                # 首次启用仅建立基线游标，避免把历史旧 Issue/PR 全量灌进收件箱
                if newest:
                    self.storage.set_sync_state("gh_watch_seen_at", newest)
                else:
                    now_iso = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    self.storage.set_sync_state("gh_watch_seen_at", now_iso)
            else:
                if fresh:
                    for it in fresh[:10]:
                        kind = "PR" if it.get("is_pr") else "Issue"
                        title = f"[{it.get('full_name')}] {kind} #{it.get('number')} {it.get('title')}"[:120]
                        body = f"{it.get('html_url')}\n作者：{it.get('author') or '未知'}\n更新时间：{it.get('updated_at') or ''}"
                        self.storage.add_inbox_item("github", title, body, str(it.get("html_url") or ""), [])
                    preview = "、".join(
                        f"{it.get('repo')} {'PR' if it.get('is_pr') else 'Issue'} #{it.get('number')}"
                        for it in fresh[:3]
                    ) + (f" 等 {len(fresh)} 条更新" if len(fresh) > 3 else "")
                    self.notifier.send_state({"name": "GitHub 仓库动态", "id": None}, "remind", preview)
                    self.fire_event("github.watch", {
                        "count": len(fresh),
                        "preview": preview,
                        "items": [
                            {"repo": it.get("full_name"), "number": it.get("number"),
                             "title": it.get("title"), "is_pr": bool(it.get("is_pr")),
                             "url": it.get("html_url")}
                            for it in fresh[:5]
                        ],
                    })
                if newest and newest != seen_iso:
                    self.storage.set_sync_state("gh_watch_seen_at", newest)

            # 2) 巡检个人仓库新增 Star 并弹桌面喜报卡片 + 触发 github.star 事件
            try:
                repos_res = github_repos.list_repos(self.storage, 1, 50, affiliation="owner")
                owned_repos = repos_res.get("items") or []
            except Exception as exc:
                log.debug("读取个人仓库列表巡检 Star 失败：%s", exc)
                owned_repos = []
            if owned_repos:
                raw_counts = str(self.storage.get_sync_state("gh_star_counts", "") or "").strip()
                prev_map = None
                if raw_counts:
                    try:
                        parsed = _json.loads(raw_counts)
                        if isinstance(parsed, dict):
                            prev_map = {str(k): int(v) for k, v in parsed.items()}
                    except (ValueError, TypeError):
                        prev_map = None
                next_map = dict(prev_map or {})
                for rp in owned_repos:
                    slug = str(rp.get("full_name") or "").strip()
                    if not slug:
                        continue
                    cur_stars = int(rp.get("stars") or 0)
                    if prev_map is not None and slug in prev_map and cur_stars > prev_map[slug]:
                        delta = cur_stars - prev_map[slug]
                        repo_name = str(rp.get("name") or slug.split("/")[-1])
                        html_url = str(rp.get("html_url") or f"https://github.com/{slug}")
                        recent_gazers = []
                        try:
                            recent_gazers = ext.fetch_recent_stargazers(
                                token, slug, cur_stars, limit=min(10, delta + 2)
                            )[:delta]
                        except Exception as exc:
                            log.debug("拉取 %s 最新 Stargazers 失败：%s", slug, exc)
                        who = "、".join(g["login"] for g in recent_gazers[:3])
                        if who:
                            detail_msg = f"{who}{' 等' if delta > 3 else ''} 刚刚 Star 了 {repo_name}（共 {cur_stars} ⭐）"
                        else:
                            detail_msg = f"{repo_name} 新增 {delta} 个 Star（共 {cur_stars} ⭐）"
                        inbox_title = f"⭐ [{slug}] 新增 {delta} 个 Star（共 {cur_stars}）"[:120]
                        inbox_body = "\n".join([
                            f"{html_url}/stargazers",
                            f"新增用户：{who}" if who else f"新增数量：+{delta}",
                            f"当前总 Star：{cur_stars}",
                        ])
                        self.storage.add_inbox_item("github", inbox_title, inbox_body, f"{html_url}/stargazers", [])
                        self.notifier.send_state({"name": f"⭐ {repo_name} 收获新 Star！", "id": None}, "remind", detail_msg)
                        self.fire_event("github.star", {
                            "repo": slug,
                            "name": repo_name,
                            "delta": delta,
                            "total_stars": cur_stars,
                            "stargazers": recent_gazers,
                            "preview": detail_msg,
                            "url": f"{html_url}/stargazers",
                        })
                    next_map[slug] = cur_stars
                if prev_map is None or next_map != prev_map:
                    self.storage.set_sync_state("gh_star_counts", _json.dumps(next_map, ensure_ascii=False))
        except Exception:
            log.warning("巡检个人 GitHub 仓库动态失败", exc_info=True)

    def _check_ssh_auto_inspect(self):
        """到点自动执行 SSH 批量只读巡检，发现磁盘/内存超阈值或容器/服务异常时发告警。"""
        try:
            from .settings_contract import ssh_inspect_view
            from . import ssh_ops

            cfg = ssh_inspect_view(self.storage.get_setting("ssh_inspect", {}))
            if not cfg.get("enabled"):
                return
            now_dt = datetime.datetime.now()
            now_ts = int(time.time())
            # 上一轮没跑成就隔半小时再试：检查周期只有 60 秒，不退避的话
            # 同一条失败告警会每分钟刷一次
            try:
                last_fail = int(self.storage.get_sync_state("ssh_inspect_last_fail_ts", "0") or 0)
            except ValueError:
                last_fail = 0
            if last_fail > 0 and now_ts - last_fail < self.SSH_INSPECT_RETRY_SEC:
                return
            due = False
            if cfg["mode"] == "daily":
                today = now_dt.strftime("%Y-%m-%d")
                last_day = str(self.storage.get_sync_state("ssh_inspect_last_day", "") or "").strip()
                if last_day != today:
                    hh, mm = _parse_hhmm(cfg["time"], 9, 0)
                    target = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
                    if now_dt >= target:
                        due = True
            else:
                iv_sec = int(cfg["interval_hours"]) * 3600
                try:
                    last_ts = int(self.storage.get_sync_state("ssh_inspect_last_ts", "0") or 0)
                except ValueError:
                    last_ts = 0
                if last_ts <= 0 or (now_ts - last_ts) >= iv_sec:
                    due = True
            if not due:
                return
            if self._ssh_inspect_busy:
                return
            self._ssh_inspect_busy = True
            try:
                ssh_ops.run_scheduled_inspect(
                    self.storage,
                    manager=None,
                    cfg=cfg,
                    source="scheduled",
                    notifier=self.notifier,
                    fire_event=self.fire_event,
                )
            except Exception:
                try:
                    self.storage.set_sync_state("ssh_inspect_last_fail_ts", str(now_ts))
                except Exception:  # noqa: BLE001 - 记不下失败时刻也照样往上抛
                    log.debug("记录巡检失败时刻忽略", exc_info=True)
                raise
            finally:
                self._ssh_inspect_busy = False
            # 跑成功才推进游标：失败的那一轮下次到点还会再试
            if cfg["mode"] == "daily":
                self.storage.set_sync_state("ssh_inspect_last_day", now_dt.strftime("%Y-%m-%d"))
            self.storage.set_sync_state("ssh_inspect_last_ts", str(now_ts))
        except Exception:
            log.warning("SSH 定时自动巡检执行失败", exc_info=True)

    def _radar_due_check(self):
        from .trending_radar import is_radar_due, run_radar_task

        try:
            tasks = self.storage.radar_task_list()
        except Exception:
            log.warning("读取寻宝雷达配置失败", exc_info=True)
            return
        for task in tasks:
            if self.stop_event.is_set():
                return
            task_id = task["id"]
            try:
                if not is_radar_due(task):
                    continue
                result = run_radar_task(self.storage, task_id, notifier=self.notifier, due_only=True)
                if not result["ok"] and "code" not in result:
                    log.warning("定时寻宝雷达 %s 搜索失败：%s", task_id, result["error"])
            except Exception:
                log.warning("定时寻宝雷达 %s 执行失败", task_id, exc_info=True)

    def _trending_due(self, now) -> bool:
        """到没到设定的落榜时刻（github.fetch_time，"HH:MM"；00:00 = 一起来就抓）。

        判定只看「现在 >= 今天的那个时刻」，不设一次性窗口——过了点而当天还没抓到
        （应用当时没开、或抓取失败正在退避），之后每轮检查都会补上，不用等第二天。
        """
        from .settings_contract import github_fetch_time
        hh, mm = _parse_hhmm(github_fetch_time(self.storage), 9, 0)
        return now >= now.replace(hour=hh, minute=mm, second=0, microsecond=0)

    def _trending_daily_fetch(self):
        """每天按设定时刻把各口径热榜落库一次——增量与排名变化都需要**连续的历史**。

        只靠用户打开页面抓取的话，「哪天没打开就哪天没数据」：上一期缺失时
        trending.attach_history 宁可不写增量也不假装是 0，排名类字段就整列空掉。
        开关与时刻都在「设置 → 报告与 AI → GitHub 热榜 AI」（auto_fetch / fetch_time）。
        防重两层：进程内按天打标；跨重启看当天缓存行在不在（用户自己打开过也算）。
        日期一律取 trending._today_str()——它就是缓存 key 的那份，别另算一个时区。
        """
        from . import trending
        from .settings_contract import github_auto_fetch
        today = trending._today_str()
        if today in self._trending_fired:
            return
        try:
            if not github_auto_fetch(self.storage):
                return
        except Exception:  # noqa: BLE001 - 读不到设置就不抓，更别把主循环带崩
            log.exception("读取 GitHub 热榜自动落库设置失败")
            return
        if not self._trending_due(datetime.datetime.now()):
            return
        if time.time() < self._trending_retry_at:
            return
        failed = []
        fresh_items = []
        for scope in trending.SCOPES:
            if self.storage.gh_trending_get(
                    trending.cache_key(today, scope)) is not None:
                continue
            # 页面可先展示上一期，调度器必须等当日结果再通知订阅、推进游标。
            out = trending.get_day(self.storage, scope, today, refresh=True)
            if out.get("ok") and not out.get("stale"):
                items = out.get("items") or []
                fresh_items.extend(items)
                log.info("热榜自动落库 scope=%s（%d 项）",
                         scope, len(items))
            else:
                failed.append(f"{scope}: {out.get('error') or '无数据'}")
        # 每日抓榜完成后，自动检查关键词订阅并推送桌面通知
        if fresh_items:
            try:
                from . import trending_extra
                hits = trending_extra.match_subscriptions(self.storage, fresh_items)
                if hits:
                    seen = set()
                    uniq = []
                    for it, kw in hits:
                        r = str(it.get("full_name") or "")
                        if r and r not in seen:
                            seen.add(r)
                            uniq.append(f"{r}（{kw}）")
                    if uniq:
                        preview = "、".join(uniq[:3]) + (f" 等 {len(uniq)} 个项目" if len(uniq) > 3 else "")
                        self.notifier.send_state(
                            {"name": "GitHub 热榜订阅命中", "id": None},
                            "remind",
                            preview,
                        )
            except Exception:
                log.warning("热榜订阅通知检查失败", exc_info=True)
        if failed:
            self._trending_retry_at = time.time() + self.TRENDING_RETRY_AFTER
            log.warning("热榜自动落库还有 %d 个口径没成功，%d 分钟后重试：%s",
                        len(failed), self.TRENDING_RETRY_AFTER // 60,
                        "；".join(failed)[:300])
        else:
            self._trending_fired.add(today)

    def _calendar_warmup(self):
        """日历节假日预热：启动即查本地库，没有数据的年份后台直接拉取。

        只拉「去年 + 今年」——**下一年不预取**（安排年底才发布，提前拉是白打接口）；
        已缓存年份在 ensure_year 里直接返回，零网络——所以这个周期任务
        绝不重复调用公共 API，失败也只是记日志。
        """
        try:
            from . import cal_tools
            y = datetime.date.today().year
            for year in (y - 1, y):
                r = cal_tools.ensure_year(self.storage, year)
                if r.get("error"):
                    log.warning("日历节假日预热 %d：%s", year, r["error"])
        except Exception:
            log.exception("日历节假日预热失败")

    def _check_countdown_reminders(self):
        """倒数日 / 纪念日到点提醒：触发日与剩余天数都走 vigil.countdowns（唯一口径）。

        纪念日按年循环，所以「已提醒」记的是**触发日**而不是条目本身——
        明年同一天会自然再提醒一次。推失败不打标记，下一轮（30 秒后）会重试。
        """
        try:
            today = datetime.date.today()
            hhmm = datetime.datetime.now().strftime("%H:%M")
            for cd in self.storage.due_countdown_reminders(today.isoformat(), hhmm):
                title = (cd.get("title") or "记念").strip()
                left = countdowns.days_left(cd.get("day"), cd.get("kind"), today)
                if cd.get("kind") == "anniversary":
                    when = f"今天是第 {left} 天" if left is not None else "今天"
                elif left is None:
                    when = "到日期了"
                elif left == 0:
                    when = "就是今天"
                elif left > 0:
                    when = f"还有 {left} 天"
                else:
                    when = f"已经过去 {abs(left)} 天"
                note = (cd.get("note") or "").strip()
                if note:
                    when = f"{when}；{note[:60]}"
                fake = {"name": title, "notify": {}}
                try:
                    results = self.notifier.send_state(fake, "countdown", when)
                    ok = any(r == "ok" for _, r in (results or []))
                    if results and not ok:
                        log.warning("倒数日提醒「%s」渠道均未成功：%s", title, results)
                    elif results:
                        self.storage.mark_countdown_reminded(cd["uid"], today.isoformat())
                except Exception:
                    log.exception("倒数日提醒发送失败：%s", title)
        except Exception:
            log.exception("倒数日提醒检查失败")

    def _check_todo_reminders(self):
        """待办到期提醒：到提醒时间的未完成项走全局通知渠道，**送达成功才**打已提醒标记。

        与倒数日（_check_countdown_reminders）同一口径：全渠道失败 / 发送抛异常 /
        一个渠道都没配（results 为空）一律不打标，留给下一轮（30 秒）重试——以前
        无条件 mark，渠道抖一下这条提醒就永远丢了。空渠道的取舍：重试是零噪音的
        （dispatch 没渠道直接返回空列表，不弹任何通知；「系统通知」面板是拉取式
        查询，也不会反复抖），代价是空渠道期间该条暂不进通知面板（面板认
        reminded=1）——渠道一通立刻补发并补进面板，提醒不会凭空消失。
        """
        try:
            now_ms = int(time.time() * 1000)
            for todo in self.storage.due_todo_reminders(now_ms):
                title = (todo.get("title") or "待办").strip()
                due = todo.get("due_at")
                if due and due < now_ms:
                    when = "已逾期，请尽快处理"
                elif due:
                    d = datetime.datetime.fromtimestamp(due / 1000)
                    when = f"截止时间 {d:%m-%d %H:%M}"
                else:
                    when = "到提醒时间了"
                notes = (todo.get("notes") or "").strip()
                if notes:
                    when = f"{when}；{notes[:80]}"
                # 通知标题带任务名（_compose 对 todo 事件会补「待办提醒」前缀）
                fake = {"name": title, "notify": {}}
                try:
                    results = self.notifier.send_state(fake, "todo", when)
                    ok = any(r == "ok" for _, r in (results or []))
                    if results and not ok:
                        log.warning("待办提醒「%s」渠道均未成功：%s", title, results)
                    elif results:
                        # 成功才打标（与倒数日同一分支形状）：失败/空渠道不标，
                        # 下一轮 30 秒还会再发
                        log.info("待办提醒已发送：%s", title)
                        self.storage.mark_todo_reminded(todo["id"])
                except Exception:
                    log.exception("待办提醒处理失败")
        except Exception:
            log.exception("待办提醒轮次失败")

    def _check_closeout_reminder(self):
        """可选的下班前今日收尾提醒：若开启 report.closeout_remind 且当天日报未保存，
        在有待整理收件或未完成今日待办时推送桌面卡片直达 #/?closeout=1。"""
        try:
            rcfg = self.storage.get_setting("report", {}) or {}
            if not isinstance(rcfg, dict) or not rcfg.get("closeout_remind"):
                return
            remind_time = str(rcfg.get("closeout_time") or "18:15").strip()
            now = time.localtime()
            if (now.tm_hour, now.tm_min, now.tm_sec) < _parse_hms(remind_time):
                return
            today = time.strftime("%Y-%m-%d", now)
            if today in self._closeout_fired:
                return
            if self.storage.get_report("daily", today):
                self._closeout_fired.add(today)
                return
            _, end_ms = self.storage.todo_day_bounds(today)
            pending_todos = len(self.storage.todos(view="today", day_end=end_ms, limit=50) or [])
            pending_inbox = len((self.storage.list_inbox_items("pending", "", 50, 0) or {}).get("items") or [])
            parts = []
            if pending_todos:
                parts.append(f"{pending_todos} 条今日待办未完")
            if pending_inbox:
                parts.append(f"{pending_inbox} 条收件待整理")
            body = "、".join(parts) + "，点此进入今日收尾整理日报" if parts else "点此一键汇总今天的工作并保存日报"
            self.notifier.send_state(
                {"name": "今日收尾提醒", "id": None},
                "remind",
                body,
                link="#/?closeout=1",
            )
            self._closeout_fired.add(today)
        except Exception as exc:
            log.debug("今日收尾提醒检查异常：%s", exc)

    def _check_devlog_reminder(self):
        """到点检查今天的开发日志：没写就提醒，开了自动生成则先落一份草稿。

        打标（_devlog_fired）在**活干完之后**：原来先打标再 generate，generate
        抛异常当天就永远不会再提醒（标已经打了，30 秒一轮只会看见标直接 return）。
        发送口径与待办/倒数日一致——有渠道送达才打标，全失败/没渠道留给下一轮。
        已知取舍：auto_generate 落了草稿后，下一轮会被「今天已有内容」短路，
        发送失败的重试只对「草稿还没落」的情况生效（草稿本身已经是提醒的产物）。
        """
        try:
            from . import devlog as devlog_mod
            cfg = devlog_mod.settings(self.storage)
            if not cfg["enabled"]:
                return
            now = time.localtime()
            if (now.tm_hour, now.tm_min, now.tm_sec) < _parse_hms(cfg["time"]):
                return
            today = time.strftime("%Y-%m-%d", now)
            if today in self._devlog_fired:
                return
            if not devlog_mod.is_empty(self.storage, today):
                return
            source = None
            if cfg["auto_generate"]:
                source = devlog_mod.generate(self.storage, today)["source"]
            body = ("已按今天的记录生成草稿，补充两句就能收工"
                    if source else "还没写今天的开发日志，抽两分钟记一笔")
            results = self.notifier.send_state(
                {"name": f"开发日志 · {today}", "notify": {}}, "remind", body)
            # 日志按结果措辞：没送达绝不写「已发送」（以前先写日志再看结果）
            if any(r == "ok" for _, r in (results or [])):
                log.info("开发日志提醒已发送（%s，自动生成=%s）", today, bool(source))
                self._devlog_fired.add(today)
            elif results:
                log.warning("开发日志提醒渠道均未成功（%s，不打标，下一轮重试）：%s",
                            today, results)
            else:
                log.warning("开发日志提醒未发送（%s，不打标，下一轮重试）："
                            "没有可用通知渠道", today)
        except Exception:
            log.exception("开发日志提醒检查失败")

    def _prune(self):
        self._last_prune = time.time()
        try:
            days = int(self.storage.get_setting("retention_days", 30) or 30)
            n = self.storage.prune_heartbeats(now_ms() - days * 86_400_000)
            if n:
                log.info("已清理 %s 条过期心跳（保留 %s 天）", n, days)
        except Exception:
            log.exception("心跳清理失败")

    # ---------- 云同步 / 周备份 ----------

    def submit_sync(self, kind: str) -> bool:
        """提交一轮同步（push/pull/downloads）到单飞线程。
        返回 False 表示同kind任务已在队列，不重复排队。"""
        with self._sync_lock:
            if kind in self._sync_pending:
                return False
            self._sync_pending.add(kind)
        self._sync_pool.submit(self._run_sync_job, kind)
        return True

    def kick_sync(self):
        """API 层通知（附件点击拉取等）：下个 tick 立刻做一次同步检查。"""
        self._last_sync_check = 0.0

    def _run_sync_job(self, kind: str):
        try:
            from . import sync as sync_mod
            sync_mod.run_once(self.storage, kind)
        except Exception as e:
            log.warning("同步任务 %s 失败：%s", kind, e)
        finally:
            with self._sync_lock:
                self._sync_pending.discard(kind)

    # 自动 push 的保底最小间隔（毫秒）：auto_sync_sec 再小，自动推送也至多
    # 每分钟一轮防抖；改动驱动的 push 与 pull 共用 auto_sync_sec 作为间隔
    # （见 _auto_sync_kinds），手动上传不受任何间隔限制
    AUTO_PUSH_GAP_MS = 60_000

    def _auto_sync_kinds(self) -> list:
        """自动同步决策（纯查询，不起线程/网络，可直测）：
        - push / pull 共用 auto_sync_sec 作为最小间隔（用户预期「自动同步
          间隔」管住所有自动同步——以前只管 pull，push 改动后 ~1 分钟就跑，
          设置 15 分钟也没用）；push 另有 60s 下限防抖，手动上传不受影响；
        - pull：距上次拉取动作（成功或尝试）超间隔——用
          max(last_pull_at, last_pull_attempt_at) 判定，失败的尝试
          也按设定间隔退避，不会每个心跳硬重试。
        返回待提交的 kind 列表。"""
        from . import sync as sync_mod
        if not sync_mod.auto_sync_on(self.storage):
            return []
        now = time.time() * 1000
        cfg = sync_mod.settings(self.storage)
        kinds = []

        def _ms(key):
            # sync_state 存的是字符串，容错解析（历史写入可能是浮点串）
            try:
                return int(float(self.storage.get_sync_state(key) or 0))
            except (TypeError, ValueError):
                return 0

        interval = max(self.AUTO_PUSH_GAP_MS,
                       int(cfg.get("auto_sync_sec") or 300) * 1000)
        if sync_mod.is_dirty(self.storage) \
                and now - _ms("last_push_at") >= interval:
            kinds.append("push")
        if now - max(_ms("last_pull_at"), _ms("last_pull_attempt_at")) >= interval:
            kinds.append("pull")
        return kinds

    def _check_sync(self):
        """每 30s 的同步收尾检查：
        1) 手动拉取合并进来的小图（missing）按策略补标 pending，别让它们永远躺着；
        2) 补拉队列有活（pending / 用户点了「拉取」的 requested）就跑下载队列；
        3) 开了自动同步：按 _auto_sync_kinds 的决策静默提交 push/pull
           （submit_sync 单飞去重，push/pull 在单线程池里串行）；
           提交 pull 前盖尝试时间戳，失败也按设定间隔退避。"""
        try:
            from . import sync as sync_mod
            if self.storage.blobs_missing(limit=1):
                cfg = sync_mod.settings(self.storage)
                ok, _err = sync_mod.cfg_ready(cfg)
                if ok:
                    sync_mod.enqueue_missing_downloads(self.storage, cfg)
            if self.storage.pending_download_blobs(limit=1) \
                    or self.storage.requested_download_blobs(limit=1):
                self.submit_sync("downloads")
            kinds = self._auto_sync_kinds()
            if "pull" in kinds:
                self.storage.set_sync_state(
                    "last_pull_attempt_at", time.time() * 1000)
            for kind in kinds:
                self.submit_sync(kind)
        except Exception:
            log.exception("同步检查失败")

    def _clean_media_scratch(self):
        from pathlib import Path
        from .settings_contract import images_view
        from .tools import image_workspace, media_scratch

        if str(self.storage.path) == ":memory:":
            return
        tmp = Path(self.storage.path).resolve().parent / "tmp"
        config = images_view(self.storage.get_setting("images"))
        root = image_workspace.configure(tmp / "image-work", config["draft_limit_gib"])
        image_workspace.cleanup(root)
        media_scratch.cleanup(tmp, self.storage.active_media_inputs(), self.storage.active_media_paths("audio"))

    def _memory_cleanup(self):
        """保留期清理：屏幕记忆（过期图片/帧行/孤儿 JPEG/活动区间）。"""
        try:
            from . import memory_tools
            out = memory_tools.cleanup(self.storage)
            if any(out.values()):
                log.info("屏幕记忆清理：%s", out)
        except Exception:
            log.exception("屏幕记忆清理失败")

    def _weekly_backup(self):
        """每周将主数据库备份到 <data_dir>/backups/，保留最新 1 份。
        同步冲突/误删的最后一道兜底——一行几十字节的墓碑换不来这个安心。"""
        try:
            from .data_snapshots import scheduled_backup
            backup = scheduled_backup(self.storage)
            if backup is not None:
                log.info("已创建每周备份 %s", backup.name)
        except Exception:
            log.exception("每周备份失败")

    # ---------- 日报定时任务 ----------

    def _sync_report_projects(self):
        """收集所有活跃项目的新 git 提交。"""
        try:
            from . import reports
            for name, added, err in reports.sync_all(self.storage):
                if err:
                    log.warning("项目 %s 提交收集失败：%s", name, err)
                elif added:
                    log.info("项目 %s 收集 %s 条新提交", name, added)
                    self.fire_event("git.commit", {"project": name, "added": added})
        except Exception:
            log.exception("Git 提交收集异常")

    def _auto_generate_reports(self):
        """到达配置时刻自动生成日报/周/月/季/年报告（可配置邮件发送）。"""
        from .report_auto import auto_generate_reports
        auto_generate_reports(
            self.storage, self._report_fired, _parse_hhmm,
            self._mail_already_sent, self._mark_mail_sent,
            self._send_report_email)

    def _mail_key(self, kind: str, period: str) -> str:
        return f"{kind}:{period}"

    def _mail_flags(self) -> dict:
        flags = self.storage.get_setting("report_mail_fired", {})
        return flags if isinstance(flags, dict) else {}

    def _mail_already_sent(self, kind: str, period: str) -> bool:
        """发信去重写进设置：进程重启（自动升级、换数据目录）不该重寄同一封信。"""
        return bool(self._mail_flags().get(self._mail_key(kind, period)))

    def _mark_mail_sent(self, kind: str, period: str):
        flags = self._mail_flags()
        flags[self._mail_key(kind, period)] = now_ms()
        # 只留最近 20 条，防这个键无限膨胀
        self.storage.set_setting(
            "report_mail_fired",
            dict(sorted(flags.items(), key=lambda kv: kv[1])[-20:]))

    def _send_report_email(self, kind: str, period: str):
        try:
            from . import reports
            rep = self.storage.get_report(kind, period)
            if not rep:
                return
            from . import report_period
            title = f"工作{report_period.kind_label(kind)}"
            period_text = (period if kind == "daily"
                           else report_period.period_title(kind, period))
            subject = f"【日迹 {title}】{period_text}"
            res = self.notifier.send_custom(subject, rep["content_md"],
                                            reports.report_email_html(kind, rep["content_md"]))
            log.info("%s邮件发送：%s", title, res)
        except Exception:
            log.exception("报告邮件发送失败")

    # ---------- 执行检查 ----------

    def _queue_probe(self, mid: int, rt: Runtime, now: float):
        """调用方持有 _lock。同一目标只允许一次排队或探测。"""
        self._inflight.add(mid)
        rt.queued_at = now
        try:
            self._probe_pool.submit(self._run_check, mid, rt)
        except RuntimeError:
            self._inflight.discard(mid)
            rt.queued_at = None
            return False
        rt.next_run = now + _interval_of(self.monitors[mid])
        return True

    def _run_check(self, monitor_id: int, scheduled: Runtime):
        try:
            with self._lock:
                if self.runtime.get(monitor_id) is not scheduled or self.stop_event.is_set():
                    return
                mon = self.monitors[monitor_id]
            try:
                result = checker.check(mon)
            except Exception as e:
                log.exception("监控 %s 探测异常", monitor_id)
                result = checker.CheckResult(False, "down", 0, f"检查器异常：{type(e).__name__}")
            if not self.stop_event.is_set():
                self.apply_result(mon, result, scheduled)
        except Exception:
            log.exception("监控 %s 检查结果处理失败", monitor_id)
        finally:
            with self._lock:
                scheduled.queued_at = None
                self._inflight.discard(monitor_id)

    def apply_result(self, mon: dict, result: checker.CheckResult, scheduled: Runtime = None):
        """心跳、证书和故障在同一个事务中提交。发通知时不占用锁。"""
        mid = mon["id"]
        t = now_ms()
        event = duration = None
        active = mon.get("active")
        hb = {"up": STATUS_UP, "degraded": STATUS_DEGRADED}.get(result.status, STATUS_DOWN)
        # WHOIS 限流时没有取得有效期，不能据此关闭一个真实的域名故障。
        inconclusive = mon["type"] == "domain" and result.ok and not result.info.get("domain")
        with self._lock:
            rt = self.runtime.get(mid)
            if rt is None or (scheduled is not None and scheduled is not rt):
                return
            state, fails = rt.state, rt.fails
            with self.storage.transaction():
                if self.storage.get_monitor(mid) != mon:
                    return  # 暂停、删除或编辑已提交，调度器缓存尚未刷新
                self.storage.insert_heartbeat(mid, t, hb, result.latency_ms,
                                              result.message[:500], result.info)
                if result.info:
                    self.storage.observe_expiry(mon, t, result.info)
                if active and inconclusive:
                    if state != "down":
                        state = "degraded"
                elif active and result.ok:
                    state, fails = result.status, 0
                    if rt.state == "down":
                        duration = self.storage.close_incidents(mid, t)
                        if duration is not None:
                            event = "up"
                elif active:
                    fails += 1
                    if fails >= _retries_of(mon) and state != "down":
                        state = "down"
                        self.storage.open_incident(mid, t, result.message[:500])
                        event = "down"

            rt.state, rt.fails = state, fails
            rt.tls_error_host = result.info.get("tls_error_host")
            rt.last_check = t
            rt.latency = result.latency_ms
            rt.message = result.message
            rt.queued_at = None
            retry = mon["config"].get("retry_interval", 0)
            if active and not result.ok and state != "down" and retry:
                rt.next_run = min(rt.next_run, time.time() + max(5, float(retry)))

        if event:
            self._notify(mon, event, result.message, duration)
            if event in ("down", "up"):
                self.fire_event(f"monitor.{event}", {
                    "monitor_id": mon.get("id"),
                    "name": mon.get("name") or mon.get("target") or "",
                    "target": mon.get("target") or "",
                    "type": mon.get("type") or "",
                    "message": result.message or "",
                    "latency_ms": result.latency_ms,
                    "duration_ms": duration,
                })
        # HTTP 5xx 也可能已完成 TLS 握手。
        if active and mon.get("notify") and (result.ok or result.info.get("cert")):
            self._maybe_notify_expiry(mon, result.info)

    def _notify(self, mon: dict, event: str, message: str, duration_ms):
        if not mon.get("notify"):
            return
        mute_until = int((mon.get("config") or {}).get("mute_until") or 0)
        if mute_until and mute_until > now_ms():
            return
        if self._notice_pool is None:
            self._deliver_notice(mon, event, message, duration_ms)
        elif not self.stop_event.is_set():
            self._notice_pool.submit(self._deliver_notice, mon, event, message, duration_ms)

    def _deliver_notice(self, mon, event, message, duration_ms):
        try:
            self.notifier.send_state(mon, event, message, duration_ms)
        except Exception:
            log.exception("通知发送失败")

    # ---------- 证书 / 域名到期 ----------

    EXPIRY_HARD_STAGE = 7  # 距到期 7 天内再提醒一次

    def _maybe_notify_expiry(self, mon: dict, info):
        """证书/域名临期提醒：每个到期日、每个档位只发一次。

        两个档位：用户设的 warn_days（默认 30）和 7 天。到期日一变（续费或续
        签成功）就重新开始计算——否则同一张证书续过一次，明年就永久静音了。
        """
        if not isinstance(info, dict):
            return
        warn_days = _warn_days_of(mon)
        stages = {warn_days}
        if warn_days > self.EXPIRY_HARD_STAGE:
            stages.add(float(self.EXPIRY_HARD_STAGE))
        stages = sorted(stages)   # 升序：先命中更紧急的档
        for kind in ("cert", "domain"):
            data = info.get(kind)
            if not isinstance(data, dict):
                continue
            try:
                expire_at = int(data.get("expire_at") or 0)
                days = float(data.get("days"))
            except (TypeError, ValueError):
                continue
            if not expire_at:
                continue
            stage = next((s for s in stages if days <= s), 0)
            if not stage or not self._claim_expiry(mon["id"], kind, expire_at, stage):
                continue
            expiry_msg = self._expiry_text(kind, data, days, expire_at)
            self._notify(mon, "expiry", expiry_msg, None)
            self.fire_event("monitor.expiry", {
                "monitor_id": mon.get("id"),
                "name": mon.get("name") or mon.get("target") or "",
                "target": mon.get("target") or "",
                "kind": kind,
                "days": round(days, 1),
                "message": expiry_msg,
            })

    def _claim_expiry(self, monitor_id: int, kind: str, expire_at: int, stage: float) -> bool:
        """占位：这次该不该发。True 表示这个档位还没发过。"""
        key = f"{kind}:{monitor_id}"
        with self._lock:
            prev = self._expiry.get(key) or {}
            if int(prev.get("exp") or 0) == expire_at and stage >= float(prev.get("stage") or 0):
                return False   # 同一到期日的同一档（或更宽松的档）已经发过
            self._expiry[key] = {"exp": expire_at, "stage": stage}
            snapshot = dict(self._expiry)
        if len(snapshot) > 200:   # 只留最近 200 条，防这个键无限膨胀
            keep = sorted(snapshot.items(), key=lambda kv: int(kv[1].get("exp") or 0))[-200:]
            snapshot = dict(keep)
        try:
            self.storage.set_setting("expiry_fired", snapshot)
        except Exception:
            log.exception("记录到期提醒状态失败（下次可能重复提醒）")
        return True

    @staticmethod
    def _expiry_text(kind: str, data: dict, days: float, expire_at: int) -> str:
        day = time.strftime("%Y-%m-%d", time.localtime(expire_at / 1000))
        if kind == "cert":
            return f"TLS 证书将于 {day} 到期（还剩 {days:.0f} 天），记得续期"
        registrar = str(data.get("registrar") or "").strip()
        tail = f"（注册商：{registrar}）" if registrar else ""
        return f"域名将于 {day} 到期（还剩 {days:.0f} 天），记得续费{tail}"

    # ---------- 证书续期 ----------

    RENEW_TIMEOUT = 180

    def run_renew(self, monitor_id: int) -> dict:
        """执行该监控配置的续期命令，返回 {ok, code, output, duration_ms}。

        命令由用户自己填（如 certbot renew --deploy-hook "nginx -s reload"）；
        同一监控同时只允许一个续期进程——续期脚本常要 reload web server，
        并发跑会互相踩。失败不抛异常：输出要原样带回界面给用户看。
        """
        with self._lock:
            mon = self.monitors.get(monitor_id)
            if mon is None:
                return {"error": "监控不存在或尚未加载"}
            cmd = str((mon.get("config") or {}).get("renew_cmd") or "").strip()
            if not cmd:
                return {"error": "该监控还没配置续期命令，先到「编辑 → 高级选项」里填写"}
            if monitor_id in self._renewing:
                return {"error": "上一次续期还在执行中，等它结束再试"}
            self._renewing.add(monitor_id)
        start = time.perf_counter()
        try:
            code, output = self._exec_shell(cmd, self.RENEW_TIMEOUT)
        finally:
            with self._lock:
                self._renewing.discard(monitor_id)
        duration = int((time.perf_counter() - start) * 1000)
        log.info("续期命令结束 monitor=%s 退出码=%s 用时=%sms", monitor_id, code, duration)
        if code == 0:
            # 续完立刻探一次，把新的到期日刷到界面上（异步，不等它跑完）
            self.force_check(monitor_id)
        return {"ok": code == 0, "code": code, "output": output, "duration_ms": duration}

    @staticmethod
    def _exec_shell(cmd: str, timeout: int) -> tuple:
        """跑一条 shell 命令，超时连子进程树一起杀。返回 (退出码, 尾部输出)。"""
        # 平台差异收进参数表、只留一个 spawn 点：Windows 必须戴 CREATE_NO_WINDOW
        # （否则打包版每跑一次续期命令就闪一次黑框），POSIX 没这个参数，改用独立
        # 进程组——超时时才能把 shell 及其子进程一起收掉。拆成两个 Popen 会让
        # tests/test_auto_engine 的控制台守卫只看到 POSIX 分支、判成漏戴帽子。
        spawn_kw = ({"creationflags": 0x08000000} if os.name == "nt"
                    else {"start_new_session": True})
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **spawn_kw)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc.pid)
            try:
                out, _ = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out = b""
            return -1, _clip_output(_decode_output(out) +
                                    f"\n[超时] 超过 {timeout} 秒未结束，已终止进程")
        return proc.returncode, _clip_output(_decode_output(out))

    # ---------- 对外查询 / 操作 ----------

    def get_state(self, monitor_id: int) -> dict:
        with self._lock:
            rt = self.runtime.get(monitor_id)
            if rt is None:
                return {"state": "pending", "latency": None, "last_check": 0, "message": "", "fails": 0}
            mon = self.monitors[monitor_id]
            timeout = checker._num(mon["config"].get("timeout"), 10, 1, 300)
            # 慢探测可能超过原定周期，刚返回的新结果仍然有效。
            due = rt.queued_at if rt.queued_at is not None else rt.next_run
            deadline = max(due, rt.last_check / 1000) + timeout + 5
            delayed = rt.state != "paused" and time.time() > deadline
            state = rt.state
            if state not in ("down", "paused"):
                if delayed:
                    state = "stale"
                elif rt.fails:
                    state = "retrying"
            return {"state": state, "latency": rt.latency, "last_check": rt.last_check,
                    "message": rt.message, "fails": rt.fails, "tls_error_host": rt.tls_error_host,
                    "checking": rt.queued_at is not None, "delayed": delayed,
                    "next_check": int(rt.next_run * 1000) if mon["active"] else None}

    def force_check(self, monitor_id: int) -> bool:
        """手动检查与定时检查共享队列。暂停期间手动检查只记录探测结果。"""
        with self._lock:
            rt = self.runtime.get(monitor_id)
            if rt is None or monitor_id in self._inflight or self.stop_event.is_set():
                return False
            return self._queue_probe(monitor_id, rt, time.time())

    def dry_check(self, mtype: str, target: str, config: dict) -> checker.CheckResult:
        """只做一次探测，不落库、不通知（"测试"按钮用）。"""
        mon = {"id": 0, "name": "test", "type": mtype, "target": target,
               "config": config or {}, "notify": False, "active": True}
        return checker.check(mon)
