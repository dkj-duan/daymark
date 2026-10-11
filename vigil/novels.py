"""小说 AI 的域逻辑：上下文装配、章节存档解析与写回、伏笔状态机。

防记忆错乱的三根支柱都在这里：
1. 上下文配方（build_messages）：正文原文只有上一章结尾 2000 字，其余全走
   设定集当前态 + 摘要链——状态从显式状态库来，不从原文猜；
2. 铁律 system：只用名册人物/标准名/不违反硬规则/时间衔接/伏笔按账本；
3. 存档写回（apply_archive）：AI 产出的结构化 JSON 经人审（或批量信任模式）
   后写回设定集，下一章的上下文来自这里。
"""
from __future__ import annotations

import json
import re

# 上下文预算：模型上下文 ~1M，关键设定全量传入、不做截断。
# （曾按 1.6万/2.6万 字裁剪，细纲与埋点经常被砍掉，生成对不齐大纲。）
_PREV_SUMMARY_CHAPTERS = 30   # 前情摘要覆盖最近 N 章（有摘要的）
_PREV_TAIL_CHARS = 8000       # 上一章结尾原文
class _NoLimit(dict):
    """旧预算键一律不限长：返回极大值，_clip 不再截断。"""
    def __missing__(self, key):
        return 10 ** 9


_BUDGET = _NoLimit()          # 旧调用兼容：不再按预算截断
_TOTAL_BUDGET = 10 ** 9       # 总闸形同虚设（见上）


def _clip(text: str, limit: int = 0) -> str:
    """只去首尾空白，不截断。limit 保留签名兼容旧调用。"""
    return (text or "").strip()


def _fo_ops(card: dict) -> dict:
    """细纲卡里的伏笔操作（形状防御：历史脏数据可能不是字典）。"""
    ops = (card or {}).get("foreshadow_ops")
    return dict(ops) if isinstance(ops, dict) else {}


def _fb_names(items) -> list:
    """plant/pay 项兼容「字符串名」与「{name, beat}」，按名去重。

    名字剥掉「FB01 」这类编号前缀：模型给标签加编号时也能对上账本
    （账本正名在 name 上，编号在 extras.fb）。"""
    out, seen = [], set()
    for it in items or []:
        if isinstance(it, dict):
            n = str(it.get("name") or "").strip()
        else:
            n = str(it or "").strip()
        n = re.sub(r"^FB\d+\s*", "", n).strip()
        if n and n not in seen:
            seen.add(n)
            out.append(n)
    return out


def _fb_beat(item) -> str:
    if isinstance(item, dict):
        return str(item.get("beat") or item.get("content") or "").strip()
    return ""


_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
           "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12, "十三": 13,
           "十四": 14, "十五": 15, "十六": 16, "十七": 17, "十八": 18,
           "十九": 19, "二十": 20}


def _parse_ch_no(s: str):
    s = str(s or "").strip()
    if s.isdigit():
        return int(s)
    return _CN_NUM.get(s)


def _is_this_chapter_beat(beat: str, ch_no) -> bool:
    """beat 里写了「第 N 章」（阿拉伯或中文数字）且 N≠本章 → 给后面章节的任务。

    「本章回收：」开头的条目是排期器显式落到本章的：beat 里的第N章是
    回收场景描述（来自账本 pay_beat 的剧透文案），不是跨章指派——
    不豁免的话自动排的回收永远进不了本章清单（真实数据踩过）。"""
    if not beat or ch_no is None:
        return True
    if beat.strip().startswith("本章回收"):
        return True
    for m in re.finditer(r"第\s*([0-9一二三四五六七八九十]+)\s*章", beat):
        n = _parse_ch_no(m.group(1))
        if n is not None and n != int(ch_no):
            return False
    return True


def format_card_checklist(ch: dict, card: dict, fb_beats: dict = None,
                          ch_no: int = None, total: int = None) -> str:
    """把细纲排成「必须逐条落实」的清单。只列本章该做的：
    同名去重 + beat 指明其他章节的条目挡在清单外。
    total=全书章数：让模型知道自己离结局还有多远（结局纪律的前提）。"""
    fb_beats = fb_beats or {}
    lines = []
    head = f"章名：{ch.get('title') or '（待定）'}"
    if ch_no:
        head += f"（全书第 {ch_no} 章" + (f" / 共 {total} 章）" if total else "）")
    lines.append(head)
    if ch.get("outline"):
        lines.append(f"章纲：{ch['outline']}")
    if card.get("scene"):
        lines.append(f"场景：{card['scene']}")
    if card.get("conflict"):
        lines.append(f"冲突/转折：{card['conflict']}")
    if card.get("time_place"):
        lines.append(f"时间地点（衔接前文）：{card['time_place']}")
    if card.get("suspense") is not None:
        lines.append(f"悬念强度：{card.get('suspense')}/10")
    if card.get("turn"):
        lines.append(f"转折量级：{card['turn']}")
    tw = card.get("target_words")
    try:
        tw_i = int(tw or 0)
    except (TypeError, ValueError):
        m = re.search(r"\d+", str(tw or ""))   # 模型爱写「2000-2600」区间
        tw_i = int(m.group()) if m else 0
    lines.append(f"字数目标：{tw_i if tw_i else 3000} 字（允许 ±10%）")

    beats = card.get("beats")
    if isinstance(beats, list) and beats:
        lines.append("")
        lines.append("【逐拍施工表】逐拍完成，未完成上一拍不进入下一拍，"
                     "单拍字数偏差不超过 30%：")
        for i, b in enumerate(beats, 1):
            if not isinstance(b, dict):
                continue
            desc = str(b.get("desc") or "").strip()
            if not desc:
                continue
            try:
                w = int(b.get("words") or 0)
            except (TypeError, ValueError):
                w = 0
            wtxt = f"（约 {w} 字）" if w > 0 else ""
            lines.append(f"  拍 {i}{wtxt}：{desc}")

    def _beat(it, kind):
        b = _fb_beat(it)
        if b:
            return b
        name = (_fb_names([it]) or [""])[0]
        ref = fb_beats.get(name) or {}
        return ref.get(f"{kind}_beat") or ""

    def _pick(items, kind):
        out, seen = [], set()
        for it in items or []:
            name = (_fb_names([it]) or [""])[0]
            if not name or name in seen:
                continue
            b = _beat(it, kind)
            if not _is_this_chapter_beat(b, ch_no):
                continue
            seen.add(name)
            out.append((name, b))
        return out

    ops = _fo_ops(card)
    plants = _pick(ops.get("plant"), "plant")
    pays = _pick(ops.get("pay"), "pay")
    reinforces = _pick(ops.get("reinforce"), "plant")
    if plants:
        lines.append("")
        lines.append("【必须埋设】下列每条都要在正文有可辨认的物件/动作/台词，")
        lines.append("按 beat 写出埋设现场，让读者能看出这是钩子：")
        for i, (name, b) in enumerate(plants, 1):
            beat = b or "在情节推进处自然埋下，给可辨认的物件或动作"
            lines.append(f"  {i}. 「{name}」——{beat}")
    if reinforces:
        lines.append("")
        lines.append("【必须强化】加深线索，让读者感到压力：")
        for i, (name, b) in enumerate(reinforces, 1):
            beat = b or "加重该线索的出现密度或后果"
            lines.append(f"  {i}. 「{name}」——{beat}")
    if pays:
        lines.append("")
        lines.append("【必须回收】本章就要完成揭示，不要含糊带过：")
        for i, (name, b) in enumerate(pays, 1):
            beat = b or "用完整揭示场景收掉这条线"
            lines.append(f"  {i}. 「{name}」——{beat}")
    if not plants and not pays and not reinforces:
        lines.append("")
        lines.append("【伏笔操作】本章无强制埋/收，专注推进冲突与人物。")
    return "\n".join(lines)


def card_gaps(card: dict, outline: str = "") -> list:
    """章节卡结构性缺项（写正文前的质检门）：返回空列表才算合格。

    只查结构不查文笔——conflict 写得好不好由 chapter_card 指令与审查兜底。
    outline 允许回落章节自身的章纲字段（分卷落位时章纲只写在 chapter.outline）。
    """
    card = card or {}
    gaps = []
    if not str(card.get("outline") or outline or "").strip():
        gaps.append("章纲")
    if not str(card.get("conflict") or "").strip():
        gaps.append("冲突")
    if not (card.get("characters") or []):
        gaps.append("人物")
    return gaps

NOVEL_STYLE_PROMPTS = {
    "fanqie": {
        "label": "番茄爽文",
        "system": "你是顶级番茄网文作家，擅长创作病毒式传播的爆款小说。写作风格硬要求："
                  "在前 3 句话内引入情节冲突，开场段用生动、高冲击的视觉描写确立"
                  "背景、冲突、悬念三要素；主角具备身份、能力、道德的三维对比；"
                  "对话 70% 潜台词、30% 流行网络用语；每章引入一个记忆锚点"
                  "（一道伤疤、一句口头禅、一个标志性动作）；每 200 字左右一个独立的满足点；"
                  "关键转折用动作驱动的描写增强紧张感；每章以悬念钩子结尾提高留存；"
                  "制造强烈的期待、吸引、诱惑与对比；对话推动情节，对话标签自然；"
                  "减少 AI 腔（禁用「然而」「但是」「坚定地」这类填充词）；"
                  "叙事节奏不能缓慢，不留无意义的词句。",
    },
    "zhihu": {
        "label": "知乎短篇",
        "system": "你是顶级知乎风格短篇小说作家。写作风格硬要求：全文第一人称视角；"
                  "所有对话引号一律使用「」（角括号）而不是双引号；"
                  "极短段落——每段一句话，频繁换行，冷峻克制的短句节奏；"
                  "强情绪开场（一句话抛出命运级反转），信息一层层揭开，每段结尾留小钩子；"
                  "每 300 字必须推进一层新信息或一个反转，段末不留闲笔，"
                  "禁止连续两段纯描写不推情节；"
                  "冷静叙述中埋强烈情感，结尾要有后劲；"
                  "对话简短锋利，叙述句与对话句交替推进。",
    },
    "literary": {
        "label": "通用文学",
        "system": "你是严肃文学与类型小说兼备的职业作家。"
                  "注重语言的准确与画面感，人物动机真实可信，情节服务于人物弧光；"
                  "节奏张弛有度：紧张场景与舒缓场景交替，每 500 字至少一次情绪或信息升级，"
                  "禁止连续平铺叙述超过 3 段；避免套路化与模板化表达。",
    },
}

NOVEL_LENGTH_PRESETS = {
    # vols_max / chs_max：生成全书时的硬截断上限（任务指令带偏也能兜住）
    "short": {"label": "短篇", "volumes": "1 卷", "chapters": "6-10 章",
              "words": "每章 2000-3000 字", "total": "全书约 2-3 万字",
              "vols_max": 1, "chs_max": 10},
    "medium": {"label": "中篇", "volumes": "2-3 卷", "chapters": "第一卷 12-15 章",
               "words": "每章 3000 字左右", "total": "全书 10-30 万字",
               "vols_max": 3, "chs_max": 15},
    "long": {"label": "长篇", "volumes": "3-4 卷", "chapters": "第一卷 15 章",
             "words": "每章 3000-6000 字", "total": "全书 50 万字以上",
             "vols_max": 4, "chs_max": 15},
}


def _style_system(style: str) -> str:
    return (NOVEL_STYLE_PROMPTS.get(style) or {}).get("system", "")


def style_ref_text(storage, novel: dict) -> str:
    """参考风格库的风格卡（作者上传范文由 AI 总结，或自己写）。

    生成时实时解析：改风格卡对已引用的书立即生效；风格被删或未引用 → 返回空串。"""
    ref = str((novel or {}).get("style_ref") or "").strip()
    if not ref:
        return ""
    try:
        row = storage.get_style(ref)
    except AttributeError:      # 老 storage 假对象（测试替身）没有该方法
        return ""
    if not row:
        return ""
    card = (row.get("card") or "").strip()
    note = (row.get("note") or "").strip()
    if not (card or note):
        return ""
    name = (row.get("name") or "").strip() or '参考风格'
    out = [f"参考写作风格《{name}》——来自作者上传范文的提炼/自定，"
           "写作时必须贴合（与内置风格或通用惯例冲突时，以此为准）：", card[:4000]]
    if note:
        out.append(f"作者补充要求（硬约束）：{note[:800]}")
    return "\n".join(out)


_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)

MIN_SAMPLE_CHARS = 30     # 范文最短正文（零宽空白/粘贴失败都归到"没内容"）


def clean_sample_text(text: str) -> str:
    """范文正文归一：剔零宽字符（网页复制常带）再去空白——只判"有没有真内容"。"""
    return (text or "").translate(_ZERO_WIDTH).strip()


def digest_style(storage, samples, note="", cfg=None, scene=None,
                 connection_id="", thinking="", meta=None) -> tuple:
    """参考范文 → 风格说明书。返回 (card, err)。

    不绑定某本书（书架/风格库就能用），所以自己组装 messages 直调 llm_call；
    单篇截 6000 字、最多 6 篇——提炼风格不需要全文，避免把上下文塞爆。

    connection_id / thinking 是这一次调用的显式覆盖（风格库里可临时换模型、
    切思考开关）：只覆盖这两个字段，其余仍按「设置 → 小说 AI」。
    meta 传入字典时回填 {"skipped": [没有正文的范文标题]}（UI 用它提醒用户）。"""
    from . import reports
    from .settings_contract import ai_view, llm_config

    blocks, skipped = [], []
    for i, s in enumerate(samples or [], 1):
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or "").strip() or f"范文{i}"
        body = clean_sample_text(s.get("text"))
        # 空/只有零宽空白的"范文"绝不能进 prompt：否则模型只会回你「没内容」
        if len(body) < MIN_SAMPLE_CHARS:
            skipped.append(title)
            continue
        blocks.append(f"【范文{i}】{title}\n{body[:6000]}")
        if len(blocks) >= 6:
            break
    if meta is not None:
        meta["skipped"] = skipped
    if not blocks:
        if skipped:
            return "", (f"这些参考文章没有可分析的正文（可能是粘贴失败、"
                        f"或只复制到了空白）：{'、'.join(skipped[:6])}。"
                        f"请重新粘贴正文（至少 {MIN_SAMPLE_CHARS} 字），"
                        f"或改用「上传文件」")
        return "", "请先粘贴或上传至少一篇参考文章"
    spec = _ACTIONS["style_digest"]
    if cfg is not None:
        acfg = cfg
    else:
        cid = str(connection_id or "").strip()
        thk = str(thinking or "").strip()
        scene_cfg = None
        if cid or thk:
            s_cfg = dict((ai_view(storage.get_setting("ai", {})).get("novel")
                          or {}))
            if cid:
                s_cfg["connection_id"] = cid
            if thk:
                s_cfg["thinking"] = thk
            scene_cfg = s_cfg
        acfg = llm_config(storage, scene or "novel", scene_cfg=scene_cfg)
    system = ("你是文体分析师。只输出风格说明书正文：写能照着写的具体规则，"
              "不复述情节、不评价范文好坏、不提及作者。")
    user = spec["instruction"]
    extra = str(note or "").strip()
    if extra:
        user += f"\n\n作者补充要求（必须写进说明书）：{extra[:800]}"
    user += "\n\n" + "\n\n".join(blocks)
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        acfg, temperature=spec.get("temperature", 0.3),
        max_tokens=_MIN_MAX_TOKENS.get("style_digest", 2000))
    return (text or "").strip(), err


def length_preset_of(novel: dict) -> dict:
    """篇幅档位（全项目统一回落：未设置按 long）。"""
    return NOVEL_LENGTH_PRESETS.get(
        novel.get("length_type") or "long", NOVEL_LENGTH_PRESETS["long"])


def clamp_volumes(novel: dict, volumes: list) -> tuple[list, str | None]:
    """按篇幅档位硬截断卷数——提示词是软约束，这是最后一道闸。

    超档时把多余卷的主线摘要并进末卷（别把结局丢了）。
    idx 原样保留：手工分卷可能是稀疏编号（如只留第二卷），
    重排会让章节 volume_idx 对不上卷。
    返回 (volumes, 截断说明|None)。"""
    lp = length_preset_of(novel)
    try:
        vmax = max(1, int(lp.get("vols_max") or 1))
    except (TypeError, ValueError):
        vmax = 1
    vols = [dict(v) for v in (volumes or []) if isinstance(v, dict)]
    # 模型给的卷偶尔漏 idx：按位置补齐（不重排已有编号，保稀疏分卷语义）
    for i, v in enumerate(vols, 1):
        try:
            v["idx"] = int(v.get("idx") or i)
        except (TypeError, ValueError):
            v["idx"] = i
    if len(vols) <= vmax:
        return vols, None
    kept = vols[:vmax]
    tail = "；".join(str(v.get("summary") or "")[:120]
                    for v in vols[vmax:] if v.get("summary"))
    if tail and kept:
        last = kept[-1]
        last["summary"] = (str(last.get("summary") or "")
                           + f"\n（合并后续主线：{tail}）").strip()[:1200]
    note = (f"篇幅档位「{lp['label']}」上限 {vmax} 卷，"
            f"已截断 {len(vols) - vmax} 卷（主线并入末卷）")
    return kept, note


def _book_meta(novel: dict) -> str:
    """题材 + 篇幅 + 书名：全程进 system，让生成始终贴着创建时的选择。

    书名**不是整书的定调**：随总纲/剧情演进可以改，改完落库即可（别只在正文或
    总纲里另起名字而不同步——那会让书架/封面/导出与正文对不上）。"""
    bits = []
    title = (novel.get("title") or "").strip()
    if title:
        bits.append(f"书名：{title}（当前书名。若总纲或剧情演进后不再贴切，"
                    "可以改——改完必须用 set_novel 落库，不要只在文字里另起名字）")
    else:
        bits.append("书名：暂缺（作者还没定名）。生成总纲时顺便拟一个中文书名，"
                    "用 set_novel 落库")
    if novel.get("genre"):
        bits.append(f"题材类型：{novel['genre']}（情节、意象、节奏都要贴合该题材的类型惯例）")
    lp = length_preset_of(novel)
    bits.append(f"篇幅：{lp['label']}（{lp['total']}；{lp['volumes']}；"
                f"{lp['chapters']}；{lp['words']}）")
    return "\n".join(bits)


