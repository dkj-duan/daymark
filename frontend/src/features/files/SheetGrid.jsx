/* 共享只读表格网格渲染器：xlsx / xls / ods / csv / tsv / jsonl / sqlite / parquet 共用。 */
import React, { useLayoutEffect, useRef, useState } from 'react';

const XLSX_ROW_H = 24;   // 与 files.css 的 --fm-xlsx-row-h 保持一致

function sheetLayout(sheet) {
  const cols = Math.max(sheet?.cols || 0, 1);
  const letters = Array.from({ length: cols }, (_, i) => {
    let s = '';
    for (let n = i + 1; n > 0; n = Math.floor((n - 1) / 26)) {
      s = String.fromCharCode(65 + (n - 1) % 26) + s;
    }
    return s;
  });
  const widths = Array.from({ length: cols }, (_, k) => {
    let weight = 4;
    for (const row of sheet?.rows || []) {
      weight = Math.max(weight, String(row.cells[k] ?? '').length);
      if (weight >= 28) break;
    }
    return `minmax(64px, ${Math.min(28, weight)}fr)`;
  });
  return { cols, letters, colTemplate: '44px ' + widths.join(' ') };
}

const SheetRow = React.memo(function SheetRow({ row, cols }) {
  return <>
    <div className="fm-xlsx-num">{row.n}</div>
    {Array.from({ length: cols }, (_, k) => (
      <div className="fm-xlsx-cell" key={k} title={row.cells[k] ?? ''}>
        <span className="fm-xlsx-cell-txt">{row.cells[k] ?? ''}</span>
      </div>
    ))}
  </>;
});

export default function SheetGrid({ data }) {
  const [si, setSi] = useState(0);
  const [offset, setOffset] = useState(0);
  const gridRef = useRef(null);
  const [fill, setFill] = useState({ rows: 0, tail: 0, visible: 36 });
  const sheets = data?.sheets || [];
  const sheet = sheets[Math.min(si, Math.max(0, sheets.length - 1))];
  const rowCount = sheet?.rows?.length || 0;
  const { cols, letters, colTemplate } = React.useMemo(() => sheetLayout(sheet), [sheet]);

  useLayoutEffect(() => {
    const el = gridRef.current;
    if (!el) return undefined;
    const update = () => {
      const used = (rowCount + 1) * XLSX_ROW_H;
      const remaining = Math.max(0, el.clientHeight - used);
      const rows = Math.floor(remaining / XLSX_ROW_H);
      const tail = remaining - rows * XLSX_ROW_H;
      const visible = Math.ceil(el.clientHeight / XLSX_ROW_H) + 12;
      setFill({ rows, tail, visible });
    };
    el.scrollTop = 0;
    setOffset(0);
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [rowCount, sheet?.name, si]);

  if (!sheet) return <div className="fm-pane-msg">没有可显示的工作表</div>;
  const first = sheet.rows[0]?.n ?? 0;
  const last = sheet.rows[sheet.rows.length - 1]?.n ?? 0;
  const from = Math.max(0, Math.min(offset, rowCount - fill.visible));
  const to = Math.min(rowCount, from + fill.visible);
  return (
    <div className="fm-xlsx">
      {sheets.length > 1 ? (
        <div className="fm-xlsx-tabs">
          {sheets.map((s, i) => (
            <button type="button" key={s.name}
              className={`fm-xlsx-tab${i === si ? ' on' : ''}`}
              onClick={() => setSi(i)}>{s.name}</button>
          ))}
        </div>
      ) : null}
      <div className="fm-xlsx-grid fm-scroll" ref={gridRef}
        onScroll={e => setOffset(Math.max(0, Math.floor(e.currentTarget.scrollTop / XLSX_ROW_H) - 6))}>
        <div className="fm-xlsx-inner" style={{ gridTemplateColumns: colTemplate }}>
          <div className="fm-xlsx-head corner">行</div>
          {letters.map((l) => <div key={`h${l}`} className="fm-xlsx-head">{l}</div>)}
          {from > 0 && <div style={{ gridColumn: '1 / -1', height: from * XLSX_ROW_H }} />}
          {sheet.rows.slice(from, to).map(row => <SheetRow key={row.n} row={row} cols={cols} />)}
          {to < rowCount && <div style={{ gridColumn: '1 / -1', height: (rowCount - to) * XLSX_ROW_H }} />}
          {Array.from({ length: fill.rows }, (_, r) => (
            <React.Fragment key={`fill${r}`}>
              <div className="fm-xlsx-num" />
              {Array.from({ length: cols }, (_, k) => (
                <div className="fm-xlsx-cell" key={k} />
              ))}
            </React.Fragment>
          ))}
          {fill.tail > 0 ? (
            <React.Fragment key="fill-tail">
              <div className="fm-xlsx-num" style={{ height: fill.tail }} />
              {Array.from({ length: cols }, (_, k) => (
                <div className="fm-xlsx-cell" key={k} style={{ height: fill.tail }} />
              ))}
            </React.Fragment>
          ) : null}
        </div>
      </div>
      <div className="fm-xlsx-note">
        {sheet.rows.length
          ? `${sheet.name} · 第 ${first}–${last} 行${sheet.partial ? '' : ' · 共 ' + sheet.total_rows + ' 行'}${
            sheet.truncated ? ' · 仅显示部分内容' : ''}`
          : `${sheet.name} · 空表`}
      </div>
    </div>
  );
}
