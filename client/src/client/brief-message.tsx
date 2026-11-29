export type BriefSnapshot = {
  date: string;
  slot: 'morning' | 'evening';
  rows: {title: string; source: string; conversation: string}[];
};

export function BriefMessage({report}: {report: BriefSnapshot}) {
  return <section aria-label="简报摘要">
    <p>{report.rows[0]?.title}</p>
    <details><summary>查看{report.slot === 'morning' ? '早报' : '晚报'}</summary>
      <ul>{report.rows.map((row, index) => <li key={index}>{row.title}</li>)}</ul>
    </details>
  </section>;
}