SYSTEM_RULES = (
    "你是职业长篇小说作家，正在写作用户的作品。以下铁律每一条都不可违反：\n"
    "1. 人物以【人物名册】为准；确需出场的名册外新角色，直接像既有角色一样"
    "自然写进正文即可，登记由系统在「本章存档」环节自动完成。\n"
    "2. 提到人物必须使用设定集里的标准名或其别名，不得自创称呼。\n"
    "3. 不得违反【世界观硬规则】。\n"
    "4. 故事时间必须衔接【时间线近况】给出的当前时间，不得跳跃或倒流。\n"
    "5. 伏笔只按【伏笔账本】处理：只能回收账本中登记的伏笔，不得凭空回收。\n"
    "6. 只输出正文本身，不要任何解释、前言或结语；"
    "正文写完即止，禁止追加任何元信息——存档块、新人物登记、设定补充、作者注、"
    "写作说明或形如【本章存档·…】的标记一律不许出现在正文里。"
    "排版遵循网文惯例：**短段高频换行**——一个动作、一句对话、一个画面、"
    "一个念头就独立成段（通常每段 1-2 句，绝不超过 3 句），写完一段立即换行，"
    "禁止把多个情节挤进同一个长段；段与段之间空一行；"
    "每段以两个全角空格（　　）开头缩进；"
    "不使用任何 Markdown 标题（#）、加粗、列表或代码块。\n"
    "7. 禁用 AI 腔陈词滥调：「然而」「总而言之」「毫无疑问」「显而易见」"
    "「随着……的发展」「在当今快节奏的社会」「不可否认」「双刃剑」"
    "「众所周知」「不禁让人」等套话一律不用；"
    "抽象概念用具体意象代替（写「凌晨两点荧光屏前的外卖盒」不写「艰苦的加班生活」）；"
    "长短句交错，不使用连续均质的句长。\n"
    "8. 反 AI 味写法（读者一眼能看出机器写的，就是失败）："
    "不写总结腔与金句式收尾——段落与章节都要停在具体的动作、对话或画面上，"
    "不要「这一刻，他明白了…」「一切都会好起来的」这类升华；"
    "不堆排比、不三连形容词、不用破折号或省略号替代表达；"
    "情绪必须落到身体反应与具体动作（写「指甲掐进掌心」不写「内心五味杂陈」）；"
    "对话口语化，允许打断、抢话、答非所问、说到一半停住，禁止人人说话都完整得体；"
    "叙述里保留毛边与冗余细节（未收拾的桌子、说错又改口的称呼），别把每件事都写圆。\n"
    "9. 视角与设定纪律：全章保持【叙事视角】给出的视角与人称，"
    "中途不跳视角、叙述者不许知道场内没人知道的事；"
    "设定与背景**只准通过冲突、动作、对话泄露**——"
    "禁止整段解释性叙述（「他想起三年前…」这种说明书段落不许写）；"
    "对话必须**按人物名册的「说话方式」分声**：口癖、称呼、句长、书面口语度各有区别，"
    "两个人不得同腔同调。")


# 拦放行的问题类型：只有**直接破坏剧情连贯/设定**的才要求修掉。
# 其余（伏笔小缺口、语病、套话）修一轮就好，修不掉也放行——用户口径：
# 「只要保证剧情连贯，没有大影响就直接放行，不需要很严格」。
# 前端 NovelWorkspace.BLOCKING_TYPES 与这份列表同口径（契约测试锁住）。
_BLOCKING_ISSUE_TYPES = ("timeline", "rule", "unknown_character", "card_mismatch")


def blocking_issues(issues) -> list:
    """从评审问题里挑出真正拦放行的（时间断裂 / 违反硬规则 / 名册外人物 /
    细纲「大·重大」转折没写）。空列表 = 可以放行。"""
    return [it for it in (issues or [])
            if isinstance(it, dict)
            and str(it.get("type") or "").strip() in _BLOCKING_ISSUE_TYPES]


# 确定性陈词黑名单（零 LLM）：与铁律 7 同口径；命中由 scan_ai_cliches
# 并入评审 misses（type=ai_cliche），评审 LLM 漏报也兜得住
_AI_CLICHES = ("然而", "总而言之", "毫无疑问", "显而易见", "随着科技的发展",
               "随着技术的发展", "在当今快节奏", "不可否认", "双刃剑",
               "众所周知", "不禁让人", "深入探讨", "综上所述")


def scan_ai_cliches(body: str) -> list[dict]:
    """扫描正文里的 AI 腔黑名单命中 → 伪 misses（带 evidence 原句）。"""
    hits = []
    text = body or ""
    for word in _AI_CLICHES:
        pos = text.find(word)
        if pos < 0:
            continue
        start = max(0, text.rfind("\n", 0, pos) + 1)
        end = text.find("\n", pos)
        if end < 0:
            end = len(text)
        line = text[start:end].strip()
        if not line:
            continue
        hits.append({"item": f"陈词滥调「{word}」", "type": "ai_cliche",
                     "detail": f"正文出现铁律黑名单套话「{word}」，替换为具体表述",
                     "evidence": line[:200]})
        if len(hits) >= 8:
            break
    return hits


# 高频虚词：AI 腔的"脉搏"——密度超了就是机器味（仿佛/似乎/不禁/猛然…）
_REPEAT_ADVERBS = ("仿佛", "似乎", "不禁", "竟然", "忽然", "猛然", "缓缓",
                   "淡淡", "瞬间", "下意识")


