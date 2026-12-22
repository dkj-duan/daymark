"""GitHub 热榜进阶能力单元测试：历史趋势 / 对比 / 翻译缓存 / 屏蔽订阅 / 收藏进阶 / 简报与联动。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from vigil import trending_extra
from vigil.api import Api
from vigil.storage import Storage


class _DummySched:
    pass


class _DummyNotif:
    pass


class TrendingExtraTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "vigil.db"))
        self.api = Api(self.storage, _DummySched(), _DummyNotif(), self_port=0)

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_sparklines_and_compare(self):
        self.storage.gh_trending_set("2026-12-20|hot", {
            "items": [
                {"full_name": "acme/alpha", "stars": 1000, "desc": "A"},
                {"full_name": "acme/beta", "stars": 500, "desc": "B"},
            ],
            "fetched_at": 1,
        })
        self.storage.gh_trending_set("2026-12-21|hot", {
            "items": [
                {"full_name": "acme/alpha", "stars": 1250, "desc": "A"},
                {"full_name": "acme/beta", "stars": 620, "desc": "B"},
            ],
            "fetched_at": 2,
        })
        items = [{"full_name": "acme/alpha", "stars": 1250}]
        trending_extra.attach_sparklines(self.storage, items)
        self.assertEqual(items[0]["spark"], [1000, 1250])
        self.assertEqual(items[0]["history_days"], 2)

        cmp_res = trending_extra.compare_repos(self.storage, ["acme/alpha", "acme/beta"])
        self.assertTrue(cmp_res["ok"])
        self.assertEqual(cmp_res["dates"], ["2026-12-20", "2026-12-21"])
        self.assertEqual(cmp_res["series"][0]["gain"], 250)
        self.assertEqual(cmp_res["series"][1]["gain"], 120)

    def test_prefs_preserve_token_and_match_subscriptions(self):
        self.storage.set_setting("github", {"token": "ghp_secret_keep_me", "auto_fetch": True, "fetch_time": "09:00"})
        saved = trending_extra.save_prefs(self.storage, {
            "blocked_repos": ["spam/repo"],
            "blocked_owners": ["farm-user"],
            "blocked_keywords": ["awesome-"],
            "sub_keywords": ["mcp", "rust"],
            "sub_notify": True,
        })
        self.assertTrue(saved["has_token"])
        self.assertEqual(saved["blocked_repos"], ["spam/repo"])
        self.assertEqual(saved["sub_keywords"], ["mcp", "rust"])
        raw_after = self.storage.get_setting("github", {})
        self.assertEqual(raw_after.get("token"), "ghp_secret_keep_me")

        hits = trending_extra.match_subscriptions(self.storage, [
            {"full_name": "demo/fast-mcp", "desc": "An MCP server", "lang": "Python", "topics": []},
            {"full_name": "other/web", "desc": "HTML template", "lang": "HTML", "topics": []},
        ])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0]["full_name"], "demo/fast-mcp")
        self.assertEqual(hits[0][1], "mcp")

    def test_translate_descriptions_caches_in_sqlite(self):
        with mock.patch("vigil.translate.translate_segments",
                        return_value=(json.dumps([{"id": 0, "text": "超快构建工具 &amp; 插件"}]), None)) as m_tr:
            r1 = trending_extra.translate_descriptions(self.storage, [
                {"repo": "acme/build", "desc": "Ultra fast build tool & plugins"},
            ])
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["translations"]["acme/build"], "超快构建工具 & 插件")
            self.assertEqual(r1["fetched_count"], 1)
            self.assertEqual(m_tr.call_count, 1)

            r2 = trending_extra.translate_descriptions(self.storage, [
                {"repo": "acme/build", "desc": "Ultra fast build tool & plugins"},
            ])
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["translations"]["acme/build"], "超快构建工具 & 插件")
            self.assertEqual(r2["cached_count"], 1)
            self.assertEqual(m_tr.call_count, 1)

    def test_translate_heals_poisoned_dict_repr_cache(self):
        key = trending_extra._i18n_key("Open source meeting notepad", "ai")
        self.storage.gh_i18n_put_many([(
            key,
            "Open source meeting notepad",
            "{'id': 5, 'text': '开源，本地SQLite，BYOK&amp; Granola替代品。'}",
            "ai",
        )])
        res = trending_extra.translate_descriptions(self.storage, [
            {"repo": "fastrepl/anarlog", "desc": "Open source meeting notepad"},
        ])
        self.assertTrue(res["ok"])
        self.assertEqual(
            res["translations"]["fastrepl/anarlog"],
            "开源，本地SQLite，BYOK& Granola替代品。",
        )
        # 确认 SQLite 缓存已自动覆盖修复
        healed = self.storage.gh_i18n_get_many([key])[key]["translated"]
        self.assertEqual(healed, "开源，本地SQLite，BYOK& Granola替代品。")

    def test_fav_meta_digest_note_todo_and_routes(self):
        self.storage.gh_fav_add({
            "repo": "acme/tool", "name": "acme/tool", "desc": "Great CLI",
            "url": "https://github.com/acme/tool", "stars": 888, "lang": "Rust",
        })
        code, res = self.api.handle("POST", "/api/trending/fav/meta", {}, {
            "repo": "acme/tool",
            "tags": ["CLI", "待试用"],
            "note": "周末测一下性能",
            "status": "todo",
        })
        self.assertEqual(code, 200)
        self.assertEqual(res["item"]["status"], "todo")
        self.assertEqual(res["item"]["tags"], ["CLI", "待试用"])
        self.assertEqual(res["item"]["note"], "周末测一下性能")

        # 已读 API
        c_r, d_r = self.api.handle("POST", "/api/trending/read", {}, {"repo": "acme/tool", "read": True})
        self.assertEqual(c_r, 200)
        self.assertIn("acme/tool", d_r["read_repos"])

        # 导出简报并存为笔记
        c_d, d_d = self.api.handle("POST", "/api/trending/export-digest", {}, {
            "title": "本周精选",
            "items": [{"full_name": "acme/tool", "stars": 888, "lang": "Rust", "desc": "Great CLI"}],
            "save_note": True,
        })
        self.assertEqual(c_d, 200)
        self.assertTrue(d_d["note_uid"])
        self.assertIn("acme/tool", d_d["markdown"])

        # 一键转笔记 & 转待办
        c_n, d_n = self.api.handle("POST", "/api/trending/to-note", {}, {
            "repo": "acme/tool", "desc": "Great CLI", "stars": 888, "lang": "Rust",
        })
        self.assertEqual(c_n, 200)
        self.assertTrue(d_n["note"]["uid"])

        c_t, d_t = self.api.handle("POST", "/api/trending/to-todo", {}, {
            "repo": "acme/tool", "desc": "Great CLI", "lang": "Rust",
        })
        self.assertEqual(c_t, 200)
        self.assertTrue(d_t["todo_id"] > 0)


if __name__ == "__main__":
    unittest.main()
