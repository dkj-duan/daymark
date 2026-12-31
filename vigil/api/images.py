"""图片处理 / AI 视觉工具 API。

从 api_settings 拆出：设置保存与图片处理是两类职责，路由都在 /api/images/*。
方法定义在 Mixin 上，由 vigil.api.Api 继承，对外仍是 Api 实例方法。

重推理（去水印/旧照修复 LaMa、人像抠图 U²-Net）走异步 job：POST 立即
返回 job_id，产出经 GET /api/images/result 轮询——与音频/PDF/视频同款
（台账在 api/jobs.py）。同步跑会把 handler 线程占死几十秒、前端无进度，
fetch 超时即断。
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid

from .common import ApiError
from .jobs import job_get as _job_get
from .jobs import job_put as _job_put
from .jobs import job_update as _job_update

log = logging.getLogger("vigil.api")   # save_download_output 的失败分支要记日志


class ImagesApiMixin:
    # 路径工具（图片/视频共用，挂在本 Mixin 上，Api 多继承可见）

    def images_data_base_dir(self) -> str:
        path = getattr(self.storage, "path", "") or ""
        sp = str(path)
        if sp == ":memory:" or sp.endswith(os.sep + ":memory:") or sp.endswith("/:memory:"):
            return os.path.join(os.path.expanduser("~"), ".daymark")
        return os.path.dirname(os.path.abspath(path)) or os.path.join(
            os.path.expanduser("~"), ".daymark")

    def _path_under_data_dir(self, target: str) -> bool:
        base = os.path.abspath(self.images_data_base_dir())
        path = os.path.abspath(target)
        try:
            rel = os.path.relpath(path, base)
        except ValueError:
            return False
        return rel != "." and not rel.startswith("..") and not os.path.isabs(rel)

    def configured_output_dir(self, domain: str) -> str:
        config = self.storage.get_setting(domain, {}) or {}
        configured = str(config.get("output_dir") or "").strip().strip('"') if isinstance(config, dict) else ""
        return os.path.abspath(os.path.expanduser(configured or os.path.join(self.images_data_base_dir(), domain)))

    def save_download_output(self, domain, source, name):
        from ..tools.output_files import save_output_file
        try:
            saved = save_output_file(source, self.configured_output_dir(domain), name)
        except OSError as exc:
            log.warning("保存输出文件失败：%s", name, exc_info=True)
            raise ApiError(500, f"无法保存到输出目录：{exc}") from exc
        return 200, {"ok": True, "path": str(saved)}

    def images_default_output_dir(self) -> str:
        """图片另存默认目录：<data_dir>/images（与 clipboard/notes 同级）。"""
        out = self.configured_output_dir("images")
        os.makedirs(out, exist_ok=True)
        return out

    # ---------- 批量处理 / AI 工具 ----------

    def images_process(self, match, query, body):
        """批量图片处理：缩放/转格式/压缩/去 EXIF/水印 → ZIP 或另存目录。"""
        from ..tools import image_tools
        body = dict(body or {})
        if str(body.get("delivery") or "") == "folder":
            t = str(body.get("target_dir") or "").strip().strip('"')
            if not t:
                # 留空 → 默认 <data_dir>/images
                body["target_dir"] = self.images_default_output_dir()
            elif not os.path.isdir(t) and self._path_under_data_dir(t):
                # 数据目录下尚不存在的子目录（如 images/）自动创建
                try:
                    os.makedirs(t, exist_ok=True)
                except OSError:
                    pass
        try:
            return 200, image_tools.run(body)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e

    # ---------- 重推理 job（去水印 / 抠图） ----------

    def _images_ai_job_start(self, work) -> dict:
        """AI 重推理统一启动器：立即返回 job_id，work(job_id) 在后台线程跑。

        work 内部负责把 percent / error / result 写进台账（api/jobs.py）；
        这里只兜 work 自身没料到的异常，保证 job 永远有终态。"""
        job_id = uuid.uuid4().hex
        _job_put(job_id, {"status": "running", "percent": 0, "error": None,
                          "result": None, "started": time.time()})

        def _work():
            try:
                work(job_id)
            except Exception as e:   # noqa: BLE001 - job 线程必须有终态
                _job_update(job_id, status="error", percent=100,
                            error=str(e) or "处理失败")

        threading.Thread(target=_work, name=f"images-ai-{job_id[:6]}",
                         daemon=True).start()
        return {"ok": True, "job_id": job_id, "started": True}

    @staticmethod
    def _images_ai_payload(outputs, failed) -> dict:
        """结果载荷：与 job 化前的同步响应同构（前端少改）。"""
        import base64
        return {
            "ok": True,
            "count": len(outputs),
            "failed": failed,
            "results": [
                {"name": name, "data": base64.b64encode(data).decode("ascii")}
                for name, data in outputs
            ],
        }

    def images_result(self, match, query, body):
        """重推理 job 进度/结果轮询（与 /api/audio/progress 同构）。"""
        job_id = (query.get("job_id") or [""])[0]
        if not job_id:
            raise ApiError(400, "缺少 job_id")
        job = _job_get(job_id)
        if not job:
            raise ApiError(404, "任务不存在或已过期")
        out = {"job_id": job_id, "status": job.get("status"),
               "percent": job.get("percent", 0)}
        if job.get("error"):
            out["error"] = job["error"]
        if job.get("result") is not None:
            out["result"] = job["result"]
        return 200, out

    def images_remove_watermark(self, match, query, body):
        """AI 去水印/物体消除/旧照修复共用的处理端点（异步 job）。

        处理与保存分离：结果经轮询返回内联 base64，不落盘——用户在页面上
        确认效果后，再调 /api/images/save-results 保存。参数校验仍同步 4xx。"""
        from ..tools import image_tools
        body = dict(body or {})
        files, options, _delivery, _target_dir = image_tools.validate_request(body)
        # 用户输入错误保持同步 4xx（与 audio_process 同口径）：缺选区不该
        # 让前端白开一个 job 再轮询到 error。工具函数内部还有同款兜底。
        if not bool((options or {}).get("auto")):
            areas = (options or {}).get("areas")
            if not isinstance(areas, list) or not areas:
                raise ApiError(400, "请先在图上框选或涂抹水印区域")

        def _work(job_id: str):
            def _progress(done: int, total: int):
                _job_update(job_id, percent=int(done * 100 / max(1, total)))
            try:
                outputs, failed = image_tools.process_watermark_remove(
                    files, options, on_progress=_progress)
            except image_tools.ImageToolsError as e:
                _job_update(job_id, status="error", percent=100, error=e.message)
                return
            _job_update(job_id, status="done", percent=100,
                        result=self._images_ai_payload(outputs, failed))

        return 200, self._images_ai_job_start(_work)

    def images_cutout(self, match, query, body):
        """人像抠图：自动识别人物，输出透明背景 PNG（异步 job，处理与保存分离）。

        options.strokes 为前端画笔笔画（点数组 + erase 标记，原图像素
        坐标）——逐张图：AI alpha 上按顺序叠笔画，补充并入、清除减去。
        参数校验仍同步 4xx。"""
        from ..tools import image_tools
        body = dict(body or {})
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        strokes = options.get("strokes")
        if strokes is not None and not isinstance(strokes, list):
            raise ApiError(400, "笔画参数无效")
        try:
            files, _o, _dl, _td = image_tools.validate_request(body)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e

        def _work(job_id: str):
            def _progress(done: int, total: int):
                _job_update(job_id, percent=int(done * 100 / max(1, total)))
            try:
                outputs, failed = image_tools.process_cutout(
                    files, strokes, on_progress=_progress)
            except image_tools.ImageToolsError as e:
                _job_update(job_id, status="error", percent=100, error=e.message)
                return
            _job_update(job_id, status="done", percent=100,
                        result=self._images_ai_payload(outputs, failed))

        return 200, self._images_ai_job_start(_work)

    def images_cutout_preview(self, match, query, body):
        """人像分割预览：单图 U²-Net alpha 掩膜（base64 PNG），
        供前端进入工具时叠加显示自动识别的区域。"""
        import base64
        import io
        import cv2
        import numpy as np

        from ..tools import image_tools
        from ..tools import cutout as cutout_mod
        body = dict(body or {})
        files = body.get("files")
        if not isinstance(files, list) or not files or not isinstance(files[0], dict):
            raise ApiError(400, "请先添加图片")
        try:
            data = image_tools.decode_base64_image(
                str(files[0].get("data") or ""))
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        try:
            from PIL import Image
            arr = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
            alpha = cutout_mod.alpha_only(arr)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        ok, png = cv2.imencode(".png", alpha)
        return 200, {
            "ok": bool(ok),
            "alpha_png": base64.b64encode(png.tobytes()).decode("ascii"),
        }

    def images_perler(self, match, query, body):
        """拼豆效果：颗粒化 + 拼豆色板量化 + 圆珠渲染（处理与保存分离）。

        options: beads 短边颗粒数 / palette 24|48|free / board cream|dark|none /
        bead_px 导出像素每珠 / chart 是否同时输出拼豆图纸。"""
        import base64
        from ..tools import image_tools
        from ..tools import perler
        body = dict(body or {})
        files, options, _delivery, _target_dir = image_tools.validate_request(body)
        try:
            outputs = perler.process(files, options)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {
            "ok": True,
            "count": len(outputs),
            "failed": [],
            "results": [
                {"name": name, "data": base64.b64encode(data).decode("ascii"),
                 "meta": meta}
                for name, data, meta in outputs
            ],
        }

    def images_pixelate(self, match, query, body):
        """像素图：方块栅格降采样 + 可选限色/误差扩散/网格线（处理与保存分离）。

        options: blocks 短边块数 / colors free|8|16|32|64 / dither / grid /
        cell 导出像素每块 / saturation 饱和度。"""
        import base64
        from ..tools import image_tools
        from ..tools import pixelate
        body = dict(body or {})
        files, options, _delivery, _target_dir = image_tools.validate_request(body)
        try:
            outputs = pixelate.process(files, options)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {
            "ok": True,
            "count": len(outputs),
            "failed": [],
            "results": [
                {"name": name, "data": base64.b64encode(data).decode("ascii"),
                 "meta": meta}
                for name, data, meta in outputs
            ],
        }

    def images_save_results(self, match, query, body):
        """保存 AI 工具的处理结果到目录（处理与保存分离的保存端点）。
        空目录默认数据目录/images；直接写入目标目录，同名自动加序号防覆盖。"""
        import base64
        from ..tools import image_tools
        body = dict(body or {})
        files = body.get("files")
        if not isinstance(files, list) or not files:
            raise ApiError(400, "没有可保存的结果")
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = self.images_default_output_dir()
        elif not os.path.isdir(target_dir) and self._path_under_data_dir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError:
                pass
        outputs = []
        for i, item in enumerate(files):
            if not isinstance(item, dict):
                raise ApiError(400, "结果列表格式无效")
            name = str(item.get("name") or f"result-{i + 1}.png")
            try:
                data = base64.b64decode(str(item.get("data") or ""))
            except Exception as e:
                raise ApiError(400, "结果数据不是合法的 Base64") from e
            if not data:
                raise ApiError(400, f"第 {i + 1} 项结果数据为空")
            outputs.append((name, data))
        try:
            dest, saved = image_tools.write_folder(target_dir, outputs)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True, "count": len(outputs),
                     "path": dest, "saved_bytes": saved}

    def images_cv_status(self, match, query, body):
        """去水印/旧照修复引擎可用性：OpenCV、LaMa、上色、清晰化。"""
        from ..tools import image_tools
        from ..tools import colorizer as colorizer_mod
        from ..tools import restorer as restorer_mod
        from ..tools import face_restorer as face_mod
        from ..tools import vision_models
        return 200, {
            "available": image_tools.cv2_available(),
            "shiftmap": image_tools.shiftmap_available(),
            "lama": image_tools.lama_available(),
            "cutout": image_tools.cutout_available(),
            "restore": image_tools.lama_available() or image_tools.cv2_available(),
            "colorize": colorizer_mod.available(),
            "colorize_heuristic": True,  # 无 ONNX 时仍有启发式上色
            "enhance": restorer_mod.available(),
            "face": face_mod.available(),
            "colorize_dl": colorizer_mod.download_state(),
            "models": vision_models.all_status(self.images_data_base_dir()),
        }

    def images_models_status(self, match, query, body):
        """四个按需图片模型（lama/cutout/enhance/colorize）的安装与下载进度。"""
        from ..tools import vision_models
        data_dir = self.images_data_base_dir()
        return 200, {"ok": True, "models": vision_models.all_status(data_dir)}

    def images_models_download(self, match, query, body):
        """按需下载图片模型（body.model = lama|cutout|enhance|colorize）。"""
        from ..tools import vision_models
        body = dict(body or {})
        try:
            key = vision_models._check_key(body.get("model"))
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        data_dir = self.images_data_base_dir()
        st = vision_models.download_state(key)
        if st.get("status") == "downloading":
            return 200, {"ok": True, "started": False, "message": "已在下载中",
                         "model": key, "models": vision_models.all_status(data_dir)}
        if vision_models.is_installed(key, data_dir) and not body.get("force"):
            return 200, {"ok": True, "started": False, "message": "模型已就绪",
                         "model": key, "models": vision_models.all_status(data_dir)}
        url = str(body.get("url") or "").strip()
        sha = str(body.get("sha256") or "").strip()
        label = vision_models.status(key, data_dir)["label"]
        vision_models.mark_started(key, f"正在下载{label}…")

        def _work():
            try:
                vision_models.download_model(key, url, sha, data_dir=data_dir)
            except Exception as e:
                vision_models.mark_failed(key, str(e) or "下载失败")

        threading.Thread(target=_work, daemon=True).start()
        return 200, {"ok": True, "started": True, "message": f"开始下载{label}…",
                     "model": key, "models": vision_models.all_status(data_dir)}

    def images_colorize_manifest(self, match, query, body):
        """查询上色模型清单（下载地址/校验/来源）。query.manifest_url 可选。"""
        from ..tools import colorizer as colorizer_mod
        url = self._q1(query, "manifest_url", "").strip()
        try:
            m = colorizer_mod.fetch_manifest(url)
        except Exception as e:
            raise ApiError(502, str(e)) from e
        return 200, {"ok": True, "manifest": m,
                     "installed": colorizer_mod.available(),
                     "download": colorizer_mod.download_state()}

    def images_colorize_download(self, match, query, body):
        """应用内下载上色模型（后台线程 + 进度轮询）。

        body.url / body.sha256 可选：自定义直链（用户粘贴）；
        缺省走 colorize.manifest.json。重复点击仅当空闲/失败时启动。"""
        import threading
        from ..tools import colorizer as colorizer_mod
        body = dict(body or {})
        st = colorizer_mod.download_state()
        if st.get("status") == "downloading":
            return 200, {"ok": True, "started": False,
                         "message": "已在下载中", "download": st}
        if colorizer_mod.available() and not body.get("force"):
            return 200, {"ok": True, "started": False,
                         "message": "上色模型已就绪", "download": st}
        url = str(body.get("url") or "").strip()
        sha = str(body.get("sha256") or "").strip()
        data_dir = self.images_data_base_dir()

        def _work():
            try:
                colorizer_mod.download_model(url, sha, data_dir=data_dir)
            except Exception as e:
                # download() 内部各失败路径都写 error 状态；这里兜的是
                # wrapper 在进入 download() 之前抛错的口子——不捞出来的话
                # 界面永远停在"正在下载"且无错误出口
                colorizer_mod.mark_failed(str(e) or "下载失败")

        t = threading.Thread(target=_work, daemon=True)
        t.start()
        return 200, {"ok": True, "started": True,
                     "message": "开始下载上色模型…",
                     "download": colorizer_mod.download_state()}

    def images_colorize_progress(self, match, query, body):
        from ..tools import colorizer as colorizer_mod
        return 200, {"ok": True, "download": colorizer_mod.download_state(),
                     "installed": colorizer_mod.available()}

    def images_cv_install(self, match, query, body):
        """一键安装去水印依赖（contrib 版 OpenCV + onnxruntime，国内镜像链）。
        LaMa 模型在精简包需按需下载（/api/images/models/download），装完无需重启。"""
        from ..tools import image_tools
        if image_tools.cv2_available() and image_tools.shiftmap_available():
            return 200, {"ok": True, "message": "去水印引擎已就绪"}
        from .. import deps
        import importlib.util
        log = []
        ok = deps.pip_install(
            "opencv-contrib-python-headless",
            check=lambda: importlib.util.find_spec("cv2") is not None
            and "xphoto" in dir(__import__("cv2")),
            on_log=log.append)
        if ok:
            ok = deps.pip_install(
                "onnxruntime",
                check=lambda: importlib.util.find_spec("onnxruntime") is not None,
                on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": ("去水印引擎安装成功" if ok
                        else "安装失败，请手动执行：pip install opencv-contrib-python-headless onnxruntime"),
        }
