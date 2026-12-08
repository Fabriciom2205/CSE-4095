import {Card} from '@astryxdesign/core/Card';
import {Heading} from '@astryxdesign/core/Heading';
import {Text} from '@astryxdesign/core/Text';
import {VStack} from '@astryxdesign/core/VStack';
import {PriceChart} from './PriceChart';
import {safeHttpUrl} from './safeHttpUrl';
import type {ResearchVisual} from './researchStream';

function StatementTable({visual}: {visual: ResearchVisual}) {
  return <table>
    <thead><tr><th>Period</th>{visual.columns.map(column => <th key={column.key}>{column.label}</th>)}</tr></thead>
    <tbody>
      {visual.rows.map(row => <tr key={row.period_end}>
        <th>{row.period_end} · {row.period}</th>
        {visual.columns.map(column => {
          const cell = row.cells[column.key];
          const amount = cell?.value == null ? '—' : Number(cell.value).toLocaleString(undefined, {maximumFractionDigits: 2});
          return <td key={column.key}>{amount}{cell?.derived ? ' †' : ''}</td>;
        })}
      </tr>)}
    </tbody>
  </table>;
}

function StatementChart({visual}: {visual: ResearchVisual}) {
  const series = visual.columns.map(column => ({
    ...column,
    values: visual.rows.map(row => {
      const value = row.cells[column.key]?.value;
      return value == null ? null : Number(value);
    }),
  }));
  const values = series.flatMap(item => item.values.filter(value => value != null));
  const low = Math.min(0, ...values);
  const range = Math.max(0, ...values) - low || 1;
  const width = 100 / Math.max(1, visual.rows.length);
  const y = (value: number) => 90 - (value - low) / range * 78;
  const seriesWidth = width / Math.max(1, series.length);

  return <>
    <svg className="research-chart" viewBox="0 0 100 100" role="img" aria-label={`${visual.kind} chart for ${visual.title}`}>
      <path className="chart-gridline" d="M0 10H100 M0 50H100 M0 90H100"/>
      {series.map((item, column) => {
        if (visual.kind === 'line') {
          const points = item.values.flatMap((value, row) => value == null ? [] : [
            `${row * width + width / 2},${y(value)}`,
          ]).join(' ');
          return <polyline key={item.key} className={`research-line series-${column % 5}`} points={points}/>;
        }
        return item.values.map((value, row) => value == null ? null : (
          <rect key={`${visual.rows[row].period_end}-${item.key}`} className={`research-bar series-${column % 5}`}
            x={row * width + column * seriesWidth + 0.1} y={y(Math.max(0, value))}
            width={seriesWidth * 0.72} height={Math.abs(value) / range * 78}/>
        ));
      })}
    </svg>
    <ul className="visual-legend">{series.map((item, index) => (
      <li className={`series-label-${index % 5}`} key={item.key}>{item.label}</li>
    ))}</ul>
  </>;
}

export function ResearchVisualCard({visual}: {visual: ResearchVisual}) {
  if (visual.statement === 'stock_price') {
    const bars = visual.rows.map(row => ({date: row.period_end, close: Number(row.cells.close.value)}));
    return <Card padding={3} className="visual-card"><VStack gap={2}>
      <Heading level={3}>{visual.title}</Heading>
      <Text type="supporting" color="secondary">
        {bars[0]?.date} to {bars.at(-1)?.date} · {visual.unit} · Massive split-adjusted closes
      </Text>
      <PriceChart bars={bars}/>
    </VStack></Card>;
  }

  const hasDerivedValues = visual.rows.some(row => Object.values(row.cells).some(cell => cell.derived));
  return <Card padding={3} className="visual-card"><VStack gap={2}>
    <Heading level={3}>{visual.title}</Heading>
    <Text type="supporting" color="secondary">
      {visual.statement.replaceAll('_', ' ')} · {visual.unit}
      {hasDerivedValues && ' · † derived from reported filings'}
    </Text>
    {visual.kind !== 'table' && <StatementChart visual={visual}/>}
    <StatementTable visual={visual}/>
    <VStack gap={1}>
      {visual.rows.flatMap(row => visual.columns.flatMap(column => (row.cells[column.key]?.sources ?? []).map(source => {
        const key = `${row.period_end}-${column.key}-${source.accession}-${source.role}`;
        const label = `${source.accession} · filed ${source.filed_at} (${source.role})`;
        const url = safeHttpUrl(source.url);
        return url ? <a key={key} href={url} target="_blank" rel="noreferrer">{label}</a>
          : <Text key={key}>{label}</Text>;
      })))}
    </VStack>
  </VStack></Card>;
}
