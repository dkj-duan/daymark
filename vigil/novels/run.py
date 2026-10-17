"""目标驱动续写引擎：把「写完这一卷」交给它——tick 循环 + 断点续跑 + 走停策略。

与批量（按章号范围跑完即止）不同，run 是**目标驱动**：
- 逐章走 novels_flow.run_chapter_flow 完整闭环（细纲质检→正文→评审修稿→润色→存档）；
- 每章后自查自愈（填坑排期 / 细纲跑道补位），cursor 持久化到 novel_runs，断点可续；
- 「走走停停」在关键节点停下等人：卷末复盘点（顺手跑全书审读）、单次额度用满、
  连续失败熔断、用户叫停——说「继续」就从断点接着跑；
- 结局纪律由写正文提示词保证（非末章禁止结局化收束）。

设计红线：引擎**只写正文与既有闭环的产物**，不做破坏性操作（删章/改设定要人确认，
那是 replan/会话智能体的事）。
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("vigil.novel_run")

# 运行态注册表：内存只放停止旗 / 线程 / 进度镜像（job dict，供 UI 轮询）；
# 真正的任务状态在 novel_runs 表——进程重启后可从 cursor 续跑。
_RUNS: dict = {}


def _state(novel_uid: str) -> dict:
    return _RUNS.setdefault(novel_uid, {"stop": False, "thread": None,
                                        "job": None, "run_id": 0})


def is_running(novel_uid: str) -> bool:
    st = _RUNS.get(novel_uid) or {}
    t = st.get("thread")
    return bool(t and t.is_alive())


# ---------- 占用登记：这本书在忙什么（互斥的唯一真相） ----------
# 以前批量/整书生成查 `_novel_batch_jobs`、续写查 `is_running()`，两张表互相
# 看不见：会话里让智能体开「自动续写」后再点「批量生成」，两个线程会写同一批
# 章（重复烧额度 + 正文互相覆盖）。现在统一登记到这里，两边都认。
_CLAIM_LOCK = threading.Lock()
_CLAIM: dict = {}
CLAIM_RUN = "自动续写"


def claim(novel_uid: str, who: str) -> str:
    """原子占用这本书。返回 '' 表示占上了；否则返回当前占用者描述。"""
    with _CLAIM_LOCK:
        cur = _CLAIM.get(novel_uid)
        if cur:
            return cur
        _CLAIM[novel_uid] = who
        return ""


def release(novel_uid: str) -> None:
    """释放占用（任何路径都要走到，否则这本书的 AI 入口会被永久挡）。"""
    with _CLAIM_LOCK:
        _CLAIM.pop(novel_uid, None)


def busy(novel_uid: str) -> str:
    """当前占用者描述；空串＝空闲。"""
    return _CLAIM.get(novel_uid) or ""


def progress(novel_uid: str) -> dict | None:
    """进度镜像（api 轮询用）；没跑过返回 None。"""
    return (_RUNS.get(novel_uid) or {}).get("job")


def start(storage, novel_uid: str, cfg: dict, scene=None, *, goal: str = "",
          volume_idx: int = 0, max_chapters: int = 5, job=None,
          claimed: bool = False) -> dict:
    """开跑：建 run 行 + 起后台线程。同一本书同时只跑一个续写任务。

    claimed=True 表示调用方已 `claim()` 占好位（api 层要把占位和任务镜像
    登记原子完成，得自己先占）——本函数不再 claim/release，失败分支由调用方
    释放**它自己**的占用。谁占的位谁负责放：占位与释放不是同一个所有者时，
    失败方会把胜者的占用/镜像一起清掉（2026-10 双击起跑踩过：互斥失效 +
    正在跑的任务 batch-status 404）。
    """
    if is_running(novel_uid):
        raise RuntimeError("这本书已有续写任务在跑")
    owned = not claimed    # 本函数自己占的位才由本函数释放（别动别人的）
    if owned:
        cur = claim(novel_uid, CLAIM_RUN)
        if cur:
            raise RuntimeError(f"这本书已有任务在跑（{cur}）——先等它跑完或叫停")
    try:
        run = storage.add_run(novel_uid, goal=goal, volume_idx=volume_idx,
                              max_chapters=max_chapters)
    except Exception:
        if owned:
            release(novel_uid)      # 建行失败别把书锁死
        raise
    st = _state(novel_uid)
    st["stop"] = False
    # 进度镜像：调用方没给 job（智能体用 auto_write 工具起跑就是这样）也要有地方写，
    # 否则 /api/novels/<uid>/run 的 live 全空、前端看不出它在写第几章
    st["job"] = job if isinstance(job, dict) else {}
    st["run_id"] = run["id"]
    t = threading.Thread(target=_loop,
                         args=(storage, novel_uid, run["id"], cfg, scene),
                         name=f"novel-run-{novel_uid[:6]}", daemon=True)
    st["thread"] = t
    try:
        t.start()
    except Exception:
        if owned:
            release(novel_uid)   # 线程起不来就没有 _loop 收尾释放，占位必须还
        raise
    log.info("续写任务开跑 run=%s novel=%s 目标=%s 卷=%s 限额=%s",
             run["id"], novel_uid[:8], goal or "（推进即可）",
             volume_idx or "不限", max_chapters or "不设限")
    return run


def resume(storage, novel_uid: str, cfg: dict, scene=None, *,
           max_chapters: int = 5, job=None) -> dict:
    """断点续跑：从最近一条未完 run 的 cursor 接着跑（进程重启后用）。"""
    run = storage.latest_run(novel_uid)
    if run and run.get("status") == "running" and not is_running(novel_uid):
        # 表里还在跑但线程没了 = 上次进程中断：就地落成 paused，别假装在跑
        storage.update_run(run["id"], status="paused",
                           stop_reason="进程中断，已从断点就绪")
        run = storage.get_run(run["id"])
    return start(storage, novel_uid, cfg, scene,
                 goal=(run or {}).get("goal") or "",
                 volume_idx=int((run or {}).get("volume_idx") or 0),
                 max_chapters=max_chapters, job=job)


def stop(novel_uid: str, reason: str = "用户叫停") -> bool:
    """叫停：当前章收尾后停（不撕烂正在写的章）。没在跑返回 False。"""
    st = _RUNS.get(novel_uid)
    if not st or not is_running(novel_uid):
        return False
    st["stop"] = True
    st["stop_reason"] = reason
    return True


class _RunReporter:
    """run 的进度出口：镜像进 job dict（UI 轮询），停止旗接 run 自己的。"""

    def __init__(self, job, st):
        self.job = job
        self.st = st

    def _put(self, **kw):
        if isinstance(self.job, dict):
            self.job.update(kw)

    def phase(self, label):
        self._put(phase=label, live=None)

    def live(self, label, text="", reasoning=""):
        if text:
            self._put(chars=len(text))
        self._put(live={"label": label, "text": (text or "")[-1600:],
                        "reasoning": (reasoning or "")[-1400:]})

    def done_msg(self, label, text):
        self._put(live=None)
        if isinstance(self.job, dict):
            msgs = (self.job.get("messages") or [])[-7:]
            msgs.append({"label": label, "text": (text or "")[-1600:],
                         "reasoning": ""})
            self._put(messages=msgs)

    def issue(self, item):
        if isinstance(self.job, dict):
            issues = self.job.get("issues") or []
            issues.append({k: item.get(k) for k in ("type", "detail", "quote")})
            self._put(issues=issues)

    def stopped(self):
        # run 自己的停止旗 + UI 批停旗（batch-stop 走 job["stop"]）都要认
        return bool(self.st.get("stop")
                    or (isinstance(self.job, dict) and self.job.get("stop")))


def _has_must_pay(storage, novel_uid: str) -> bool:
    from .. import novels as nm
    return nm.has_must_pay(storage, novel_uid)


def _finish(storage, run_id: int, st: dict, status: str, reason: str) -> None:
    storage.update_run(run_id, status=status, stop_reason=reason)
    job = st.get("job")
    if isinstance(job, dict):
        job.update({"running": False, "done": True, "phase": "",
                    "error": reason if status == "error" else None,
                    "stop_reason": reason})
    log.info("续写任务结束 run=%s status=%s：%s", run_id, status, reason)


def _loop(storage, novel_uid: str, run_id: int, cfg: dict, scene) -> None:
    """续写循环外壳：不论怎么退出都要释放占用登记，别把书锁死。"""
    try:
        _loop_inner(storage, novel_uid, run_id, cfg, scene)
    finally:
        release(novel_uid)


def _loop_inner(storage, novel_uid: str, run_id: int, cfg: dict, scene) -> None:
    from .. import novels as nm
    from . import flow as novels_flow

    st = _state(novel_uid)
    job = st.get("job") if isinstance(st.get("job"), dict) else None
    fails = 0
    try:
        while not st.get("stop"):
            run = storage.get_run(run_id) or {}
            if run.get("status") != "running":
                break
            vidx = int(run.get("volume_idx") or 0)
            max_ch = int(run.get("max_chapters") or 0)
            rows = storage.list_chapters(novel_uid, with_body=False)
            scope = [r for r in rows
                     if not vidx or int(r.get("volume_idx") or 0) == vidx]
            todo = [r for r in scope if not (r.get("word_count") or 0)]
            done_n = len(scope) - len(todo)

            if not todo:
                # 无章可写：还有必收伏笔 → 跑道补位接着写；否则目标达成
                if _has_must_pay(storage, novel_uid):
                    made = nm.ensure_outline_runway(storage, novel_uid)
                    if made:
                        log.info("续写补位：%s", "、".join(made))
                        continue
                _finish(storage, run_id, st, "done",
                        "目标达成：范围内章节写完，必收伏笔已清")
                return

            if max_ch and int((run.get("stats") or {}).get("chapters_done")
                              or 0) >= max_ch:
                _finish(storage, run_id, st, "paused",
                        f"本轮额度用满（{max_ch} 章），说「继续」从断点接着跑")
                return

            ch = todo[0]
            title = ch.get("title") or f"第{done_n + 1}章"
            if job is not None:
                job.update({"current_id": ch["id"], "current_title": title,
                            "total": max_ch or len(scope), "done_ch": done_n,
                            "running": True, "done": False, "error": None})
            try:
                out = novels_flow.run_chapter_flow(
                    storage, novel_uid, ch["id"], cfg, scene,
                    reporter=_RunReporter(job, st))
                if out.get("stopped"):
                    _finish(storage, run_id, st, "stopped",
                            st.get("stop_reason") or "用户叫停")
                    return
                if out.get("error"):
                    fails += 1
                else:
                    fails = 0
            except Exception as e:   # noqa: BLE001 - 单章失败不炸整跑
                log.exception("续写章节失败 run=%s chapter=%s", run_id, ch["id"])
                fails += 1
                out = {"error": str(e)}
            if fails >= 2:
                _finish(storage, run_id, st, "error",
                        f"连续 {fails} 章失败，已停（最近错误：{out.get('error')}）")
                return

            # checkpoint：每章落一次，进程断了也从这续
            done_n += 1
            stats = dict(run.get("stats") or {})
            stats["chapters_done"] = int(stats.get("chapters_done") or 0) + 1
            if out.get("issues"):
                stats["issues"] = (int(stats.get("issues") or 0)
                                   + len(out.get("issues") or []))
            storage.update_run(run_id, cursor=done_n, stats=stats)

            # —— 走停策略 ——
            remain = [r for r in scope if not (r.get("word_count") or 0)]
            if vidx and not remain:
                # 卷末复盘点：顺手跑一次全书审读，报告落库随停因带出
                review_note = ""
                try:
                    r = novels_flow.run_generation_action(
                        storage, novel_uid, "book_review", {}, cfg, scene)
                    review_note = f"；{r.get('summary') or ''}"
                    stats["review"] = r.get("summary") or ""
                    storage.update_run(run_id, stats=stats)
                except Exception:   # noqa: BLE001 - 审读失败不挡收尾
                    log.exception("卷末全书审读失败 run=%s", run_id)
                _finish(storage, run_id, st, "done",
                        f"本卷写完——卷末复盘点{review_note}："
                        f"可跑结构复盘/继续下一卷")
                return
    except Exception as e:   # noqa: BLE001 - 引擎兜底
        log.exception("续写引擎异常 run=%s", run_id)
        _finish(storage, run_id, st, "error", f"引擎异常：{e}")
        return
    # while 被 stop 旗打断
    if st.get("stop"):
        _finish(storage, run_id, st, "stopped",
                st.get("stop_reason") or "用户叫停")
