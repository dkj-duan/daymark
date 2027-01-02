"""GitHub 开源项目评测 API。"""
from __future__ import annotations

from .. import repo_evaluator as evaluator
from .common import ApiError


class RepoEvalApiMixin:
    def _repo_eval_call(self, handler, *args, **kwargs):
        try:
            return handler(self.storage, *args, **kwargs)
        except evaluator.EvalError as exc:
            raise ApiError(exc.status, str(exc)) from exc

    def _repo_eval_run(self, match):
        run = evaluator.get_eval(self.storage, match.group(1))
        if not run:
            raise ApiError(404, "评测记录不存在")
        return run

    def repo_eval_config_get(self, match, query, body):
        from ..tools.repo_eval_sandbox import docker_available

        return 200, {
            "presets": [{"key": key, **preset} for key, preset in evaluator.EVAL_FOCUS_PRESETS.items()],
            "defaults": evaluator.eval_profile(self.storage),
            "ssh_hosts": [{"id": host["id"], "name": host["name"]} for host in self.storage.list_ssh_hosts()],
            "docker_available": docker_available(),
        }

    def repo_eval_config_save(self, match, query, body):
        if not isinstance(body, dict):
            raise ApiError(400, "评测配置须为 JSON 对象")
        profile = self._repo_eval_call(evaluator.save_profile, body)
        return 200, {"ok": True, "defaults": profile}

    def repo_eval_start(self, match, query, body):
        if not isinstance(body, dict):
            raise ApiError(400, "评测参数须为 JSON 对象")
        profile = evaluator.eval_profile(self.storage)
        run = self._repo_eval_call(
            evaluator.start_eval, repo=body.get("repo"),
            mode=body.get("mode", profile["default_mode"]), focus=body.get("focus", profile["default_focus"]),
            custom_concerns=body.get("custom_concerns", profile["custom_concerns"]),
            ssh_host_id=body.get("ssh_host_id", profile["default_ssh_host_id"]), notifier=self.notifier,
            docker_timeout_sec=body.get("docker_timeout_sec"),
        )
        return 200, {"ok": True, "run": run}

    def repo_eval_runs(self, match, query, body):
        repo = (query.get("repo") or [""])[0]
        try:
            if repo:
                evaluator.validate_repo(repo)
            limit = max(1, min(100, int((query.get("limit") or ["30"])[0])))
        except ValueError as exc:
            raise ApiError(400, str(exc) if isinstance(exc, evaluator.EvalError) else "limit 须为整数") from exc
        return 200, {"runs": [
            {key: value for key, value in run.items() if key not in ("report_md", "logs")}
            for run in evaluator.list_evals(self.storage, repo, limit)
        ]}

    def repo_eval_run_get(self, match, query, body):
        return 200, {"run": self._repo_eval_run(match)}

    def repo_eval_run_cancel(self, match, query, body):
        run = self._repo_eval_run(match)
        if run["status"] == "cancelled":
            return 200, {"ok": True, "run": run}
        if not evaluator.cancel_eval(run["id"]):
            raise ApiError(409, "此评测已结束")
        return 200, {"ok": True, "run": evaluator.get_eval(self.storage, run["id"])}

    def repo_eval_run_save_note(self, match, query, body):
        if not isinstance(body, dict):
            raise ApiError(400, "保存参数须为 JSON 对象")
        todo_id = body.get("todo_id")
        if todo_id is not None and (type(todo_id) is not int or not 1 <= todo_id < 2 ** 63):
            raise ApiError(400, "待办编号无效")
        if todo_id is not None or body.get("link_todo") is True:
            link = self._repo_eval_call(evaluator.link_eval_to_todo, match.group(1), todo_id)
            return 200, {"ok": True, **link}
        note = self._repo_eval_call(evaluator.save_eval_to_note, match.group(1))
        return 200, {"ok": True, "note_uid": note["uid"]}

    def repo_eval_run_delete(self, match, query, body):
        run = self._repo_eval_run(match)
        if run["status"] in evaluator.ACTIVE_STATUSES:
            raise ApiError(409, "请先取消评测并等待退出，再删除记录")
        if not self.storage.repo_eval_delete(run["id"]):
            raise ApiError(404, "评测记录不存在")
        return 200, {"ok": True}
