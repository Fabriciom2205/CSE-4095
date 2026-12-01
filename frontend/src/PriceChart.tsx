import {useState, type PointerEvent} from 'react';
import {money} from './formatters';

export type Bar = {date: string; close: number};

type Props = {bars: Bar[]; pending?: boolean; error?: string; empty?: string};

export function PriceChart({bars, pending = false, error = '', empty = 'No price observations for this period.'}: Props) {
  const [hover, setHover] = useState<number | null>(null);
  if (pending) return <p className="chart-empty" role="status">Loading history…</p>;
  if (error) return <p className="chart-empty" role="alert">{error}</p>;
  if (bars.length === 0) return <p className="chart-empty">{empty}</p>;
  if (bars.length === 1) {
    return <p className="chart-empty">One observation · {bars[0].date} · {money(bars[0].close)}</p>;
  }

  const closes = bars.map(bar => Number(bar.close));
  const low = Math.min(...closes);
  const spread = Math.max(...closes) - low || 1;
  const lastIndex = closes.length - 1;
  const x = (index: number) => index * 100 / lastIndex;
  const y = (index: number) => 96 - (closes[index] - low) / spread * 88;
  const points = closes.map((_, index) => `${x(index)},${y(index)}`).join(' ');
  const direction = closes[lastIndex] >= closes[0] ? 'positive' : 'negative';
  const selected = hover == null ? null : Math.min(hover, lastIndex);

  function inspectPoint(event: PointerEvent<SVGSVGElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    if (bounds.width <= 0) return;
    const fraction = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
    setHover(Math.round(fraction * lastIndex));
  }

  return <figure className="price-chart-wrap" onPointerLeave={() => setHover(null)}>
    <svg className={`price-chart ${direction}`} viewBox="0 0 100 100" preserveAspectRatio="none" role="img"
      aria-label={`${bars.length} prices from ${bars[0].date} through ${bars[lastIndex].date}`} onPointerMove={inspectPoint}>
      <path className="chart-gridline" d="M0 8H100 M0 52H100 M0 96H100"/>
      <polyline points={points}/>
      {selected != null && <>
        <path className="chart-crosshair" d={`M${x(selected)} 0V100`}/>
        <circle className="chart-point" cx={x(selected)} cy={y(selected)} r="1.5"/>
      </>}
    </svg>
    {selected != null && (
      <output className="chart-tooltip" style={{left: `${Math.max(8, Math.min(78, x(selected)))}%`}}>
        <strong>{money(bars[selected].close)}</strong>
        <small>{new Date(bars[selected].date).toLocaleString(undefined, bars[selected].date.includes('T')
          ? {dateStyle: 'medium', timeStyle: 'short'}
          : {dateStyle: 'medium', timeZone: 'UTC'})}</small>
      </output>
    )}
    <figcaption className="sr-only">Move over the chart to inspect each date and price.</figcaption>
  </figure>;
}