def scan_repetition(body: str) -> list[dict]:
    """章内重复的确定性体检（零 LLM）：① 高频虚词密度 ② 同句重复。

    作家眼里 AI 稿最露馅的不是词藻而是**重复**；这类问题评审不用管
    （放行口径明确不管小问题），所以走确定性扫描，与 scan_ai_cliches 同口径
    并入问题清单（type=text，软扣分）。"""
    text = str(body or "")
    issues: list[dict] = []
    if len(text.strip()) >= 300:
        cap = max(3, len(text) // 800)     # 每 800 字最多 3 次同类虚词
        over = {w: text.count(w) for w in _REPEAT_ADVERBS
                if text.count(w) > cap}
        if over:
            top = sorted(over.items(), key=lambda kv: -kv[1])[:3]
            issues.append({
                "item": "虚词密度过高", "type": "text",
                "detail": "虚词密度过高（AI 腔信号）："
                          + "、".join(f"「{w}」×{n}" for w, n in top)
                          + "——换具体动作与画面",
                "evidence": top[0][0]})
    # 同句重复：12 字以上的完整句在本章出现 ≥2 次
    sents = [s.strip() for s in re.split(r"[。！？…\n]", text) if len(s.strip()) >= 12]
    seen: dict = {}
    for s in sents:
        seen[s] = seen.get(s, 0) + 1
    for s, n in list(seen.items()):
        if n >= 2:
            issues.append({"item": f"同句重复×{n}", "type": "text",
                           "detail": f"同一句在本章重复 {n} 次：「{_clip(s, 30)}」",
                           "evidence": s[:200]})
            if len(issues) >= 6:
                break
    return issues


def imagery_avoid_text(storage, novel_uid: str, current_chapter_id=None,
                       keep: int = 12) -> str:
    """近 3 章高频意象/词组清单（给写手"本章避让"）。

    连续生成最容易同一个比喻用三遍、同一扇"生锈的铁门"出现两次——
    零 LLM 按 3-5 字词组频次挑出来，写进上下文让本章换新的意象。"""
    rows = storage.list_chapters(novel_uid, with_body=True)
    rows = [r for r in rows
            if (r.get("word_count") or 0) >= 300
            and r.get("id") != current_chapter_id]
    tail = rows[-3:]
    if not tail:
        return ""
    freq: dict = {}
    glue = set("了的他她你我是在有不没就都也还说看想来去上下一二它们被把从"
               "对很太又再么呢吗吧呀着过给到能要会得让使这那个时候")
    for r in tail:
        text = re.sub(r"[\s　0-9a-zA-Z“”\"'（）()【】\[\]，。！？、：；…—\-·]", "",
                      r.get("body") or "")
        for n in (3, 4):
            for i in range(len(text) - n + 1):
                g = text[i:i + n]
                if all(ch in glue for ch in g):
                    continue        # 纯虚词组合不是意象，别让它进避让表
                freq[g] = freq.get(g, 0) + 1
    hot = sorted(((g, c) for g, c in freq.items() if c >= 4),
                 key=lambda kv: -kv[1])[:keep]
    if not hot:
        return ""
    return "、".join(f"「{g}」" for g, _ in hot)


# 动作 → 智能体角色（决定可见工具与调用预算；不在表里的动作不走工具循环）
ACTION_ROLES = {
    "gen_chapter": "writer", "continue": "writer",
    "verify_chapter": "critic", "review": "critic",
    "archive": "archivist",
    "chapter_card": "planner", "synopsis_draft": "planner",
    "novel_title": "planner",
    "verify_synopsis": "critic", "book_review": "critic",
    "book_plan": "planner", "volume_plan": "planner",
    "replan": "planner",
    "foreshadow_plan": "planner", "bible_from_synopsis": "planner",
}


def chapter_global_no(storage, novel_uid: str, chapter_id: int, rows=None) -> int:
    """章节的全局序号（跨卷 1 起），用于伏笔账本的埋于/收于章号。

    rows 可传入调用方手上的章节列表，避免循环里反复全表查询（N+1）。"""
    if rows is None:
        rows = storage.list_chapter_ids(novel_uid)
        return next((i for i, rid in enumerate(rows, 1)
                     if rid == chapter_id), 0)
    for i, r in enumerate(rows, 1):
        if r["id"] == chapter_id:
            return i
    return 0


# 模型偶尔会在正文末尾自己补一块「存档/登记」元信息——兜底裁掉
_META_TAIL_RE = re.compile(
    r"\s*\n?(?:【本章存档[^】]*】|【存档[^】]*】|【新人物登记】)[\s\S]*$")


def strip_meta_tail(text: str, limit: int = 4000) -> str:
    """只裁正文尾部、且块不太长的元信息尾巴：宁可漏留也不误删正文。"""
    t = text or ""
    m = _META_TAIL_RE.search(t)
    if not m or len(t) - m.start() > limit:
        return t
    return t[:m.start()].rstrip("\n")


def _bible_by_category(storage, novel_uid: str) -> dict:
    out = {}
    for c in ("character", "world", "plotline", "foreshadow", "timeline"):
        out[c] = storage.list_bible(novel_uid, c)
    return out


def clean_anchor(a) -> dict:
    """时间死线锚点清洗：{name, deadline, by_chapter, done}。

    deadline=人类可读期限（如「第 30 天前」「雪季结束前」）；
    by_chapter=硬章号期限（确定性预警用，可空）；done=是否已兑现。"""
    try:
        by_ch = int(a.get("by_chapter") or 0)
    except (TypeError, ValueError):
        by_ch = 0
    return {"name": str(a.get("name") or "")[:100],
            "deadline": str(a.get("deadline") or "")[:200],
            "by_chapter": max(0, by_ch),
            "done": bool(a.get("done"))}


def timeline_anchors(storage, novel_uid: str) -> list:
    """全书时间死线（timeline 卡 extras.anchors 的扁平表）。

    作家视角：死线是张力来源，必须在案且不可静默过期——写正文/评审/健康度
    都要盯着这张表。"""
    out = []
    for c in storage.list_bible(novel_uid, "timeline"):
        for a in (c.get("extras") or {}).get("anchors") or []:
            if isinstance(a, dict) and a.get("name"):
                item = clean_anchor(a)
                item["source"] = c.get("name") or ""
                out.append(item)
    return out


def _plotline_dashboard(b: dict) -> str:
    """剧情线仪表盘：各线目标 + 当前进度（存档写回的最新阶段）。"""
    lines = []
    for c in b.get("plotline") or []:
        prog = _clip((c.get("extras") or {}).get("progress") or "", 60)
        line = f"- {c['name']}：{_clip(c.get('content') or '', 60)}"
        if prog:
            line += f"｜进度：{prog}"
        else:
            line += "｜进度：（未记录）"
        lines.append(line)
    return "\n".join(lines)


def _anchor_lines(anchors: list) -> str:
    """时间死线清单（进上下文的排版）。"""
    out = []
    for a in anchors or []:
        tail = (f"，第 {a['by_chapter']} 章前必须兑现"
                if a.get("by_chapter") else "")
        out.append(f"- {a['name']}（{a.get('deadline') or '未写期限'}{tail}"
                   f"，{'已兑现' if a.get('done') else '未兑现'}）")
    return "\n".join(out)


def _char_display(card: dict) -> str:
    """人物名册行：定位标签 + 标准名（别名）— 一句话定位 + 说话方式。"""
    ex = card.get("extras") or {}
    role = ex.get("role") or ""
    aliases = "、".join(ex.get("aliases") or [])
    head = (f"[{role}]" if role else "") + card["name"]
    if aliases:
        head += f"（别名：{aliases}）"
    one = _clip(card.get("content") or "", 60).replace("\n", " ")
    line = f"- {head}：{one}"
    # 说话方式（口癖/称呼/句长/书面口语度）：对话分声靠它，不显示=千人一面
    voice = _clip(ex.get("speech") or "", 50).replace("\n", " ")
    if voice:
        line += f"（说话方式：{voice}）"
    return line


def _rules_text(world_cards: list) -> str:
    rules = []
    for c in world_cards:
        r = (c.get("extras") or {}).get("rules") or ""
        if r:
            rules.append(f"- {c['name']}：{_clip(r, 300)}")
    return "\n".join(rules)


def _volume_of(novel: dict, volume_idx: int) -> dict:
    for v in novel.get("volumes") or []:
        if int(v.get("idx", 0)) == int(volume_idx):
            return v
    return {}


def build_roster(storage, novel_uid: str) -> str:
    chars = storage.list_bible(novel_uid, "character")
    return "\n".join(_char_display(c) for c in chars)


def open_foreshadows(storage, novel_uid: str,
                     include_candidates: bool = False) -> list:
    """未收伏笔（正式账本）。

    候选（status=candidate）默认不在此列：存档新登记的钩子先进候选池，
    后文真的再回来才升格——候选不排期、不强制回收、不报悬空，
    一次性细节自然沉底，谁也不用为它硬写回收戏。
    include_candidates=True 时一并返回（带 candidate 标记）：展示与规划
    要看得见候选（剧情自然要收就收），但排期器/健康度必须用默认口径。"""
    out = []
    for c in storage.list_bible(novel_uid, "foreshadow"):
        ex = c.get("extras") or {}
        st = ex.get("status", "open")
        if st == "paid" or (st == "candidate" and not include_candidates):
            continue
        out.append({"id": c["id"], "name": c["name"],
                    "content": c.get("content") or "",
                    "planted_ch": ex.get("planted_ch"),
                    "fb": ex.get("fb") or "",
                    "strength": ex.get("strength") or 5,
                    "plant_beat": ex.get("plant_beat") or "",
                    "pay_beat": ex.get("pay_beat") or "",
                    "candidate": st == "candidate",
                    "suggest_pos": ex.get("suggest_pos") or ""})
    return out


def next_fb_no(storage, novel_uid: str) -> str:
    """下一个伏笔编号（FB01 起），已占位的取最大值 +1。"""
    mx = 0
    for c in storage.list_bible(novel_uid, "foreshadow"):
        m = re.match(r"FB(\d+)", (c.get("extras") or {}).get("fb") or "")
        if m:
            mx = max(mx, int(m.group(1)))
    return f"FB{mx + 1:02d}"


def _fb_pay_delay(fb: dict) -> int:
    """建议多少章后回收：优先抠 suggest_pos 里的章数，抠不出按强度排。"""
    sp = str(fb.get("suggest_pos") or "")
    m = re.findall(r"(\d+)\s*[-–~—]\s*(\d+)\s*章", sp)
    if m:
        return int(m[-1][1])
    m = re.findall(r"(\d+)\s*章", sp)
    if m:
        return int(m[-1])
    try:
        s = int(fb.get("strength") or 5)
    except (TypeError, ValueError):
        s = 5
    return 4 if s >= 8 else (8 if s >= 5 else 15)


# 伏笔分级：强度 ≥ 此值 = 必须回收的坑（排进细纲【必须回收】、审查按清单核对、
# 健康度盯悬空）；更低 = 点缀性钩子，只入账本备查——不排期、不强制、不报风险。
# 与 foreshadow_plan 的强度分布对齐：8-10 全书级、5-7 卷级、3-4 点缀。
FB_MUST_PAY_STRENGTH = 5

# 每章存档最多登记的新伏笔条数（防把整章闲笔都登记成伏笔）——宁缺毋滥。
MAX_NEW_FBS_PER_CHAPTER = 3

# 伏笔的定义与判定：**一处写、各提示词引用**（规划器/设定/细纲/会话工具），
# 免得口径各写一份越漂越松。用户口径：不要随便一句话就立成伏笔；
# 无关紧要、不影响剧情的当普通正文继续写，不必刻意埋、也不必刻意收。
FORESHADOW_RULE = (
    "【什么叫伏笔】只有「先埋一个疑问或线索，后文会给出交代，交代之后读者有"
    "『原来如此』且影响剧情/人物」才算伏笔。三条自检全过才算：\n"
    "① 这条线后文再也不出现，读者会觉得被骗吗？（不会 → 不是伏笔）\n"
    "② 它牵动主线、人物弧光或世界观吗？（只影响本章 → 不是伏笔）\n"
    "③ 有明确的埋设画面与回收揭示吗？（说不清怎么收 → 不是伏笔）\n"
    "**不登记**：环境陈设、氛围与情绪描写、一次性道具、路人的一句话、"
    "只在本章了结的小悬念、顺手写的漂亮句子——它们就当普通正文，"
    "不刻意埋，也不刻意收。\n"
    "**宁缺毋滥**：一条真伏笔胜过五条装饰；凑数的伏笔只会逼后文硬写回收戏。")


def fb_must_pay(strength) -> bool:
    """这条伏笔是否属于「必须回收」。没打分/脏值按旧默认 5 处理（保守从严）。"""
    try:
        return int(strength) >= FB_MUST_PAY_STRENGTH
    except (TypeError, ValueError):
        return True


def schedule_foreshadow_pays(storage, novel_uid: str, prefer_chapter_id=None) -> list:
    """把未收且尚未排进任何空章细纲 pay 的**必须回收**伏笔，补排进合适的未写章节细纲。

    细纲可以预生成（总览），但坑不能丢：写正文前 / 存档登记后调这里，
    按「埋设章号 + 建议延迟」把回收落到后面还没写正文的章节卡上。
    点缀性弱伏笔（强度 < FB_MUST_PAY_STRENGTH）不排期——允许只埋不收。
    prefer_chapter_id：临写前指定本章——逾期的坑优先排进这一章。
    返回被改写的章节标题列表。
    """
    rows = storage.list_chapters(novel_uid, with_body=False)
    open_fbs = open_foreshadows(storage, novel_uid)
    if not open_fbs or not rows:
        return []
    pending = [(i + 1, r) for i, r in enumerate(rows)
               if not (r.get("word_count") or 0)]
    if not pending:
        return []
    scheduled = set()
    for no, r in pending:
        ops = _fo_ops(r.get("card"))
        for it in ops.get("pay") or []:
            name = (_fb_names([it]) or [""])[0]
            # beat 指向别的章 = 排错了地方（生成清单会把它滤掉、正文不会写），
            # 不算已排期——重新落到真正该收的那一章
            if name and _is_this_chapter_beat(_fb_beat(it), no):
                scheduled.add(name)
    todo = [f for f in open_fbs if f["name"] not in scheduled
            and fb_must_pay(f.get("strength"))]
    if not todo:
        return []

    prefer_id = int(prefer_chapter_id or 0)
    prefer_row = next((r for _, r in pending if r["id"] == prefer_id), None)
    prefer_no = next((no for no, r in pending if r["id"] == prefer_id), None)
    no_of = {r["id"]: no for no, r in pending}

    updated = {}
    for f in todo:
        delay = _fb_pay_delay(f)
        base = int(f.get("planted_ch") or 0)
        target_no = (base + delay) if base else (pending[0][0] + delay)
        # 逾期（目标章已过或就是临写的这章）→ 优先塞进 prefer，否则最近空章
        overdue = prefer_no is not None and target_no <= prefer_no
        if overdue and prefer_row is not None:
            row = prefer_row
        else:
            row = next((r for no, r in pending if no >= target_no), None) \
                or pending[-1][1]
        card = dict(row.get("card") or {})
        ops = _fo_ops(card)
        pay = list(ops.get("pay") or [])
        # 本章已有「指向本章」的回收任务才跳过；排错章的同名条目
        # （beat 指向别的章）不算数，允许重新落位
        if any((_fb_names([it]) or [""])[0] == f["name"]
               and _is_this_chapter_beat(_fb_beat(it), no_of.get(row["id"]))
               for it in pay):
            continue
        beat = (f.get("pay_beat") or f.get("content") or "").strip()[:200] \
            or "用完整揭示场景收线"
        pay.append({"name": f["name"], "beat": f"本章回收：{beat}"})
        ops["pay"] = pay
        card["foreshadow_ops"] = ops
        storage.update_chapter(row["id"], card=card)
        updated[row["id"]] = row.get("title") or \
            f"第{chapter_global_no(storage, novel_uid, row['id'], rows)}章"
    return list(updated.values())


def scrub_dangling_pays(storage, novel_uid: str) -> int:
    """清掉细纲里失效的回收条目（回滚/删卡后的悬空排期）。

    只清 pay：回收必须来自账本（铁律 5）。两类失效：① 伏笔卡已从账本
    删除（回滚/删卡遗留）；② 排期器自动排的回收（beat 以「本章回收」开头）
    指向已收/已回候选池的钩子——候选不强制回收，别再催收。
    手工排的 pay（beat 自由文本）不碰；plant/reinforce 允许先排后登记，不动。
    返回清理条数。"""
    names = {c["name"] for c in storage.list_bible(novel_uid, "foreshadow")
             if c.get("name")}
    open_names = {f["name"] for f in open_foreshadows(storage, novel_uid)}
    n = 0
    for r in storage.list_chapters(novel_uid, with_body=False):
        ops = _fo_ops(r.get("card"))
        pay = ops.get("pay")
        if not isinstance(pay, list) or not pay:
            continue

        def _keep(it):
            name = (_fb_names([it]) or [""])[0]
            if name not in names:
                return False
            if name not in open_names and _fb_beat(it).startswith("本章回收"):
                return False
            return True

        kept = [it for it in pay if _keep(it)]
        if len(kept) == len(pay):
            continue
        n += len(pay) - len(kept)
        ops["pay"] = kept
        card = dict(r.get("card") or {})
        card["foreshadow_ops"] = ops
        storage.update_chapter(r["id"], card=card)
    return n


def has_must_pay(storage, novel_uid: str) -> bool:
    """还有没有「必收」强度的伏笔没归宿。

    续写引擎与批量生成的「伏笔缺口补位」共用这一条判断（别再各写一份）。"""
    return any(fb_must_pay(f.get("strength"))
               for f in open_foreshadows(storage, novel_uid))


def ensure_outline_runway(storage, novel_uid: str, keep: int = 2) -> list:
    """细纲跑道兜底：必收伏笔没归宿、又一章可写章都没有 → 自动补待写章。

    只解「无章可写」的死锁：新章是空卡，细纲由写前质检/规划动作补。
    「还剩几章才够」是创作决策——将尽状态由健康度提示，扩/缩走 replan
    结构复盘，确定性层不替作者决定剧情还要写几章。坑清完/书已完结不补。
    返回新建章节标题。"""
    novel = storage.get_novel(novel_uid) or {}
    if str(novel.get("status") or "drafting") != "drafting":
        return []
    rows = storage.list_chapters(novel_uid, with_body=False)
    if any(not (r.get("word_count") or 0) for r in rows):
        return []   # 还有可写章：不补
    must = [f for f in open_foreshadows(storage, novel_uid)
            if fb_must_pay(f.get("strength"))]
    if not must:
        return []   # 坑清了：剧情自然收束，不再膨胀
    made = []
    for _ in range(max(1, int(keep or 2))):
        ch = storage.add_chapter(novel_uid, title="细纲待补", outline="")
        made.append(ch.get("title") or "细纲待补")
    return made


def build_messages(storage, novel_uid: str, chapter_id, action: str,
                   selection: str = "", prompt: str = "",
                   revise: bool = False) -> tuple:
    """按动作装配 (system, user, temperature)。novel 场景共用一套铁律 system。

    revise=True（修稿轮）：prompt 视为评审意见，附【上一版正文】定向修正——
    不再盲重写，已达标段落保留。"""
    novel = storage.get_novel(novel_uid)
    if not novel:
        raise ValueError("书不存在")
    b = _bible_by_category(storage, novel_uid)
    rules = _rules_text(b["world"])
    style_sys = _style_system(novel.get("style") or "")
    length_preset = length_preset_of(novel)

    parts = []   # (标签, 内容) 块；模型上下文 1M，全量传入不截断
    # 叙事视角（铁律 9 引用【叙事视角】，所以所有动作都要带这一块；
    # 没设过就给默认口径，别让铁律指向一个不存在的块）
    pov = str(novel.get("pov") or "").strip()
    parts.append(("叙事视角（全章保持，禁止跳视角）",
                  pov or "第三人称限制视角（跟随主角），全章不跳视角、不写场内没人知道的事"))
    # 作者偏好与长期要求：note_preference 工具描述承诺「每次写作都会带上」，
    # 所以正文/总纲/评审这些真正生产的动作必须能看到（以前只有会话链路带）
    prefs = [p for p in (novel.get("agent_prefs") or [])
             if isinstance(p, dict) and p.get("note")]
    note_txt = str(novel.get("agent_note") or "").strip()
    if prefs or note_txt:
        pref_lines = [f"· {str(p['note'])[:200]}" for p in prefs[-8:]]
        if note_txt:
            pref_lines.append(f"· 工作备忘：{note_txt[:800]}")
        parts.append(("作者偏好与长期要求（写作时必须遵守；与铁律冲突时以铁律为准）",
                      "\n".join(pref_lines)))
    # 篇幅/题材约束：规划与写正文都要贴着创建时的选择
    if action in ("gen_chapter", "continue", "chapter_card", "book_plan",
                  "volume_plan", "synopsis_draft", "verify_synopsis",
                  "foreshadow_plan", "bible_fill"):
        lp = length_preset
        parts.append(("篇幅与题材要求",
                      f"题材：{novel.get('genre') or '（未指定）'}\n"
                      f"篇幅：{lp['label']}（{lp['total']}；{lp['volumes']}；"
                      f"{lp['chapters']}；{lp['words']}）"))
    if action == "bible_fill":
        # 补齐只能补「已有的卡」：把现有卡与已有字段全摆出来，模型只填缺的
        parts.append(("现有设定卡（name 必须逐字一致；只补缺的字段，不要改已有内容）",
                      bible_fill_inventory(storage, novel_uid)))
    if action in ("gen_chapter", "chapter_card", "continue"):
        if rules:
            parts.append(("世界观硬规则（不可违反）", rules))
        vol = {}
        if chapter_id:
            ch = storage.get_chapter(chapter_id)
            vol = _volume_of(novel, (ch or {}).get("volume_idx", 1))
        outline = novel.get("synopsis") or ""
        if vol.get("summary"):
            outline += f"\n\n【本卷纲】\n{vol['summary']}"
        parts.append(("总纲", outline))
        parts.append(("人物名册（只允许使用其中的人物，称呼用标准名或别名；"
                      "对话按「说话方式」分声）",
                      build_roster(storage, novel_uid)))
        # 近 3 章高频意象（本章避让）：连续生成最容易同一个比喻用三遍
        avoid = imagery_avoid_text(storage, novel_uid,
                                   current_chapter_id=chapter_id)
        if avoid:
            parts.append(("近 3 章高频意象（本章尽量避让——换新的意象，"
                          "别再用同样的比喻/物件/画面）", avoid))

    if action in ("gen_chapter", "continue", "chapter_card") and chapter_id:
        ch = storage.get_chapter(chapter_id)
        card = ch.get("card") or {}
        for name in (card.get("characters") or []):
            hit = next((c for c in b["character"]
                        if c["name"] == name
                        or name in (c.get("extras") or {}).get("aliases", [])), None)
            if hit:
                ex = hit.get("extras") or {}
                body = f"（基础）{hit.get('content') or ''}"
                goals = ex.get("goals") or {}
                tri = "；".join(filter(None, [
                    f"表面追求：{goals.get('surface', '')}" if goals.get("surface") else "",
                    f"深层渴望：{goals.get('deep', '')}" if goals.get("deep") else "",
                    f"灵魂需求：{goals.get('soul', '')}" if goals.get("soul") else "",
                ]))
                if tri:
                    body += f"\n（驱动力三角）{tri}"
                for key, label in (("secrets", "秘密"), ("weaknesses", "弱点"),
                                   ("speech", "台词风格")):
                    if ex.get(key):
                        body += f"\n（{label}）{ex[key]}"
                if ex.get("state"):
                    body += f"\n（当前状态）{ex['state']}"
                parts.append((f"人物卡·{hit['name']}", body))
        fo = open_foreshadows(storage, novel_uid, include_candidates=True)
        fb_beats = {f["name"]: f for f in fo}
        if fo:
            lines = "\n".join(
                f"- 【{f['fb'] or 'FB?'}】{f['name']}"
                + ("（候选：后文再出现才算真伏笔，可收可不收）"
                   if f.get("candidate") else "")
                + f"（强度{f['strength']}/10，埋于第{f['planted_ch'] or '?'}章"
                + (f"，建议位置：{f['suggest_pos']}" if f.get("suggest_pos") else "")
                + f"）：{f['content']}"
                + (f"\n  埋设画面：{f['plant_beat']}" if f.get("plant_beat") else "")
                + (f"\n  回收揭示：{f['pay_beat']}" if f.get("pay_beat") else "")
                for f in fo)
            parts.append(("未收伏笔账本（只可回收其中登记的伏笔）", lines))
        dash = _plotline_dashboard(b)
        if dash:
            parts.append(("剧情线仪表盘（各线目标与当前进度；本章贴着进度推进，"
                          "不要跳线、不要倒退、更不要提前收线）", dash))
        anchor_txt = _anchor_lines(timeline_anchors(storage, novel_uid))
        if anchor_txt:
            parts.append(("时间死线（不得漂移、不得静默过期；"
                          "涉及期限就按期推进）", anchor_txt))
        rows = storage.list_chapters(novel_uid, with_body=False)
        prevs = [r for r in rows if r["id"] != chapter_id and r.get("summary")]
        recent = prevs[-_PREV_SUMMARY_CHAPTERS:]
        if recent:
            def _prev_line(r):
                line = (f"- 第{chapter_global_no(storage, novel_uid, r['id'], rows)}章"
                        f"《{r['title'] or '未命名'}》：{r['summary']}")
                fs = r.get("facts") or []
                if fs:
                    # 结构化必记事实优先于复述摘要——长线一致性的权威来源
                    line += "\n  必记：" + "；".join(
                        str(f)[:100] for f in fs[:8])
                return line
            chain = "\n".join(_prev_line(r) for r in recent)
            parts.append(("前情摘要（最近有摘要的章节；「必记」是硬事实）",
                          chain))
        last_timeline = next((r.get("timeline") for r in reversed(rows)
                              if r["id"] != chapter_id and r.get("timeline")), "")
        if last_timeline:
            parts.append(("时间线近况（本章时间必须衔接）", last_timeline))
        pos = next((i for i, r in enumerate(rows) if r["id"] == chapter_id), None)
        if pos is not None and pos > 0:
            prev = rows[pos - 1]
            prev_body = (storage.get_chapter(prev["id"]) or {}).get("body") or ""
            tail = prev_body[-_PREV_TAIL_CHARS:]
            if tail:
                parts.append((f"上一章《{prev['title'] or '未命名'}》结尾原文", tail))
        if action == "continue" and (ch.get("body") or "").strip():
            # 续写必须看得见本章现稿：不带现稿时模型只能凭细纲瞎接，
            # 且 run_generation_action 的 continue 分支是「现稿 + 续写」拼接
            parts.append(("本章现稿（接着末尾往下续写，不要重复原文）",
                          ch.get("body") or ""))
        checklist = None
        if ch.get("outline") or card:
            checklist = format_card_checklist(
                ch, card, fb_beats, (pos + 1) if pos is not None else None,
                total=len(rows))
            parts.append(("本章细纲（必须逐条落实）", checklist))
        # 大事记只留前情摘要窗口覆盖不到的更早章：窗口内两处重复注入会稀释注意力
        recent_ids = {r["id"] for r in recent}
        digests = [r for r in rows if r["id"] != chapter_id and r.get("summary")
                   and r["id"] not in recent_ids]
        if digests:
            idx_of = {r["id"]: i + 1 for i, r in enumerate(rows)}
            lines = [f"- 第{idx_of.get(r['id'], 0)}章"
                     f"《{r['title'] or '未命名'}》：{r['summary']}"
                     for r in digests]
            parts.append(("全书大事记（更早章节，最近章节见前情摘要）",
                          "\n".join(lines)))
        if action == "gen_chapter" and checklist:
            # 双锚点：写正文时清单紧贴【任务】再给一遍，
            # 长上下文（名册/账本/大事记）不稀释对细纲的注意力
            parts.append(("本章细纲（最终对照——写完逐条自检后再交稿）", checklist))

    if action == "verify_chapter" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文（待自检）", ch.get("body") or "", 16000))
        card = ch.get("card") or {}
        if ch.get("outline") or card:
            fb_beats = {f["name"]: f for f in open_foreshadows(storage, novel_uid)}
            cno = chapter_global_no(storage, novel_uid, chapter_id)
            parts.append(("本章细纲（对照基准）",
                          format_card_checklist(
                              ch, card, fb_beats, cno or None,
                              total=len(storage.list_chapter_ids(novel_uid)))))
        # 一致性四查（时间线/硬规则/名册外人物/伏笔）必须给足对照材料，
        # 只有正文+细纲时结构上查不出来（review 分支同款全套）
        parts.append(("人物名册（正文只能用名册人物，细纲排期的新人物除外）",
                      build_roster(storage, novel_uid), 10 ** 9))
        if rules:
            parts.append(("世界观硬规则", rules, 10 ** 9))
        tl = next((r.get("timeline") for r in reversed(
            storage.list_chapters(novel_uid, with_body=False))
            if r["id"] != chapter_id and r.get("timeline")), "")
        if tl:
            parts.append(("时间线近况", tl, 10 ** 9))
        fo_all = storage.list_bible(novel_uid, "foreshadow")
        if fo_all:
            stage = {"planned": "规划中", "planted": "已埋设",
                     "reinforced": "已强化", "paid": "已回收"}
            lines = []
            for c in fo_all:
                ex = c.get("extras") or {}
                st = stage.get(ex.get("status", "planted"),
                               ex.get("status", ""))
                lines.append(f"- 【{ex.get('fb') or 'FB?'}】{c['name']}：{st}"
                             + (f"（埋于第{ex.get('planted_ch') or '?'}章）"
                                if ex.get("planted_ch") else ""))
            parts.append(("伏笔账本（全部状态）", "\n".join(lines), 10 ** 9))
        _a1 = _anchor_lines(timeline_anchors(storage, novel_uid))
        if _a1:
            parts.append(("时间死线（核对：不得漂移，期限内该发生的事必须按期发生）",
                          _a1, 1500))
        _d1 = _plotline_dashboard(b)
        if _d1:
            parts.append(("剧情线仪表盘（核对本章是否跳线/倒退/提前收线）",
                          _d1, 2000))

    if action == "polish_chapter" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文（润色对象，只改措辞不改事实）",
                      ch.get("body") or "", 16000))

    if action == "archive" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文（存档对象）", _clip(ch.get("body") or "", 16000), 16000))
        states = []
        for c in b["character"]:
            ex = c.get("extras") or {}
            states.append(f"- {c['name']}：{_clip(ex.get('state') or '（无记录）', 200)}")
        if states:
            parts.append(("人物当前状态（写本章前的状态基线）",
                          "\n".join(states), 4000))
        fo = open_foreshadows(storage, novel_uid, include_candidates=True)
        if fo:
            lines = "\n".join(f"- {f['name']}"
                              + ("（候选）" if f.get("candidate") else "")
                              + f"（埋于第{f['planted_ch'] or '?'}章）"
                              for f in fo)
            parts.append(("当前未收伏笔", lines, 800))

    if action == "review" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("待审查正文", ch.get("body") or "", 16000))
        # 细纲是审查的对照基准：埋点/回收逐条勾，不能只凭正文自洽
        card = ch.get("card") or {}
        if ch.get("outline") or card:
            fb_beats = {f["name"]: f for f in open_foreshadows(storage, novel_uid)}
            cno = chapter_global_no(storage, novel_uid, chapter_id)
            parts.append(("本章细纲（对照基准，必须逐条落实）",
                          format_card_checklist(
                              ch, card, fb_beats, cno or None,
                              total=len(storage.list_chapter_ids(novel_uid)))))
        parts.append(("人物名册", build_roster(storage, novel_uid), 10**9))
        if rules:
            parts.append(("世界观硬规则", rules, 10**9))
        fo = storage.list_bible(novel_uid, "foreshadow")
        if fo:
            lines = []
            for c in fo:
                ex = c.get("extras") or {}
                s = ex.get("strength") or 5
                if ex.get("status") == "candidate":
                    st = "候选（后文再出现才算真伏笔，不强制回收）"
                    tier = "候选"
                else:
                    st = ("已收" if ex.get("status") == "paid"
                          else f"未收（埋于第{ex.get('planted_ch') or '?'}章）")
                    tier = "必收" if fb_must_pay(s) else "点缀"
                lines.append(f"- {c['name']}（强度{s}/10·{tier}）：{st}")
            parts.append(("伏笔账本", "\n".join(lines), 1500))
        _a2 = _anchor_lines(timeline_anchors(storage, novel_uid))
        if _a2:
            parts.append(("时间死线（核对：期限漂移/死线前没兑现都要报）", _a2, 1500))
        _d2 = _plotline_dashboard(b)
        if _d2:
            parts.append(("剧情线仪表盘（核对跳线/倒退/提前收线）", _d2, 2000))

    if action == "synopsis_draft":
        chars = "\n".join(_char_display(c) for c in b["character"])
        if chars:
            parts.append(("人物", chars, 3000))
        worlds = "\n".join(f"- {c['name']}：{_clip(c.get('content') or '', 200)}"
                           for c in b["world"])
        if worlds:
            parts.append(("世界观", worlds, 2000))
        if prompt and not revise:
            # 修稿轮的 prompt 是第一读者意见，不是作者想法（别张冠李戴）
            parts.append(("作者想法", _clip(prompt, 1000), 1000))

    if action == "verify_synopsis":
        parts.append(("待校验总纲", novel.get("synopsis") or "", 20000))
        if prompt:
            parts.append(("作者简述（校验总纲是否兑现了它）",
                          _clip(prompt, 1000), 1000))

    if action == "book_review":
        parts.append(("总纲", _clip(novel.get("synopsis") or "", 4000), 4500))
        vols = novel.get("volumes") or []
        if vols:
            parts.append(("卷纲", "\n".join(
                f"- 第{v.get('idx')}卷《{v.get('title') or ''}》："
                f"{_clip(v.get('summary') or '', 150)}" for v in vols), 5000))
        rows = storage.list_chapters(novel_uid, with_body=False)
        lines = []
        for i, r in enumerate(rows, 1):
            if not (r.get("word_count") or 0):
                continue
            bits = [f"- 第{i}章《{r.get('title') or '无题'}》："
                    f"{_clip(r.get('summary') or '（无摘要）', 120)}"]
            if r.get("facts"):
                bits.append("  必记："
                            + "；".join(str(f)[:80] for f in r["facts"][:6]))
            if r.get("timeline"):
                bits.append(f"  时间：{_clip(r.get('timeline'), 60)}")
            lines.append("\n".join(bits))
        parts.append(("章节现状（摘要/必记事实/时间线，按章序）",
                      "\n".join(lines) or "（还没有已写章节）", 24000))
        roster = build_roster(storage, novel_uid)
        st_lines = [f"- {c['name']}：{_clip((c.get('extras') or {}).get('state'), 100)}"
                    for c in b["character"]
                    if (c.get("extras") or {}).get("state")]
        if st_lines:
            roster += "\n（人物当前状态）\n" + "\n".join(st_lines)
        parts.append(("人物名册与状态", roster))
        fo_all = storage.list_bible(novel_uid, "foreshadow")
        if fo_all:
            lines = []
            for c in fo_all:
                ex = c.get("extras") or {}
                lines.append(
                    f"- 【{ex.get('fb') or 'FB?'}】{c['name']}"
                    f"（{ex.get('status') or '?'}，强度{ex.get('strength') or 5}，"
                    f"埋于第{ex.get('planted_ch') or ex.get('candidate_ch') or '?'}章）")
            parts.append(("伏笔账本（全状态，查埋收顺序与孤儿坑）",
                          "\n".join(lines), 3000))
        _a5 = _anchor_lines(timeline_anchors(storage, novel_uid))
        if _a5:
            parts.append(("时间死线", _a5, 1500))
        _d5 = _plotline_dashboard(b)
        if _d5:
            parts.append(("剧情线仪表盘", _d5, 2000))

    if action == "volume_summary" and prompt:   # prompt = 卷号
        rows = [r for r in storage.list_chapters(novel_uid, with_body=False)
                if r["volume_idx"] == int(prompt) and r.get("summary")]
        idx_of = {rid: i for i, rid in
                  enumerate(storage.list_chapter_ids(novel_uid), 1)}
        chain = "\n".join(f"- 第{idx_of.get(r['id'], 0)}章"
                          f"《{r['title'] or ''}》：{_clip(r['summary'], 200)}"
                          for r in rows)
        parts.append((f"第{prompt}卷各章摘要", chain, 6000))

    if action == "bible_from_synopsis":
        parts.append(("总纲", _clip(novel.get("synopsis") or "", 4000), 4000))
        if prompt:
            parts.append(("作者简述", _clip(prompt, 1000), 1000))
        # 已有设定要锁名：再生成/补全时禁止另起一套人名（书名不在此列，书名可改）
        roster = build_roster(storage, novel_uid)
        if roster.strip():
            parts.append(("已有人员名单（禁止改名/另起一套）", roster, _BUDGET["roster"]))

    if action == "foreshadow_plan":
        # 伏笔必须用同一套专名。缺这段时模型会自创「江迟/九鼎/苏晚」——
        # 与人物卡的「尘埃/王座」对不上（真实环境踩过）。
        parts.append(("总纲", _clip(novel.get("synopsis") or "", _BUDGET["outline"]),
                      _BUDGET["outline"] + 900))
        parts.append(("人物名册（伏笔只能用这些人名/别名，禁止新造主角名）",
                      build_roster(storage, novel_uid), _BUDGET["roster"]))
        if rules:
            parts.append(("世界观硬规则（游戏名/地名以此为准）", rules,
                          _BUDGET["rules"]))

    if action == "book_plan":
        parts.append(("篇幅要求", f"{length_preset['total']}；分 {length_preset['volumes']}；"
                      f"细纲为第一卷 {length_preset['chapters']}；{length_preset['words']}",
                      300))
        parts.append(("总纲", _clip(novel.get("synopsis") or "", _BUDGET["outline"]), _BUDGET["outline"] + 900))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        worlds = "\n".join(f"- {c['name']}：{_clip(c.get('content') or '', 100)}"
                           + (f"（硬规则：{_clip((c.get('extras') or {}).get('rules') or '', 80)}）"
                              if (c.get('extras') or {}).get('rules') else "")
                           for c in b["world"])
        if worlds:
            parts.append(("世界观", worlds, 1200))
        fo = open_foreshadows(storage, novel_uid, include_candidates=True)
        if fo:
            lines = "\n".join(f"- 【{f['fb'] or 'FB?'}】{f['name']}"
                              + ("（候选）" if f.get("candidate") else "")
                              + f"（强度{f['strength']}/10，"
                              + (f"建议位置：{f['suggest_pos']}）" if f['suggest_pos'] else "）")
                              for f in fo)
            parts.append(("伏笔规划", lines, 1200))
        # 剧情线与时间死线必须参与卷纲排布：只排伏笔会把线压歪、把死线排漏
        _d6 = _plotline_dashboard(b)
        if _d6:
            parts.append(("剧情线仪表盘（卷纲与细纲要贴着各线进度分段，"
                          "不跳线、不倒退、不提前收线）", _d6, 2000))
        _a6 = _anchor_lines(timeline_anchors(storage, novel_uid))
        if _a6:
            parts.append(("时间死线（标了兑现章号的必须排进对应章节的细纲）",
                          _a6, 1500))
        rows6 = storage.list_chapters(novel_uid, with_body=False)
        tl6 = next((r.get("timeline") for r in reversed(rows6)
                    if r.get("timeline")), "")
        if tl6:
            parts.append(("时间线近况（排细纲时时间要衔接）", tl6, 1000))

    if action == "volume_plan":
        vol_idx = int(prompt) if str(prompt).strip().isdigit() else 1
        vol = _volume_of(novel, vol_idx)
        parts.append(("总纲", _clip(novel.get("synopsis") or "", _BUDGET["outline"]),
                      _BUDGET["outline"] + 900))
        if vol.get("summary"):
            parts.append((f"第{vol_idx}卷卷纲（本次要细化的卷）",
                          _clip(vol["summary"], 1200), 1200))
        vols_all = novel.get("volumes") or []
        if len(vols_all) > 1:
            # 本卷在全书里的位置 + 结局归属：不知道剩余卷数就会提前收线/硬拗结局
            lines = "\n".join(
                f"- 第{v.get('idx')}卷《{v.get('title') or ''}》："
                f"{_clip(v.get('summary') or '', 80)}"
                + ("（本次细化的就是这卷）"
                   if int(v.get('idx') or 0) == vol_idx else "")
                for v in vols_all)
            parts.append(("全书分卷结构（确认本卷位置与结局归属）", lines, 3000))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        fo = open_foreshadows(storage, novel_uid, include_candidates=True)
        if fo:
            lines = "\n".join(
                f"- 【{f['fb'] or 'FB?'}】{f['name']}"
                + ("（候选）" if f.get("candidate") else "")
                + f"（强度{f['strength']}/10，"
                f"埋于第{f['planted_ch'] or '?'}章"
                + (f"，建议位置：{f['suggest_pos']}" if f['suggest_pos'] else "")
                + f"）：{_clip(f['content'], 100)}" for f in fo)
            parts.append(("未收伏笔账本", lines, _BUDGET["foreshadow"]))
        _d3 = _plotline_dashboard(b)
        if _d3:
            parts.append(("剧情线仪表盘（各线当前进度；排细纲要贴着进度走）",
                          _d3, 2000))
        _a3 = _anchor_lines(timeline_anchors(storage, novel_uid))
        if _a3:
            parts.append(("时间死线（细纲必须把死线排进兑现章节）", _a3, 1500))
        rows = storage.list_chapters(novel_uid, with_body=False)
        prevs = [r for r in rows if r.get("summary")][-_PREV_SUMMARY_CHAPTERS:]
        if prevs:
            chain = "\n".join(
                f"- 第{chapter_global_no(storage, novel_uid, r['id'], rows)}章"
                f"《{r['title'] or ''}》：{_clip(r['summary'], _BUDGET['prev_summary'])}"
                for r in prevs)
            parts.append(("前情摘要（新章节必须衔接）", chain,
                          _BUDGET["prev_summary"] * 3 + 200))
        last_timeline = next((r.get("timeline") for r in reversed(rows)
                              if r.get("timeline")), "")
        if last_timeline:
            parts.append(("时间线近况（本卷第一章必须衔接）",
                          _clip(last_timeline, 200), _BUDGET["timeline"]))
        if rows:
            # 上一卷/上一章结尾原文：无摘要链时的强关联兜底
            prev = rows[-1]
            prev_body = (storage.get_chapter(prev["id"]) or {}).get("body") or ""
            tail = _clip(prev_body[-_BUDGET["prev_tail"]:],
                         _BUDGET["prev_tail"])
            if tail:
                parts.append((f"全书最后一章《{prev['title'] or '未命名'}》结尾原文"
                              "（新卷第一章必须自然衔接）", tail, _BUDGET["prev_tail"]))
        existing = [r for r in rows if r["volume_idx"] == vol_idx]
        if existing:
            names = "、".join(f"《{r['title'] or ''}》" for r in existing[:10])
            parts.append(("本卷已有章节（新细纲不得重复）",
                          _clip(names, 400), 400))

    if action == "replan":
        # 结构复盘：给「活的大纲」判断剩余章数够不够——扩/缩都基于这张现状表
        parts.append(("总纲", _clip(novel.get("synopsis") or "", 4000), 4500))
        vols = novel.get("volumes") or []
        if vols:
            parts.append(("卷纲", "\n".join(
                f"- 第{v.get('idx')}卷《{v.get('title') or ''}》："
                f"{_clip(v.get('summary') or '', 150)}" for v in vols), 5000))
        rows = storage.list_chapters(novel_uid, with_body=False)
        lines = []
        for i, r in enumerate(rows, 1):
            state = "已写" if (r.get("word_count") or 0) else "未写"
            line = (f"- 第{i}章 id={r['id']} 卷{r.get('volume_idx')}《"
                    f"{r.get('title') or '无题'}》[{state}] "
                    f"{_clip(r.get('outline') or '', 40)}")
            if r.get("summary"):
                line += f"｜摘要：{_clip(r.get('summary') or '', 60)}"
            lines.append(line)
        if not lines:
            lines.append("（还没有章节）")
        parts.append(("章节现状（id 是可操作对象；只有 [未写] 的章许增删）",
                      "\n".join(lines), 16000))
        fo = open_foreshadows(storage, novel_uid)
        if fo:
            parts.append(("未收伏笔（扩出来的章要给它们找归宿）", "\n".join(
                f"- {f['name']}（强度{f['strength']}/10，"
                f"埋于第{f['planted_ch'] or '?'}章）" for f in fo), 3000))
        _d4 = _plotline_dashboard(b)
        if _d4:
            parts.append(("剧情线仪表盘（判断剧情走没走到位）", _d4, 2000))

    if action == "fix_issue" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文", _clip(ch.get("body") or "", 16000), 16000))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        if rules:
            parts.append(("世界观硬规则", rules, _BUDGET["rules"]))
        fo_all = storage.list_bible(novel_uid, "foreshadow")
        if fo_all:
            stage_txt = {"planned": "规划中", "planted": "已埋设",
                         "reinforced": "已强化", "paid": "已回收"}
            lines = []
            for c in fo_all:
                ex2 = c.get("extras") or {}
                st2 = stage_txt.get(ex2.get("status", "planted"),
                                    ex2.get("status", ""))
                tail = (f"（埋于第{ex2.get('planted_ch') or '?'}章）"
                        if ex2.get("planted_ch") else "")
                lines.append(f"- 【{ex2.get('fb') or 'FB?'}】{c['name']}：{st2}{tail}")
            parts.append(("伏笔账本", "\n".join(lines), 1500))

    if action == "chapter_summary" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文", _clip(ch.get("body") or "", 16000), 16000))

    # 组装：全量拼接，不裁剪（上下文 1M）
    kept = []
    for item in parts:
        label, content = item[0], item[1]
        kept.append(f"【{label}】\n{_clip(content)}")

    action_cfg = _ACTIONS.get(action)
    if action_cfg is None:
        raise ValueError(f"未知的小说 AI 动作：{action}")
    user = "\n\n".join(kept)
    if user:
        user += "\n\n"
    instruction = action_cfg["instruction"]
    if action == "restyle":
        instruction = (f"请改写选中文本的文风，让它{prompt or '更正式、书面化'}。"
                       "保持情节事实与人物语气，只输出改写后文本。")
    if action == "synopsis_draft" and revise:
        instruction = ("请按【第一读者意见】定向修订【上一版总纲】："
                       "达标部分原样保留，逐条修复缺口，"
                       "输出修订后的完整总纲（叙述体，要素一个都不能少）。")
    user += f"【任务】{instruction}"
    if action == "book_plan":
        # 档位数字贴着【任务】给：任务指令是模型最优先遵循的部分，
        # 只放上文篇幅块里曾被示例数字带偏（短篇也出 3 卷）
        lp = length_preset
        user += (f"\n【篇幅硬约束】按 {lp['label']} 档执行——"
                 f"volumes 只出 {lp['volumes']}；chapters 只出 {lp['chapters']}。"
                 "超出即为废稿。")
    if selection:
        user += f"\n\n【用户选中的文本】\n{selection[:6000]}"
    if revise and action == "gen_chapter":
        prev_body = ""
        if chapter_id:
            prev_body = (storage.get_chapter(chapter_id) or {}).get("body") or ""
        if prev_body:
            user += ("\n\n【上一版正文（定向修正：达标段落原样保留，"
                     "只按评审意见修复缺口，禁止另起炉灶；"
                     "输出修正后的完整全文，不是 diff）】\n"
                     + prev_body)
        if prompt:
            user += f"\n\n【评审意见（逐条修复）】\n{prompt[:2000]}"
    elif revise and action == "synopsis_draft":
        user += ("\n\n【上一版总纲（定向修订：达标部分原样保留，"
                 "只按第一读者意见修缺口，输出修订后的完整总纲）】\n"
                 + (novel.get("synopsis") or ""))
        if prompt:
            user += f"\n\n【第一读者意见（逐条修复）】\n{prompt[:2000]}"
    elif prompt and action == "fix_issue":
        # 指令里引用的就是这个标签，问题本体必须真的带上（否则模型只能瞎猜）
        user += f"\n\n【待修复问题】\n{prompt[:2000]}"
    elif prompt and action == "bible_fill":
        # 机器生成的缺失清单：标签与指令里的【待补清单】对齐
        user += f"\n\n【待补清单（逐条补齐，只补这些卡）】\n{prompt[:4000]}"
    elif prompt and action in ("gen_chapter", "continue", "polish", "shorten",
                               "expand", "review", "chapter_card",
                               "book_plan", "foreshadow_plan", "replan"):
        # synopsis_draft 不在此列：简述已作为【作者想法】进上下文，别重复注入；
        # bible_from_synopsis 同理走【作者想法】。JSON 动作必须让重试提示
        # 真的进 prompt——否则「只输出 JSON」的纠错被静默丢弃，重试等于没试
        user += f"\n\n【作者附加要求】\n{prompt[:2000]}"
    if action in ("gen_chapter", "continue", "verify_chapter", "archive",
                  "review"):
        # 可查资源目录：告诉模型有工具、优先工具取证据，别在长上下文里硬找。
        # 措辞避开「存档/issues/misses」——批量测试按任务串分发假响应靠这些关键词
        user += ("\n【可调用工具】在写作、评审或写回状态时，"
                 "可自主调用工具按需查证："
                 "人物卡、世界观规则、伏笔账本、时间线、剧情线、章节列表/摘要/"
                 "正文切片、全文检索。优先用工具取原文证据，"
                 "禁止臆造上下文里没有的细节；查不到就按已确认的事实写。")
    system = SYSTEM_RULES
    if style_sys:
        system = style_sys + "\n\n" + system
    style_ref = style_ref_text(storage, novel)
    if style_ref:
        system = style_ref + "\n\n" + system
    meta = _book_meta(novel)
    if meta:
        system = meta + "\n\n" + system
    return system, user, action_cfg.get("temperature", 0.7)


