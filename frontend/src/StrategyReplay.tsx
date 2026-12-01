import {useState, type FormEvent, type ReactNode} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Heading} from '@astryxdesign/core/Heading';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {VStack} from '@astryxdesign/core/VStack';
import {request} from './apiClient';
import {money, pct} from './formatters';
import {PriceChart} from './PriceChart';
import {PhilMessage} from './PhilChat';
import {usePhilConversation} from './usePhil';

const strategyTypes = {
  moving_average: {label: 'Moving average', rule: 'Each day, compare each closing price with its average over the lookback. The strategy enters above the average and exits below it or when the closing price reaches the stop-loss threshold.'},
  momentum: {label: 'Momentum', rule: 'Rank symbols by how much their closing prices rose over the lookback. At the first eligible close each month, the strategy selects the highest-ranked symbols.'},
  quality_value: {label: 'Smart beta · Quality and value', rule: 'Each month, rank companies by profit relative to assets and earnings per share relative to price. Only annual SEC filings already available at the time count. Use operating-company tickers such as AAPL and MSFT.'},
  sentiment: {label: 'Momentum + news sentiment', rule: 'Each month, combine the price momentum rank with the average sentiment rank from the prior 30 days of labeled news. Symbols need labeled news to qualify. The replay uses publication dates to estimate when labels were available.'},
};
type StrategyKind = keyof typeof strategyTypes;

type Backtest = {turnover: string; benchmark: {final_equity: string; max_drawdown: string; turnover: string}; start: string; end: string; input_sha256: string; final_equity: string; max_drawdown: string; initial_cash: string; fills: {symbol: string; side: string; quantity: number; price: string; fill_date: string}[]; equity_curve: {date: string; equity: string}[]};
type StrategySettings = {
  kind: StrategyKind;
  topN: string;
  name: string;
  symbols: string;
  lookback: string;
  allocation: string;
  stopLoss: string;
};
type StrategyDraft = Omit<StrategySettings, 'kind' | 'topN'> & Partial<Pick<StrategySettings, 'kind' | 'topN'>> & {id: string};

const initialSettings: StrategySettings = {
  name: 'Moving-average strategy', kind: 'moving_average', symbols: 'SPY, QQQ',
  lookback: '20', allocation: '0.25', stopLoss: '0.10', topN: '1',
};
const draftStorageKey = 'monroe-strategy-drafts';
function loadStrategyDrafts(): StrategyDraft[] {
  try {
    const drafts: unknown = JSON.parse(localStorage.getItem(draftStorageKey) ?? '[]');
    if (!Array.isArray(drafts)) return [];
    return drafts.filter((item): item is StrategyDraft => item != null &&
      ['id', 'name', 'symbols', 'lookback', 'allocation', 'stopLoss'].every(key => typeof item[key] === 'string'));
  } catch {
    return [];
  }
}

