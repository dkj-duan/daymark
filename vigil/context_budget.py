"""会话上下文预算与自动压缩（全仓唯一实现）。

## 职责

带会话记忆的 AI 链（SSH AI / 自动化编排 / 报告精修）每轮都要把之前的对话
一起发过去。对话一长，两件事同时发生：请求撞模型的上下文上限报 400，以及账单上躺着
一份没人再看的重复历史。本模块做四件事：

1. `estimate_tokens(text)` —— 不用任何分词库，按 UTF-8 字节长度粗估 token（汉字
   1 字 ≈ 1 token，其余 4 字符 ≈ 1 token）；估算一律偏保守，宁可早压一点。
2. `budget_for(storage)` —— 从「设置 → AI 设置」的 llm 域读出窗口与压缩临界。
3. `fit_history(...)` —— 越过临界就把**最早**的若干轮折成一段中文摘要，返回
   `(保留的近期消息, 摘要文本)`；摘要由调用方拼进 system 继续带着走。
4. 窗口硬闸 —— 压完仍超「模型上下文窗口」就继续从最早端丢到装得下（记 WARNING）：
   发出去必然 400 的请求没有意义，宁可不记事也别炸整轮。

两个设置都留 0 时一条也不做，行为与没有这个设置时完全一致。

## 为什么摘要拼进 system，而不是当一条历史消息插进列表

各家 OpenAI 兼容接口对「消息序列中间的 system」支持不一致（有的直接忽略），而
system 头部是每轮必发的位置——摘要放那儿，四条链的写法还能完全一致。

## 滚动摘要与 memo

每轮都从头重写摘要既慢又贵，所以做一层**进程内 memo**：记住「这个会话的前 N 条
已经被压成这段摘要」，下一轮只把新滑出去的那几轮和旧摘要合并。memo 的键带了指纹
校验（前 N 条的内容哈希），会话被改写或清空就自动失效重算。

memo 是**派生缓存**，不是数据：重启就没了，代价是重新压一次，用户的东西一条不丢。
所以这里不建表、不动 storage——摘要永远可以从会话历史重算出来。

## 依赖方向

只向上用 `reports.llm_call` 发摘要请求、读 `settings_contract` 的设置；不引用
`api/`、`storage/`、`desktop/`。压缩调用失败即降级为「按预算丢弃最早轮次」并写
WARNING 日志——长会话宁可少记点事，也别把整轮请求炸掉。
"""
from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict

log = logging.getLogger("vigil.context")

# compress_at 留 0 时的自动临界：窗口的八成——「临界」要压在第 400 报错之前，
# 但也不能太早（过早就把用户刚说过的话压没了）。
AUTO_RATIO = 0.8
# 临界点之上留给「近期原文」的份额：其余名额让给摘要与本轮输入、模型回复。
KEEP_RATIO = 0.6
MIN_KEEP_TAIL = 2          # 再挤也必须原样保留的最近条数
MSG_OVERHEAD = 8           # role / 分隔符之类的固定开销
SUMMARIZE_INPUT_MAX = 60000  # 一次摘要请求最多喂多少字符（超了分块滚动）
SUMMARIZE_LINE_MAX = 2000    # 单条消息进摘要稿的截断长度
SUMMARY_OUTPUT_TOKENS = 1200  # 摘要的输出额度（400 字量级，留一倍余量）
SUMMARY_MAX_CHARS = 3000     # 摘要本身长度上限（摘要不该变成第二个历史）
MEMO_MAX = 64

SUMMARIZER_PROMPT = (
    "你是会话压缩器。把给定的多轮对话压成一段中文「此前对话摘要」，"
    "它将成为后续对话的唯一历史上下文。\n"
    "要求：\n"
    "1. 只写对话里确实出现过的事实，**不得虚构、不得推测补充**；\n"
    "2. 必须保留：用户的目标与硬性约束、已经确认的决定、正在进行中的任务及其状态、"
    "涉及的名称/路径/表名/参数等关键标识、尚未解决的问题；\n"
    "3. 丢了会让后续对话接不上的信息一律保留；寒暄、重复表述、过程性废话可以删；\n"
    "4. 输出纯文本要点，不要开场白与结尾语，总长不超过 400 字；\n"
    "5. 若给了「已有摘要」，把它与新对话合并成一份，冲突处以新对话为准。"
)

_MEMO: "OrderedDict[str, dict]" = OrderedDict()
_MEMO_LOCK = threading.Lock()