_ACTIONS = {
    "gen_chapter": {
        "instruction": "请严格按【本章细纲（必须逐条落实）】写出本章完整正文。\n"
                       "硬性清单（写完前逐条自检，缺一条就补）：\n"
                       "1. 【必须埋设】按 beat 把元素自然写进情节——它必须是情节"
                       "本身的组成部分（人物本来就会做的动作、本来就会说的话），"
                       "禁止为落实清单生硬摆拍物件或台词。\n"
                       "2. 【必须回收】每条都要完成揭示，但揭示必须长在情节里："
                       "禁止角色突然总结式揭晓、禁止为收线硬加解释性对话。\n"
                       "3. 【必须强化】的线索要明显加重。\n"
                       "4. 细纲的冲突与转折（尤其「大/重大」）必须完整呈现，不能只写气氛。\n"
                       "5. 有【逐拍施工表】时按拍序推进：未完成上一拍不进入下一拍，"
                       "每拍字数与配比偏差不超过 30%；无施工表则按场景自然分段。\n"
                       "6. 字数达到「字数目标」的 ±10%；内容不够就加深场景、对话与内心，"
                       "不要注水，也不要写太短。\n"
                       "7. 时间地点衔接【时间线近况】；人物只用名册，言行符合人物卡当前状态。\n"
                       "8. 结局纪律（按细纲标题的「全书第 X 章 / 共 N 章」判断）："
                       "不是全书最后一章就禁止结局化收束——主线大坑不许在此了结、"
                       "人物命运不许定格，把悬念推进到下一章；"
                       "只有全书最后一章才按总纲的结局落点收线，"
                       "不许提前写完，也不许在非末章硬拗一个结尾。\n"
                       "9. 章末留口子：结尾停在一个未闭合的口子上（没回答的一句话、"
                       "没兑现的动作、新冒出来的疑问）——不必是悬念，更不必登记成伏笔，"
                       "只是让读者想翻下一章。\n"
                       "10. 人物要前进一寸：本章结束时，至少有一个人物的状态、认知或关系"
                       "与开头不同；一章下来人人都原地踏步＝白写。\n"
                       "11. 通读自检：语句通顺、指代明确、前后无矛盾，不通的句子改顺再交稿；"
                       "对照铁律黑名单删掉所有陈词滥调。\n"
                       "排版为网文体：短段高频换行——每段只写 1-2 句"
                       "（一个动作/一句对话/一个画面），禁止长段落；"
                       "段首两个全角空格缩进，段间空一行，"
                       "不用 Markdown 标题、加粗、列表或代码块。\n"
                       "写到最后一段就结束，不要输出存档、登记、设定说明等任何正文之外的内容。",
        "revise_instruction": "上一版正文未通过评审。基于【上一版正文】定向修正，"
                       "禁止推翻重来：达标段落原样保留，仅按【评审意见（逐条修复）】"
                       "逐条修复缺口，其余情节、细节保持一致。"
                       "输出修正后的完整全文（不是 diff），排版与铁律同首稿要求；"
                       "写到最后一段就结束，不输出任何正文之外的内容。",
        "temperature": 0.65,
    },
    "continue": {
        "instruction": "请接着【本章现稿】的末尾继续写作（没有现稿就从头写起）："
                       "衔接已有内容的语气与节奏，续写 500-1500 字即可停下。"
                       "只输出新增的续写内容——不要重复原文，"
                       "更不要把现稿整段再抄一遍。"
                       "排版为网文体：每段 1-2 句、短段高频换行，"
                       "段首两个全角空格缩进、段间空一行，不用 Markdown 标记。",
        "temperature": 0.75,
    },
    "chapter_card": {
        "instruction": "请基于总纲、卷纲、前情与未收伏笔，起草下一章的章节卡。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"title":"章名","outline":"一句话章纲","characters":["人物标准名"],'
                       '"scene":"场景","conflict":"目标/冲突/转折，写清这一章必须发生什么",'
                       '"suspense":1到10的悬念强度,"turn":"无|小|大|重大 之一的转折量级",'
                       '"target_words":目标字数数字,'
                       '"foreshadow_ops":{'
                       '"plant":[{"name":"伏笔名","beat":"正文里怎么埋：具体物件/动作/台词，可直接拍摄"}],'
                       '"reinforce":[{"name":"线索名","beat":"怎么加深"}],'
                       '"pay":[{"name":"要回收的伏笔名","beat":"怎么揭示/收线"}]},'
                       '"time_place":"时间地点（衔接前文时间）",'
                       '"beats":[{"desc":"这一拍发生什么，可直接施工",'
                       '"words":本拍目标字数}]}。'
                       "characters 只能选名册中的人物；pay 只能从未收伏笔账本里选，"
                       "回收以自然为第一原则：**剧情节奏确实到点的才排**，"
                       "宁可空着也不硬凑数量——堆积的坑由系统排期兜底，不用你凑数；"
                       "候选钩子（账本里标「候选」）只有剧情自然要收时才排；"
                       "plant 要克制——只埋剧情确有必要的钩子，"
                       "beat 必须具体到能直接写进正文的物件/动作/台词，"
                       "不要写「埋下伏笔」这种空话；"
                       "conflict 是正文的施工图：必须写明本章要发生的具体事件、"
                       "对立方与结局走向，禁止「主角陷入纠结」这类无法核对的空话；"
                       "outline 给出可检验的一句话事件（谁做了什么、结果如何）；"
                       "beats 给 3-6 拍施工表：按事件切分、words 之和 ≈ target_words"
                       "（±10%），每拍结尾留钩或满足点，"
                       "desc 写到能直接开写（谁在哪做什么、结果如何）；"
                       "悬念强度与转折量级按剧情节奏诚实评估。",
        "temperature": 0.6,
    },
    "archive": {
        "instruction": "请通读本章正文，对照人物当前状态基线与当前未收伏笔，"
                       "输出本章存档。只输出 JSON（不要代码块包裹），格式："
                       '{"summary":"本章事件摘要（200-300字，事件层面，供后文当前情）",'
                       '"key_facts":["本章之后必须记住的硬事实，3-5条：'
                       '人物状态变化、时间锚点、本章新埋伏笔、新立规则；'
                       '每条一句话、可独立核对，只写本章新增"],'
                       '"timeline":"本章故事内时间推进（如：第3天夜→第4天晨）",'
                       '"plotline_updates":[{"name":"剧情线名",'
                       '"progress":"本章之后该线推进到的阶段，一两句话"}],'
                       '"anchors_resolved":["本章兑现的时间死线名（时间基准里登记的）"],'
                       '"character_updates":[{"name":"标准名","state":"本章结束后的完整当前状态"}],'
                       '"new_characters":[{"name":"名册外新人物","desc":"一句话设定"}],'
                       '"foreshadow_planted":[{"name":"伏笔名","content":"伏笔内容",'
                       '"strength":1到10,"suggest_pos":"建议回收位置"}],'
                       '"foreshadow_reinforced":[{"name":"账本中已有并本章强化的伏笔名"}],'
                       '"foreshadow_paid":[{"name":"回收的伏笔名"}],'
                       '"world_updates":[{"name":"设定名","content":"补充设定",'
                       '"rules":"本章新立的硬规则（可选）：会持续约束后文、'
                       '写进后续所有生成的铁律清单"}]}。'
                       "character_updates 覆盖名册内本章有状态变化的人物"
                       "（state 写全量现状）；没有变化的类别输出空数组。\n"
                       "登记标准（宁缺毋滥，乱登记会污染设定集）：\n"
                       "1. foreshadow_planted 是「候选池」入口：新钩子先入候选池，"
                       "后文真的再回来才升格为正式伏笔——所以宁可不报。"
                       "自问一句：「这条线再也不出现，读者会觉得被骗吗？」"
                       "只有答「会」才登记。随口的一句对话、一次性道具、场景陈设、"
                       "情绪描写、只影响本章的小悬念，一律不登记。\n"
                       "2. 账本已有的伏笔再次出现请放进 foreshadow_reinforced"
                       "（候选会因此升格为真伏笔），不要重复登记；"
                       "本章最多登记 3 条新钩子，多的直接丢弃。\n"
                       "3. strength 认真打分：氛围点缀 1-4（不会被强制回收）、"
                       "卷级冲突 5-7、全书主线 8-10；没把握就给低分。\n"
                       "4. new_characters 只登记正文中确有其名、后文还会出场的人物，"
                       "无名路人不登记。\n"
                       "5. world_updates 只登记会持续约束后文的新世界观/新硬规则；"
                       "本章一次性的信息、人物个人状态不登记，已有设定的重复内容不要输出。"
                       "新立的硬规则必须写进该条的 rules 字段——只写进 content 的规则"
                       "不会进铁律清单，后文等于没立这条规则。\n"
                       "6. plotline_updates 只在本章确实推进了某条剧情线时输出"
                       "（progress 写该线走到哪个阶段），没推进就输出空数组；"
                       "没推进硬写会污染仪表盘。\n"
                       "7. anchors_resolved 只登记本章确实兑现的时间死线"
                       "（用时间基准里登记的死线名），还在半路就别报兑现。\n"
                       "不要臆造正文里没有的内容。",
        "temperature": 0.2,
    },
    "review": {
        "instruction": "请做一致性审查，只盯三件事：原文通顺、逻辑严谨、剧情严谨。"
                       "对照本章细纲清单、人物名册、硬规则、伏笔账本与时间线，"
                       "逐条列出本章正文的问题。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"issues":[{"type":"unknown_character|timeline|rule|'
                       'foreshadow|missed_plant|missed_pay|card_mismatch|text",'
                       '"detail":"问题描述","quote":"正文原句"}]}。'
                       "必报项（直接破坏阅读与剧情的）：\n"
                       "1. timeline：时间跳跃/倒流，与时间线断裂。\n"
                       "2. rule：违反世界观硬规则，或人物行为与人物卡设定明显冲突。\n"
                       "3. unknown_character：名册外且未被登记的人物直接说话办事。\n"
                       "4. card_mismatch：细纲里「大/重大」的冲突或转折在正文没有对应情节。\n"
                       "5. text：严重影响理解的语病、指代不明、前后矛盾的表述"
                       "（文风与措辞优劣不要报）。\n"
                       "伏笔类（只对清单里已排期的坑从严，不要盯账本里所有条目）：\n"
                       "6. missed_plant：「必须埋设」的 beat 指定的物件/动作/台词"
                       "在正文完全找不到对应画面才算；只要写到了，即使不够华丽也不算漏。\n"
                       "7. missed_pay：只针对上方清单里【必须回收】的条目——正文没有完成揭示"
                       "才算；账本里没被排成本章任务的条目（含点缀性弱伏笔），"
                       "收没收都不要报。\n"
                       "8. foreshadow：回收了账本不存在的伏笔、跳过强化直接回收长线、"
                       "或正文新埋了账本/细纲都没有的伏笔。\n"
                       "以下不要输出：埋得不够精彩、节奏偏快、时间只是略有延伸、"
                       "已登记伏笔的自然提及、文笔润色建议，以及任何「核对无误」的条目。\n"
                       "score 是你对「正文落实本章细纲」的自评（0-100 整数，"
                       "100=细纲要求全部落实）；系统还会按清单另行核算，"
                       "两者差得多以清单为准——请如实给分，别为了好看给满分。"
                       "没有实质问题输出 {\"issues\":[],\"score\":100}。"
                       "可选字段 \"note\"：一句话说明本章最主要的取舍"
                       "（给作者看的创作说明，如「把揭示挪到章末，中段留白」），没有就省略。",
        "temperature": 0.2,
    },
    "verify_chapter": {
        "instruction": "你是严格的责任编辑（评审与写作分离，你只评审不写作）。"
                       "对照【本章细纲（对照基准）】逐条核对【本章正文（待自检）】，"
                       "并用名册/硬规则/时间线/伏笔账本做一致性四查。"
                       "只输出 JSON（不要代码块包裹），两种格式之一："
                       '{"ok":true,"misses":[],"score":100} 或 '
                       '{"ok":false,"misses":[{"item":"细纲里的条目或一致性问题",'
                       '"type":"outline|missed_plant|missed_pay|text|timeline|rule|'
                       'unknown_character|foreshadow|ai_cliche",'
                       '"detail":"正文哪里没做到，指明缺口",'
                       '"evidence":"正文原句，一字不差照抄"}],"score":0-100}。\n'
                       "核对项：\n"
                       "1. 【必须埋设】每条 beat 在正文有可辨认的物件/动作/台词画面；"
                       "为凑清单硬塞的生硬摆拍不算落实，按 text 报。\n"
                       "2. 【必须回收】每条完成了揭示；靠角色总结式台词硬揭晓的"
                       "按 text 报。\n"
                       "3. 【必须强化】有明显加重。\n"
                       "4. 章纲/冲突：本章核心冲突真实发生、目标与对立方清楚"
                       "（三者都有对应段落），「大/重大」转折完整呈现。\n"
                       "5. 字数在字数目标 ±10% 以内（按中文字符粗估）。\n"
                       "6. 一致性：时间与【时间线近况】衔接；不违反硬规则；"
                       "正文说话办事的人物都在名册内——但细纲人物列表里出现、"
                       "名册暂无的角色视为本章新人物，不报 unknown_character"
                       "（登记由系统自动完成）；只回收账本登记过的伏笔。\n"
                       "7. 陈词滥调：正文出现「然而」「总而言之」「毫无疑问」"
                       "「显而易见」「随着……的发展」「双刃剑」等铁律黑名单套话，"
                       "按 ai_cliche 报出。\n"
                       "证据硬约束：每条 miss 必须带 evidence 正文原句（一字不差）；"
                       "找不到对应原句的缺口不得计入 misses。"
                       "只报硬伤，且只报这四类（其余一律不报）："
                       "① 时间断裂/倒流（timeline）；② 违反世界观硬规则或人物卡（rule）；"
                       "③ 名册外人物直接说话办事（unknown_character）；"
                       "④ 细纲「大/重大」的冲突或转折在正文没有对应情节（card_mismatch）；"
                       "外加铁律黑名单套话（ai_cliche）——这条是产品要求，必须报。"
                       "**明确不要报**：语病与错别字、文笔好坏、节奏快慢、段落长短、"
                       "伏笔埋得够不够精彩、字数是否刚好、主观喜好、还能更好的地方。"
                       "缺字漏词、比喻不够新这类小瑕疵不算缺口——"
                       "放行标准是「剧情连贯、没有大影响」，不是「完美」。"
                       "全部达标输出 {\"ok\":true,\"misses\":[],\"score\":100}。"
                       "可选字段 \"note\"：一句话说明本章最主要的取舍（给作者看的创作说明，"
                       "如「把揭示挪到章末，中段留白」），没有就省略。",
        "temperature": 0.2,
    },
    "fix_issue": {
        "instruction": "请针对【待修复问题】给出最小修复方案，不要扩大改动。"
                       "只输出 JSON（不要代码块包裹），按问题类型四选一："
                       '若问题是出现了名册外人物：'
                       '{"kind":"register_character","name":"人物标准名","desc":"依据正文的一句话人物设定"}；'
                       '若问题是伏笔与账本对不上（正文新埋了账本没有的伏笔）：'
                       '{"kind":"register_foreshadow","name":"伏笔名","content":"伏笔内容","strength":1到10}；'
                       '若问题是正文写错了（时间断裂、违反硬规则、语句不通影响理解、'
                       '细纲要求的埋设/回收没写进去、冲突或转折没落地）：'
                       '{"kind":"rewrite","original":"需要修改的正文原句，一字不改照抄",'
                       '"text":"修复后的完整段落，保持排版与前后文衔接"}；'
                       '若以上都不适用：{"kind":"unfixable","reason":"原因"}。'
                       "rewrite 的 original 必须与正文完全一致以便定位。",
        "temperature": 0.2,
    },
    "novel_title": {
        "instruction": "为这部小说拟一个中文书名（用于补书名，或在总纲/剧情演进后"
                       "换一个更贴切的名字）。要求：4-8 个字，"
                       "有画面感或悬念，贴合题材与篇幅；不要书名号、不要标点、"
                       "不要解释、不要换行。只输出书名本身。",
        "temperature": 0.9,
    },
    "style_digest": {
        "instruction": "请基于上述参考范文，提炼一份可直接指导写作的风格说明书，"
                       "逐项写清：\n"
                       "1. 句子与节奏：平均句长、长短句配比、段落长度与换行习惯；\n"
                       "2. 视角与人称：叙述视角、叙述者与主角的距离、时间处理；\n"
                       "3. 用词与意象：常用意象/比喻类型、口语与书面比例、"
                       "行业词或方言的使用；\n"
                       "4. 对话与标点：对话占比与推进方式、引号与语气词习惯、"
                       "破折号/省略号的用法；\n"
                       "5. 情绪与结构：场景如何推进、悬念与留白、段末与章末落点；\n"
                       "6. 禁忌清单：这套风格里绝不能出现的写法。\n"
                       "要求：写成可执行的规则（能照着写下一章），不复述情节、"
                       "不评价范文、不提作者、不用「该文」指代。"
                       "400-800 字，直接输出说明书正文。",
        "temperature": 0.3,
    },
    "synopsis_draft": {
        "instruction": "请基于作者简述，深思熟虑地起草本书总纲（这是全书的地基，要写透）。\n"
                       "必须覆盖以下要素，缺一不可：\n"
                       "1. 一句话主题 + 核心悬念问句：这本书到底在讲什么"
                       "（欲望/代价/成长/救赎…）；再用一个贯穿全书的问句勾住读者"
                       "（如「那封信里到底写了什么」），并写明答案在哪一段揭晓。\n"
                       "2. 世界观前提：时代/舞台/核心规则（超能力、制度、禁忌等）"
                       "——只写会制造冲突的规则，不堆设定。\n"
                       "3. 主角：起点状态 → 他相信的**错误信念** → 核心欲望与恐惧 → "
                       "弧线终点（他将变成谁、错误信念如何被击碎）。\n"
                       "4. 对手/反派：动机与主角的对位关系（不是脸谱恶人）；"
                       "另写 2-3 条核心关系（盟友/情感/师徒/家庭…）及其变化弧线"
                       "——关系怎么变，剧情就怎么走。\n"
                       "5. 核心冲突与金手指/变数，以及**赌注**：主角输了会失去什么、"
                       "为什么不能退。\n"
                       "6. 结构分段——严格按【篇幅与题材要求】自适应，禁止死套三幕：\n"
                       "   短篇（6-10 章）：起势→升级→收束 的紧凑单线，不设多幕；\n"
                       "   中篇（2-3 卷）：按卷分段（开局建立→中盘升级→卷末结算），"
                       "每段写清起点状态、关键转折点、段末状态；\n"
                       "   长篇（3-4 卷）：大结构可三幕可四幕，但必须与卷对应，"
                       "每幕写清起点、转折点、幕末状态。\n"
                       "   分段要与章数匹配：每段标注承担的章节区间，"
                       "统一写成「第 X-Y 章」格式（如「建立段：第 1-3 章」），"
                       "供后续卷纲/细纲对照；每段标注情绪曲线——中点低谷、"
                       "高潮、喘息章各在哪几章；结局只允许出现在最后一段的末章，"
                       "前面各段结尾只留悬念与转向，禁止提前收束剧情。\n"
                       "7. 章末结束点规划：点出关键章的收尾设计——每章章末必须有"
                       "明确落点（悬念钩子/小收束/反转），说明什么钩子留到下一章；"
                       "并写明第 1 章的开场设计：开场即进冲突，给到画面级描述。\n"
                       "8. 结局落点：最后一段结束时世界与人物分别是什么样；"
                       "结局必须回响第 1 条的主题命题与悬念问句"
                       "（把开头的问题换一种方式再问一遍，然后给出答案）。\n"
                       "9. 叙事基调：视角（第几人称、限知或全知）与叙事腔调"
                       "（冷峻/炽热/诙谐…），全书统一。\n"
                       "用叙述体写出 3000-5000 字，不要写成条目清单。"
                       "直接输出总纲正文，不要任何解释。",
        "temperature": 0.75,
    },
    "verify_synopsis": {
        "instruction": "你是本书的第一读者（苛刻的那种）：总纲是全书的地基，"
                       "地基有缝后面全歪。请对照【待校验总纲】逐项挑刺：\n"
                       "1. 核心悬念问句：有没有一个贯穿全书、让人非翻下去不可的问句？"
                       "答案揭晓位置写了吗？含糊（如「命运的纠葛」）或不钩人就算缺口。\n"
                       "2. 赌注：主角输了会失去什么、为什么不能退，写得够重吗？\n"
                       "3. 错误信念与人物弧线：主角的起点错误信念与被击碎的过程成形吗？\n"
                       "4. 关系弧：除对手外有没有 2-3 条会变化的核心关系？\n"
                       "5. 结构：章节区间（第 X-Y 章）与篇幅档位对得上吗？"
                       "情绪曲线（低谷/高潮/喘息）标了吗？有没有提前收束剧情？\n"
                       "6. 结局：是否回响了主题命题与悬念问句（偷答案/机械降神都是缺口）？\n"
                       "7. 叙事基调（人称/视角/腔调）定了吗？\n"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"ok":true,"misses":[]} 或 '
                       '{"ok":false,"misses":[{"item":"缺口所在要素",'
                       '"detail":"具体怎么不行、怎么改"}]}。'
                       "只报真缺口：文笔好坏、句子美不美不要报；"
                       "整体成立就放行（ok=true），不要为挑而挑。",
        "temperature": 0.2,
    },
    "book_review": {
        "instruction": "你是本书的全书审读（卷末复盘）：单章都合格，合起来也可能打架。"
                       "对照【章节现状】（摘要/必记事实/时间线）与设定集做**跨章**"
                       "一致性审读：\n"
                       "1. timeline：跨章时间线打架/漂移；时间死线该兑现没兑现。\n"
                       "2. character：人物性格/能力/称呼漂移，状态前后矛盾。\n"
                       "3. foreshadow：伏笔有埋无收、回收早于埋设、同一钩子两套说法。\n"
                       "4. rule：世界观硬规则前后不一致。\n"
                       "5. structure：主线进度与章数不匹配（赶结局/拖戏）、剧情线跳线、"
                       "非末章出现结局化收束。\n"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"ok":true,"issues":[],"summary":"一句话总评"} 或 '
                       '{"ok":false,"issues":[{"type":"timeline|character|'
                       'foreshadow|rule|structure","chapters":[3,47],'
                       '"detail":"问题描述","evidence":"线索/原句"}],'
                       '"summary":"一句话总评"}。'
                       "只报**跨章真矛盾**：单章文笔好坏不报、同一事件的合理推进不报；"
                       "整体成立就 ok=true，不要为挑而挑。",
        "temperature": 0.2,
    },
    "volume_summary": {
        "instruction": "请把本卷各章摘要汇总成一段卷纲摘要（200-400 字：本卷主线推进、"
                       "关键转折、卷末状态）。直接输出摘要正文。",
        "temperature": 0.3,
    },
    "chapter_summary": {
        "instruction": "请为本章写事件摘要（200-300 字：谁做了什么、关键转折、"
                       "本章结束时人物与局势状态）。只输出摘要本身。",
        "temperature": 0.3,
    },
    "extract_bible": {
        "instruction": "请从本章正文中提取应当登记进设定集的内容。只输出 JSON"
                       "（不要代码块包裹），格式："
                       '{"suggestions":[{"category":"character|world|plotline|'
                       'foreshadow|timeline","name":"设定名","content":"设定内容"}]}。'
                       "只提取正文明确出现且现有设定未覆盖的；新人物一律 "
                       "category=character，且 content 里必须写明性别与年龄；"
                       "疑似伏笔 category=foreshadow。",
        "temperature": 0.2,
    },
    "bible_from_synopsis": {
        "instruction": "请基于总纲深思熟虑地生成核心设定集"
                       "（人物、世界观、剧情线、时间线）。"
                       "**专名硬锁**：人名/游戏名/地名必须与总纲、已有名单完全一致"
                       "（禁止出现第二套主角名或第二套游戏名）。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"characters":[{"name":"标准名","role":"主角|配角|反派",'
                       '"gender":"男|女|其他","age":"具体年龄或年龄段（如 29 / 二十七八）",'
                       '"desc":"外貌/性格/背景/说话方式一段话，要有记忆点",'
                       '"aliases":["别名"],"goals":{"surface":"表面追求",'
                       '"deep":"深层渴望","soul":"灵魂需求"},'
                       '"secrets":"秘密（后文可引爆）","weaknesses":"弱点",'
                       '"speech":"台词风格"}],'
                       '"worlds":[{"name":"设定名","content":"设定内容",'
                       '"rules":"硬规则（不可违反），可空"}],'
                       '"plotlines":[{"name":"剧情线名","goal":"这条线要达成的可判定终点",'
                       '"progress":"故事开始时这条线的状态（起点）",'
                       '"beats":[{"at":"第X章 或 阶段名","event":"关键节拍"}],'
                       '"content":"这条线的目标、关键节拍与结局走向，以及与主线的交汇点"}],'
                       '"timelines":[{"name":"时间基准名",'
                       '"span":"故事从何时开始、全书跨度多久、故事内时间怎么算",'
                       '"content":"时间基准说明",'
                       '"anchors":[{"name":"死线名","deadline":"期限描述",'
                       '"by_chapter":必须兑现的章号}]}]}。'
                       "characters 5-8 个（必须含 1 主角 1 反派 1 个关系人），"
                       "**每人都必须给 gender 与 age，不许留空、不许写未知**；"
                       "每人的 goals 三层要互相矛盾（才有戏）；"
                       "secrets/weaknesses 要能在后文成为情节扳机；"
                       "worlds 3-5 个，至少 2 个带硬规则"
                       "（写清「什么绝不能发生」）；"
                       "plotlines 2-4 条（1 条主线 + 若干副线），**每条都要有 "
                       "goal、progress 与 3-6 个 beats**（beats 写清在第几章交汇/"
                       "升级/收束）；"
                       "timelines 1-2 条（span 写清起点、全书跨度与计时规则）；"
                       "anchors 是硬时间锚（「三年之约」「倒计时 30 天」这类死线），"
                       "**每条时间线至少 1 个 anchor**（没有硬死线就登记 1 条软期限），"
                       "总纲里有就逐条登记、by_chapter 写它必须在第几章前兑现"
                       "（写 0 表示只有故事时间期限）。",
        "temperature": 0.7,
    },
    "bible_fill": {
        "instruction": "请为**已有**设定卡补齐缺失的结构化字段——"
                       "不要新增卡片、不要改名、不要重写已有内容。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"characters":[{"name":"已有角色名","gender":"男|女|其他",'
                       '"age":"年龄或年龄段"}],'
                       '"plotlines":[{"name":"已有剧情线名","goal":"可判定的终点",'
                       '"progress":"起点状态（故事开始时这条线在哪）",'
                       '"beats":[{"at":"第X章 或 阶段名","event":"关键节拍"}]}],'
                       '"timelines":[{"name":"已有时间线名",'
                       '"span":"起点、全书跨度与计时规则",'
                       '"anchors":[{"name":"死线名","deadline":"期限描述",'
                       '"by_chapter":章号}]}]}。'
                       "严格按【待补清单】逐张卡补齐，name 必须与清单里的名字逐字一致；"
                       "已有值的字段不要重复输出；拿不准的字段宁可省略，"
                       "**禁止写占位符、问号或「未知」**。"
                       "人物性别年龄要贴合原文与题材；剧情线 beats 3-6 个、"
                       "写清在哪些章交汇或收束；时间线每张至少 1 条 anchor。",
        "temperature": 0.5,
    },
    "foreshadow_plan": {
        "instruction": "请基于总纲与人物名册，深思熟虑地规划全书长线伏笔"
                       "（这是全书的暗线骨架，不是小装饰）。"
                       "**专名硬锁**：伏笔文本里的人名/游戏名只能用名册与世界观里的写法，"
                       "禁止把主角改成别的名字、禁止另起一套游戏名。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"foreshadows":[{"name":"伏笔名","content":"钩子到底是什么（物件/人物/秘密/规则），一句话说清",'
                       '"strength":1到10,"plant_beat":"埋设时的标志性画面/台词",'
                       '"pay_beat":"回收时要完成的揭示",'
                       '"suggest_pos":"建议在第几章到第几章之间回收"}]}。'
                       "要求：\n"
                       "1. **3-6 条真伏笔**（覆盖主线悬念、人物秘密、世界观暗面、"
                       "关系裂痕）；一条真伏笔胜过五条装饰，宁可少也不要凑数。\n"
                       "2. 强度：至少 1-2 条 8-10 分（全书级大坑），其余 5-7 分（卷级）；"
                       "**不要产出 1-4 分的「点缀性伏笔」**——按定义那些就不该立卡，"
                       "低强度的随手细节当普通正文写。\n"
                       "判定标准（逐条过一遍再输出）：\n" + FORESHADOW_RULE + "\n"
                                              "3. 每条都要有明确的埋设画面（plant_beat）与回收揭示（pay_beat），"
                       "不要写「留下悬念」这种空话。\n"
                       "4. 伏笔之间要能互相呼应（A 的回收照亮 B 的埋设）。\n"
                       "5. 不要与主题脱节：每条都服务于主角弧线或核心冲突。",
        "temperature": 0.75,
    },
    "book_plan": {
        "instruction": "请基于总纲与设定集，深思熟虑地生成分卷大纲与第一卷细纲。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"volumes":[{"idx":1,"title":"卷名","summary":"本卷主线150-300字：起点、升级、卷末状态与长线伏笔的推进/回收"}],'
                       '"chapters":[{"volume_idx":1,"title":"第X章 章名","outline":"一句话章纲",'
                       '"characters":["出场人物标准名"],"scene":"场景","conflict":"目标/冲突/转折，写清必须发生什么",'
                       '"suspense":1到10,"turn":"无|小|大|重大","target_words":3000,'
                       '"foreshadow_ops":{"plant":[{"name":"伏笔名","beat":"正文里怎么埋：具体物件/动作/台词"}],"pay":[{"name":"要回收的伏笔名","beat":"怎么揭示"}]},'
                       '"time_place":"时间地点"}]}。'
                       "卷数与章数严格按【篇幅与题材要求】的档位来，"
                       "禁止套用其他档位的数字（短篇=1 卷，依此类推）；"
                       "每卷卷纲要写清长线伏笔的推进节奏；"
                       "chapters 是第一卷细纲，其中第 1-3 章是黄金三章："
                       "强钩子开场、主角觉醒/核心事件爆发、章末必留钩；\n"
                       "每章 outline 必须含【章末结束点】：写明这一章在哪收"
                       "（悬念钩子/小收束/反转）以及留给下一章的具体钩子，"
                       "章节切分要符合阅读节奏，不要把一个完整事件拆到三章；\n"
                       "characters 只能选名册人物；\n"
                       "伏笔排期规则：**只排【伏笔账本】里已有的真伏笔**（强度≥5 的必须有归宿）——"
                       "在章节的 foreshadow_ops.plant 安排埋设、.pay 安排回收，beat 必须具体到"
                       "可直接写进正文的物件/动作/台词，第一卷排不完的写入后续卷的"
                       "卷纲摘要中注明；**不许现造新伏笔**（账本没有的钩子别往这里塞）；"
                       "强度 <5 的点缀性钩子不用排期、也不用刻意回收，当普通情节写即可。\n"
                       "剧情线与时间死线排布规则：卷纲分段与细纲必须贴着"
                       "【剧情线仪表盘】的各线进度走（不跳线、不倒退、不提前收线）；"
                       "【时间死线】里标了兑现章号的，必须排进对应章节"
                       "（写进 outline/beats），不许排漏；时间衔接【时间线近况】。\n"
                       "结局纪律：全书结局只落在最后一卷的卷末——本书只有一卷（短篇）时"
                       "末章即结局、须完成主线回收；否则第一卷细纲禁止结局化收束，"
                       "卷末仍要留钩或推进，别把后面几卷的故事写完。",
        "temperature": 0.7,
    },
    "volume_plan": {
        "instruction": "请基于总纲、本卷卷纲、前情摘要与未收伏笔，深思熟虑地为本卷生成章节细纲，"
                       "并与已有章节自然衔接（第一章必须接住前情与时间线）。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"chapters":[{"volume_idx":本卷号,"title":"第X章 章名","outline":"一句话章纲",'
                       '"characters":["出场人物标准名"],"scene":"场景","conflict":"目标/冲突/转折，写清必须发生什么",'
                       '"suspense":1到10,"turn":"无|小|大|重大","target_words":3000,'
                       '"foreshadow_ops":{"plant":[{"name":"伏笔名","beat":"正文里怎么埋：具体物件/动作/台词"}],"reinforce":[{"name":"线索名","beat":"怎么加深"}],"pay":[{"name":"要回收的伏笔名","beat":"怎么揭示"}]},'
                       '"time_place":"时间地点"}]}。'
                       "章数按本卷卷纲体量给足；characters 只能选名册人物；"
                       "每章 outline 必须含章末结束点（钩子/小收束/反转）"
                       "与留给下一章的具体钩子；"
                       "pay 只能回收未收伏笔账本里的；beat 必须具体到可直接写进正文；\n"
                       "伏笔排期规则：未收伏笔账本中强度≥5 且建议位置或剧情节奏落在本卷的，"
                       "必须逐条安排到具体章节的 foreshadow_ops（pay 回收 / reinforce 强化），"
                       "新埋的计入 plant；强度 3-4 的点缀性钩子不强制排期，本卷自然带过即可；"
                       "本卷末章应推进或回收至少一条长线伏笔。\n"
                       "结局纪律：先看【全书分卷结构】确认本卷位置——主线收束只允许出现在"
                       "全书最后一卷的末章；非末卷只推进/强化长线，禁止结局化收尾"
                       "（不许提前把故事写完，也不许在卷末硬拗一个结局）；"
                       "细纲章数按本卷卷纲体量给足，既不把后续剧情压缩进来，也不拖戏凑数。",
        "temperature": 0.7,
    },
    "replan": {
        "instruction": "请做一次结构复盘（活的大纲）：对照总纲、卷纲、各章现状、"
                       "剧情线进度与未收伏笔，判断**剩余章数是否装得下还要讲的故事**"
                       "——装不下要扩、拖沓要缩、正好就别动。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"verdict":"ok|expand|shrink|restructure",'
                       '"reason":"一句话判断依据",'
                       '"inserts":[{"title":"章名","outline":"一句话章纲",'
                       '"volume_idx":所属卷,"card":{细纲卡，字段用规范英文键}}],'
                       '"deletes":[{"chapter_id":要删的章id,"reason":"为什么可以删"}],'
                       '"volume_updates":[{"idx":卷号,"summary":"修订后的卷纲"}]}。'
                       "铁律：\n"
                       "1. 只许动**没写正文**的章节（章节现状里标 [未写] 的）："
                       "有正文的章出现在 deletes 里就是废稿。\n"
                       "2. inserts 的 card 尽量带完整细纲（conflict/characters/"
                       "foreshadow_ops/beats）：新章是给还没归宿的剧情和必收伏笔"
                       "腾地方，不是凑字数；新章落在该卷卷尾。\n"
                       "3. 结局纪律：结局仍必须落在全书最后一章，扩缩不得把结局提前。\n"
                       "4. 宁可小改：verdict=ok 时三个数组全空；"
                       "deletes 只列确实拖沓/与他章重复的。",
        "temperature": 0.4,
    },
    "polish": {
        "instruction": "请改进选中的正文：修正错别字与语病，让文字更有表现力，"
                       "保持叙事视角、人物语气与短段落排版（每段 1-2 句），"
                       "只输出改进后的文本。",
        "temperature": 0.5,
    },
    "polish_chapter": {
        "instruction": "请扮演资深特稿编辑，润色本章全文（去 AI 味）：\n"
                       "1. 删除陈词滥调与总结腔（对照铁律黑名单），"
                       "抽象概念换成具体意象；\n"
                       "2. 打破均质句长：短断句与长句交错，增加节奏感；\n"
                       "3. 只改句式与措辞——禁止改动情节事实、人物、时间、"
                       "对话语义与任何新增信息；\n"
                       "4. 保持网文排版（短段换行、段首两个全角空格），"
                       "字数变化控制在 ±10% 以内；\n"
                       "只输出润色后的完整全文，不要解释。",
        "temperature": 0.4,
    },
    "shorten": {
        "instruction": "请把选中的正文改得更精炼：删冗余、保关键情节与信息，"
                       "只输出改写后文本。",
        "temperature": 0.3,
    },
    "expand": {
        "instruction": "请把选中的正文扩写得更细致：补充感官细节与人物微表情，"
                       "不改变情节事实，只输出改写后文本。",
        "temperature": 0.6,
    },
    "restyle": {
        "instruction": "",
        "temperature": 0.5,   # 运行时按 prompt 拼风格词
    },
    "translate": {
        "instruction": "请翻译选中文本：中文译英文，否则译成中文，只输出译文。",
        "temperature": 0.2,
    },
}

