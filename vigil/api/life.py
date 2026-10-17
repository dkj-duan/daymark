"""人生进度接口。

方法定义在 Mixin 上，由 vigil.api.Api 组合，对外仍是 Api 实例方法。
只有这一个读接口：全部计算在 vigil/life.py，参数写在 life 设置域（保存走
/api/settings 的 _save_life_settings，与其余设置域同一条链，不另开写入口）。
"""
from __future__ import annotations

from datetime import datetime

from .. import life as life_mod
from ..settings_contract import life_view


class LifeApiMixin:
    def life_overview(self, match, query, body):
        """页面一次拉全：节奏条 + 人生主轴 + 统计 + 退休 + 生日 + 每日一句。

        支持 ?now=YYYY-MM-DD 或 ?now=YYYY-MM-DDTHH:MM —— 节奏条按「那一刻」算，
        测试才能钉住断言（真跑一天会随时间漂）。非法值忽略、按当前时间。
        节奏条每秒都在动，但页面按 60s 轮询即可——「今天还剩 8 小时」精确到分钟
        就够了，高频只会白打接口。
        """
        cfg = life_view(self.storage.get_setting("life", {}))
        # parse_qs 给的是 list（{now: ['2026-10-17']}），不拆就直接 str() 会带方括号
        q = {k: (v[0] if isinstance(v, (list, tuple)) and v else v)
             for k, v in (query or {}).items()}
        stamp = str(q.get("now") or "").strip().replace(" ", "T")
        now = None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
            try:
                now = datetime.strptime(stamp, fmt)
                break
            except ValueError:
                continue
        return 200, life_mod.overview(cfg, now)

    def life_quote(self, match, query, body):
        """「换一句」：优先一言（公开接口），拉不到就静默回落本地句子。

        失败不弹错——页面拿到的永远是一句能显示的句子，只是 online=False。
        """
        quote, online = life_mod.swap_quote()
        return 200, {"quote": quote, "online": online}
