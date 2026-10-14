"""成书质量基准：固定种子跑生成 → 自动量指标 → 回归对比。

要真 LLM（会产生费用），手动跑：
    python tools/novel_bench.py --db <vigil.db> --steps synopsis,plan
    python tools/novel_bench.py --compare bench/<A>/report.json bench/<B>/report.json

产物：bench/<时间戳>/report.json（每步产物 + 指标）。改提示词前跑一份、
改完再跑一份，用 --compare 看涨跌——凭手感改 prompt 的时代到此为止。
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SEEDS = [
    {"title": "潮痕", "genre": "现实主义", "style": "literary",
     "length": "short",
     "premise": "纪录片剪辑师回乡奔丧，发现母亲遗物里少了一封信；"
                "她顺着信的线索查下去，小城的秘密与自己的身世一起浮出水面。"},
    {"title": "吞噬", "genre": "玄幻", "style": "fanqie", "length": "short",
     "premise": "灵气复苏的都市，外卖员意外获得吞噬灵能的能力，"
                "被卷入城市地下势力与官方觉醒者组织的角力。"},
]


def load_cfg(args) -> dict:
    env_key = os.environ.get("NOVEL_BENCH_API_KEY") or ""
    if env_key:
        return {"api_key": env_key,
                "base_url": os.environ.get("NOVEL_BENCH_BASE_URL", ""),
                "model": os.environ.get("NOVEL_BENCH_MODEL", "")}
    if not args.db:
        raise SystemExit("需要 LLM 配置：--db <应用库> 或环境变量 NOVEL_BENCH_API_KEY")
    from vigil.storage import Storage
    st = Storage(args.db)
    try:
        cfg = dict(st.get_setting("report", {}).get("llm") or {})
    finally:
        st.close()
    if not cfg.get("api_key"):
        raise SystemExit("库里没有 LLM 配置（report.llm.api_key 为空）")
    return cfg


def print_summary(report: dict) -> None:
    for e in report.get("seeds") or []:
        print(f"\n== 《{e.get('title')}》 ==")
        for step, m in (e.get("metrics") or {}).items():
            print(f"  [{step}] " + "  ".join(
                f"{k}={v}" for k, v in m.items()))


def compare(paths) -> int:
    with open(paths[0], encoding="utf-8") as f:
        a = json.load(f)
    with open(paths[1], encoding="utf-8") as f:
        b = json.load(f)
    print("指标涨跌（B - A）：")
    for ea, eb in zip(a.get("seeds") or [], b.get("seeds") or []):
        print(f"\n== 《{eb.get('title')}》 ==")
        for step in (eb.get("metrics") or {}):
            ma = ((ea.get("metrics") or {}).get(step)) or {}
            mb = (eb["metrics"].get(step)) or {}
            for k, vb in mb.items():
                va = ma.get(k)
                if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                    delta = round(vb - va, 2)
                    flag = "↑" if delta > 0 else ("↓" if delta < 0 else "=")
                    print(f"  [{step}] {k}: {va} → {vb} ({flag}{abs(delta)})")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="小说生成质量基准")
    ap.add_argument("--db", help="应用库路径（读 report.llm 的 LLM 配置）")
    ap.add_argument("--steps", default="synopsis,plan",
                    help="逗号分隔：synopsis,bible,plan,chapter")
    ap.add_argument("--out", default="bench", help="产物目录")
    ap.add_argument("--compare", nargs=2, metavar=("A", "B"),
                    help="对比两份 report.json")
    args = ap.parse_args(argv)
    if args.compare:
        return compare(args.compare)

    from vigil.storage import Storage
    from vigil.novels import flow as novels_flow
    from vigil.novels import quality as nq

    cfg = load_cfg(args)
    ts = time.strftime("%Y%m%d-%H%M%S")
    out_dir = os.path.join(args.out, ts)
    os.makedirs(out_dir, exist_ok=True)
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    report = {"at": ts, "steps": steps, "seeds": []}

    for i, seed in enumerate(SEEDS):
        storage = Storage(os.path.join(out_dir, f"seed-{i}.db"))
        try:
            uid = storage.add_novel(
                title=seed["title"], genre=seed["genre"], style=seed["style"],
                length_type=seed["length"])["uid"]
            storage.set_setting("ai", {"novel": {"tools_enabled": False,
                                                 "auto_polish": False}})
            entry = {"title": seed["title"], "premise": seed["premise"],
                     "metrics": {}}
            if "synopsis" in steps:
                r = novels_flow.run_generation_action(
                    storage, uid, "gen_synopsis",
                    {"prompt": seed["premise"]}, cfg)
                syn = (storage.get_novel(uid) or {}).get("synopsis") or ""
                entry["synopsis"] = syn
                entry["synopsis_note"] = r.get("summary")
                entry["metrics"]["synopsis"] = nq.synopsis_metrics(syn)
            if "bible" in steps:
                novels_flow.run_generation_action(storage, uid, "gen_bible",
                                                  {}, cfg)
                entry["metrics"]["bible"] = {
                    c: len(storage.list_bible(uid, c))
                    for c in ("character", "world", "plotline",
                              "foreshadow", "timeline")}
            if "plan" in steps:
                r = novels_flow.run_generation_action(storage, uid,
                                                      "gen_volumes", {}, cfg)
                entry["plan_note"] = r.get("summary")
            if "chapter" in steps:
                rows = storage.list_chapters(uid, with_body=False)
                if rows:
                    novels_flow.run_chapter_flow(storage, uid, rows[0]["id"],
                                                 cfg)
                entry["metrics"]["book"] = nq.book_metrics(storage, uid)
            report["seeds"].append(entry)
        finally:
            storage.close()

    path = os.path.join(out_dir, "report.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"基准完成：{path}")
    print_summary(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