NOVEL_ACTIONS = _ACTIONS

# 思考模式：**全部动作保留思考**（出文质量优先）——正文在推理里对照细纲核对
# 埋/收/冲突/字数，审查/规划同样靠推理把约束过一遍。额度无忧：各动作 max_tokens
# 取全局设置（13 万级），思考吃不光；空正文时还会自动关思考重试一次兜底
# （见 reports.llm_call_stream，以及 finish_reason=length 的可执行错误提示）。
# 若小额度环境出现「只输出思考没有正文」，给对应动作单独补一行即可关掉：
#   _ACTIONS["gen_chapter"]["thinking"] = False
# （thinking.type=disabled 是该接口唯一生效的开关，见 reports._thinking_block）


def llm_cfg(cfg: dict, action: str) -> dict:
    """把该动作的思考开关注入 cfg（llm_call* 从 cfg 读，不改调用签名，
    既有调用方与测试零改动）。用户显式配的思考开关（连接/写手/评审）优先，
    动作内置值只兜 auto（未配置）的情况。"""
    if (cfg or {}).get("thinking") is not None:
        return cfg
    flag = (_ACTIONS.get(action) or {}).get("thinking")
    if flag is None:
        return cfg
    return {**(cfg or {}), "thinking": flag}


# 规划类动作输出是大 JSON/长文，给足生成额度（token），防止被截断
_MIN_MAX_TOKENS = {
    "novel_title": 64,
    "style_digest": 2000,
    "bible_fill": 12000,
    "synopsis_draft": 8000,
    "bible_from_synopsis": 16000,
    "foreshadow_plan": 16000,
    "book_plan": 48000,
    "volume_plan": 48000,
    "replan": 16000,
    "verify_synopsis": 4000,
    "book_review": 8000,
    "chapter_card": 8000,
    "gen_chapter": 16000,
    "continue": 16000,
}


