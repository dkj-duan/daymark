/* 轻量纯 JS 逐行 Diff（LCS）：供 SFTP 配置文件版本对比内联预览使用。 */

export function buildLineDiff(beforeText, afterText, maxLines = 1500) {
  const a = String(beforeText ?? '').replace(/\r\n/g, '\n').split('\n');
  const b = String(afterText ?? '').replace(/\r\n/g, '\n').split('\n');
  if (a.length > maxLines || b.length > maxLines) {
    // 超大文件直接走快速顺序对齐，避免 O(N*M) 卡顿，同时建议点「内容对比页」看完整比对
    const rows = [];
    const totalLen = Math.max(a.length, b.length);
    let added = 0;
    let removed = 0;
    for (let idx = 0; idx < Math.min(totalLen, maxLines); idx += 1) {
      const la = idx < a.length ? a[idx] : null;
      const lb = idx < b.length ? b[idx] : null;
      if (la === lb) {
        rows.push({ kind: 'eq', aNo: idx + 1, bNo: idx + 1, text: la });
      } else {
        if (la !== null) { rows.push({ kind: 'del', aNo: idx + 1, bNo: null, text: la }); removed += 1; }
        if (lb !== null) { rows.push({ kind: 'add', aNo: null, bNo: idx + 1, text: lb }); added += 1; }
      }
    }
    return { rows, added, removed, truncated: totalLen > maxLines };
  }

  // 先剥离相同前缀/后缀，大幅缩小 LCS 矩阵
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let endA = a.length - 1;
  let endB = b.length - 1;
  while (endA >= start && endB >= start && a[endA] === b[endB]) {
    endA -= 1;
    endB -= 1;
  }

  const rows = [];
  for (let i = 0; i < start; i += 1) {
    rows.push({ kind: 'eq', aNo: i + 1, bNo: i + 1, text: a[i] });
  }

  const midA = a.slice(start, endA + 1);
  const midB = b.slice(start, endB + 1);
  const lenA = midA.length;
  const lenB = midB.length;
  const dp = Array.from({ length: lenA + 1 }, () => new Uint16Array(lenB + 1));
  for (let row = lenA - 1; row >= 0; row -= 1) {
    for (let col = lenB - 1; col >= 0; col -= 1) {
      dp[row][col] = midA[row] === midB[col]
        ? dp[row + 1][col + 1] + 1
        : (dp[row + 1][col] >= dp[row][col + 1] ? dp[row + 1][col] : dp[row][col + 1]);
    }
  }

  let pa = 0;
  let pb = 0;
  let added = 0;
  let removed = 0;
  while (pa < lenA && pb < lenB) {
    if (midA[pa] === midB[pb]) {
      rows.push({ kind: 'eq', aNo: start + pa + 1, bNo: start + pb + 1, text: midA[pa] });
      pa += 1;
      pb += 1;
    } else if (dp[pa + 1][pb] >= dp[pa][pb + 1]) {
      rows.push({ kind: 'del', aNo: start + pa + 1, bNo: null, text: midA[pa] });
      removed += 1;
      pa += 1;
    } else {
      rows.push({ kind: 'add', aNo: null, bNo: start + pb + 1, text: midB[pb] });
      added += 1;
      pb += 1;
    }
  }
  while (pa < lenA) {
    rows.push({ kind: 'del', aNo: start + pa + 1, bNo: null, text: midA[pa] });
    removed += 1;
    pa += 1;
  }
  while (pb < lenB) {
    rows.push({ kind: 'add', aNo: null, bNo: start + pb + 1, text: midB[pb] });
    added += 1;
    pb += 1;
  }

  for (let k = endA + 1, l = endB + 1; k < a.length; k += 1, l += 1) {
    rows.push({ kind: 'eq', aNo: k + 1, bNo: l + 1, text: a[k] });
  }

  return { rows, added, removed, truncated: false };
}
