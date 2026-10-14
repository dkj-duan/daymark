"""节点图模型的契约：校验、清洗、拓扑排序、敏感路径拦截。

这张「图」是整条链路的地基——AI 编译出来的图、用户在画布上改的图、执行器跑的
图，都必须先过这里。所以边界要钉死：

- 结构错误（未知类型 / id 重复 / 悬空连线 / 自环 / 成环 / 空图）必须**拒绝**，
  因为执行器无法对它们做出有意义的行为；
- 参数越界（数字超范围、select 给了非法值）必须**夹回/回落默认**而不是报错——
  用户手抖填个大数字，不该让整个任务存不下去。

另外钉住「同图同序」：拓扑排序结果必须稳定，否则「可复现」就是空话。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import auto_graph as G


def _fetch(node_id="n1", **params):
    return {"id": node_id, "type": "local_fetch", "params": params}


def _gen(node_id="n2", **params):
    return {"id": node_id, "type": "ai_generate", "params": params}


class NodeTypesTest(unittest.TestCase):
    def test_registry_shape(self):
        types = G.node_types()
        keys = {t["type"] for t in types}
        self.assertEqual(keys, {"local_fetch", "ai_generate"})
        for item in types:
            self.assertTrue(item["label"])
            self.assertTrue(item["desc"])
            self.assertTrue(item["fields"])
            for field in item["fields"]:
                self.assertIn("key", field)
                self.assertIn("type", field)

    def test_describe_for_prompt_lists_every_field(self):
        text = G.describe_for_prompt()
        for spec in G.NODE_TYPES.values():
            self.assertIn(spec["label"], text)
            for field in spec["fields"]:
                self.assertIn(field["key"], text)

    def test_default_params_covers_all_fields(self):
        for key, spec in G.NODE_TYPES.items():
            params = G.default_params(key)
            self.assertEqual(set(params), {f["key"] for f in spec["fields"]})

    def test_clean_params_drops_unknown_and_clamps(self):
        params = G.clean_params("local_fetch", {
            "source": "git", "max_chars": 10 ** 9, "不存在的字段": "x"})
        self.assertNotIn("不存在的字段", params)
        self.assertLessEqual(params["max_chars"], 200_000)

    def test_clean_params_falls_back_on_bad_select(self):
        params = G.clean_params("local_fetch", {"source": "ftp"})
        self.assertEqual(params["source"], "git")   # 回落默认值

    def test_clean_params_rejects_unknown_type(self):
        with self.assertRaises(G.GraphInvalid):
            G.clean_params("nope", {})


class NormalizeTest(unittest.TestCase):
    def test_fills_defaults_and_positions(self):
        graph = G.normalize({"nodes": [_gen()], "edges": []})
        node = graph["nodes"][0]
        self.assertEqual(node["x"], 0)
        self.assertEqual(node["title"], "AI 生成")          # 缺 title 用类型名兜底
        self.assertEqual(node["params"]["prompt"], "")

    def test_missing_edges_key_is_tolerated(self):
        graph = G.normalize({"nodes": [_gen()]})
        self.assertEqual(graph["edges"], [])

    def test_rejects_empty_graph(self):
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": []})

    def test_rejects_unknown_node_type(self):
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": [{"id": "a", "type": "nope"}]})

    def test_rejects_duplicate_id(self):
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": [_gen("a"), _gen("a")]})

    def test_rejects_dangling_edge(self):
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": [_gen("a")],
                         "edges": [{"from": "a", "to": "ghost"}]})

    def test_rejects_self_loop(self):
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": [_gen("a")], "edges": [{"from": "a", "to": "a"}]})

    def test_rejects_cycle(self):
        with self.assertRaises(G.GraphInvalid) as ctx:
            G.normalize({"nodes": [_gen("a"), _gen("b")],
                         "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}]})
        self.assertIn("循环", str(ctx.exception))

    def test_duplicate_edge_is_dropped_not_rejected(self):
        graph = G.normalize({
            "nodes": [_fetch("a"), _gen("b")],
            "edges": [{"from": "a", "to": "b"}, {"from": "a", "to": "b"}]})
        self.assertEqual(len(graph["edges"]), 1)

    def test_rejects_too_many_nodes(self):
        nodes = [_gen(f"n{i}") for i in range(G.MAX_NODES + 1)]
        with self.assertRaises(G.GraphInvalid):
            G.normalize({"nodes": nodes})


class TopoOrderTest(unittest.TestCase):
    def test_linear_order(self):
        graph = G.normalize({"nodes": [_fetch("a"), _gen("b"), _gen("c")],
                             "edges": [{"from": "a", "to": "b"},
                                       {"from": "b", "to": "c"}]})
        self.assertEqual(G.topo_order(graph), ["a", "b", "c"])

    def test_order_is_stable_across_runs(self):
        """同一张图多次排序结果必须一致——否则「可复现」无从谈起。"""
        graph = G.normalize({
            "nodes": [_fetch("a"), _gen("b"), _gen("c"), _gen("d")],
            "edges": [{"from": "a", "to": "b"}, {"from": "a", "to": "c"},
                      {"from": "b", "to": "d"}, {"from": "c", "to": "d"}]})
        first = G.topo_order(graph)
        for _ in range(5):
            self.assertEqual(G.topo_order(graph), first)
        self.assertEqual(first[0], "a")
        self.assertEqual(first[-1], "d")

    def test_upstream_map(self):
        graph = G.normalize({"nodes": [_fetch("a"), _gen("b")],
                             "edges": [{"from": "a", "to": "b"}]})
        self.assertEqual(G.upstream_map(graph), {"a": [], "b": ["a"]})


class SensitivePathTest(unittest.TestCase):
    def test_credential_paths_rejected(self):
        for path in ("/home/u/.ssh/id_rsa", "C:/Users/x/.aws/credentials",
                     "/srv/app/.env", "/etc/passwd", "F:/certs/server.pem",
                     "~/.netrc", "/root/.kube/config"):
            self.assertTrue(G.path_is_sensitive(path), path)

    def test_normal_paths_allowed(self):
        for path in ("F:/code/proj", "F:/logs/today.log", "/home/u/notes.md",
                     "C:/Users/x/projects/readme.txt"):
            self.assertFalse(G.path_is_sensitive(path), path)


class SummarizeTest(unittest.TestCase):
    def test_summary_uses_titles(self):
        graph = G.normalize({"nodes": [
            {"id": "a", "type": "local_fetch", "title": "取提交", "params": {}},
            {"id": "b", "type": "ai_generate", "title": "写周报", "params": {}}],
            "edges": [{"from": "a", "to": "b"}]})
        self.assertEqual(G.summarize(graph), "取提交 → 写周报")

    def test_summary_of_empty(self):
        self.assertEqual(G.summarize({}), "（空流程）")


if __name__ == "__main__":
    unittest.main()