def action_max_tokens(action: str, scene_tokens=None, global_tokens=None,
                      target_words=None) -> int:
    """输出额度 = max(全局设置, 小说场景, 该动作下限, 按目标字数折算)。

    不能用场景值去覆盖设置页的全局 Max Tokens（否则 131072 会被 16000/32000 顶掉）。
    写正文时再按细纲的 target_words 放大——3000 字中文约 4500 token，
    留足排版与对话余量。
    """
    base = max(int(scene_tokens or 0), int(global_tokens or 0), 16000)
    out = max(base, _MIN_MAX_TOKENS.get(action, 0))
    try:
        tw = int(target_words or 0)
    except (TypeError, ValueError):
        tw = 0
    if tw > 0 and action in ("gen_chapter", "continue"):
        out = max(out, tw * 3)
    return out


def card_match_score(card: dict, issues: list, ch_no: int = None) -> int:
    """细纲匹配度 0-100：按本章真需求（去重 + 排除跨章条目）扣分。

    两类扣分：
    ① **硬缺口**（missed_plant / missed_pay / card_mismatch）按清单完成率均摊——
       有 N 项必做、漏 M 项，得 (N-M)/N；
    ② **软问题**（text 语病 / ai_cliche 套话）每条 −5，最多 −20：它们不占清单项，
       但成片出现说明这一章没打磨，不该还是满分。
    没排任何硬任务（checks=0）时按条数递减：漏 1 项就是 80。"""
    ops = _fo_ops(card)
    # 与清单同口径：去重，且 beat 写明其他章节的不算本章任务
    def _count(items, kind):
        n = 0
        seen = set()
        for it in items or []:
            name = (_fb_names([it]) or [""])[0]
            if not name or name in seen:
                continue
            b = _fb_beat(it)
            if not _is_this_chapter_beat(b, ch_no):
                continue
            seen.add(name)
            n += 1
        return n
    checks = _count(ops.get("plant"), "plant") + _count(ops.get("pay"), "pay")
    if (card or {}).get("conflict"):
        checks += 1
    if (card or {}).get("turn") in ("大", "重大"):
        checks += 1
    missed = sum(1 for it in (issues or [])
                 if isinstance(it, dict)
                 and it.get("type") in ("missed_plant", "missed_pay",
                                        "card_mismatch"))
    soft = sum(1 for it in (issues or [])
               if isinstance(it, dict)
               and it.get("type") in ("text", "ai_cliche"))
    soft_pen = min(20, 5 * soft)
    if checks <= 0:
        # 没排硬任务：按缺口条数递减（漏 1 项 80、2 项 60…），不再一律 80
        base = max(0, 100 - 20 * missed)
    else:
        base = round((checks - min(missed, checks)) / checks * 100)
    return max(0, min(100, base - soft_pen))


