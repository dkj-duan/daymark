"""REST API 门面：路由表 + handle()。

各域实现见 api/*.py 中的 Mixin；本文件只组装 Api 与共享入口。
handle(method, path, query, body) -> (status:int, data:dict)
参数不合法抛 ApiError，由 HTTP 层转成错误响应。
"""
from __future__ import annotations

import logging
import re
import threading

log = logging.getLogger("vigil.api")

from .common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
)
from .auth import AuthApiMixin
from .ai import AiApiMixin
from .auto import AutoApiMixin
from .app import AppApiMixin
from .audio import AudioApiMixin
from .calendar import CalendarApiMixin
from .clipboard import ClipboardApiMixin
from .countdowns import CountdownApiMixin
from .compare import CompareApiMixin
from .devlog import DevlogApiMixin
from .files import FilesApiMixin
from .home import HomeApiMixin
from .images import ImagesApiMixin
from .inbox import InboxApiMixin
from .ip import IpApiMixin
from .json_tools import JsonToolsApiMixin
from .lan import LanApiMixin, LanTransferApiMixin
from .ssh import SshApiMixin
from .launcher import LauncherApiMixin
from .life import LifeApiMixin
from .memory import MemoryApiMixin
from .media_tasks import MediaTasksApiMixin
from .monitor import MonitorApiMixin
from .notes import NotesApiMixin
from .note_exports import NoteExportsApiMixin
from .ocr import OcrApiMixin
from .passwords import PasswordsApiMixin
from .pdf2cad import Pdf2CadApiMixin
from .pdfs import PdfsApiMixin
from .proxy import ProxyApiMixin
from .project_workspace import ProjectWorkspaceApiMixin
from .qr import QrApiMixin
from .record import RecordApiMixin
from .report import ReportApiMixin
from .settings import SettingsApiMixin
from .sync import SyncApiMixin
from .todo import TodoApiMixin
from .trending import TrendingApiMixin
from .upload import UploadApiMixin
from .video import VideoApiMixin

# 保持 from vigil.api import ApiError / SESSION_TTL_MS 可用
__all__ = [
    "Api",
    "ApiError",
    "SESSION_TTL_MS",
    "MONITOR_TYPES",
    "HTTP_METHODS",
    "RANGES",
]