def estimate_tokens(text) -> int:
    """粗估 token 数：汉字 1 字 ≈ 1 token，其余 4 字符 ≈ 1 token。

    走 UTF-8 字节长度做代理（CJK 一字 3 字节、ASCII 1 字节），两次 C 级运算就够——
    长会话几 MB 文本每轮都要算，逐字符判断会慢到能感知。
    """
    t = str(text or "")
    if not t:
        return 0
    chars = len(t)
    extra = len(t.encode("utf-8", "ignore")) - chars
    cjk = max(0, extra // 2)          # 三字节字符每个多出 2 字节
    other = chars - cjk
    return cjk + (other + 3) // 4


def msg_tokens(msg: dict) -> int:
    """一条消息占多少 token（带思考回传的链要把 reasoning 也算进去）。"""
    if not isinstance(msg, dict):
        return MSG_OVERHEAD
    return (estimate_tokens(msg.get("content"))
            + estimate_tokens(msg.get("reasoning")
                             or msg.get("reasoning_content"))
            + MSG_OVERHEAD)


def budget_for(storage, cfg: dict | None = None) -> dict:
    """会话上下文预算（显式设置优先，否则用所选模型登记的窗口）。

    两个值都是 0 = 不压缩，行为与没有这个设置时完全一致；只填窗口不填临界时，
    临界按窗口的 `AUTO_RATIO` 取。`storage` 为 None（调用方手里没有设置，如
    devlog 的单次润色）也返回全 0。
    """
    if storage is None:
        return {"max_context": 0, "compress_at": 0, "enabled": False}
    from .settings_contract import context_settings
    raw = context_settings(storage)
    window = int(raw.get("max_context") or 0)
    if not window:
        try:
            window = max(0, int((cfg or {}).get("model_context_tokens") or 0))
        except (TypeError, ValueError):
            log.warning("模型上下文窗口元数据无效，按未设置处理")
    at = int(raw.get("compress_at") or 0)
    if not at and window:
        at = int(window * AUTO_RATIO)
    return {"max_context": window, "compress_at": at, "enabled": at > 0}


def summary_block(summary: str) -> str:
    """摘要拼进 system 的统一写法（四条链共用一份措辞）。"""
    text = str(summary or "").strip()
    if not text:
        return ""
    return "\n\n【此前对话摘要】\n" + text


def _trim_to_window(msgs: list, *, head: int, window: int, tag: str) -> list:
    """硬闸：整包仍超「模型上下文窗口」就从最早的一条起丢，直到装得下。

    摘要只解决「越过临界就提前压」；万一保留的尾块本身就超窗口（超大屏输出、
    整章正文塞进对话），继续发出去只会换一个 400。这里丢的是**最早**的，且
    一律记 WARNING——丢内容可比报错更需要留痕，绝不允许静默。
    """
    if window <= 0 or not msgs:
        return msgs
    sizes = [msg_tokens(m) for m in msgs]
    total = sum(sizes) + head
    if total <= window:
        return msgs
    floor = min(MIN_KEEP_TAIL, len(msgs))
    cut = 0
    # 先只丢「保底之外」的，丢完还不够再连保底一起丢——剩最后一条也比报错强
    while cut < len(msgs) - floor and total > window:
        total -= sizes[cut]
        cut += 1
    while cut < len(msgs) - 1 and total > window:
        total -= sizes[cut]
        cut += 1
    log.warning("%s超窗口：整包 %d token > 窗口 %d，丢弃最早 %d 条（剩 %d 条 / %d token）",
                tag, sum(sizes) + head, window, cut, len(msgs) - cut, total)
    return msgs[cut:]


def fit_history(history, *, cfg: dict, storage=None, overhead_tokens: int = 0,
                cache_key: str = "", tag: str = "会话") -> tuple[list, str]:
    """把会话历史压进预算：返回 `(保留的近期消息, 摘要)`。

    - 未启用（没 storage / 两个值都 0）/ 没超临界 → 原样返回、摘要空串
      （默认零行为变化）；
    - 超临界 → 从最近一条往前留出 `KEEP_RATIO` 份额的原文，更早的折成摘要；
      摘要失败就退回纯截断（记 WARNING，不静默）；
    - 压完仍超「上下文窗口」→ `_trim_to_window` 再从最早端丢到装得下；
    - `overhead_tokens` 是本轮固定开销（system 头、终端屏幕输出、报告全文等），
      算进来才真能挡住「历史没到临界但整包已经超限」。
    - `cache_key` 给了才做滚动 memo（SSH 用主机+会话、
      编排用 `auto:<会话id>`、报告精修用 `report:<类型>:<日期>`）。
    """
    msgs = [m for m in (history or []) if isinstance(m, dict)]
    if not msgs:
        return msgs, ""
    budget = budget_for(storage, cfg)
    limit = int(budget.get("compress_at") or 0)
    window = int(budget.get("max_context") or 0)
    head = max(0, int(overhead_tokens or 0))

    kept, summary = msgs, ""
    if limit > 0 and str((cfg or {}).get("api_key") or "").strip():
        sizes = [msg_tokens(m) for m in msgs]
        total = sum(sizes) + head
        if total > limit:
            kept, summary = _fold(msgs, sizes, cfg=cfg, head=head, limit=limit,
                                  total=total, cache_key=cache_key, tag=tag)
    return _trim_to_window(kept, head=head + estimate_tokens(summary),
                           window=window, tag=tag), summary


def _fold(msgs: list, sizes: list, *, cfg: dict, head: int, limit: int,
          total: int, cache_key: str, tag: str) -> tuple[list, str]:
    """越过临界的那一步：算出切点，把早期轮次折成滚动摘要。"""
    # 先保底留住最近 MIN_KEEP_TAIL 条，再按份额往前扩——保底条数优先于份额，
    # 否则超大数据块（比如 SSH 贴了整屏输出）会把尾块挤成 0 条、这轮没法对话。
    split = len(msgs) - min(len(msgs), MIN_KEEP_TAIL)
    tail_tokens = sum(sizes[split:])
    room = max(0, int((limit - head) * KEEP_RATIO))
    while split > 0 and tail_tokens + sizes[split - 1] <= room:
        split -= 1
        tail_tokens += sizes[split]
    old = msgs[:split]
    if not old:
        log.warning("%s压缩跳过：尾 %d 条已占 %d token（临界 %d），无早期轮次可压",
                    tag, len(msgs) - split, tail_tokens, limit)
        return msgs, ""

    prior, upto = _memo_get(cache_key, msgs, split)
    summary = _roll_summarize(prior, msgs[upto:split], cfg)
    # 摘要失败但已有旧摘要 → 继续用旧的，别把已经压好的丢了
    if cache_key:
        _memo_put(cache_key, msgs[:split], summary or prior)
    if summary:
        log.info("%s压缩：历史 %d 条 / 约 %d token（含固定开销 %d）→ 摘要 %d 字 "
                 "+ 保留最近 %d 条，临界 %d token", tag, len(msgs), total, head,
                 len(summary), len(msgs) - split, limit)
        return msgs[split:], summary[:SUMMARY_MAX_CHARS]
    log.warning("%s压缩：摘要生成失败，退回直接截断（丢弃最早 %d 条）", tag, len(old))
    return msgs[split:], ""


def _roll_summarize(prior: str, pending: list, cfg: dict) -> str:
    """把 pending 分块滚动压进 prior 摘要；任一块失败就带着已有摘要停下。"""
    from . import reports
    summary = str(prior or "")[:SUMMARY_MAX_CHARS]
    for block in _chunks(pending):
        ask = ""
        if summary:
            ask += f"已有摘要：\n{summary}\n\n"
        ask += "需要压缩的对话：\n" + block
        messages = [{"role": "system", "content": SUMMARIZER_PROMPT},
                    {"role": "user", "content": ask}]
        text, err = reports.llm_call(messages, cfg, temperature=0.2,
                                     max_tokens=SUMMARY_OUTPUT_TOKENS)
        if err or not str(text or "").strip():
            log.warning("会话摘要调用失败（保留已压好的部分）：%s", err or "空返回")
            break
        summary = str(text).strip()[:SUMMARY_MAX_CHARS]
    return summary


def _chunks(msgs: list) -> list[str]:
    """把消息按字符预算切成几段喂摘要（单条也截到 SUMMARIZE_LINE_MAX）。"""
    out, buf, size = [], [], 0
    for m in msgs:
        role = "用户" if m.get("role") == "user" else "助手"
        line = f"{role}：{str(m.get('content') or '')[:SUMMARIZE_LINE_MAX]}"
        if size + len(line) > SUMMARIZE_INPUT_MAX and buf:
            out.append("\n".join(buf))
            buf, size = [], 0
        buf.append(line)
        size += len(line)
    if buf:
        out.append("\n".join(buf))
    return out


def _fingerprint(msgs: list) -> str:
    """前缀指纹：会话被改写、清空或换了内容，memo 就必须重算。"""
    h = hashlib.sha1()
    for m in msgs:
        h.update(str(m.get("role") or "").encode("utf-8", "ignore"))
        h.update(str(m.get("content") or "").encode("utf-8", "ignore"))
    return h.hexdigest()[:16]


def _memo_get(key: str, msgs: list, split: int) -> tuple[str, int]:
    if not key:
        return "", 0
    with _MEMO_LOCK:
        ent = _MEMO.get(key)
        if not ent:
            return "", 0
        upto = int(ent.get("upto") or 0)
        if upto <= 0 or upto > split:
            return "", 0
        if ent.get("fp") != _fingerprint(msgs[:upto]):
            return "", 0
        _MEMO.move_to_end(key)
        return str(ent.get("summary") or ""), upto


def _memo_put(key: str, folded: list, summary: str) -> None:
    if not key or not summary:
        return
    with _MEMO_LOCK:
        _MEMO[key] = {"upto": len(folded), "fp": _fingerprint(folded),
                      "summary": summary}
        _MEMO.move_to_end(key)
        while len(_MEMO) > MEMO_MAX:
            _MEMO.popitem(last=False)


def memo_clear() -> None:
    """清空 memo（测试与「新对话」按钮用；派生缓存，清了只会多压一次）。"""
    with _MEMO_LOCK:
        _MEMO.clear()