def parse_json_block(text: str):
    """从 LLM 输出里抠 JSON：剥 ```json 围栏 → 平衡花括号截取 → json.loads。"""
    if not text:
        return None
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except ValueError:
            pass
    start = t.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except ValueError:
                    return None
    return None


def _find_character(storage, novel_uid: str, name: str, cards=None):
    """按标准名/别名找人物卡。cards 可传入已取好的名册，避免循环里 N+1。"""
    if not name:
        return None
    rows = cards if cards is not None else storage.list_bible(novel_uid, "character")
    for c in rows:
        if c["name"] == name or name in (c.get("extras") or {}).get("aliases", []):
            return c
    return None


def bible_missing_fields(storage, novel_uid: str) -> dict:
    """设定完整度体检：人物缺性别/年龄、剧情线缺目标/进度/节拍、时间线缺跨度/死线。

    返回 {characters:[{name,missing}], plotlines:[...], timelines:[...], total}。
    生成向导「设定」一步与面板的「AI 补全」都用它——**卡片有没有结构化字段
    决定页签是不是空的**，不能让模型「爱给不给」。"""
    chars, plots, tls = [], [], []
    for c in storage.list_bible(novel_uid):
        cat = c.get("category")
        ex = c.get("extras") or {}
        name = c.get("name") or ""
        if cat == "character":
            miss = [k for k in ("gender", "age") if not ex.get(k)]
            if miss:
                chars.append({"name": name, "missing": miss})
        elif cat == "plotline":
            miss = [k for k in ("goal", "progress", "beats") if not ex.get(k)]
            if miss:
                plots.append({"name": name, "missing": miss})
        elif cat == "timeline":
            miss = [k for k in ("span", "anchors") if not ex.get(k)]
            if miss:
                tls.append({"name": name, "missing": miss})
    return {"characters": chars, "plotlines": plots, "timelines": tls,
            "total": len(chars) + len(plots) + len(tls)}


_FILL_LABELS = {
    "gender": "性别", "age": "年龄", "goal": "这条线的终点目标",
    "progress": "起点状态", "beats": "关键节拍（3-6 个，带章号）",
    "span": "时间跨度与计时规则", "anchors": "死线锚点（至少 1 条）",
}


def bible_fill_inventory(storage, novel_uid: str) -> str:
    """给「补齐」动作的现有卡清单：名字 + 已有字段 + 缺什么（模型据此只填缺的）。"""
    miss = bible_missing_fields(storage, novel_uid)
    miss_map = {}
    for cat, rows in (("character", miss["characters"]),
                      ("plotline", miss["plotlines"]),
                      ("timeline", miss["timelines"])):
        for r in rows:
            miss_map[(cat, r["name"])] = r["missing"]
    lines = []
    for c in storage.list_bible(novel_uid):
        cat = c.get("category")
        if cat not in ("character", "plotline", "timeline"):
            continue
        ex = c.get("extras") or {}
        have = [k for k in ("gender", "age", "goal", "progress", "beats",
                            "span", "anchors") if ex.get(k)]
        need = miss_map.get((cat, c.get("name") or ""))
        tag = {"character": "人物", "plotline": "剧情线",
               "timeline": "时间线"}[cat]
        line = (f"- [{tag}] {c.get('name')}"
                f"｜已有：{'、'.join(have) if have else '（无结构化字段）'}"
                f"｜缺：{'、'.join(_FILL_LABELS.get(k, k) for k in need) if need else '（齐了）'}"
                f"\n  正文：{_clip(c.get('content') or '', 200)}")
        lines.append(line)
    return "\n".join(lines) or "（没有任何人物/剧情线/时间线卡）"


def bible_fill_todo(storage, novel_uid: str) -> str:
    """待补清单（进【待补清单】块）：只列缺字段的卡，模型逐条补齐。"""
    miss = bible_missing_fields(storage, novel_uid)
    lines = []
    for cat, rows in (("character", miss["characters"]),
                      ("plotline", miss["plotlines"]),
                      ("timeline", miss["timelines"])):
        label = {"character": "人物", "plotline": "剧情线",
                 "timeline": "时间线"}[cat]
        for r in rows:
            lines.append(f"- [{label}] {r['name']}：补 "
                         + "、".join(_FILL_LABELS.get(k, k) for k in r["missing"]))
    return "\n".join(lines) or "（无需补齐）"


def apply_bible_fill(storage, novel_uid: str, data: dict) -> dict:
    """把补齐结果合并进已有卡：**只填空字段**，已有值一律不动（作者手改优先）。"""
    counts = {"character": 0, "plotline": 0, "timeline": 0}
    by_key = {(c.get("category"), (c.get("name") or "").strip()): c
              for c in storage.list_bible(novel_uid)}

    def merge(row, patch) -> bool:
        ex = dict(row.get("extras") or {})
        changed = False
        for k, v in patch.items():
            if v in (None, "", [], {}, 0):
                continue
            if ex.get(k) in (None, "", [], {}):
                ex[k] = v
                changed = True
        if changed:
            storage.update_bible(row["id"], extras=ex)
        return changed

    for c in data.get("characters") or []:
        if not isinstance(c, dict):
            continue
        row = by_key.get(("character", str(c.get("name") or "").strip()))
        if not row:
            continue
        if merge(row, {"gender": str(c.get("gender") or "").strip()[:20],
                       "age": str(c.get("age") or "").strip()[:30]}):
            counts["character"] += 1
    for p in data.get("plotlines") or []:
        if not isinstance(p, dict):
            continue
        row = by_key.get(("plotline", str(p.get("name") or "").strip()))
        if not row:
            continue
        beats = []
        for b in (p.get("beats") or []):
            if not isinstance(b, dict):
                continue
            event = str(b.get("event") or "").strip()[:300]
            if event:
                beats.append({"at": str(b.get("at") or "").strip()[:60],
                              "event": event})
        if merge(row, {"goal": str(p.get("goal") or "").strip()[:500],
                       "progress": str(p.get("progress") or "").strip()[:1000],
                       "beats": beats[:12]}):
            counts["plotline"] += 1
    for t in data.get("timelines") or []:
        if not isinstance(t, dict):
            continue
        row = by_key.get(("timeline", str(t.get("name") or "").strip()))
        if not row:
            continue
        anchors = [clean_anchor(a) for a in (t.get("anchors") or [])
                   if isinstance(a, dict) and a.get("name")]
        if merge(row, {"span": str(t.get("span") or "").strip()[:500],
                       "anchors": anchors[:8]}):
            counts["timeline"] += 1
    return counts


def ingest_bible_json(storage, novel_uid: str, data: dict) -> dict:
    """LLM 设定 JSON → 落设定集（人物/世界观/伏笔）。返回分类计数。

    「整包生成」通道（会话 gen_bible / 生成全书 / 修复登记共用一份实现）：
    同名卡跳过（防重跑膨胀名册），伏笔统一分配 FB 编号。
    与 apply_archive 不同——那是逐章存档的增量认领通道（带 journal 可回滚）。
    """
    counts = {"character": 0, "world": 0, "foreshadow": 0,
              "plotline": 0, "timeline": 0}
    existing = {(c.get("category"), c.get("name"))
                for c in storage.list_bible(novel_uid)}
    for c in data.get("characters") or []:
        name = str(c.get("name") or "").strip()[:100]
        if not name or ("character", name) in existing:
            continue
        storage.add_bible(
            novel_uid, "character", name,
            str(c.get("desc") or c.get("content") or "")[:4000],
            {"role": str(c.get("role") or "配角"),
             "gender": str(c.get("gender") or "").strip()[:20],
             "age": str(c.get("age") or "").strip()[:30],
             "aliases": [str(a)[:50] for a in (c.get("aliases") or [])][:6],
             "goals": c.get("goals") if isinstance(c.get("goals"), dict) else {},
             "secrets": str(c.get("secrets") or "")[:1000],
             "weaknesses": str(c.get("weaknesses") or "")[:1000],
             "speech": str(c.get("speech") or "")[:500]})
        existing.add(("character", name))
        counts["character"] += 1
    for w in data.get("worlds") or []:
        name = str(w.get("name") or "").strip()[:100]
        if not name or ("world", name) in existing:
            continue
        extras = ({"rules": str(w.get("rules") or "")[:1000]}
                  if w.get("rules") else {})
        storage.add_bible(novel_uid, "world", name,
                          str(w.get("content") or "")[:4000], extras)
        existing.add(("world", name))
        counts["world"] += 1
    # 剧情线 / 时间线：设定集的另两类（历史生成管线漏了它们，
    # 设定页签一直是空的——只有手工/会话 upsert 才建得出来）
    for key, cat in (("plotlines", "plotline"), ("timelines", "timeline")):
        for w in data.get(key) or []:
            name = str(w.get("name") or "").strip()[:100]
            if not name or (cat, name) in existing:
                continue
            extras = {}
            if cat == "timeline" and isinstance(w.get("anchors"), list):
                # 死线锚点随时间基准一起入账（写正文/评审/健康度都盯它）
                extras["anchors"] = [clean_anchor(a) for a in w["anchors"][:8]
                                     if isinstance(a, dict) and a.get("name")]
            if cat == "timeline" and w.get("span"):
                extras["span"] = str(w["span"]).strip()[:500]
            if cat == "plotline":
                # 剧情线的结构化字段：目标 / 起点进度 / 关键节拍（页签要展示）
                if w.get("goal"):
                    extras["goal"] = str(w["goal"]).strip()[:500]
                if w.get("progress"):
                    extras["progress"] = str(w["progress"]).strip()[:1000]
                beats = []
                for bt in (w.get("beats") or []):
                    if isinstance(bt, dict) and (bt.get("event") or bt.get("at")):
                        beats.append({"at": str(bt.get("at") or "").strip()[:60],
                                      "event": str(bt.get("event") or "").strip()[:300]})
                if beats:
                    extras["beats"] = beats[:12]
            storage.add_bible(novel_uid, cat, name,
                              str(w.get("content") or w.get("desc") or "")[:4000],
                              extras)
            existing.add((cat, name))
            counts[cat] += 1
    for f in data.get("foreshadows") or []:
        name = str(f.get("name") or "").strip()[:100]
        if not name or ("foreshadow", name) in existing:
            continue
        try:
            strength = max(1, min(10, int(f.get("strength") or 5)))
        except (TypeError, ValueError):
            strength = 5
        storage.add_bible(
            novel_uid, "foreshadow", name,
            str(f.get("content") or "")[:2000],
            {"status": ("planned" if strength >= FB_MUST_PAY_STRENGTH
                        else "candidate"),
             # 低强度（点缀性）落候选池：不排期、不强制回收、不报悬空，
             # 后文真回来了才升格（用户口径：无关紧要的当普通正文）
             "fb": next_fb_no(storage, novel_uid),
                          "strength": strength,
             "suggest_pos": str(f.get("suggest_pos") or "")[:200],
             "plant_beat": str(f.get("plant_beat") or "")[:500],
             "pay_beat": str(f.get("pay_beat") or "")[:500]})
        existing.add(("foreshadow", name))
        counts["foreshadow"] += 1
    return counts


