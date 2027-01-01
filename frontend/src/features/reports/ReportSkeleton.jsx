import React from 'react';

export function ReportDocSkeleton() {
  return (
    <div className="report-doc-skel" aria-label="正在加载报告正文">
      <span className="rds-bar title" />
      <span className="rds-bar w-85" />
      <span className="rds-bar w-70" />
      <span className="rds-bar w-92" />
      <div style={{ height: 10 }} />
      <span className="rds-bar sub" />
      <span className="rds-bar w-80" />
      <span className="rds-bar w-60" />
      <span className="rds-bar w-76" />
    </div>
  );
}