class Api(
    AutoApiMixin,
    MonitorApiMixin,
    AudioApiMixin,
    OcrApiMixin,
    RecordApiMixin,
    ImagesApiMixin,
    SettingsApiMixin,
    ReportApiMixin,
    ProjectWorkspaceApiMixin,
    DevlogApiMixin,
    HomeApiMixin,
    CalendarApiMixin,
    AppApiMixin,
    ClipboardApiMixin,
    InboxApiMixin,
    CompareApiMixin,
    FilesApiMixin,
    JsonToolsApiMixin,
    TodoApiMixin,
    CountdownApiMixin,
    LifeApiMixin,
    NotesApiMixin,
    NoteExportsApiMixin,
    PasswordsApiMixin,
    SyncApiMixin,
    AuthApiMixin,
    UploadApiMixin,
    VideoApiMixin,
    MemoryApiMixin,
    MediaTasksApiMixin,
    LauncherApiMixin,
    Pdf2CadApiMixin,
    PdfsApiMixin,
    ProxyApiMixin,
    QrApiMixin,
    LanApiMixin,
    LanTransferApiMixin,
    AiApiMixin,
    SshApiMixin,
    TrendingApiMixin,
    IpApiMixin,
):
    def __init__(self, storage, scheduler, notifier, self_port: int = 0):
        from .. import record_tools, reports
        from ..media_tasks import MediaTaskRunner
        import time as _time
        record_tools.bind_storage(storage)   # 录制结束线程异步落历史
        reports.bind_usage_storage(storage)  # 全站 LLM 调用统计入库
        self.boot_time = int(_time.time() * 1000)
        self.storage = storage
        self.scheduler = scheduler
        runner = getattr(scheduler, 'media_tasks', None)
        self._media_tasks = runner if isinstance(runner, MediaTaskRunner) else MediaTaskRunner(storage)
        self.notifier = notifier
        self.self_port = self_port
        self.sessions = {}  # token -> 最近一次使用时间（毫秒）；重启需重新登录
        # 会话表由 ThreadingHTTPServer 的多线程并发访问，读写都要持锁
        # （原先整体重建 dict，与并发的 session_touch 抢同一引用）
        self._session_lock = threading.Lock()
        # 登录失败退避（见 api_auth）：纯内存计数，进程重启即清零
        self._login_lock = threading.Lock()
        self._login_state = {"fails": 0, "until": 0.0}
        # 局域网传输：auto_start 开着就随应用拉起服务（默认关 = 不开端口）
        try:
            self._lan_svc()
        except Exception as e:
            log.warning("局域网传输：启动自检失败：%s", e)
        self.routes = [
            ("GET", re.compile(r"^/api/overview$"), self.overview),
            ("POST", re.compile(r"^/api/seed$"), self.seed),
            ("GET", re.compile(r"^/api/monitors$"), self.list_monitors),
            ("POST", re.compile(r"^/api/monitors$"), self.create_monitor),
            ("PUT", re.compile(r"^/api/monitors/(\d+)$"), self.update_monitor),
            ("DELETE", re.compile(r"^/api/monitors/(\d+)$"), self.delete_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/pause$"), self.pause_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/resume$"), self.resume_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/check$"), self.force_check),
            ("POST", re.compile(r"^/api/monitors/batch$"), self.batch_monitors),
            ("POST", re.compile(r"^/api/monitors/check-all$"), self.check_all_monitors),
            ("POST", re.compile(r"^/api/monitors/ssl-sync-all$"), self.ssl_sync_all),
            ("POST", re.compile(r"^/api/monitors/discover-ssh$"), self.discover_ssh_monitors),
            ("POST", re.compile(r"^/api/monitors/import-ssh$"), self.import_ssh_monitors),
            ("POST", re.compile(r"^/api/monitors/(\d+)/clone$"), self.clone_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/mute$"), self.mute_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/fault-diag$"), self.fault_diag_monitor),
            ("POST", re.compile(r"^/api/monitors/(\d+)/renew$"), self.renew_cert),
            ("GET", re.compile(r"^/api/monitors/(\d+)/ssl-plan$"), self.ssl_plan),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-bind$"), self.ssl_bind),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-probe$"), self.ssl_probe),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-apply$"), self.ssl_apply),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-renew$"), self.ssl_renew),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-sync$"), self.ssl_sync),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-report$"), self.ssl_report),
            ("POST", re.compile(r"^/api/monitors/(\d+)/ssl-ai-diagnose$"), self.ssl_ai_diagnose),
            ("GET", re.compile(r"^/api/monitors/(\d+)/ssl-ai-status$"), self.ssl_ai_status),
            ("POST", re.compile(r"^/api/monitors/(\d+)/renew-callback$"), self.ssl_renew_callback),
            ("GET", re.compile(r"^/api/monitors/(\d+)/heartbeats$"), self.heartbeats),
            ("GET", re.compile(r"^/api/monitors/(\d+)/beats$"), self.beats),
            ("GET", re.compile(r"^/api/incidents$"), self.incidents),
            ("GET", re.compile(r"^/api/notices$"), self.notices),
            ("GET", re.compile(r"^/api/notices/timeline$"), self.notices_timeline),
            ("GET", re.compile(r"^/api/notices/dnd$"), self.notices_dnd_get),
            ("POST", re.compile(r"^/api/notices/dnd$"), self.notices_dnd_set),
            ("GET", re.compile(r"^/api/stats$"), self.stats),
            ("GET", re.compile(r"^/api/media-tasks$"), self.media_tasks_list),
            ("GET", re.compile(r"^/api/media-tasks/([a-f0-9]{32})$"), self.media_task_detail),
            ("DELETE", re.compile(r"^/api/media-tasks/([a-f0-9]{32})$"), self.media_task_delete),
            ("POST", re.compile(r"^/api/media-tasks/history/clear$"), self.media_task_clear_history),
            ("POST", re.compile(r"^/api/media-tasks/([a-f0-9]{32})/cancel$"), self.media_task_cancel),
            ("POST", re.compile(r"^/api/media-tasks/([a-f0-9]{32})/retry$"), self.media_task_retry),
            ("POST", re.compile(r"^/api/media-tasks/([a-f0-9]{32})/save$"), self.media_task_save),
            ("POST", re.compile(r"^/api/media-tasks/([a-f0-9]{32})/files/([0-9]{1,7})/save$"), self.media_task_file_save),
            ("GET", re.compile(r"^/api/export$"), self.export_data),
            ("POST", re.compile(r"^/api/export/save$"), self.export_save),
            ("POST", re.compile(r"^/api/test$"), self.test_check),
            ("GET", re.compile(r"^/api/settings$"), self.get_settings),
            ("POST", re.compile(r"^/api/settings$"), self.save_settings),
            ("POST", re.compile(r"^/api/profile/avatar$"), self.upload_avatar),
            ("DELETE", re.compile(r"^/api/profile/avatar$"), self.delete_avatar),
            ("POST", re.compile(r"^/api/images/process$"), self.images_process),
            ("POST", re.compile(r"^/api/images/remove-watermark$"), self.images_remove_watermark),
            ("POST", re.compile(r"^/api/images/perler$"), self.images_perler),
            ("POST", re.compile(r"^/api/images/pixelate$"), self.images_pixelate),
            ("POST", re.compile(r"^/api/images/save-results$"), self.images_save_results),
            ("POST", re.compile(r"^/api/images/cutout$"), self.images_cutout),
            ("POST", re.compile(r"^/api/images/cutout-preview$"), self.images_cutout_preview),
            ("GET", re.compile(r"^/api/images/result$"), self.images_result),
            ("GET", re.compile(r"^/api/images/cv$"), self.images_cv_status),
            ("POST", re.compile(r"^/api/images/cv/install$"), self.images_cv_install),
            ("GET", re.compile(r"^/api/images/models/status$"), self.images_models_status),
            ("POST", re.compile(r"^/api/images/models/download$"), self.images_models_download),
            ("GET", re.compile(r"^/api/images/colorize/manifest$"), self.images_colorize_manifest),
            ("POST", re.compile(r"^/api/images/colorize/download$"), self.images_colorize_download),
            ("GET", re.compile(r"^/api/images/colorize/progress$"), self.images_colorize_progress),
            ("GET", re.compile(r"^/api/videos/ffmpeg$"), self.videos_ffmpeg),
            ("POST", re.compile(r"^/api/videos/ffmpeg$"), self.videos_ffmpeg_set_path),
            ("POST", re.compile(r"^/api/videos/ffmpeg/install$"), self.videos_ffmpeg_install),
            ("POST", re.compile(r"^/api/videos/probe$"), self.videos_probe),
            ("GET", re.compile(r"^/api/videos/frames$"), self.videos_frames),
            ("POST", re.compile(r"^/api/videos/process$"), self.videos_process),
            ("GET", re.compile(r"^/api/videos/progress$"), self.videos_progress),
            ("POST", re.compile(r"^/api/notify/test$"), self.notify_test),
            ("GET", re.compile(r"^/api/report/entries$"), self.report_entries),
            ("GET", re.compile(r"^/api/report/authors$"), self.report_authors),
            ("POST", re.compile(r"^/api/report/entries$"), self.report_add_entry),
            ("PUT", re.compile(r"^/api/report/entries/(\d+)$"), self.report_update_entry),
            ("DELETE", re.compile(r"^/api/report/entries/(\d+)$"), self.report_del_entry),
            ("GET", re.compile(r"^/api/report/projects$"), self.report_projects),
            ("POST", re.compile(r"^/api/report/projects$"), self.report_add_project),
            ("PUT", re.compile(r"^/api/report/projects/(\d+)$"), self.report_update_project),
            ("DELETE", re.compile(r"^/api/report/projects/(\d+)$"), self.report_del_project),
            ("POST", re.compile(r"^/api/report/projects/(\d+)/sync$"), self.report_sync_project),
            ("GET", re.compile(r"^/api/git/status$"), self.git_status),
            ("GET", re.compile(r"^/api/git/projects/(\d{1,19})/workspace$"), self.git_project_workspace),
            ("GET", re.compile(r"^/api/git/projects/(\d{1,19})/workspace/candidates$"), self.git_project_workspace_candidates),
            ("POST", re.compile(r"^/api/git/projects/(\d{1,19})/workspace/links$"), self.git_project_workspace_link),
            ("POST", re.compile(r"^/api/git/projects/(\d{1,19})/workspace/items$"), self.git_project_workspace_create),
            ("DELETE", re.compile(r"^/api/git/projects/(\d{1,19})/workspace/links$"), self.git_project_workspace_unlink),
            ("GET", re.compile(r"^/api/projects/entity-links$"), self.projects_entity_links_get),
            ("PUT", re.compile(r"^/api/projects/entity-links$"), self.projects_entity_links_set),
            ("GET", re.compile(r"^/api/projects/links-map$"), self.projects_links_map),
            ("GET", re.compile(r"^/api/git/commit$"), self.git_commit_detail),
            ("POST", re.compile(r"^/api/git/scan$"), self.git_scan_repos),
            ("POST", re.compile(r"^/api/git/projects/batch$"), self.git_batch_add_projects),
            ("POST", re.compile(r"^/api/git/open$"), self.git_open_project),
            ("POST", re.compile(r"^/api/git/projects/(\d+)/prune$"), self.git_prune_project),
            ("GET", re.compile(r"^/api/git/heatmap$"), self.git_heatmap),
            ("POST", re.compile(r"^/api/git/summarize$"), self.git_summarize),
            ("GET", re.compile(r"^/api/report/list$"), self.report_list),
            ("GET", re.compile(r"^/api/report/view$"), self.report_view),
            ("POST", re.compile(r"^/api/report/generate$"), self.report_generate),
            ("POST", re.compile(r"^/api/report/refine$"), self.report_refine),
            ("POST", re.compile(r"^/api/report/save$"), self.report_save),
            ("POST", re.compile(r"^/api/report/send$"), self.report_send),
            ("GET", re.compile(r"^/api/report/llm/providers$"), self.llm_providers),
            ("POST", re.compile(r"^/api/report/llm/models$"), self.llm_models),
            ("POST", re.compile(r"^/api/report/llm/test$"), self.llm_test),
            ("GET", re.compile(r"^/api/auto/tasks$"), self.auto_tasks),
            ("GET", re.compile(r"^/api/auto/tasks/(\d+)$"), self.auto_task_get),
            ("POST", re.compile(r"^/api/auto/tasks/save$"), self.auto_task_save),
            ("POST", re.compile(r"^/api/auto/compile$"), self.auto_compile),
            ("POST", re.compile(r"^/api/auto/flow-chat$"), self.auto_flow_chat),
            ("POST", re.compile(r"^/api/auto/flow-chat/control$"), self.auto_flow_control),
            ("GET", re.compile(r"^/api/auto/chat$"), self.auto_chat_get),
            ("GET", re.compile(r"^/api/auto/chats$"), self.auto_chats),
            ("POST", re.compile(r"^/api/auto/chat/new$"), self.auto_chat_new),
            ("GET", re.compile(r"^/api/auto/compile/status$"), self.auto_compile_status),
            ("GET", re.compile(r"^/api/auto/node_types$"), self.auto_node_types),
            ("POST", re.compile(r"^/api/auto/node-generate$"), self.auto_node_generate),
            ("POST", re.compile(r"^/api/auto/run-node$"), self.auto_run_node),
            ("POST", re.compile(r"^/api/auto/check$"), self.auto_check),
            ("POST", re.compile(r"^/api/auto/tasks/delete$"), self.auto_task_delete),
            ("POST", re.compile(r"^/api/auto/tasks/toggle$"), self.auto_task_toggle),
            ("POST", re.compile(r"^/api/auto/tasks/run$"), self.auto_task_run),
            ("POST", re.compile(r"^/api/auto/tasks/apply-repair$"), self.auto_task_apply_repair),
            ("GET", re.compile(r"^/api/auto/runs$"), self.auto_runs),
            ("GET", re.compile(r"^/api/auto/runs/(\d+)$"), self.auto_run_get),
            ("GET", re.compile(r"^/api/auto/sources$"), self.auto_sources),
            ("GET", re.compile(r"^/api/devlogs$"), self.devlog_list),
            ("GET", re.compile(r"^/api/devlog/month$"), self.devlog_month),
            ("GET", re.compile(r"^/api/devlog$"), self.devlog_get),
            ("POST", re.compile(r"^/api/devlog$"), self.devlog_save),
            ("POST", re.compile(r"^/api/devlog/auto$"), self.devlog_auto),
            ("DELETE", re.compile(r"^/api/devlog/(\d+)$"), self.devlog_delete),
            ("GET", re.compile(r"^/api/home$"), self.home),
            ("GET", re.compile(r"^/api/home/closeout$"), self.home_closeout),
            ("PUT", re.compile(r"^/api/home/closeout$"), self.home_closeout_save),
            ("PUT", re.compile(r"^/api/home/closeout/draft$"), self.home_closeout_draft),
            ("POST", re.compile(r"^/api/home/closeout/defer/(\d{1,19})$"), self.home_closeout_defer),
            ("GET", re.compile(r"^/api/nav-badges$"), self.nav_badges),
            ("GET", re.compile(r"^/api/calendar/month$"), self.calendar_month),
            ("GET", re.compile(r"^/api/calendar/day$"), self.calendar_day),
            ("GET", re.compile(r"^/api/trending$"), self.trending_get),
            ("POST", re.compile(r"^/api/trending/item-summarize$"),
             self.trending_item_summarize),
            ("POST", re.compile(r"^/api/trending/ai-search$"), self.trending_ai_search),
            ("POST", re.compile(r"^/api/trending/search-summarize$"),
             self.trending_search_summarize),
            ("POST", re.compile(r"^/api/trending/fav$"), self.trending_fav_add),
            ("POST", re.compile(r"^/api/trending/fav/remove$"), self.trending_fav_remove),
            ("GET", re.compile(r"^/api/trending/favs$"), self.trending_fav_list),
            ("POST", re.compile(r"^/api/trending/github/device-code$"),
             self.trending_github_device_code),
            ("POST", re.compile(r"^/api/trending/github/device-token$"),
             self.trending_github_device_token),
            ("GET", re.compile(r"^/api/trending/github/my-repos$"), self.trending_my_repos),
            ("GET", re.compile(r"^/api/trending/github/my-repos/dashboard$"), self.trending_my_repos_dashboard),
            ("GET", re.compile(r"^/api/trending/github/my-repos/rate-limit$"), self.trending_my_repos_rate_limit),
            ("POST", re.compile(r"^/api/trending/github/my-repos(/update)?$"),
             self.trending_my_repo_save),
            ("GET", re.compile(r"^/api/trending/github/my-repos/workspace/"
                               r"(overview|issues|issue|pulls|pull|files|checks|reviews|releases|release|labels|refs|compare|"
                               r"contents|tree|commits|commit|milestones|workflows|workflow-jobs|workflow-job-logs|insights)$"),
             self.trending_my_repo_read),
            ("POST", re.compile(r"^/api/trending/github/my-repos/workspace/"
                                r"(issue-create|issue-update|comment|review|merge|release-save|release-publish|ai|ai-stream|todo|"
                                r"file-save|file-delete|branch-create|branch-delete|"
                                r"pull-create|pull-update|pull-update-branch|pull-inline-comment|"
                                r"comment-update|comment-delete|reaction|"
                                r"label-create|label-update|label-delete|"
                                r"milestone-create|milestone-update|milestone-delete|"
                                r"release-update|release-delete|release-notes-auto|release-asset-upload|release-asset-delete|"
                                r"workflow-rerun|workflow-dispatch|fork-sync|note-to-file|todo-to-issue)$"),
             self.trending_my_repo_action),
            ("POST", re.compile(r"^/api/trending/github/star$"), self.trending_github_star_toggle),
            ("POST", re.compile(r"^/api/trending/github/fork$"), self.trending_github_fork),
            ("POST", re.compile(r"^/api/trending/github/watch$"), self.trending_github_watch),
            ("GET", re.compile(r"^/api/trending/detail$"), self.trending_detail),
            ("POST", re.compile(r"^/api/trending/ai-stream$"), self.trending_ai_stream),
            ("POST", re.compile(r"^/api/trending/translate$"), self.trending_translate),
            ("POST", re.compile(r"^/api/trending/compare$"), self.trending_compare),
            ("POST", re.compile(r"^/api/trending/read$"), self.trending_read),
            ("GET", re.compile(r"^/api/trending/prefs$"), self.trending_prefs_get),
            ("POST", re.compile(r"^/api/trending/prefs$"), self.trending_prefs_save),
            ("POST", re.compile(r"^/api/trending/fav/meta$"), self.trending_fav_meta),
            ("POST", re.compile(r"^/api/trending/fav/check-releases$"),
             self.trending_fav_check_releases),
            ("GET", re.compile(r"^/api/trending/github-stars$"),
             self.trending_github_stars_get),
            ("POST", re.compile(r"^/api/trending/github-stars/sync$"),
             self.trending_github_stars_sync),
            ("POST", re.compile(r"^/api/trending/export-digest$"),
             self.trending_export_digest),
            ("POST", re.compile(r"^/api/trending/to-note$"), self.trending_to_note),
            ("POST", re.compile(r"^/api/trending/to-todo$"), self.trending_to_todo),
            ("GET", re.compile(r"^/api/ip/info$"), self.ip_info),
            ("GET", re.compile(r"^/api/ip/local$"), self.ip_local),
            ("GET", re.compile(r"^/api/ip/domestic$"), self.ip_domestic),
            ("GET", re.compile(r"^/api/ip/foreign$"), self.ip_foreign),
            ("GET", re.compile(r"^/api/ip/dns$"), self.ip_dns),
            ("GET", re.compile(r"^/api/ip/latency$"), self.ip_latency),
            ("GET", re.compile(r"^/api/search$"), self.search),
            ("GET", re.compile(r"^/api/timeline$"), self.timeline),
            ("GET", re.compile(r"^/api/ports$"), self.list_ports),
            ("POST", re.compile(r"^/api/ports/kill$"), self.kill_port),
            ("GET", re.compile(r"^/api/processes$"), self.list_processes),
            ("GET", re.compile(r"^/api/processes/detail$"), self.process_detail),
            ("GET", re.compile(r"^/api/processes/icons$"), self.process_icons),
            ("POST", re.compile(r"^/api/processes/kill$"), self.kill_process),
            ("GET", re.compile(r"^/api/data-dir$"), self.get_data_dir),
            ("POST", re.compile(r"^/api/data-dir/move$"), self.move_data_dir),
            ("GET", re.compile(r"^/api/data-dir/backups$"), self.get_backups),
            ("GET", re.compile(r"^/api/data-dir/backups/check$"), self.check_backup),
            ("POST", re.compile(r"^/api/data-dir/backups/restore$"), self.restore_data_backup),
            ("GET", re.compile(r"^/api/data-dir/workspace-export$"), self.workspace_export),
            ("POST", re.compile(r"^/api/data-dir/workspace-import$"), self.workspace_import),
            ("GET", re.compile(r"^/api/data-dir/audit$"), self.data_dir_audit),
            ("POST", re.compile(r"^/api/data-dir/cleanup$"), self.data_dir_cleanup),
            ("GET", re.compile(r"^/api/models/overview$"), self.models_overview),
            ("POST", re.compile(r"^/api/models/download$"), self.models_download),
            ("POST", re.compile(r"^/api/models/delete$"), self.models_delete),
            ("GET", re.compile(r"^/api/toolbox/deps$"), self.toolbox_deps),
            ("GET", re.compile(r"^/api/inbox$"), self.inbox_list),
            ("POST", re.compile(r"^/api/inbox$"), self.inbox_create),
            ("POST", re.compile(r"^/api/inbox/batch$"), self.inbox_batch),
            ("POST", re.compile(r"^/api/inbox/batch-ai-classify$"), self.inbox_batch_ai_classify),
            ("GET", re.compile(r"^/api/inbox/([a-f0-9]{32})$"), self.inbox_detail),
            ("DELETE", re.compile(r"^/api/inbox/([a-f0-9]{32})$"), self.inbox_delete),
            ("POST", re.compile(r"^/api/inbox/([a-f0-9]{32})/assets/([0-9]{1,7})/save$"), self.inbox_asset_save),
            ("POST", re.compile(r"^/api/inbox/([a-f0-9]{32})/convert$"), self.inbox_convert),
            ("POST", re.compile(r"^/api/inbox/([a-f0-9]{32})/archive$"), self.inbox_archive),
            ("POST", re.compile(r"^/api/inbox/([a-f0-9]{32})/ai-summary$"), self.inbox_ai_summary),
            ("POST", re.compile(r"^/api/app/restart$"), self.restart_app),
            ("GET", re.compile(r"^/api/app/runtime$"), self.app_runtime),
            ("POST", re.compile(r"^/api/app/theme$"), self.app_theme),
            ("GET", re.compile(r"^/api/update/state$"), self.update_state),
            ("GET", re.compile(r"^/api/update/check$"), self.update_check),
            ("POST", re.compile(r"^/api/update/download$"), self.update_download),
            ("POST", re.compile(r"^/api/update/cancel$"), self.update_cancel),
            ("GET", re.compile(r"^/api/update/progress$"), self.update_progress),
            ("POST", re.compile(r"^/api/update/install$"), self.update_install),
            ("POST", re.compile(r"^/api/update/skip$"), self.update_skip),
            ("POST", re.compile(r"^/api/update/open-folder$"), self.update_open_folder),
            ("GET", re.compile(r"^/api/ocr/status$"), self.ocr_status),
            ("POST", re.compile(r"^/api/ocr/capture$"), self.ocr_capture),
            ("POST", re.compile(r"^/api/ocr/image$"), self.ocr_image),
            ("POST", re.compile(r"^/api/ocr/save-note$"), self.ocr_save_note),
            ("POST", re.compile(r"^/api/ocr/save-inbox$"), self.ocr_save_inbox),
            ("POST", re.compile(r"^/api/ocr/pin$"), self.ocr_pin),
            ("POST", re.compile(r"^/api/ocr/pin/close$"), self.ocr_pin_close),
            ("POST", re.compile(r"^/api/ocr/snip$"), self.ocr_snip_start),
            ("POST", re.compile(r"^/api/ocr/translate$"), self.ocr_translate),
            ("POST", re.compile(r"^/api/ocr/install$"), self.ocr_install),
            ("GET", re.compile(r"^/api/record/config$"), self.record_config),
            ("GET", re.compile(r"^/api/record/monitors$"), self.record_monitors),
            ("GET", re.compile(r"^/api/record/windows$"), self.record_windows),
            ("POST", re.compile(r"^/api/record/start$"), self.record_start),
            ("POST", re.compile(r"^/api/record/install-speaker$"), self.record_install_speaker),
            ("POST", re.compile(r"^/api/record/preflight$"), self.record_preflight),
            ("POST", re.compile(r"^/api/record/estimate$"), self.record_estimate),
            ("POST", re.compile(r"^/api/record/audio-test$"), self.record_audio_test),
            ("POST", re.compile(r"^/api/record/mute$"), self.record_mute),
            ("GET", re.compile(r"^/api/record/preview$"), self.record_preview),
            ("POST", re.compile(r"^/api/record/trim$"), self.record_trim),
            ("POST", re.compile(r"^/api/record/zoom$"), self.record_zoom),
            ("POST", re.compile(r"^/api/record/pause$"), self.record_pause),
            ("POST", re.compile(r"^/api/record/stop$"), self.record_stop),
            ("GET", re.compile(r"^/api/record/status$"), self.record_status),
            ("GET", re.compile(r"^/api/record/list$"), self.record_list),
            ("POST", re.compile(r"^/api/record/open$"), self.record_open),
            ("POST", re.compile(r"^/api/record/delete$"), self.record_delete),
            ("POST", re.compile(r"^/api/record/reveal$"), self.record_reveal),
            ("GET", re.compile(r"^/api/clipboard/list$"), self.clipboard_list),
            ("POST", re.compile(r"^/api/clipboard/clear$"), self.clipboard_clear),
            ("POST", re.compile(r"^/api/clipboard/merge$"), self.clipboard_merge),
            ("POST", re.compile(r"^/api/clipboard/merge-note$"), self.clipboard_merge_note),
            ("GET", re.compile(r"^/api/clipboard/compare-pair$"), self.clipboard_compare_pair),
            ("POST", re.compile(r"^/api/clipboard/(\d+)/copy$"), self.clipboard_copy),
            ("POST", re.compile(r"^/api/clipboard/(\d+)/pin$"), self.clipboard_pin),
            ("DELETE", re.compile(r"^/api/clipboard/(\d+)$"), self.clipboard_delete),
            ("GET", re.compile(r"^/api/todos$"), self.todo_list),
            ("GET", re.compile(r"^/api/todos/([0-9]{1,19})$"), self.todo_detail),
            ("POST", re.compile(r"^/api/todos/clear-done$"), self.todo_clear_done),
            ("POST", re.compile(r"^/api/todos$"), self.todo_create),
            ("PUT", re.compile(r"^/api/todos/(\d+)$"), self.todo_update),
            ("POST", re.compile(r"^/api/todos/(\d+)/toggle$"), self.todo_toggle),
            ("POST", re.compile(r"^/api/todos/(\d+)/end-repeat$"), self.todo_end_repeat),
            ("POST", re.compile(r"^/api/todos/(\d+)/pin$"), self.todo_pin),
            ("DELETE", re.compile(r"^/api/todos/(\d+)$"), self.todo_delete),
            ("GET", re.compile(r"^/api/countdowns$"), self.list_countdowns),
            ("GET", re.compile(r"^/api/countdowns/status$"), self.countdown_status),
            ("GET", re.compile(r"^/api/countdowns/lunar$"), self.countdown_lunar_preview),
            ("POST", re.compile(r"^/api/countdowns$"), self.create_countdown),
            ("PUT", re.compile(r"^/api/countdowns/([\w\-]{8,64})$"), self.update_countdown),
            ("DELETE", re.compile(r"^/api/countdowns/([\w\-]{8,64})$"), self.delete_countdown),
            ("POST", re.compile(r"^/api/countdowns/([\w\-]{8,64})/cover$"), self.countdown_cover_upload),
            ("DELETE", re.compile(r"^/api/countdowns/([\w\-]{8,64})/cover$"), self.countdown_cover_delete),
            # 人生进度（页面 #/life）：只有读接口，参数保存走 /api/settings 的 life 域
            ("GET", re.compile(r"^/api/life$"), self.life_overview),
            ("GET", re.compile(r"^/api/life/quote$"), self.life_quote),
            ("GET", re.compile(r"^/api/notes/tags$"), self.note_tags_list),
            ("POST", re.compile(r"^/api/notes/groups$"), self.note_group_create),
            ("PUT", re.compile(r"^/api/notes/groups$"), self.note_group_rename),
            ("DELETE", re.compile(r"^/api/notes/groups$"), self.note_group_delete),
            ("GET", re.compile(r"^/api/notes/blobs/orphans$"), self.note_orphan_stats),
            ("POST", re.compile(r"^/api/notes/blobs/purge$"), self.note_orphan_purge),
            ("GET", re.compile(r"^/api/notes/trash$"), self.note_trash_list),
            ("GET", re.compile(r"^/api/notes/recent$"), self.note_recent),
            ("POST", re.compile(r"^/api/notes/export$"), self.note_export_start),
            ("GET", re.compile(r"^/api/notes/export/([0-9a-f]{32})$"), self.note_export_status),
            ("POST", re.compile(r"^/api/notes/export/([0-9a-f]{32})/cancel$"), self.note_export_cancel),
            ("POST", re.compile(r"^/api/notes/export/([0-9a-f]{32})/save$"), self.note_export_save),
            ("DELETE", re.compile(r"^/api/notes/([\w\-]{8,64})/trash$"), self.note_trash_delete),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/trash/restore$"), self.note_trash_restore),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/draft/restore$"), self.note_draft_restore),
            ("GET", re.compile(r"^/api/notes$"), self.note_list),
            ("POST", re.compile(r"^/api/notes$"), self.note_create),
            ("GET", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_get),
            ("GET", re.compile(r"^/api/notes/([\w\-]{8,64})/backlinks$"), self.note_backlinks),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/visit$"), self.note_visit),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/todos$"), self.note_create_todo),
            ("PUT", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_update),
            ("DELETE", re.compile(r"^/api/notes/([\w\-]{8,64})$"), self.note_delete),
            ("GET", re.compile(r"^/api/notes/([\w\-]{8,64})/revisions$"), self.note_rev_list),
            ("POST", re.compile(r"^/api/notes/([\w\-]{8,64})/revisions/(\d+)/restore$"),
             self.note_rev_restore),
            ("POST", re.compile(r"^/api/notes/att/([\w\-]{8,64})/fetch$"), self.note_att_fetch),
            ("PUT", re.compile(r"^/api/notes/att/([\w\-]{8,64})$"), self.note_att_update),
            ("DELETE", re.compile(r"^/api/notes/att/([\w\-]{8,64})$"), self.note_att_delete),
            # 密码库：仅本机回环（app.py 有 /api/passwords 前缀守卫）；钥匙只存进程内存
            ("GET", re.compile(r"^/api/passwords/status$"), self.passwords_status),
            ("POST", re.compile(r"^/api/passwords/setup$"), self.passwords_setup),
            ("POST", re.compile(r"^/api/passwords/unlock$"), self.passwords_unlock),
            ("POST", re.compile(r"^/api/passwords/lock$"), self.passwords_lock),
            ("POST", re.compile(r"^/api/passwords/master$"), self.passwords_change_master),
            ("GET", re.compile(r"^/api/passwords/items$"), self.passwords_items),
            ("GET", re.compile(r"^/api/passwords/health$"), self.passwords_health),
            ("POST", re.compile(r"^/api/passwords/import-csv$"), self.passwords_import_csv),
            ("GET", re.compile(r"^/api/passwords/export-encrypted$"), self.passwords_export_encrypted),
            ("POST", re.compile(r"^/api/passwords/import-encrypted$"), self.passwords_import_encrypted),
            ("POST", re.compile(r"^/api/passwords/clipboard/copy$"), self.passwords_clipboard_copy),
            ("POST", re.compile(r"^/api/passwords/clipboard/clear$"), self.passwords_clipboard_clear),
            ("POST", re.compile(r"^/api/passwords/clipboard/cancel$"), self.passwords_clipboard_cancel),
            ("POST", re.compile(r"^/api/passwords/items$"), self.passwords_item_create),
            ("GET", re.compile(r"^/api/passwords/items/([0-9a-f]{32})$"),
             self.passwords_item_get),
            ("PUT", re.compile(r"^/api/passwords/items/([0-9a-f]{32})$"),
             self.passwords_item_update),
            ("DELETE", re.compile(r"^/api/passwords/items/([0-9a-f]{32})$"),
             self.passwords_item_delete),
            ("POST", re.compile(r"^/api/passwords/items/([0-9a-f]{32})/reveal$"),
             self.passwords_item_reveal),
            ("POST", re.compile(r"^/api/passwords/items/([0-9a-f]{32})/totp$"),
             self.passwords_item_totp),
            ("POST", re.compile(r"^/api/passwords/items/([0-9a-f]{32})/favorite$"),
             self.passwords_item_favorite),
            ("GET", re.compile(r"^/api/sync/status$"), self.sync_status),
            ("POST", re.compile(r"^/api/sync/conflicts/(\d+)/ack$"), self.sync_conflict_ack),
            ("POST", re.compile(r"^/api/sync/push$"), self.sync_push),
            ("POST", re.compile(r"^/api/sync/pull$"), self.sync_pull),
            ("GET", re.compile(r"^/api/sync/progress$"), self.sync_progress),
            ("POST", re.compile(r"^/api/sync/blobs/give-up$"), self.sync_blobs_cleanup),
            ("GET", re.compile(r"^/api/sync/devices$"), self.sync_devices),
            ("POST", re.compile(r"^/api/sync/devices/delete$"), self.sync_device_delete),
            ("POST", re.compile(r"^/api/sync/discover$"), self.sync_discover),
            ("POST", re.compile(r"^/api/sync/clean-cloud$"), self.sync_clean_cloud),
            ("POST", re.compile(r"^/api/compare/text$"), self.compare_text),
            ("POST", re.compile(r"^/api/compare/peek$"), self.compare_peek),
            ("POST", re.compile(r"^/api/compare/dirs$"), self.compare_dirs),
            ("POST", re.compile(r"^/api/compare/image$"), self.compare_image),
            ("POST", re.compile(r"^/api/compare/install-pdf$"), self.compare_install_pdf),
            # 文件管理：浏览 / 预览读取 / 基础操作 / 打开定位（流式在 web_streams）
            ("GET", re.compile(r"^/api/files/list$"), self.files_list),
            ("GET", re.compile(r"^/api/files/info$"), self.files_info),
            ("GET", re.compile(r"^/api/files/text$"), self.files_text),
            ("GET", re.compile(r"^/api/files/table$"), self.files_table),
            ("GET", re.compile(r"^/api/files/xlsx$"), self.files_xlsx),
            ("GET", re.compile(r"^/api/files/archive$"), self.files_archive),
            ("GET", re.compile(r"^/api/files/zip$"), self.files_zip),
            ("POST", re.compile(r"^/api/files/mkdir$"), self.files_mkdir),
            ("POST", re.compile(r"^/api/files/touch$"), self.files_touch),
            ("POST", re.compile(r"^/api/files/extract$"), self.files_extract),
            ("POST", re.compile(r"^/api/files/rename$"), self.files_rename),
            ("POST", re.compile(r"^/api/files/rename-plan$"), self.files_rename_plan),
            ("POST", re.compile(r"^/api/files/rename-ai-plan$"), self.files_rename_ai_plan),
            ("POST", re.compile(r"^/api/files/rename-ai-start$"), self.files_rename_ai_start),
            ("GET", re.compile(r"^/api/files/rename-ai-status$"), self.files_rename_ai_status),
            ("POST", re.compile(r"^/api/files/rename-ai-cancel$"), self.files_rename_ai_cancel),
            ("POST", re.compile(r"^/api/files/rename-ai-preview-ctx$"), self.files_rename_ai_preview_ctx),
            ("POST", re.compile(r"^/api/files/rename-apply$"), self.files_rename_apply),
            ("POST", re.compile(r"^/api/files/copy$"), self.files_copy),
            ("POST", re.compile(r"^/api/files/move$"), self.files_move),
            ("POST", re.compile(r"^/api/files/delete$"), self.files_delete),
            ("GET", re.compile(r"^/api/files/clipboard$"), self.files_clipboard_get),
            ("POST", re.compile(r"^/api/files/clipboard$"), self.files_clipboard_set),
            ("POST", re.compile(r"^/api/files/open$"), self.files_open),
            ("POST", re.compile(r"^/api/files/reveal$"), self.files_reveal),
            ("GET", re.compile(r"^/api/files/search$"), self.files_search),
            ("GET", re.compile(r"^/api/files/recent$"), self.files_recent),
            ("GET", re.compile(r"^/api/files/index/status$"), self.files_index_status),
            ("POST", re.compile(r"^/api/files/index/start$"), self.files_index_start),
            ("POST", re.compile(r"^/api/files/index/stop$"), self.files_index_stop),
            ("POST", re.compile(r"^/api/files/index/clear$"), self.files_index_clear),
            ("POST", re.compile(r"^/api/files/index/optimize$"), self.files_index_optimize),
            ("POST", re.compile(r"^/api/files/index/cfg$"), self.files_index_cfg),
            ("POST", re.compile(r"^/api/files/dupes/scan$"), self.files_dupes_start),
            ("GET", re.compile(r"^/api/files/dupes/status$"), self.files_dupes_status),
            ("POST", re.compile(r"^/api/files/dupes/stop$"), self.files_dupes_stop),
            ("GET", re.compile(r"^/api/files/large$"), self.files_large),
            ("POST", re.compile(r"^/api/json/large$"), self.json_large),
            ("POST", re.compile(r"^/api/files/dirsize$"), self.files_dirsize),
            ("GET", re.compile(r"^/api/upload/config$"), self.upload_config),
            ("GET", re.compile(r"^/api/upload/progress$"), self.upload_progress),
            ("POST", re.compile(r"^/api/upload/cancel$"), self.upload_cancel),
            ("GET", re.compile(r"^/api/uploads$"), self.upload_list),
            ("PUT", re.compile(r"^/api/uploads/([\w\-]{8,64})$"), self.upload_update),
            ("DELETE", re.compile(r"^/api/uploads/([\w\-]{8,64})$"), self.upload_remove),
            ("POST", re.compile(r"^/api/uploads/([\w\-]{8,64})/share$"), self.upload_share),
            ("GET", re.compile(r"^/api/memory/status$"), self.memory_status),
            ("POST", re.compile(r"^/api/memory/pause$"), self.memory_pause),
            ("GET", re.compile(r"^/api/memory/search$"), self.memory_search),
            ("GET", re.compile(r"^/api/memory/apps$"), self.memory_apps),
            ("GET", re.compile(r"^/api/memory/frame/(\d+)$"), self.memory_frame),
            ("GET", re.compile(r"^/api/memory/activity/day$"), self.memory_activity_day),
            ("GET", re.compile(r"^/api/memory/activity/range$"), self.memory_activity_range),
            ("POST", re.compile(r"^/api/memory/clear$"), self.memory_clear),
            ("GET", re.compile(r"^/api/launcher/search$"), self.launcher_search),
            ("POST", re.compile(r"^/api/launcher/exec$"), self.launcher_exec),
            ("GET", re.compile(r"^/api/launcher/clipboard$"), self.launcher_clipboard),
            ("POST", re.compile(r"^/api/launcher/detect$"), self.launcher_detect),
            ("GET", re.compile(r"^/api/hotkeys/status$"), self.hotkeys_status),
            ("GET", re.compile(r"^/api/pdf2cad/status$"), self.pdf2cad_status),
            ("POST", re.compile(r"^/api/pdf2cad/convert$"), self.pdf2cad_convert),
            ("POST", re.compile(r"^/api/pdf2cad/downgrade$"), self.pdf2cad_downgrade),
            ("POST", re.compile(r"^/api/pdf2cad/preview$"), self.pdf2cad_preview),
            ("POST", re.compile(r"^/api/pdf2cad/install$"), self.pdf2cad_install),
            ("POST", re.compile(r"^/api/pdf2cad/save$"), self.pdf2cad_save),
            ("POST", re.compile(r"^/api/paths/allow$"), self.paths_allow),
            ("GET", re.compile(r"^/api/peek/current$"), self.peek_current),
            ("POST", re.compile(r"^/api/peek/dismiss$"), self.peek_dismiss),
            ("POST", re.compile(r"^/api/peek/note$"), self.peek_note),
            ("GET", re.compile(r"^/api/peek/step$"), self.peek_step),
            ("GET", re.compile(r"^/api/pdfs/status$"), self.pdfs_status),
            ("POST", re.compile(r"^/api/pdfs/install$"), self.pdfs_install),
            ("POST", re.compile(r"^/api/pdfs/process$"), self.pdfs_process),
            ("POST", re.compile(r"^/api/pdfs/save$"), self.pdfs_save),
            ("GET", re.compile(r"^/api/pdfs/progress$"), self.pdfs_progress),
            ("POST", re.compile(r"^/api/pdfs/thumbs$"), self.pdfs_thumbs),
            ("POST", re.compile(r"^/api/pdfs/inspect$"), self.pdfs_inspect),
            ("GET", re.compile(r"^/api/qr/status$"), self.qr_status),
            ("POST", re.compile(r"^/api/qr/install$"), self.qr_install),
            ("POST", re.compile(r"^/api/qr/generate$"), self.qr_generate),
            ("POST", re.compile(r"^/api/qr/decode$"), self.qr_decode),
            ("POST", re.compile(r"^/api/qr/save$"), self.qr_save),
            ("GET", re.compile(r"^/api/lan/status$"), self.lan_status),
            ("POST", re.compile(r"^/api/lan/start$"), self.lan_start),
            ("POST", re.compile(r"^/api/lan/stop$"), self.lan_stop),
            ("POST", re.compile(r"^/api/lan/received/delete$"), self.lan_received_delete),
            # 局域网设备直传（设备 ↔ 电脑）：服务开关 / 配对 / 发送 / 进度
            ("GET", re.compile(r"^/api/lan/service$"), self.lan_service),
            ("POST", re.compile(r"^/api/lan/service$"), self.lan_service_set),
            ("POST", re.compile(r"^/api/lan/code/reset$"), self.lan_code_reset),
            ("POST", re.compile(r"^/api/lan/pair$"), self.lan_pair),
            ("POST", re.compile(r"^/api/lan/peers/remove$"), self.lan_peers_remove),
            ("POST", re.compile(r"^/api/lan/send$"), self.lan_send),
            ("GET", re.compile(r"^/api/lan/transfer/([A-Za-z0-9_-]+)$"), self.lan_transfer_status),
            ("POST", re.compile(r"^/api/lan/transfer/cancel$"), self.lan_transfer_cancel),
            ("POST", re.compile(r"^/api/lan/transfer/delete$"), self.lan_transfer_delete),
            ("GET", re.compile(r"^/api/lan/transfers$"), self.lan_transfers),
            ("POST", re.compile(r"^/api/lan/inbox/delete$"), self.lan_inbox_delete),
            ("GET", re.compile(r"^/api/ssh/status$"), self.ssh_status),
            ("GET", re.compile(r"^/api/ssh/hosts$"), self.ssh_hosts),
            ("POST", re.compile(r"^/api/ssh/host/save$"), self.ssh_host_save),
            ("POST", re.compile(r"^/api/ssh/host/delete$"), self.ssh_host_delete),
            ("POST", re.compile(r"^/api/ssh/connect$"), self.ssh_connect),
            ("GET", re.compile(r"^/api/ssh/output$"), self.ssh_output),
            ("GET", re.compile(r"^/api/ssh/output/multi$"), self.ssh_output_multi),
            ("POST", re.compile(r"^/api/ssh/input$"), self.ssh_input),
            ("POST", re.compile(r"^/api/ssh/resize$"), self.ssh_resize),
            ("POST", re.compile(r"^/api/ssh/close$"), self.ssh_close),
            ("POST", re.compile(r"^/api/ssh/install$"), self.ssh_install),
            ("GET", re.compile(r"^/api/ssh/snips$"), self.ssh_snips),
            ("POST", re.compile(r"^/api/ssh/snip/save$"), self.ssh_snip_save),
            ("POST", re.compile(r"^/api/ssh/snip/delete$"), self.ssh_snip_delete),
            ("GET", re.compile(r"^/api/ssh/info$"), self.ssh_server_info),
            ("GET", re.compile(r"^/api/ssh/inspect/presets$"), self.ssh_inspect_presets),
            ("POST", re.compile(r"^/api/ssh/inspect/run$"), self.ssh_inspect_run),
            ("GET", re.compile(r"^/api/ssh/services$"), self.ssh_services),
            ("GET", re.compile(r"^/api/ssh/services/logs$"), self.ssh_service_logs),
            ("POST", re.compile(r"^/api/ssh/services/action/check$"), self.ssh_service_action_check),
            ("POST", re.compile(r"^/api/ssh/services/action$"), self.ssh_service_action),
            ("POST", re.compile(r"^/api/ssh/ai$"), self.ssh_ai),
            ("GET", re.compile(r"^/api/ssh/ai/result$"), self.ssh_ai_result),
            ("POST", re.compile(r"^/api/ssh/ai/approve$"), self.ssh_ai_approve),
            ("POST", re.compile(r"^/api/ssh/ai/stop$"), self.ssh_ai_stop),
            ("GET", re.compile(r"^/api/ssh/ai/sessions$"), self.ssh_ai_sessions),
            ("POST", re.compile(r"^/api/ssh/ai/session/save$"), self.ssh_ai_session_save),
            ("GET", re.compile(r"^/api/ssh/ai/session/messages$"), self.ssh_ai_session_messages),
            ("POST", re.compile(r"^/api/ssh/ai/session/delete$"), self.ssh_ai_session_delete),
            ("GET", re.compile(r"^/api/ssh/ai/memory$"), self.ssh_ai_memory),
            ("POST", re.compile(r"^/api/ssh/ai/memory/save$"), self.ssh_ai_memory_save),
            ("POST", re.compile(r"^/api/ssh/ai/memory/delete$"), self.ssh_ai_memory_delete),
            ("POST", re.compile(r"^/api/ssh/check-command$"), self.ssh_check_command),
            ("POST", re.compile(r"^/api/ssh/run-capture$"), self.ssh_run_capture),
            ("GET", re.compile(r"^/api/ssh/ai/context$"), self.ssh_ai_context),
            ("POST", re.compile(r"^/api/ssh/ai/file-preview$"), self.ssh_ai_file_preview),
            ("GET", re.compile(r"^/api/ssh/forwards$"), self.ssh_forwards),
            ("POST", re.compile(r"^/api/ssh/forward/save$"), self.ssh_forward_save),
            ("POST", re.compile(r"^/api/ssh/forward/delete$"), self.ssh_forward_delete),
            ("POST", re.compile(r"^/api/ssh/forward/start$"), self.ssh_forward_start),
            ("POST", re.compile(r"^/api/ssh/forward/stop$"), self.ssh_forward_stop),
            ("GET", re.compile(r"^/api/ssh/forward/status$"), self.ssh_forward_status),
            ("GET", re.compile(r"^/api/ssh/stats$"), self.ssh_stats),
            ("GET", re.compile(r"^/api/ssh/sessions$"), self.ssh_sessions),
            ("GET", re.compile(r"^/api/ssh/sftp/list$"), self.ssh_sftp_list),
            ("POST", re.compile(r"^/api/ssh/sftp/download$"), self.ssh_sftp_download),
            ("GET", re.compile(r"^/api/ssh/sftp/download/status$"),
             self.ssh_sftp_download_status),
            ("POST", re.compile(r"^/api/ssh/sftp/download/cancel$"),
             self.ssh_sftp_download_cancel),
            ("POST", re.compile(r"^/api/ssh/sftp/mkdir$"), self.ssh_sftp_mkdir),
            ("POST", re.compile(r"^/api/ssh/sftp/touch$"), self.ssh_sftp_touch),
            ("POST", re.compile(r"^/api/ssh/sftp/delete$"), self.ssh_sftp_delete),
            ("POST", re.compile(r"^/api/ssh/sftp/rename$"), self.ssh_sftp_rename),
            ("POST", re.compile(r"^/api/ssh/sftp/chmod$"), self.ssh_sftp_chmod),
            ("POST", re.compile(r"^/api/ssh/sftp/read$"), self.ssh_sftp_read),
            ("POST", re.compile(r"^/api/ssh/sftp/write$"), self.ssh_sftp_write),
            ("POST", re.compile(r"^/api/ssh/sftp/edit/open$"),
             self.ssh_sftp_edit_open),
            ("GET", re.compile(r"^/api/ssh/sftp/edit/watches$"),
             self.ssh_sftp_edit_watches),
            ("POST", re.compile(r"^/api/ssh/sftp/upload$"), self.ssh_sftp_upload),
            ("GET", re.compile(r"^/api/ssh/sftp/upload/status$"), self.ssh_sftp_upload_status),
            ("POST", re.compile(r"^/api/ssh/sftp/upload/cancel$"), self.ssh_sftp_upload_cancel),
            ("POST", re.compile(r"^/api/lan/shared/add$"), self.lan_shared_add),
            ("POST", re.compile(r"^/api/lan/shared/remove$"), self.lan_shared_remove),
            ("POST", re.compile(r"^/api/audio/process$"), self.audio_process),
            ("POST", re.compile(r"^/api/audio/save$"), self.audio_save),
            ("GET", re.compile(r"^/api/audio/progress$"), self.audio_progress),
            ("POST", re.compile(r"^/api/audio/probe$"), self.audio_probe),
            ("POST", re.compile(r"^/api/audio/extract$"), self.audio_extract),
            ("GET", re.compile(r"^/api/audio/separate/status$"), self.audio_separate_status),
            ("POST", re.compile(r"^/api/audio/separate/manifest$"), self.audio_separate_manifest),
            ("POST", re.compile(r"^/api/audio/separate/download$"), self.audio_separate_download),
            ("GET", re.compile(r"^/api/audio/separate/progress$"), self.audio_separate_progress),
            ("GET", re.compile(r"^/api/ai/status$"), self.ai_status),
            ("POST", re.compile(r"^/api/ai/chat$"), self.ai_chat),
            ("GET", re.compile(r"^/api/ai/context$"), self.ai_context_sources),
            ("POST", re.compile(r"^/api/ai/context$"), self.ai_context),
            ("GET", re.compile(r"^/api/ai/usage$"), self.ai_usage_get),
            ("POST", re.compile(r"^/api/ai/usage/clear$"), self.ai_usage_clear),
            ("GET", re.compile(r"^/api/ai/prompts$"), self.ai_prompts_list),
            ("POST", re.compile(r"^/api/ai/prompts$"), self.ai_prompts_save),
            ("DELETE", re.compile(r"^/api/ai/prompts/([a-zA-Z0-9_-]+)$"), self.ai_prompts_delete),
            ("POST", re.compile(r"^/api/ai/chat/stop$"), self.ai_chat_stop),
            ("GET", re.compile(r"^/api/ai/chat/result$"), self.ai_chat_result),
            # 网络抓包工具（mitmproxy）
            ("GET", re.compile(r"^/api/proxy/status$"), self.proxy_status),
            ("POST", re.compile(r"^/api/proxy/start$"), self.proxy_start),
            ("POST", re.compile(r"^/api/proxy/stop$"), self.proxy_stop),
            ("POST", re.compile(r"^/api/proxy/sysproxy$"), self.proxy_sysproxy),
            ("POST", re.compile(r"^/api/proxy/config$"), self.proxy_config),
            ("POST", re.compile(r"^/api/proxy/install$"), self.proxy_install),
            ("GET", re.compile(r"^/api/proxy/install/status$"), self.proxy_install_status),
            ("GET", re.compile(r"^/api/proxy/cert$"), self.proxy_cert_info),
            ("POST", re.compile(r"^/api/proxy/cert/install$"), self.proxy_cert_install),
            ("POST", re.compile(r"^/api/proxy/cert/uninstall$"), self.proxy_cert_uninstall),
            ("GET", re.compile(r"^/api/proxy/flows$"), self.proxy_flows_list),
            ("POST", re.compile(r"^/api/proxy/flows/clear$"), self.proxy_flows_clear),
            ("GET", re.compile(r"^/api/proxy/flows/([A-Za-z0-9_-]+)$"), self.proxy_flow_detail),
            ("DELETE", re.compile(r"^/api/proxy/flows/([A-Za-z0-9_-]+)$"), self.proxy_flow_delete),
            ("POST", re.compile(r"^/api/proxy/flows/([A-Za-z0-9_-]+)/replay$"), self.proxy_flow_replay),
            ("POST", re.compile(r"^/api/proxy/flows/([A-Za-z0-9_-]+)/code$"), self.proxy_flow_code),
            ("POST", re.compile(r"^/api/proxy/compose$"), self.proxy_compose),
            ("POST", re.compile(r"^/api/proxy/ai-diagnose$"), self.proxy_ai_diagnose),
            ("GET", re.compile(r"^/api/proxy/rules$"), self.proxy_rules_list),
            ("POST", re.compile(r"^/api/proxy/rules$"), self.proxy_rules_create),
            ("PUT", re.compile(r"^/api/proxy/rules/(\d+)$"), self.proxy_rules_update),
            ("POST", re.compile(r"^/api/proxy/rules/(\d+)/toggle$"), self.proxy_rules_toggle),
            ("DELETE", re.compile(r"^/api/proxy/rules/(\d+)$"), self.proxy_rules_delete),
            ("GET", re.compile(r"^/api/proxy/breakpoints$"), self.proxy_breakpoints_list),
            ("POST", re.compile(r"^/api/proxy/breakpoints/([A-Za-z0-9_-]+)/resolve$"),
             self.proxy_breakpoint_resolve),
            ("POST", re.compile(r"^/api/proxy/har/export$"), self.proxy_har_export),
            ("POST", re.compile(r"^/api/proxy/har/import$"), self.proxy_har_import),
            ("GET", re.compile(r"^/api/proxy/sessions$"), self.proxy_sessions_list),
            ("POST", re.compile(r"^/api/proxy/sessions$"), self.proxy_sessions_save),
            ("POST", re.compile(r"^/api/proxy/sessions/(\d+)/load$"), self.proxy_sessions_load),
            ("DELETE", re.compile(r"^/api/proxy/sessions/(\d+)$"), self.proxy_sessions_delete),
            # 目标驱动续写（断点可续）+ 全书审读 + 偏好沉淀
            # 对话会话（MiMoCode 式）：sessions 放在 uid 路由前防误匹配
            ("POST", re.compile(r"^/api/login$"), self.login),
        ]
        self.hotkey_listeners = []  # 桌面模式注入：功能热键，保存设置后热重载
        self.hotkey_listener = None  # 兼容旧注入方式
        self.clipboard_hotkey_listener = None
        self.todo_hotkey_listener = None
        self.restart_callback = None  # 桌面模式注入，支持自动重启
        self.app_exit_callback = None  # 桌面模式注入，升级时优雅退出
        self._update_lock = threading.Lock()
        self._update_cancel = None
        self._update_last_check = None
        self._update_state = {"status": "idle", "percent": 0,
                              "downloaded": 0, "total": 0,
                              "speed_bps": 0, "eta_sec": 0,
                              "error": "", "path": "", "version": ""}
        # 上一次 /api/update/check 从清单里读到的下载地址与校验和：
        # 下载只认这两个值，客户端传什么都不作数（防被指到别处的 exe）
        self._update_target = {"url": "", "fallback_urls": [], "sha256": "",
                               "version": "", "size": 0}
        self._route_index = self._build_route_index(self.routes)

    @staticmethod
    def _build_route_index(routes: list) -> dict:
        """路由分桶索引：(method, 路径首段) -> [(pattern, fn)，保序]。

        376 条路由线性 re.match，每个请求最坏要扫同 method 的上百条正则；
        全部路由的首段都是字面量 `^/api/<seg>`（tests/test_api.py 的形状
        契约锁住），按首段分桶后每次请求只匹配本桶的十几条。首段解析不出
        字面量的路由整体落 "*" 兜底桶最后扫——未来真出现这种形状也不至于
        静默 404。"""
        index: dict = {}
        fallback = []
        for m, pattern, fn in routes:
            pm = re.match(r"\^/api/([A-Za-z0-9_.-]+)(?=[/\\$([(])",
                          pattern.pattern)
            if pm:
                index.setdefault((m, pm.group(1)), []).append((pattern, fn))
            else:
                fallback.append((pattern, fn))
        if fallback:
            index["*"] = fallback
        return index

    def handle(self, method: str, path: str, query: dict, body: dict):
        # "/api/ssh/output" → 首段 "ssh"；桶内保序匹配，跨桶不可能命中
        # （首段字面量不同则正则必不匹配）
        parts = path.split("/", 3)
        bucket = self._route_index.get(
            (method, parts[2]) if len(parts) > 2 and parts[1] == "api" else None)
        if bucket:
            for pattern, fn in bucket:
                match = pattern.match(path)
                if match:
                    return fn(match, query, body or {})
        for pattern, fn in self._route_index.get("*", ()):
            match = pattern.match(path)
            if match:
                return fn(match, query, body or {})
        raise ApiError(404, "接口不存在")
