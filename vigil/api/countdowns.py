"""倒数日 / 纪念日接口。

方法定义在 Mixin 上，由 vigil.api.Api 组合，对外仍是 Api 实例方法。
封面复用两条现成管道，不另写一套：
- 图片解码与压缩走 `self._decode_cover_image`（PNG/JPEG/WebP/GIF，Pillow 在就压到 720×960）；
- 字节落盘/去重/建 blob 行走 `notes.ingest_tmp`（内容寻址，重名同图只存一份）。
这样封面天然进 OSS 上传队列，换设备自动补图。
"""
from __future__ import annotations

import io
import logging
import os
import uuid
from datetime import date

from .common import ApiError
from .. import countdowns as cd_mod
from .. import notes as notes_mod

log = logging.getLogger("vigil.api")


class CountdownApiMixin:
    def _countdown_or_404(self, uid: str) -> dict:
        row = self.storage.get_countdown(uid)
        if not row or row.get("deleted"):
            raise ApiError(404, "倒数日不存在或已删除")
        return row

    @staticmethod
    def _countdown_view(row: dict) -> dict:
        out = dict(row)
        # 封面统一给出可长缓存的地址（文件名其实就是 sha，内容不可变）
        sha = row.get("cover_sha") or ""
        out["cover_url"] = f"/api/countdowns/{row['uid']}/cover?v={sha[:12]}" if sha else ""
        # 「下次发生」与天数一律后端算：循环（周/月/年）与农历换算都在 countdowns.py 里，
        # 前端不重复实现一遍日期数学（农历还要 lunar_python，JS 侧根本没有）
        today = date.today()
        occ = cd_mod.next_occurrence(row, today)
        out["next_day"] = occ.isoformat() if occ else ""
        out["days_left"] = (occ - today).days if occ else None
        out["days_since"] = cd_mod.days_since(row, today)
        out["progress"] = cd_mod.progress(row, today)
        out["lunar_text"] = cd_mod.lunar_text(row.get("lunar_m"), row.get("lunar_d")) \
            if row.get("lunar") else ""
        return out

    # ---------- CRUD ----------

    def list_countdowns(self, match, query, body):
        rows = self.storage.list_countdowns()
        return 200, {"items": [self._countdown_view(r) for r in rows]}

    def countdown_status(self, match, query, body):
        """农历能力：是否可用、当前农历年的闰月（缺 lunar_python 时界面禁用农历开关，
        而不是悄悄按公历算——那会把生日算错一天）。"""
        ready = cd_mod.lunar_available()
        year = cd_mod.lunar_year_of()
        return 200, {
            "lunar_available": ready,
            "lunar_year": year,
            "leap_month": cd_mod.lunar_leap_month(year) if ready else 0,
            "months": list(cd_mod.LUNAR_MONTHS),
            "days": list(cd_mod.LUNAR_DAYS),
        }

    def countdown_lunar_preview(self, match, query, body):
        """农历换算（双向）：

        - `?m=&d=` 农历月日 → 下一次的公历日期；
        - `?day=YYYY-MM-DD` 公历 → 对应的农历月日。
        表单打开农历开关时用后者把已选的公历日期种进两个下拉。
        """
        # parse_qs 给的是 list（{m: ['12']}），不拆就直接 int() 会炸成 400
        q = {k: (v[0] if isinstance(v, (list, tuple)) and v else v)
             for k, v in (query or {}).items()}
        if q.get("day"):
            got = cd_mod.solar_to_lunar(q.get("day"))
            if not got:
                raise ApiError(400, "这个公历日期换算不出农历")
            m, d = got
            return 200, {"y": cd_mod.lunar_year_of(q.get("day")), "m": m, "d": d,
                         "text": cd_mod.lunar_text(m, d),
                         "solar": cd_mod.normalize_day(q.get("day"))}
        try:
            y = int(q.get("y") or 0)
            m = int(q.get("m") or 0)
            d = int(q.get("d") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "农历日期不合法")
        if not 1 <= abs(m) <= 12 or not 1 <= d <= 30:
            raise ApiError(400, "农历月日不合法")
        # 给了年份就是「那一年的那个农历日」；没给就是下一次（今年或明年）
        solar = cd_mod.lunar_to_solar(y, m, d) if y else cd_mod.lunar_next_solar(m, d)
        return 200, {
            "y": y or cd_mod.lunar_year_of(solar) if solar else y,
            "m": m, "d": d,
            "solar": solar.isoformat() if solar else "",
            "text": cd_mod.lunar_text(m, d),
        }

    def create_countdown(self, match, query, body):
        title = str((body or {}).get("title") or "").strip()
        if not title:
            raise ApiError(400, "写个标题吧")
        lunar, lunar_m, lunar_d, lunar_y = self._lunar_payload(body)
        if lunar:
            solar = (cd_mod.lunar_to_solar(lunar_y, lunar_m, lunar_d) if lunar_y
                     else cd_mod.lunar_next_solar(lunar_m, lunar_d))
            if solar is None:
                raise ApiError(400, "这个农历日期换算不出来，检查一下月份和日子")
            day = solar.isoformat()
        else:
            day = str((body or {}).get("day") or "").strip()
            if not self._valid_day(day):
                raise ApiError(400, "日期格式应为 YYYY-MM-DD")
        row = self.storage.add_countdown(
            title=title,
            day=day,
            kind=str((body or {}).get("kind") or "countdown"),
            note=str((body or {}).get("note") or ""),
            remind=int((body or {}).get("remind") or 0),
            remind_at=str((body or {}).get("remind_at") or "09:00"),
            repeat="year" if lunar else str((body or {}).get("repeat") or "none"),
            lunar=lunar, lunar_m=lunar_m, lunar_d=lunar_d,
        )
        return 200, {"item": self._countdown_view(row)}

    def update_countdown(self, match, query, body):
        uid = match.group(1)
        self._countdown_or_404(uid)
        fields = {}
        for key in ("title", "day", "kind", "note", "remind", "remind_at", "repeat", "lunar"):
            if key in (body or {}):
                fields[key] = body[key]
        if "title" in fields and not str(fields["title"] or "").strip():
            raise ApiError(400, "标题不能为空")
        lunar, lunar_m, lunar_d, lunar_y = self._lunar_payload(body)
        if lunar:
            solar = (cd_mod.lunar_to_solar(lunar_y, lunar_m, lunar_d) if lunar_y
                     else cd_mod.lunar_next_solar(lunar_m, lunar_d))
            if solar is None:
                raise ApiError(400, "这个农历日期换算不出来，检查一下月份和日子")
            fields.pop("day", None)
            fields["day"] = solar.isoformat()
            fields["lunar_m"] = lunar_m
            fields["lunar_d"] = lunar_d
            fields["lunar"] = 1
            fields["repeat"] = "year"
        elif "day" in fields and not self._valid_day(str(fields["day"] or "")):
            raise ApiError(400, "日期格式应为 YYYY-MM-DD")
        row = self.storage.update_countdown(uid, **fields)
        return 200, {"item": self._countdown_view(row)}

    def delete_countdown(self, match, query, body):
        uid = match.group(1)
        self._countdown_or_404(uid)
        self.storage.delete_countdown(uid)
        return 200, {"ok": True}

    @staticmethod
    def _valid_day(value: str) -> bool:
        return cd_mod.parse_day(value) is not None

    @staticmethod
    def _lunar_payload(body) -> tuple:
        """(是否农历, 月, 日, 年【可空】)；农历必须带合法的月日，否则 400。"""
        if not (body or {}).get("lunar"):
            return 0, 0, 0, 0
        if not cd_mod.lunar_available():
            raise ApiError(400, "农历换算需要 lunar_python，当前环境未安装")
        try:
            y = int((body or {}).get("lunar_y") or 0)
            m = int((body or {}).get("lunar_m") or 0)
            d = int((body or {}).get("lunar_d") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "农历日期不合法")
        if not 1 <= abs(m) <= 12 or not 1 <= d <= 30:
            raise ApiError(400, "农历月日不合法")
        if y and not (1900 <= y <= 2100):
            raise ApiError(400, "农历年份超出可换算范围")
        return 1, m, d, y

    # ---------- 封面 ----------

    COVER_MAX = (720, 960)          # 竖图最多 720 宽，横图最多 960 宽；再大只是费流量

    @classmethod
    def _shrink_cover(cls, data: bytes, kind: str) -> tuple:
        """Pillow 在就等比缩到 COVER_MAX 以内；带透明通道转 WebP，其余转 JPEG。

        动图（GIF / 动画 WebP / APNG）原样保留——转存会丢帧。压不动或 Pillow
        不在也原样返回，封面只是锦上添花，不该因为压缩失败让上传 500。
        """
        if kind == "gif":
            return data, "gif"
        try:
            from PIL import Image
        except ImportError:
            return data, kind
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
            if getattr(im, "is_animated", False):
                return data, kind
            scale = min(cls.COVER_MAX[0] / im.width, cls.COVER_MAX[1] / im.height, 1.0)
            if scale < 1.0:
                im = im.resize((max(1, round(im.width * scale)),
                                max(1, round(im.height * scale))), Image.LANCZOS)
            out = io.BytesIO()
            if im.mode in ("RGBA", "LA", "P"):
                im.convert("RGBA").save(out, format="WEBP", quality=88, method=6)
                ext = "webp"
            else:
                im = im.convert("RGB")
                im.save(out, format="JPEG", quality=88, optimize=True)
                ext = "jpg"
            shrunk = out.getvalue()
            return (shrunk, ext) if shrunk else (data, kind)
        except Exception as exc:  # noqa: BLE001 - 压缩是优化项，失败保留原图
            log.debug("倒数日封面压缩失败（保留原图）：%s", exc)
            return data, kind

    @classmethod
    def _decode_cover_image(cls, raw: str) -> tuple:
        """data URL / 裸 base64 → (bytes, ext)。与头像解码同款校验（大小、魔数）。"""
        import base64
        s = (raw or "").strip()
        if not s:
            raise ApiError(400, "请选择封面图片")
        if "," in s and s.lower().startswith("data:"):
            s = s.split(",", 1)[1]
        s = "".join(s.split())
        try:
            data = base64.b64decode(s, validate=False)
        except Exception as exc:
            raise ApiError(400, "图片数据不是合法的 Base64") from exc
        if len(data) < 8:
            raise ApiError(400, "图片数据无效")
        if len(data) > 20_000_000:
            raise ApiError(400, "图片过大，请选择 20MB 以内的图片")
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            kind = "png"
        elif data[:3] == b"\xff\xd8\xff":
            kind = "jpg"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = "webp"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            kind = "gif"
        else:
            raise ApiError(400, "仅支持 PNG / JPEG / WebP / GIF 封面")
        return cls._shrink_cover(data, kind)

    def countdown_cover_upload(self, match, query, body):
        uid = match.group(1)
        self._countdown_or_404(uid)
        data, ext = self._decode_cover_image((body or {}).get("image") or "")
        tmp_dir = notes_mod.tmp_dir(self.storage)
        tmp = os.path.join(tmp_dir, f"cd-{uuid.uuid4().hex}.part")
        with open(tmp, "wb") as f:
            f.write(data)
        try:
            blob, _created = notes_mod.ingest_tmp(self.storage, tmp, f"cover.{ext}")
        except Exception as e:                       # 落盘失败别把临时文件留在 tmp
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise ApiError(500, f"封面保存失败：{e}") from e
        row = self.storage.set_countdown_cover(uid, blob)
        return 200, {"item": self._countdown_view(row), "blob": {"sha256": blob["sha256"],
                                                                "size": blob["size"]}}

    def countdown_cover_delete(self, match, query, body):
        uid = match.group(1)
        self._countdown_or_404(uid)
        row = self.storage.clear_countdown_cover(uid)
        return 200, {"item": self._countdown_view(row)}
