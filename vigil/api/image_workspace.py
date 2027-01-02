"""Image workbench endpoints. The original inline image API remains available."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
import os
from pathlib import Path
import threading
import uuid
import zipfile

from .common import ApiError
from ..media_tasks import MediaTaskCancelled, MediaWork
from ..tools import image_tools as im
from ..tools import image_workspace as draft
from ..tools.output_files import save_output_file


class ImageWorkspaceApiMixin:
    def image_workspace_root(self):
        from ..settings_contract import images_view
        config = images_view(self.storage.get_setting("images"))
        return draft.configure(Path(self.images_data_base_dir()) / "tmp" / "image-work", config["draft_limit_gib"])

    def images_draft(self, match, query, body):
        action = match.group(1)
        body = body or {}
        session = body.get("session")
        root = self.image_workspace_root()
        try:
            if action == "clear":
                draft.discard(root, session)
                return 200, {"ok": True}
            with draft.workspace(root, session, create=action == "import") as folder:
                if action == "touch":
                    draft.cleanup(root)
                    return 200, {"ok": True}
                if action == "import":
                    from ..web_streams import FileStreamsMixin
                    path = str(Path(str(body.get("path") or "")).expanduser().resolve())
                    if not FileStreamsMixin.files_read_allowed(path, self.images_data_base_dir()):
                        raise ApiError(403, "请先授权读取所选图片")
                    return 200, draft.register_path(folder, path)
                if action == "alpha":
                    return 200, self._draft_alpha(folder, body.get("ref"))
                if action == "edit":
                    return 200, self._draft_edit(folder, body)
                return self._draft_submit(folder, body, action)
        except im.ImageToolsError as exc:
            raise ApiError(exc.status, exc.message) from exc
        except (ValueError, TypeError, OverflowError, KeyError) as exc:
            raise ApiError(400, "图片处理参数无效") from exc

    @staticmethod
    def _draft_alpha(folder, ref):
        import numpy as np
        from PIL import Image
        from ..tools import cutout

        draft._node(folder, ref)
        path = folder / f"preview-alpha-{ref}.png"
        if not path.is_file():
            with Image.open(draft.preview(folder, ref)) as source:
                alpha = cutout.alpha_only(np.array(source.convert("RGB")))
            mask = Image.fromarray(alpha).point(lambda value: round(value * 100 / 255))
            overlay = Image.new("RGBA", mask.size, (82, 196, 26, 0))
            overlay.putalpha(mask)
            draft._publish_preview(path, overlay)
        return {"url": f"/api/images/draft-file?session={folder.name}&ref={ref}&kind=alpha"}

    @staticmethod
    def _draft_edit(folder, body):
        files, options, _, _ = im.validate_request(body, decode=False)
        files = [(name, ref, draft._node(folder, ref)) for name, ref in files]
        basis = body.get("basis")
        if basis is not None and (not isinstance(basis, list) or len(basis) != 2
                                  or any(type(n) is not int or n < 1 for n in basis)):
            raise ApiError(400, "裁剪比例无效")
        preview_refs = body.get("preview_refs")
        if preview_refs is not None and (
                not isinstance(preview_refs, list) or any(not isinstance(ref, str) for ref in preview_refs)):
            raise ApiError(400, "预览列表无效")
        im.validate_watermark_image(draft._options(folder, options))
        outputs, failed = [], []
        for name, ref, _ in files:
            try:
                eager = preview_refs is None or ref in preview_refs
                outputs.append({**draft.edit(folder, ref, options, basis, eager_preview=eager), "inputRef": ref})
            except im.ImageToolsError as exc:
                if exc.status == 400 or exc.status == 507:
                    raise
                failed.append({"name": name, "error": exc.message})
            except OSError as exc:
                failed.append({"name": name, "error": str(exc)})
        if not outputs and failed:
            raise ApiError(422, failed[0]["error"])
        return {"results": outputs, "failed": failed, "count": len(outputs)}

    def _draft_submit(self, folder, body, action, *, retry_of=None):
        tool = str(body.get("tool") or "")
        mode = body.get("delivery", "folder")
        if action == "effect" and tool not in {"cutout", "nowm", "restore", "object", "perler", "pixelate"}:
            raise ApiError(400, "未知图片工具")
        if action == "export" and mode not in {"folder", "zip"}:
            raise ApiError(400, "交付方式必须是 folder 或 zip")
        target = ""
        if action == "export" and mode == "folder":
            target = str(body.get("target_dir") or "").strip().strip('"') or self.configured_output_dir("images")
            if not os.path.isdir(target):
                if not self._path_under_data_dir(target):
                    raise ApiError(400, "目标文件夹不存在，请重新选择")
                os.makedirs(target, exist_ok=True)
        files, options, _, _ = im.validate_request({**body, "delivery": "preview"}, decode=False)
        inputs = [(ref, draft._node(folder, ref)) for _, ref in files]
        direct = body.get("apply_options") is True
        if direct and (action != "export" or tool != "compress"):
            raise ApiError(400, "直出仅用于图片压缩")
        extra = ({field: options[field] for field in ("format", "quality", "strip_exif") if field in options}
                 if direct else None)
        merge = action == "export" and im._merge_meta(options)
        if merge and merge["kind"]:
            self._validate_merge(inputs, merge)
        else:
            merge = None
        if action == "effect" and tool in ("nowm", "object"):
            im.validate_inpaint_options(options, [(node["width"], node["height"]) for _, node in inputs])
        if action == "effect" and tool in ("cutout", "object") and not isinstance(
                options.get("strokes" if tool == "cutout" else "brush", []), list):
            raise ApiError(400, "画笔参数无效")
        job_id = uuid.uuid4().hex
        root = self.image_workspace_root()

        lease = draft.workspace(root, folder.name)
        opened = lease.__enter__()

        def release():
            lease.__exit__(None, None, None)

        def process(progress):
            progress(5)
            if action == "effect":
                return self._draft_effect(opened, tool, inputs, options, progress)
            return self._draft_export(opened, job_id, mode, target, inputs, options, merge, progress, extra)

        work = MediaWork(job_id, "image", tool if action == "effect" or merge else "export",
                         {"action": action, "body": {**body, "target_dir": target} if target else body},
                         target or str(folder),
                         cooperative_cancel=True, on_finish=release)
        try:
            response = self._submit_media_work(work, process, retry_of=retry_of)
        except Exception:
            release()
            raise
        if response[1].get("existing"):
            release()
        return response

    @staticmethod
    def _validate_merge(inputs, meta):
        sizes = [(node["width"], node["height"]) for _, node in inputs]
        if sum(w * h for w, h in sizes) > draft.MAX_PIXELS:
            raise ApiError(422, "合并图片像素总量过大，请减少图片数量或先缩小尺寸")
        width = max(w for w, _ in sizes)
        height = max(h for _, h in sizes)
        if meta["kind"] == "gif":
            if width * height * len(sizes) > draft.MAX_PIXELS:
                raise ApiError(422, "动图画布像素总量过大，请减少帧数或缩小尺寸")
        elif meta["kind"] == "image":
            gap = meta["gap"] * (len(sizes) - 1)
            if meta["direction"] == "horizontal":
                width = sum(max(1, round(w * height / h)) for w, h in sizes) + gap
            else:
                height = sum(max(1, round(h * width / w)) for w, h in sizes) + gap
            draft._size_guard((width, height))

    @staticmethod
    def _draft_effect(folder, tool, inputs, options, progress):
        from ..tools import perler, pixelate
        results, failed = [], []
        for index, (ref, node) in enumerate(inputs):
            name = node["name"]
            try:
                with draft.full_source(folder, ref) as source:
                    files = [(name, source)]
                    original_bytes = draft.original_size(folder, ref)
                    if tool == "cutout":
                        pairs, _ = im.process_cutout(files, options.get("strokes"))
                    elif tool in ("nowm", "restore", "object"):
                        pairs, _ = im.process_watermark_remove(files, options)
                    else:
                        pairs = (perler if tool == "perler" else pixelate).process(files, options)
                    for out_name, data, *extra in pairs:
                        item = draft.checkpoint(folder, out_name, data, original_bytes=original_bytes)
                        results.append({**item, "inputRef": ref, "meta": extra[0] if extra else None})
            except (im.ImageToolsError, OSError) as exc:
                failed.append({"inputRef": ref, "name": name, "error": getattr(exc, "message", str(exc))})
            progress(round((index + 1) / len(inputs) * 99))
        if not results:
            raise im.ImageToolsError(422, failed[0]["error"])
        return {"results": results, "failed": failed, "count": len(results)}

    @staticmethod
    def _draft_export(folder, job_id, mode, target, inputs, options, merge, progress, extra=None):
        entries, failed, output_items = [], [], []
        names = set()
        exported = []
        filename = f"daymark-images-{date.today().isoformat()}.zip"

        def deliver(name, source, archive, reserve):
            if archive:
                stem, ext = os.path.splitext(name)
                counter = 1
                while name.casefold() in names:
                    name = f"{stem}-{counter}{ext}"
                    counter += 1
                reserve(source.stat().st_size + 1024)
                archive.write(source, name)
                names.add(name.casefold())
                entries.append({"name": name})
            else:
                path = save_output_file(source, target, name)
                entries.append({"name": path.name, "path": str(path)})
            return entries[-1]

        def run(archive=None, reserve=None):
            if merge:
                with ExitStack() as stack:
                    files = [(node["name"], stack.enter_context(draft.full_source(folder, ref)))
                             for ref, node in inputs]
                    merged = stack.enter_context(draft.scratch_file(folder))
                    results, errors = im.process_batch(files, options, merge_destination=merged)
                    failed.extend(errors)
                    progress(95)
                    name = results[0][0]
                    output = deliver(name, merged, archive, reserve)
                    output_items.append({"name": f"{len(inputs)} 张图片", "outputName": output["name"],
                                         "inputBytes": sum(draft.original_size(folder, ref) for ref, _ in inputs),
                                         "outputBytes": merged.stat().st_size})
                return
            def render_one(ref, node):
                name = node["name"]
                record = {"inputRef": ref, "name": name}
                record["inputBytes"] = draft.original_size(folder, ref)
                if extra:
                    fmt = im._target_format(None, extra.get("format") or "keep", node["format"])
                    name = im.safe_output_name(name, fmt)
                return name, record

            if len(inputs) <= 1:
                for i, (ref, node) in enumerate(inputs):
                    name = node["name"]
                    record = {"inputRef": ref, "name": name}
                    try:
                        name, record = render_one(ref, node)
                        with draft.full_source(folder, ref, extra) as source:
                            output_bytes = source.stat().st_size
                            output = deliver(name, source, archive, reserve)
                            output_items.append({**record, "outputName": output["name"], "outputBytes": output_bytes})
                            exported.append(ref)
                    except (im.ImageToolsError, OSError) as exc:
                        failed.append({**record, "error": getattr(exc, "message", str(exc))})
                    progress(round((i + 1) / len(inputs) * 99))
                return

            workers = min(3, max(2, (os.cpu_count() or 2) // 2), len(inputs))
            pixel_budget = 40_000_000
            active_pixels = 0
            pixel_cond = threading.Condition()
            deliver_cond = threading.Condition()
            next_deliver = 0
            cancel_event = threading.Event()
            cancel_holder = [None]
            fatal_holder = [None]

            def export_item(index, ref, node):
                nonlocal active_pixels, next_deliver
                name = node["name"]
                record = {"inputRef": ref, "name": name}
                pixels = max(1, int(node.get("width") or 1) * int(node.get("height") or 1))
                with pixel_cond:
                    while not cancel_event.is_set() and active_pixels > 0 and active_pixels + pixels > pixel_budget:
                        pixel_cond.wait()
                    if cancel_event.is_set():
                        return
                    active_pixels += pixels

                ctx = None
                source = None
                err = None
                fatal = False
                try:
                    name, record = render_one(ref, node)
                    ctx = draft.full_source(folder, ref, extra)
                    source = ctx.__enter__()
                except (im.ImageToolsError, OSError) as exc:
                    err = exc
                    ctx = None
                except BaseException as exc:
                    fatal = True
                    with deliver_cond:
                        if fatal_holder[0] is None:
                            fatal_holder[0] = exc
                        cancel_event.set()
                        deliver_cond.notify_all()
                finally:
                    # full_source closes decoded Pillow pixels before yielding the disk path,
                    # so releasing pixel budget here avoids holding it while waiting to deliver.
                    with pixel_cond:
                        active_pixels -= pixels
                        pixel_cond.notify_all()
                if fatal:
                    return

                try:
                    with deliver_cond:
                        while not cancel_event.is_set() and next_deliver != index:
                            deliver_cond.wait()
                        if cancel_event.is_set():
                            return
                        try:
                            if err is not None:
                                failed.append({**record, "error": getattr(err, "message", str(err))})
                            else:
                                try:
                                    output_bytes = source.stat().st_size
                                    output = deliver(name, source, archive, reserve)
                                    output_items.append({**record, "outputName": output["name"],
                                                         "outputBytes": output_bytes})
                                    exported.append(ref)
                                except (im.ImageToolsError, OSError) as exc:
                                    failed.append({**record, "error": getattr(exc, "message", str(exc))})
                            try:
                                progress(round((index + 1) / len(inputs) * 99))
                            except MediaTaskCancelled as exc:
                                cancel_holder[0] = exc
                                cancel_event.set()
                                with pixel_cond:
                                    pixel_cond.notify_all()
                        except BaseException as exc:
                            if fatal_holder[0] is None:
                                fatal_holder[0] = exc
                            cancel_event.set()
                            with pixel_cond:
                                pixel_cond.notify_all()
                        finally:
                            next_deliver = index + 1
                            deliver_cond.notify_all()
                finally:
                    if ctx is not None:
                        ctx.__exit__(None, None, None)

            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="vigil-img-exp") as pool:
                futures = [pool.submit(export_item, i, ref, node) for i, (ref, node) in enumerate(inputs)]
                for future in futures:
                    future.result()
            if fatal_holder[0] is not None:
                raise fatal_holder[0]
            if cancel_holder[0] is not None:
                raise cancel_holder[0]

        result = {"filename": filename, "results": entries, "failed": failed, "path": target,
                  "exported": exported, "items": output_items}
        if mode == "zip":
            def archive_to(path, reserve):
                reserve(128)
                with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_STORED) as archive:
                    run(archive, reserve)
                    if not entries:
                        raise im.ImageToolsError(422, failed[0]["error"])
            path = folder / f"{job_id}.zip"
            try:
                draft._publish(path, archive_to, budgeted=True)
            except im.ImageToolsError as exc:
                if entries or not failed:
                    raise
                return {**result, "count": 0, "error": exc.message}
            result["url"] = f"/api/images/draft-file?session={folder.name}&ref={job_id}&kind=zip"
            result["results"] = [{"name": filename, "path": str(path)}]
        else:
            try:
                run()
            except MediaTaskCancelled as exc:
                exc.result = {**result, "count": len(entries)}
                raise
            if failed and not entries:
                result["error"] = failed[0]["error"]
        return {**result, "count": len(entries)}

    def images_draft_progress(self, match, query, body):
        return self._media_progress(query, "image")

    def images_draft_retry(self, match, query, request, *, retry_of=None):
        action = request.get("action")
        if action not in {"effect", "export"}:
            raise ApiError(400, "图片任务参数无效")
        body = request["body"]
        try:
            with draft.workspace(self.image_workspace_root(), body.get("session")) as folder:
                return self._draft_submit(folder, body, action, retry_of=retry_of)
        except im.ImageToolsError as exc:
            raise ApiError(exc.status, exc.message) from exc