function pastReplayDate(daysAgo: number): string {
  const today = new Intl.DateTimeFormat('en-CA', {timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit'}).formatToParts(new Date());
  const [year, month, day] = ['year', 'month', 'day'].map(type => Number(today.find(part => part.type === type)?.value));
  const date = new Date(Date.UTC(year, month - 1, day));
  date.setUTCDate(date.getUTCDate() - daysAgo);
  return date.toISOString().slice(0, 10);
}

function validateReplay(symbols: string[], selections: number, snapshot: string | undefined, start: string, end: string): string {
  if (!symbols.length || symbols.length > 10 || symbols.some(symbol => !/^[A-Z][A-Z0-9.-]{0,9}$/.test(symbol))) {
    return 'Enter 1 to 10 stock or ETF tickers, separated by commas.';
  }
  if (symbols.length !== new Set(symbols).size) return 'Use each ticker only once.';
  if (selections > symbols.length) return 'The number of selections cannot exceed the number of symbols.';
  if (snapshot !== undefined) return /^[A-Za-z0-9_-]{1,80}$/.test(snapshot) ? '' : 'Enter a snapshot ID using up to 80 letters, numbers, dashes, or underscores.';
  const days = (Date.parse(end) - Date.parse(start)) / 86_400_000;
  if (!Number.isFinite(days) || days < 1 || days > 366) return 'Choose a start and end date 1 to 366 calendar days apart.';
  if (end > pastReplayDate(1)) return 'Choose an end date before today in New York.';
  return '';
}

type Props = {
  visible: boolean;
  token: string;
  connected: boolean;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  setError: (message: string) => void;
  children: ReactNode;
};

export function StrategyReplay({visible, token, connected, busy, setBusy, setError, children}: Props) {
  const feedback = usePhilConversation({token, connected, busy, setBusy}, true);
  const [settings, setSettings] = useState(initialSettings);
  const {kind: strategyKind, name: strategyName, symbols: strategySymbols, lookback, allocation, stopLoss, topN} = settings;
  const [strategyDrafts, setStrategyDrafts] = useState(loadStrategyDrafts);
  const [selectedStrategy, setSelectedStrategy] = useState('');
  const [initialCash, setInitialCash] = useState('10000');
  const [strategyStart, setStrategyStart] = useState(() => pastReplayDate(90));
  const [strategyEnd, setStrategyEnd] = useState(() => pastReplayDate(1));
  const [snapshotId, setSnapshotId] = useState('');
  const [backtest, setBacktest] = useState<{name: string; result: Backtest} | null>(null);
  const [replayError, setReplayError] = useState('');

  async function runBacktest(event: FormEvent) {
    event.preventDefault();
    await submitReplay();
  }

  async function submitReplay(snapshot?: string) {
    if (!connected || busy) return;
    setReplayError(''); setBacktest(null);
    const strategy = strategyConfig();
    const inputError = validateReplay(strategy.symbols, strategy.top_n, snapshot, strategyStart, strategyEnd);
    if (inputError) { setReplayError(inputError); return; }
    if (!Number.isFinite(Number(initialCash)) || Number(initialCash) <= 0) {
      setReplayError('Enter a positive amount for starting cash.');
      return;
    }
    const body = {strategy, initial_cash: initialCash};
    const payload = snapshot === undefined ? {...body, start: strategyStart, end: strategyEnd} : {...body, snapshot_id: snapshot};
    setBusy(true);
    try {
      const result = await request<Backtest>(snapshot === undefined ? '/strategy/backtest' : '/backtest', token, {method: 'POST', body: JSON.stringify(payload)});
      setBacktest({name: strategyName.trim() || strategyTypes[strategyKind].label, result});
    } catch (cause) {
      setReplayError(cause instanceof Error ? cause.message : 'Strategy replay failed.');
    } finally { setBusy(false); }
  }

  function setField<Key extends keyof StrategySettings>(key: Key, value: StrategySettings[Key]) {
    setSettings(previous => ({...previous, [key]: value}));
  }

  function saveStrategyDraft() {
    if (!strategyName.trim() || !strategySymbols.trim()) return;
    const draft = {...settings, id: selectedStrategy || crypto.randomUUID(), name: strategyName.trim()};
    const drafts = selectedStrategy
      ? strategyDrafts.map(item => item.id === selectedStrategy ? draft : item)
      : [...strategyDrafts, draft];
    setStrategyDrafts(drafts);
    setSelectedStrategy(draft.id);
    try {
      localStorage.setItem(draftStorageKey, JSON.stringify(drafts));
    } catch {
      setError('Draft is available for this session but could not be saved in browser storage.');
    }
  }

  function selectStrategyDraft(id: string) {
    setSelectedStrategy(id);
    const draft = strategyDrafts.find(item => item.id === id);
    if (!draft) return;
    const {name, symbols, lookback, allocation, stopLoss, kind, topN} = draft;
    setSettings({name, symbols, lookback, allocation, stopLoss,
      kind: kind && Object.hasOwn(strategyTypes, kind) ? kind : initialSettings.kind,
      topN: topN ?? initialSettings.topN,
    });
    setBacktest(null);
  }

  function newStrategyDraft() {
    setSelectedStrategy('');
    setSettings({...initialSettings, name: 'New strategy'});
    setBacktest(null);
  }

  function strategyConfig() {
    return {
      kind: strategyKind,
      top_n: strategyKind === 'moving_average' ? 1 : Number(topN),
      symbols: strategySymbols.split(',').map(symbol => symbol.trim().toUpperCase()).filter(Boolean),
      lookback_sessions: strategyKind === 'quality_value' ? Number(initialSettings.lookback) : Number(lookback),
      allocation_fraction: allocation,
      stop_loss_fraction: strategyKind === 'moving_average' ? stopLoss : initialSettings.stopLoss,
    };
  }

  function replaySnapshot(event: FormEvent) {
    event.preventDefault();
    void submitReplay(snapshotId.trim());
  }

  if (!visible) return null;
  return <VStack gap={4}>
    <Card padding={4}><VStack gap={3}>
      <Heading level={2}>Review a strategy with Phil</Heading>
      <Text color="secondary">Describe a rule you’d like to test on historical data. Phil can explain what to watch for and help turn the idea into a simulation.</Text>
      <section aria-label="Strategy feedback" aria-live="polite">
        <VStack gap={2}>
          {feedback.messages.map(message => <PhilMessage key={message.id} message={message}/>)}
          {feedback.askingPhil && <Text type="supporting" color="secondary">Phil is reviewing your plan…</Text>}
        </VStack>
      </section>
      {feedback.chatError && <p role="alert" className="error-message">{feedback.chatError}</p>}
      <form onSubmit={event => {event.preventDefault(); void feedback.send(feedback.question.trim());}}
        aria-busy={feedback.askingPhil}><VStack gap={2}>
        <label className="native-field">{feedback.messages.length ? 'Ask a follow-up' : 'Your strategy idea'}
          <textarea value={feedback.question} onChange={event => feedback.setQuestion(event.target.value)} maxLength={2000} rows={4}
            disabled={feedback.askingPhil} placeholder="What if I compare each stock’s closing price with its recent average?"/>
        </label>
        <Button label={feedback.messages.length ? 'Send follow-up' : 'Get feedback from Phil'} type="submit" variant="primary"
          isLoading={feedback.askingPhil} isDisabled={!connected || busy || !feedback.question.trim()}/>
      </VStack></form>
    </VStack></Card>
    <details>
      <summary>Historical replay settings</summary>
      <Card padding={4}><VStack gap={3}>
      <Heading level={2}>Historical replay</Heading>
      <Text>{strategyTypes[strategyKind].rule} Orders in the simulation use the next trading session’s opening price.</Text>
      <Text color="secondary">To try a replay, choose a rule, enter symbols, and run it over past dates. Compare the result with buying the same symbols in equal weights and holding them for the whole period.</Text>
      <section className="strategy-drafts" aria-label="Saved strategy drafts"><label className="form-label">Saved drafts<select value={selectedStrategy} onChange={event => selectStrategyDraft(event.target.value)}><option value="">Unsaved draft</option>{strategyDrafts.map(draft => <option value={draft.id} key={draft.id}>{draft.name}</option>)}</select></label><Button label="New draft" type="button" variant="secondary" onClick={newStrategyDraft}/><Button label={selectedStrategy ? 'Update saved draft' : 'Save strategy draft'} type="button" variant="secondary" onClick={saveStrategyDraft}/></section>
      <form className="strategy-form" onSubmit={runBacktest}>
        <label className="form-label">Strategy type<select value={strategyKind} onChange={event => {setField('kind', event.target.value as StrategyKind); setBacktest(null);}}>{Object.entries(strategyTypes).map(([key, value]) => <option value={key} key={key}>{value.label}</option>)}</select></label>
        {strategyKind !== 'moving_average' && <label className="native-field">Holdings to select<input type="number" min="1" max="10" step="1" value={topN} onChange={event => setField('topN', event.target.value)} required/></label>}
        <TextInput label="Strategy name" value={strategyName} onChange={value => setField('name', value)} placeholder="Monthly momentum replay"/>
        <TextInput label="Symbols (up to 10, comma separated)" value={strategySymbols} onChange={value => setField('symbols', value)} placeholder="SPY, QQQ"/>
        {strategyKind !== 'quality_value' && <label className="native-field">Trading days used for the signal (2–200)<input type="number" min="2" max="200" step="1" value={lookback} onChange={event => setField('lookback', event.target.value)} required/></label>}
        <label className="native-field">Allocation per symbol (0.25 = 25%)<input type="number" min="0.01" max="1" step="0.01" value={allocation} onChange={event => setField('allocation', event.target.value)} required/></label>
        {strategyKind === 'moving_average' && <label className="native-field">Stop loss (0.10 = 10% below entry)<input type="number" min="0.01" max="1" step="0.01" value={stopLoss} onChange={event => setField('stopLoss', event.target.value)} required/></label>}
        <label className="native-field">Starting cash ($)<input type="number" min="0.01" step="any" value={initialCash} onChange={event => setInitialCash(event.target.value)} required/></label>
        <label className="native-field">Start date<input type="date" max={strategyEnd || pastReplayDate(1)} value={strategyStart} onChange={event => setStrategyStart(event.target.value)} required/></label>
        <label className="native-field">End date<input type="date" min={strategyStart} max={pastReplayDate(1)} value={strategyEnd} onChange={event => setStrategyEnd(event.target.value)} required/></label>
        <Button label="Run historical replay" type="submit" variant="primary" isLoading={busy} isDisabled={!connected || busy}/>
      </form>
      <Text type="supporting" color="secondary">{strategyKind === 'quality_value' ? 'Include at least two trading sessions for a decision and its next-open fill.' : 'Include at least one trading day beyond the lookback for the next-open fill.'} Allocation limits how much of the simulated portfolio can be assigned to one symbol when sizing a trade.</Text>
      <Text color="secondary">Saved drafts stay in this browser. To reuse captured data, enter a snapshot ID. The snapshot supplies the dates and data, and the replay uses the current strategy settings.</Text>
      <form className="snapshot-form" onSubmit={replaySnapshot}><TextInput label="Saved snapshot ID" value={snapshotId} onChange={setSnapshotId} placeholder="Snapshot ID from the configured snapshots folder"/><Button label="Replay saved snapshot" type="submit" variant="secondary" isLoading={busy} isDisabled={!connected || busy || !snapshotId.trim()}/></form>
      {replayError && <p role="alert" className="error-message">{replayError}</p>}
      </VStack></Card>
    </details>
    {backtest && <ReplayResults name={backtest.name} result={backtest.result}/>}
    {children}
  </VStack>;
}

function ReplayResults({name, result}: {name: string; result: Backtest}) {
  const returnPct = (equity: string) => pct(Number(equity) / Number(result.initial_cash) - 1);
  const unsignedPct = (value: string) => pct(value).replace(/^\+/, '');
  const rows = [
    ['Final equity', money(result.final_equity), money(result.benchmark.final_equity)],
    ['Simulated return', returnPct(result.final_equity), returnPct(result.benchmark.final_equity)],
    ['Max drawdown', unsignedPct(result.max_drawdown), unsignedPct(result.benchmark.max_drawdown)],
    ['Traded value / starting cash', unsignedPct(result.turnover), unsignedPct(result.benchmark.turnover)],
  ];
  return <>
    <Card padding={4}><VStack gap={2}>
      <Heading level={2}>Replay comparison</Heading>
      <table className="replay-comparison">
        <thead><tr>
          <th scope="col">Metric</th><th scope="col">Strategy</th><th scope="col">Equal-weight buy and hold</th>
        </tr></thead>
        <tbody>{rows.map(([metric, strategy, benchmark]) => (
          <tr key={metric}><th scope="row">{metric}</th><td>{strategy}</td><td>{benchmark}</td></tr>
        ))}</tbody>
      </table>
    </VStack></Card>
    <Card padding={4}><VStack gap={3}>
      <Heading level={2}>{name} · Equity curve</Heading>
      <PriceChart bars={result.equity_curve.map(point => ({date: point.date, close: Number(point.equity)}))}/>
      <Text type="supporting" color="secondary">
        {result.start} — {result.end} · {result.fills.length} fills · SHA-256 {result.input_sha256}
      </Text>
      {result.fills.length === 0 && <Text color="secondary">
        The simulation recorded zero trades. A trade needs a signal, a next session, and enough allocated cash for at least one share.
      </Text>}
      {result.fills.slice(0, 20).map((fill, index) => (
        <article className="filing-row" key={`${fill.symbol}-${fill.fill_date}-${index}`}>
          <strong>{fill.side.toUpperCase()} {fill.symbol}</strong>
          <time>{fill.fill_date}</time><Text>{fill.quantity} shares</Text><Text>{money(fill.price)}</Text>
        </article>
      ))}
    </VStack></Card>
    <Text type="supporting" color="secondary">
      Historical replay uses a fixed universe and excludes fees, slippage, and cash dividends. It is not a forecast.
    </Text>
  </>;
}