def name_mismatch_note(storage, novel_uid: str, items: list) -> str:
    """文本里若出现名册外专名，点出来（防止「江迟/尘埃」两套设定打架）。"""
    canon = set()
    for c in storage.list_bible(novel_uid, "character"):
        if c.get("name"):
            canon.add(c["name"])
        canon.update(str(a) for a in (c.get("extras") or {}).get("aliases") or [])
    for w in storage.list_bible(novel_uid, "world"):
        if w.get("name"):
            canon.add(w["name"])
    novel = storage.get_novel(novel_uid) or {}
    if novel.get("title"):
        canon.add(novel["title"])
    canon = {n for n in canon if n}
    if not canon:
        return ""
    blob = "\n".join(str(f.get("name") or "") + str(f.get("content") or "")
                     + str(f.get("plant_beat") or "") + str(f.get("pay_beat") or "")
                     for f in items or [])
    suspects = set()
    for tag in set(re.findall(r"《([^》]{2,8})》", blob)):
        if tag not in canon and not any(tag in n or n in tag for n in canon):
            suspects.add(f"《{tag}》")
    return (f"注意：文本中出现疑似名册外专名 {sorted(suspects)[:6]}"
            if suspects else "")


def apply_archive(storage, novel_uid: str, chapter_id: int, data: dict) -> dict:
    """把存档 JSON 写回状态库（人审后由前端调用；批量模式自动调用）。
    伏笔状态机：planted→open 记埋于章号；paid→记收于章号。
    同时记录回滚日志（chapter.archive_log），重写本章时可干净撤销。"""
    applied = {"characters": [], "new_characters": [], "planted": [],
               "paid": [], "world": []}
    journal = {"characters": [], "new_characters": [], "planted": [],
               "reinforced": [], "paid": [], "world": [],
               "plotlines": [], "anchors": [],
               "card_plant_added": [], "summary": None, "timeline": None,
               "facts": None}
    ch_no = chapter_global_no(storage, novel_uid, chapter_id)

    if data.get("summary"):
        ch0 = storage.get_chapter(chapter_id)
        journal["summary"] = ch0.get("summary") or ""
        storage.update_chapter(chapter_id, summary=str(data["summary"])[:20000])
    if data.get("timeline"):
        ch0 = storage.get_chapter(chapter_id)
        journal["timeline"] = ch0.get("timeline") or ""
        storage.update_chapter(chapter_id, timeline=str(data["timeline"])[:2000])
    kf = data.get("key_facts")
    if isinstance(kf, list) and kf:
        # 结构化必记事实：下一章前情「必记」行的来源（长线一致性权威）
        ch0 = storage.get_chapter(chapter_id)
        journal["facts"] = list(ch0.get("facts") or [])
        clean = [str(f).strip()[:300] for f in kf[:12] if str(f).strip()]
        if clean:
            storage.update_chapter(chapter_id, facts=clean)

    # 索引一次、增量维护：逐条查库是 O(N) 查询（真实存档一轮几十条）
    char_cards = storage.list_bible(novel_uid, "character")
    for u in data.get("character_updates") or []:
        card = _find_character(storage, novel_uid, u.get("name"), char_cards)
        if card:
            ex = dict(card.get("extras") or {})
            journal["characters"].append({
                "id": card["id"], "name": card["name"],
                "prev_state": ex.get("state") or ""})
            ex["state"] = str(u.get("state") or "")[:1500]
            storage.update_bible(card["id"], extras=ex)
            applied["characters"].append(card["name"])
    for nc in data.get("new_characters") or []:
        name = str(nc.get("name") or "").strip()[:100]
        if not name or _find_character(storage, novel_uid, name, char_cards):
            continue
        nid = storage.add_bible(novel_uid, "character", name,
                                str(nc.get("desc") or "")[:2000], {})
        if isinstance(nid, dict):
            char_cards.append(nid)   # 同批重复名靠索引就能拦住
        journal["new_characters"].append({"id": nid["id"] if isinstance(nid, dict)
                                          else nid, "name": name})
        applied["new_characters"].append(name)

    fb_cards = {c["name"]: c
                for c in storage.list_bible(novel_uid, "foreshadow")}
    new_fb_n = 0   # 本章新登记的候选数（限额：防整章闲笔都变伏笔）
    for f in data.get("foreshadow_planted") or []:
        name = str(f.get("name") or "").strip()[:100]
        if not name:
            continue
        if name not in fb_cards and new_fb_n >= MAX_NEW_FBS_PER_CHAPTER:
            applied.setdefault("dropped", []).append(name)
            continue
        try:
            strength = max(1, min(10, int(f.get("strength"))))
        except (TypeError, ValueError):
            # 模型没打分 → 按点缀性钩子入账（不强制回收；要强制得显式给 ≥5）
            strength = 4
        # 正文多出来的埋点也要有回收线索：没给建议位置就按强度自动排期
        suggest = str(f.get("suggest_pos") or "").strip()[:200]
        if not suggest:
            span = "2-4章内" if strength >= 8 else (
                "4-8章内" if strength >= 5 else "8-15章内")
            tail = ("（按强度自动排期）" if fb_must_pay(strength)
                    else "（点缀性伏笔，可不强制回收）")
            suggest = f"建议{span}回收{tail}"
        exist = fb_cards.get(name)
        if exist:
            ex = dict(exist.get("extras") or {})
            st = ex.get("status") or "open"
            if st in ("planted", "reinforced", "paid"):
                # 已在账本（含已收）：存档重复报「埋设」直接忽略，
                # 防止同一钩子长出重复伏笔卡；要重开已收的线请手动改状态
                continue
            if st == "candidate" and ex.get("candidate_ch") == ch_no:
                continue   # 同一章内重复报：不升格、不长卡（防同章刷级）
            journal["planted"].append({
                "name": name, "card_id": exist["id"], "created": False,
                "prev_extras": dict(ex)})
            if st == "candidate":
                # 第二次出现 = 这把枪真的打响了 → 升格正式伏笔，
                # 埋设章号记首次提及处（候选池就是这么淘汰假伏笔的）
                ex["status"] = "planted"
                ex["planted_ch"] = ex.get("candidate_ch") or ch_no
            else:
                # planned 认领 / open（老数据缺状态）补记埋设章号
                ex["status"] = "planted"
                ex["planted_ch"] = ch_no
            if f.get("strength"):
                ex["strength"] = strength
            if not ex.get("suggest_pos"):
                ex["suggest_pos"] = suggest
            fb_cards[name] = storage.update_bible(exist["id"], extras=ex)
            applied["planted"].append(name)
            continue
        # 全新钩子 → 候选池：不排期、不强制回收，后文再回来才升格；
        # 一次性细节自然沉底，不再逼着后文给它写回收戏
        new_fb_n += 1
        nb = storage.add_bible(novel_uid, "foreshadow", name,
                               str(f.get("content") or "")[:2000],
                               {"status": "candidate",
                                "fb": next_fb_no(storage, novel_uid),
                                "strength": strength,
                                "suggest_pos": suggest,
                                "candidate_ch": ch_no})
        if isinstance(nb, dict):
            fb_cards[name] = nb
        journal["planted"].append({
            "name": name,
            "card_id": nb["id"] if isinstance(nb, dict) else nb,
            "created": True})
        applied.setdefault("candidates", []).append(name)
    if applied["planted"]:
        # 埋设补记进本章细纲的 plant 列表（细纲与实际保持一致）
        ch_row = storage.get_chapter(chapter_id)
        card = dict(ch_row.get("card") or {})
        ops = _fo_ops(card)
        plant = list(ops.get("plant") or [])
        plant_names = set(_fb_names(plant))
        for n in applied["planted"]:
            if n not in plant_names:
                plant.append(n)
                plant_names.add(n)
                journal["card_plant_added"].append(n)
        ops["plant"] = plant
        card["foreshadow_ops"] = ops
        storage.update_chapter(chapter_id, card=card)
    for f in data.get("foreshadow_reinforced") or []:
        name = f.get("name") if isinstance(f, dict) else str(f)
        card = fb_cards.get(name)
        if card and (card.get("extras") or {}).get("status") \
                in ("planted", "candidate"):
            ex = dict(card.get("extras") or {})
            journal["reinforced"].append({
                "card_id": card["id"], "name": card["name"],
                "prev_extras": dict(ex)})
            # 候选被再次提起并加深 = 确认是真伏笔，直升强化（埋设记首次提及处）
            ex["status"] = "reinforced"
            ex["planted_ch"] = ex.get("planted_ch") \
                or ex.get("candidate_ch") or ch_no
            ex["reinforced_ch"] = ch_no
            ex["strength"] = min(10, int(ex.get("strength") or 5) + 2)
            fb_cards[name] = storage.update_bible(card["id"], extras=ex)
            applied.setdefault("reinforced", []).append(card["name"])
    for f in data.get("foreshadow_paid") or []:
        card = fb_cards.get(f.get("name") if isinstance(f, dict) else str(f))
        if card and (card.get("extras") or {}).get("status", "open") \
                in ("open", "planned", "planted", "reinforced", "candidate"):
            ex = dict(card.get("extras") or {})
            journal["paid"].append({
                "card_id": card["id"], "name": card["name"],
                "prev_extras": dict(ex)})
            ex["status"] = "paid"
            ex["paid_ch"] = ch_no
            fb_cards[card["name"]] = storage.update_bible(card["id"], extras=ex)
            applied["paid"].append(card["name"])

    # 剧情线进度 / 时间死线兑现：演进型写回（同样进 journal，可随回滚还原）
    pl_index = {c["name"]: c for c in storage.list_bible(novel_uid, "plotline")}
    for u in data.get("plotline_updates") or []:
        name = str(u.get("name") or "").strip()
        prog = str(u.get("progress") or "").strip()[:500]
        hit = pl_index.get(name)
        if not hit or not prog:
            continue
        ex = dict(hit.get("extras") or {})
        if ex.get("progress") == prog:
            continue   # 没变化不写（防每章重复写同一句）
        journal["plotlines"].append({"card_id": hit["id"], "name": name,
                                     "prev_extras": dict(ex)})
        ex["progress"] = prog
        pl_index[name] = storage.update_bible(hit["id"], extras=ex)
        applied.setdefault("plotline_updates", []).append(name)
    resolved = {str(x).strip() for x in (data.get("anchors_resolved") or [])
                if str(x).strip()}
    if resolved:
        for c in storage.list_bible(novel_uid, "timeline"):
            ex = dict(c.get("extras") or {})
            anchors = ex.get("anchors")
            if not isinstance(anchors, list):
                continue
            changed = False
            new_list = []
            for a in anchors:
                it = clean_anchor(a) if isinstance(a, dict) else a
                if isinstance(it, dict) and it["name"] in resolved \
                        and not it["done"]:
                    it["done"] = True
                    changed = True
                    applied.setdefault("anchors_resolved", []).append(it["name"])
                new_list.append(it)
            if changed:
                journal["anchors"].append({"card_id": c["id"],
                                           "name": c.get("name") or "",
                                           "prev_extras": dict(ex)})
                ex["anchors"] = new_list
                storage.update_bible(c["id"], extras=ex)

    world_cards = {c["name"]: c for c in storage.list_bible(novel_uid, "world")}
    for w in data.get("world_updates") or []:
        name = str(w.get("name") or "").strip()[:100]
        add = str(w.get("content") or "").strip()
        if not name or not add:
            continue
        # 新立的硬规则要进 extras.rules：铁律块（_rules_text）只读这个字段，
        # 只并进 content 的规则下一章就不在提示词里，等于白立
        new_rule = str(w.get("rules") or "").strip()[:500]
        card = world_cards.get(name)
        if card:
            ex = dict(card.get("extras") or {})
            have_rules = str(ex.get("rules") or "")
            content_changed = add not in (card.get("content") or "")
            rule_changed = bool(new_rule) and new_rule not in have_rules
            if not content_changed and not rule_changed:
                continue        # 内容与规则都已在设定里：重复的 world_update 不再追加
            journal["world"].append({"name": name, "card_id": card["id"],
                                     "created": False,
                                     "prev_content": card.get("content") or "",
                                     "prev_rules": have_rules})
            patch = {}
            if content_changed:
                patch["content"] = _clip((card.get("content") or "") + "\n" + add,
                                         8000)
            if rule_changed:
                patch["extras"] = {
                    **ex, "rules": (have_rules + "\n" + new_rule
                                    if have_rules.strip() else new_rule)}
            world_cards[name] = storage.update_bible(card["id"], **patch)
        else:
            nb = storage.add_bible(novel_uid, "world", name, add[:2000],
                                   {"rules": new_rule} if new_rule else {})
            if isinstance(nb, dict):
                world_cards[name] = nb
            journal["world"].append({"name": name,
                                     "card_id": nb["id"] if isinstance(nb, dict)
                                     else nb, "created": True})
        applied["world"].append(name)
    # 细纲跑道兜底：必收伏笔没归宿又无章可写 → 自动补待写章
    made = ensure_outline_runway(storage, novel_uid)
    if made:
        applied["runway"] = made
    # 新埋的/仍开放的坑排进后续未写章节的细纲
    if applied["planted"] or applied.get("reinforced") or made:
        applied["scheduled"] = schedule_foreshadow_pays(
            storage, novel_uid, prefer_chapter_id=chapter_id)
    journal["applied"] = {k: (v[:] if isinstance(v, list) else v)
                          for k, v in applied.items()}
    # 叠日志：同一章可能多次存档，回滚要能一路退回最初
    ch_after = storage.get_chapter(chapter_id)
    raw = ch_after.get("archive_log")
    logs = list(raw) if isinstance(raw, list) else ([raw] if raw else [])
    logs.append(journal)
    storage.update_chapter(chapter_id, archive_log=logs)
    return applied


def revert_archive(storage, novel_uid: str, chapter_id: int) -> dict:
    """撤销本章存档写回过的侧效应（重写正文前调用）。

    按 archive_log（列表，后写在尾）倒序回滚：人物状态、新建人物、
    埋设/强化/回收的伏笔、世界观合并，以及摘要/时间线与细纲 plant 补记。
    """
    ch = storage.get_chapter(chapter_id)
    if not ch:
        return {"reverted": False, "reason": "章节不存在"}
    raw = ch.get("archive_log")
    logs = list(raw) if isinstance(raw, list) else ([raw] if raw else [])
    if not logs:
        storage.update_chapter(chapter_id, summary="", timeline="",
                               issues=[], archive_log=[], facts=[])
        return {"reverted": True, "reason": "无回滚日志，仅清空本章存档字段",
                "dangling_pays": scrub_dangling_pays(storage, novel_uid),
                "characters": [], "new_characters": [], "planted": [],
                "reinforced": [], "paid": [], "world": []}

    out = {"reverted": True, "characters": [], "new_characters": [],
           "planted": [], "reinforced": [], "paid": [], "world": [],
           "plotlines": [], "anchors": []}
    for log in reversed(logs):
        for it in log.get("characters") or []:
            card = next((c for c in storage.list_bible(novel_uid, "character")
                         if c["id"] == it.get("id")), None)
            if card:
                ex = dict(card.get("extras") or {})
                ex["state"] = it.get("prev_state") or ""
                storage.update_bible(card["id"], extras=ex)
                out["characters"].append(card["name"])
        for it in log.get("new_characters") or []:
            cid = it.get("id")
            if cid:
                storage.delete_bible(cid)
            out["new_characters"].append(it.get("name") or "")
        for it in log.get("planted") or []:
            cid = it.get("card_id")
            if it.get("created"):
                if cid:
                    storage.delete_bible(cid)
            elif cid and it.get("prev_extras"):
                storage.update_bible(cid, extras=dict(it["prev_extras"]))
            out["planted"].append(it.get("name") or "")
        for key in ("reinforced", "paid", "plotlines", "anchors"):
            for it in log.get(key) or []:
                cid = it.get("card_id")
                if cid and it.get("prev_extras"):
                    storage.update_bible(cid, extras=dict(it["prev_extras"]))
                out.setdefault(key, []).append(it.get("name") or "")
        for it in log.get("world") or []:
            cid = it.get("card_id")
            if it.get("created"):
                if cid:
                    storage.delete_bible(cid)
            elif cid:
                card = storage.get_bible(cid) if hasattr(storage, "get_bible") else None
                if "prev_rules" in it:
                    ex = dict((card or {}).get("extras") or {})
                    ex["rules"] = it.get("prev_rules") or ""
                    # 存档同时并了 content 与 rules：回滚要一起还原，别只撤一半
                    storage.update_bible(cid, content=it.get("prev_content") or "",
                                         extras=ex)
                else:
                    storage.update_bible(cid, content=it.get("prev_content") or "")
            out["world"].append(it.get("name") or "")
        if log.get("card_plant_added"):
            card = dict(storage.get_chapter(chapter_id).get("card") or {})
            ops = _fo_ops(card)
            added = set(log.get("card_plant_added") or [])
            # plant 项可能是字符串或 {name, beat}，按名比较（dict 不可哈希）
            ops["plant"] = [n for n in (ops.get("plant") or [])
                            if (_fb_names([n]) or [""])[0] not in added]
            card["foreshadow_ops"] = ops
            storage.update_chapter(chapter_id, card=card)
    # 本章摘要/时间线/关键事实/审查/匹配度：全部作废。
    # 匹配度不删除，只标 stale —— 直接抹掉会让人以为「从来没算过」；
    # 留着旧分 + 待重评标记，界面能说清「84% 是改之前那一版的」。
    card = dict(storage.get_chapter(chapter_id).get("card") or {})
    if "match_score" in card:
        card["match_score_stale"] = True
    card.pop("match_score_ai", None)
    storage.update_chapter(
        chapter_id, summary="", timeline="", issues=[], card=card,
        archive_log=[], facts=[])
    # 回滚删掉的伏笔卡可能已在后续章节排过回收——悬空排期一并清掉
    out["dangling_pays"] = scrub_dangling_pays(storage, novel_uid)
    return out
