"""重复哨兵（零 LLM）与近 3 章意象避让。

作家视角：AI 稿最露馅的不是词藻是重复——同一句重复、虚词刷屏、
同一个比喻连用三章。这些小问题评审不管（放行口径），走确定性扫描。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import novels as nm
from vigil.storage import Storage


class ScanRepetitionTest(unittest.TestCase):
    def test_clean_text_passes(self):
        body = ("林昭在凌晨两点的写字楼下等单，手指被夜风吹得发僵。"
                "楼道的感应灯灭了又亮，有人推门出来，是穿灰色外套的女孩。"
                "他没认出对方，只把餐箱往肩上挪了挪，跨上电动车。"
                "路口的红灯比白天更长，他盯着计时器，想起明天还要交房租。"
                "第二趟单是送往医院的，电梯停在七楼迟迟不动，他爬了楼梯。"
                "回来时雨点落下来，他把雨衣让给了车后座的保温箱。")
        self.assertEqual(nm.scan_repetition(body), [])

    def test_adverb_flood_flagged(self):
        body = "他看着窗外。" * 20 + "仿佛" * 6 + "的日子就这么过去了。" * 20
        issues = nm.scan_repetition(body)
        self.assertTrue(any("虚词密度" in i["detail"] for i in issues), issues)

    def test_repeated_sentence_flagged(self):
        one = "林昭在凌晨两点的写字楼下等单，手指被夜风吹得发僵"
        body = (one + "。") * 3 + "他站起身拍了拍裤腿上的灰。"
        issues = nm.scan_repetition(body)
        self.assertTrue(any("重复" in str(i.get("item") or "") for i in issues),
                        issues)

    def test_scan_merge_in_quality_checks(self):
        from vigil.novels import agent as na
        st = Storage(":memory:")
        uid = st.add_novel(title="书")["uid"]
        cid = st.add_chapter(uid, title="第一章")["id"]
        one = "林昭在凌晨两点的写字楼下等单，手指被夜风吹得发僵"
        st.update_chapter(cid, body=(one + "。") * 3 + "他站起身走了。")
        r = na.quality_checks(st, uid, cid)
        self.assertTrue(any("重复" in str(i.get("item") or "")
                            for i in r["issues"]), r)


class ImageryAvoidTest(unittest.TestCase):
    def test_hot_phrases_returned_and_glue_filtered(self):
        st = Storage(":memory:")
        uid = st.add_novel(title="书")["uid"]
        cid = st.add_chapter(uid, title="新章")["id"]
        for i in range(3):
            c = st.add_chapter(uid, title=f"第{i}章")
            st.update_chapter(
                c["id"],
                body=("生锈的铁门在风里晃。生锈的铁门后面没有灯。"
                      "生锈的铁门让人心慌。他不知道为什么停下脚步。") * 12)
        txt = nm.imagery_avoid_text(st, uid, current_chapter_id=cid)
        self.assertIn("生锈的铁", txt, f"高频意象要进避让表：{txt}")
        self.assertNotIn("不知道", txt, "纯虚词组合不该进避让表")

    def test_empty_when_no_history(self):
        st = Storage(":memory:")
        uid = st.add_novel(title="书")["uid"]
        self.assertEqual(nm.imagery_avoid_text(st, uid), "")


class VoiceAndPovTest(unittest.TestCase):
    """人物说话方式进名册 + 叙事视角进上下文。"""

    def test_roster_shows_speech(self):
        st = Storage(":memory:")
        uid = st.add_novel(title="书")["uid"]
        st.add_bible(uid, "character", "林昭", "主角，外卖员",
                     extras={"role": "主角", "speech": "话少、爱用短句、口头禅「成吧」"})
        roster = nm.build_roster(st, uid)
        self.assertIn("说话方式", roster)
        self.assertIn("成吧", roster)

    def test_pov_in_messages(self):
        from unittest import mock
        st = Storage(":memory:")
        uid = st.add_novel(title="书", pov="第二人称（你）")["uid"]
        cid = st.add_chapter(uid, title="第一章")["id"]
        with mock.patch.object(nm, "_style_system", return_value=""):
            _sys, user, _t = nm.build_messages(st, uid, cid, "gen_chapter")
        self.assertIn("叙事视角", _sys, "铁律 9 引用【叙事视角】")
        self.assertIn("第二人称", user, "视角块要出现在任务上下文里")
        self.assertIn("叙事视角", user)

    def test_pov_roundtrip_api(self):
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        import threading
        st = Storage(":memory:")
        api = Api(st, Scheduler(st, Notifier(st), threading.Event()),
                  Notifier(st), self_port=8687)
        _, d = api.handle("POST", "/api/novels", {},
                          {"title": "书", "pov": "第一人称"})
        self.assertEqual(d["novel"]["pov"], "第一人称")
        _, d2 = api.handle("PUT", f"/api/novels/{d['novel']['uid']}", {},
                           {"pov": "第三人称全知"})
        self.assertEqual(d2["novel"]["pov"], "第三人称全知")


if __name__ == "__main__":
    unittest.main()
