"""GitHub 项目评测记录，仅存本机。"""

_INPUT_FIELDS = ("id", "repo", "mode", "focus_json", "custom_concerns", "ssh_host_id", "created_at")
_RESULT_FIELDS = ("status", "stage", "progress", "logs", "report_md", "verdict", "score",
                  "note_uid", "error", "finished_at")


class RepoEvalStorageMixin:
    def repo_eval_create(self, run_dict: dict) -> dict:
        fields = [key for key in (*_INPUT_FIELDS, *_RESULT_FIELDS) if key in run_dict]
        placeholders = ", ".join("?" for _ in fields)
        self._execute(f"INSERT INTO repo_eval_runs ({', '.join(fields)}) VALUES ({placeholders})",
                      [run_dict[key] for key in fields])
        return self.repo_eval_get(run_dict["id"])

    def repo_eval_update(self, run_id: str, **fields) -> bool:
        return self._patch_row("repo_eval_runs", run_id, fields, dict.fromkeys(_RESULT_FIELDS))

    def repo_eval_get(self, run_id: str) -> dict | None:
        return self._fetch_one("SELECT * FROM repo_eval_runs WHERE id = ?", (run_id,))

    def repo_eval_list(self, repo: str = "", limit: int = 30) -> list[dict]:
        sql = "SELECT * FROM repo_eval_runs"
        args = []
        if repo:
            sql += " WHERE repo = ? COLLATE NOCASE"
            args.append(repo)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        return self._fetch_all(sql, (*args, max(1, min(100, limit))))

    def repo_eval_delete(self, run_id: str) -> bool:
        return self._execute("DELETE FROM repo_eval_runs WHERE id = ?", (run_id,)).rowcount > 0

    def repo_eval_find_linked_todo(self, note_uid: str) -> dict | None:
        return self._fetch_one(
            "SELECT id FROM todos WHERE source_note_uid = ? ORDER BY id LIMIT 1",
            (note_uid,),
        )
