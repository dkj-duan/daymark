import { createMediaDraft } from '../../../features/media/createMediaDraft.js';
import { controlMediaTask, submitMediaTask, waitForMediaTask } from '../../../hooks/useMediaTaskPoll.js';

const useDraft = createMediaDraft();

export default function useImageExport(message, onExported) {
  const [task, setTask] = useDraft('task', null);
  const [outcome, setOutcome] = useDraft('outcome', null);

  const run = async (submit, operation, direct = false) => {
    if (task) return;
    setTask({ id: '', status: 'queued', percent: 0 });
    try {
      const start = await submit();
      const finished = await waitForMediaTask('/api/images/draft/progress', start.job_id, (state) => {
        setTask((prev) => ({ ...prev, id: start.job_id, status: state.status, percent: state.percent }));
      });
      const result = finished.result || {};
      const cancelled = finished.status === 'cancelled';
      setOutcome({ ...result, operation, direct, cancelled, jobId: start.job_id,
        error: finished.error || result.error });
      if (!direct && result.exported?.length) onExported(result.exported);
      if (result.url) {
        const link = document.createElement('a');
        link.href = result.url;
        link.download = result.filename;
        document.body.appendChild(link);
        link.click();
        link.remove();
      }
      if (cancelled) message.info('已取消导出');
      else if (finished.error) message.error(finished.error);
      else if (result.failed?.length) message.warning(`已导出 ${result.count} 张，${result.failed.length} 张失败`);
      else message.success(`已导出 ${result.count} 张`);
    } catch (error) {
      const cancelled = error.name === 'AbortError';
      setOutcome({ operation, direct, cancelled, error: cancelled ? '' : error.message });
      if (cancelled) message.info(error.message);
      else message.error(error.message);
    } finally {
      setTask(null);
    }
  };

  const cancel = async () => {
    if (!task?.id || task.cancelState || !['queued', 'running'].includes(task.status)) return;
    setTask((state) => ({ ...state, cancelState: 'requesting' }));
    try {
      await controlMediaTask(task.id, 'cancel');
      setTask((state) => state?.id === task.id ? { ...state, cancelState: 'requested' } : state);
    } catch (error) {
      setTask((state) => state?.id === task.id ? { ...state, cancelState: '' } : state);
      message.error(error.message);
    }
  };

  const retry = () => {
    if (!outcome?.jobId || !outcome.failed?.some((entry) => entry.inputRef)) return;
    return run(() => controlMediaTask(outcome.jobId, 'retry', { failed_only: true }), outcome.operation, outcome.direct);
  };
  return {
    task, outcome, cancel, retry,
    reset: () => { if (!task) setOutcome(null); },
    start: (payload, operation, direct) => run(() => submitMediaTask('/api/images/draft/export', payload), operation, direct),
  };
}
