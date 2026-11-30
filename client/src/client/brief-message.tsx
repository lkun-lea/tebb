export type BriefSnapshot = {
  date: string;
  summary?: string;
  slot: 'morning' | 'evening';
  rows: {title: string; source: string; conversation: string}[];
};

export function BriefMessage({report}: {report: BriefSnapshot}) {
  return <section className="cp-brief-message" aria-label="简报摘要">
    <p className="cp-markdown" dir="auto">{report.summary || report.rows[0]?.title}</p>
    <details><summary>{report.slot === 'morning' ? '早间简报' : '晚间简报'} · {report.date}</summary>
      <ul>{report.rows.map((row, index) => <li key={index}>{row.title}</li>)}</ul>
    </details>
  </section>;
}
