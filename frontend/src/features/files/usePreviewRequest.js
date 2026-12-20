import { useEffect, useState } from 'react';
import { api } from '../../lib/api.js';

export function usePreviewRequest(endpoint, path, suffix = '') {
  const url = '/api/files/' + endpoint + '?path=' + encodeURIComponent(path) + suffix;
  const [state, setState] = useState(null);
  useEffect(() => {
    const controller = new AbortController();
    api('GET', url, undefined, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState({ url, data });
    }).catch(error => {
      if (!controller.signal.aborted) setState({ url, error: error.message });
    });
    return () => controller.abort();
  }, [url]);
  return state?.url === url ? state : { loading: true };
}
