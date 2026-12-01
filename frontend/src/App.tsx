import {useEffect, useRef, useState, type FormEvent} from 'react';
import {apiBase, request} from './apiClient';
import {money, pct} from './formatters';
import {PhilChat} from './PhilChat';
import {PriceChart, type Bar} from './PriceChart';
import {usePhil} from './usePhil';
import {StrategyReplay} from './StrategyReplay';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {Grid} from '@astryxdesign/core/Grid';
import {Heading} from '@astryxdesign/core/Heading';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {VStack} from '@astryxdesign/core/VStack';

type Filing = {form: string; filing_date: string; report_date?: string; url?: string; snippet?: string};
type Quote = {symbol: string; price: number; change: number; percent_change: number; high: number; low: number; previous_close?: number; as_of: string};
type Holding = {symbol: string; quantity: string; market_value?: string; cost_basis: string; unrealized_pl?: string};
type BrokerOrder = {external_order_id: string; symbol?: string; side?: string; type?: string; status: string; quantity?: string; filled_quantity?: string; filled_avg_price?: string; submitted_at?: string; filled_at?: string};
type Portfolio = {account: {environment: string; status: string; currency: string; equity: string; cash?: string; buying_power?: string}; positions: Holding[]; exposure?: {gross_notional: string; name_weights: Record<string, string>} | null; retrieved_at: string};
type History = {points: {timestamp: number; equity: number; profit_loss?: number; profit_loss_pct?: number}[]};
type AssetDetails = {name?: string; market?: string; primary_exchange?: string; type?: string; description?: string; homepage_url?: string};
type TickerResult = {ticker: string; name?: string; market?: string; type?: string; primary_exchange?: string};
type ProposalOutcome = {session_id: string; portfolio_retrieved_at: string; proposals: {symbol: string; target_weight: number; rationale: string; confidence: number; evidence: {accessions: string[]; market_as_of: string}}[]; breaches: {limit: string; actual: string; maximum: string; subject?: string}[]; quotes: {symbol: string; as_of: string; status: string}[]};

const periods = ['1D', '1W', '1M', '3M', 'YTD', '1Y', 'ALL'];
const watchlist = ['NVDA', 'AAPL', 'MSFT', 'AMZN', 'GOOGL', 'SPY', 'VOO', 'QQQ'];
const localConnect = __MONROE_LOCAL_CONNECT__ && apiBase === '/api';

export default function App() {
  const [token, setToken] = useState('');
  const [connected, setConnected] = useState(false);
  const [apiHealth, setApiHealth] = useState('');
  const [tab, setTab] = useState('investing');
  const [period, setPeriod] = useState('1D');
  const activePeriod = useRef(period);
  const [ticker, setTicker] = useState('NVDA');
  const [detail, setDetail] = useState(false);
  const [portfolio, setPortfolio] = useState<Portfolio | null>(null);
  const [history, setHistory] = useState<History | null>(null);
  const [historyPending, setHistoryPending] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const historyRequest = useRef(0);
  const [orders, setOrders] = useState<BrokerOrder[]>([]);
  const [quotes, setQuotes] = useState<Record<string, Quote>>({});
  const [bars, setBars] = useState<Bar[]>([]);
  const [assetHistoryPending, setAssetHistoryPending] = useState(false);
  const [assetHistoryError, setAssetHistoryError] = useState('');
  const assetHistoryRequest = useRef(0);
  const [assetPeriod, setAssetPeriod] = useState('1D');
  const [assetSearch, setAssetSearch] = useState('');
  const [assetResults, setAssetResults] = useState<TickerResult[]>([]);
  const [details, setDetails] = useState<AssetDetails>({});
  const [filings, setFilings] = useState<Filing[]>([]);
  const [form, setForm] = useState('');
  const [search, setSearch] = useState('');
  const assetRequest = useRef(0);
  const [agentMode, setAgentMode] = useState<'proposal' | 'execute'>('proposal');
  const [proposalTickers, setProposalTickers] = useState('NVDA, AAPL');
  const [proposalCaps, setProposalCaps] = useState({max_name_weight: '', max_sector_weight: '', max_order_notional: '', max_gross_notional: '', max_drawdown: ''});
  const [proposalSession, setProposalSession] = useState<string>();
  const [proposalResult, setProposalResult] = useState<ProposalOutcome | null>(null);
  const [agentSymbol, setAgentSymbol] = useState('NVDA');
  const [agentPrompt, setAgentPrompt] = useState('Research the company and propose a cautious paper position based on current evidence.');
  const [agentConfirmed, setAgentConfirmed] = useState(false);
  const [agentResult, setAgentResult] = useState('');
  const [agentIntent, setAgentIntent] = useState<{symbol: string; prompt: string; decision_key: string; confirm_paper_only: true} | null>(null);
  const [orderSide, setOrderSide] = useState<'buy' | 'sell'>('buy');
  const [quantity, setQuantity] = useState('1');
  const [orderKey, setOrderKey] = useState('');
  const [orderReview, setOrderReview] = useState(false);
  const [orderResult, setOrderResult] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const phil = usePhil({token, connected, busy, setBusy});

  async function loadAccount(credential = token) {
    const [accountResult, orderResult] = await Promise.allSettled([
      request<Portfolio>('/portfolio', credential),
      request<BrokerOrder[]>('/orders?status=all', credential),
    ]);
    if (accountResult.status === 'rejected') throw accountResult.reason;
    const account = accountResult.value;
    setPortfolio(account); setOrders(orderResult.status === 'fulfilled' ? orderResult.value : []); setConnected(true);
    void fetchPortfolioHistory(activePeriod.current, credential);
    if (orderResult.status === 'rejected') setError('Account connected. Order history is temporarily unavailable.');
    const symbols = [...new Set([...watchlist, ...account.positions.map(position => position.symbol)])];
    void Promise.allSettled(symbols.map(async symbol => {
      const quote = await request<Quote>(`/market/quote/${encodeURIComponent(symbol)}`, credential);
      setQuotes(previous => ({...previous, [symbol]: quote}));
    }));
  }

  async function connect(event?: FormEvent) {
    event?.preventDefault();
    if (!localConnect && !token.trim()) return;
    setBusy(true); setError('');
    void fetch(`${apiBase}/health`).then(response => response.json()).then(result => setApiHealth(result.status ?? 'unknown')).catch(() => setApiHealth('unavailable'));
    try { await loadAccount(token.trim()); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Unable to connect'); setConnected(false); }
    finally { setBusy(false); }
  }

  const autoConnectStarted = useRef(false);
  useEffect(() => {
    if (localConnect && !autoConnectStarted.current) {
      autoConnectStarted.current = true;
      void connect();
    }
  }, []);

  async function fetchPortfolioHistory(value: string, credential = token) {
    const id = ++historyRequest.current;
    setHistory(null); setHistoryError(''); setHistoryPending(true);
    try {
      const result = await request<History>(`/portfolio/history?period=${value}`, credential);
      if (id === historyRequest.current) setHistory(result);
    } catch (cause) {
      if (id === historyRequest.current) setHistoryError(cause instanceof Error ? cause.message : 'Account history could not be loaded.');
    } finally {
      if (id === historyRequest.current) setHistoryPending(false);
    }
  }

  function loadPeriod(value: string) {
    activePeriod.current = value;
    setPeriod(value);
    if (connected) void fetchPortfolioHistory(value);
  }

  async function fetchAssetHistory(symbol: string, value: string) {
    const id = ++assetHistoryRequest.current;
    setBars([]); setAssetHistoryError(''); setAssetHistoryPending(true);
    try {
      const result = await request<{bars: Bar[]}>(`/market/bars/${encodeURIComponent(symbol)}?period=${value}`, token);
      if (id === assetHistoryRequest.current) setBars(result.bars);
    } catch (cause) {
      if (id === assetHistoryRequest.current) setAssetHistoryError(cause instanceof Error ? cause.message : 'Price history could not be loaded.');
    } finally {
      if (id === assetHistoryRequest.current) setAssetHistoryPending(false);
    }
  }

  function openAsset(symbol: string, chartPeriod = assetPeriod) {
    const normalized = symbol.trim().toUpperCase();
    if (!normalized || !connected) return;
    const id = ++assetRequest.current;
    setDetails({}); setTicker(normalized); setDetail(true);
    setOrderReview(false); setOrderResult(''); setError('');
    void fetchAssetHistory(normalized, chartPeriod);
    const path = encodeURIComponent(normalized);
    void request<Quote>(`/market/quote/${path}`, token).then(quote => {
      if (id === assetRequest.current) setQuotes(previous => ({...previous, [normalized]: quote}));
    }).catch(() => {});
    void request<AssetDetails>(`/market/details/${path}`, token).then(company => {
      if (id === assetRequest.current) setDetails(company);
    }).catch(() => {});
  }

  async function searchAssets(event: FormEvent) {
    event.preventDefault(); if (!connected || !assetSearch.trim()) return;
    setBusy(true); setError('');
    try { const result = await request<{results: TickerResult[]}>(`/market/search?q=${encodeURIComponent(assetSearch.trim())}`, token); setAssetResults(result.results); }
    catch (cause) { setError(cause instanceof Error ? cause.message : 'Stock and ETF search failed'); setAssetResults([]); }
    finally { setBusy(false); }
  }

  function loadAssetPeriod(value: string) {
    setAssetPeriod(value);
    void fetchAssetHistory(ticker, value);
  }

  async function searchFilings(event: FormEvent) {
    event.preventDefault(); if (!connected) return;
    setBusy(true); setError('');
    try {
      const params = new URLSearchParams();
      if (ticker.trim()) params.set('ticker', ticker.trim().toUpperCase());
      if (search.trim()) params.set('q', search.trim());
      if (form) params.set('form', form);
      const result = await request<{filings: Filing[]}>(`/filings?${params}`, token);
      setFilings(result.filings);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Filing search failed'); }
    finally { setBusy(false); }
  }

  async function buildProposal(event: FormEvent) {
    event.preventDefault(); if (!connected) return;
    setBusy(true); setError(''); setProposalResult(null);
    try {
      const constraints = Object.fromEntries(Object.entries(proposalCaps).filter(([, value]) => value.trim()).map(([key, value]) => [key, value]));
      const result = await request<ProposalOutcome>('/proposals', token, {method: 'POST', body: JSON.stringify({tickers: proposalTickers.split(',').map(symbol => symbol.trim().toUpperCase()).filter(Boolean), constraints, session_id: proposalSession})});
      setProposalSession(result.session_id); setProposalResult(result);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Portfolio proposal failed'); }
    finally { setBusy(false); }
  }

  async function runAgentPaper(intent = agentIntent) {
    if (!connected || (!agentConfirmed && !intent)) return;
    const run = intent ?? {symbol: agentSymbol.trim().toUpperCase(), prompt: agentPrompt.trim(), decision_key: crypto.randomUUID(), confirm_paper_only: true as const};
    if (!run.prompt || !run.symbol) return;
    setAgentIntent(run); setBusy(true); setError(''); setAgentResult('');
    try {
      const result = await request<{mode: string; order?: {state: string; status?: string; symbol: string; side: string; quantity: number; limit_price: string; duplicate: boolean}}>('/agent/paper-run', token, {method: 'POST', body: JSON.stringify(run)});
      setAgentResult(result.order ? `${result.order.duplicate ? 'Existing ' : ''}${result.order.state} · ${result.order.side} ${result.order.quantity} ${result.order.symbol} · ${result.order.status ?? 'status pending'} · limit ${money(result.order.limit_price)}` : 'Phil returned no eligible paper order.');
      if (result.order?.state !== 'unknown') setAgentIntent(null);
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Agent paper run failed. Retry uses the same decision key.'); }
    finally { setBusy(false); setAgentConfirmed(false); }
  }

  async function submitOrder() {
    if (!connected || !orderKey) return;
    setBusy(true); setError('');
    try {
      const result = await request<{order?: {client_order_id: string; state: string; status?: string; limit_price: string; duplicate: boolean}}>('/orders/paper', token, {method: 'POST', body: JSON.stringify({symbol: ticker, side: orderSide, quantity: Number(quantity), decision_key: orderKey})});
      setOrderResult(result.order ? `${result.order.duplicate ? 'Existing ' : ''}paper order ${result.order.state} · ${result.order.status ?? 'status pending'} · limit ${money(result.order.limit_price)}` : 'No order was submitted.');
      setOrderReview(false);
      if (result.order?.state !== 'unknown') setOrderKey('');
      try { await loadAccount(); } catch { setError('Order response received; account refresh failed. Refresh before placing another order.'); }
    } catch (cause) { setError(cause instanceof Error ? cause.message : 'Paper order was not submitted'); }
    finally { setBusy(false); }
  }

  const activeQuote = quotes[ticker];
  const firstAssetPrice = bars[0]?.close;
  const lastAssetPrice = bars.at(-1)?.close;
  const assetChange = bars.length >= 2 && firstAssetPrice > 0 ? lastAssetPrice! - firstAssetPrice : undefined;
  const assetChangePercent = assetChange == null ? undefined : assetChange / firstAssetPrice;
  const activeHolding = portfolio?.positions.find(position => position.symbol === ticker);
  const latest = history?.points.at(-1);
  const first = history?.points[0];
  const periodChange = history && history.points.length > 1 && latest && first ? Number(latest.equity) - Number(first.equity) : undefined;
  const periodPercent = periodChange != null && latest && first && Number(first.equity) ? Number(latest.equity) / Number(first.equity) - 1 : undefined;
  const performanceBars = history?.points.map(point => ({date: new Date(point.timestamp * 1000).toISOString(), close: point.equity})) ?? [];

  return <VStack as="main" gap={4} className="app-shell">
    <header className="topbar">
      <a className="brand" href="#investing" onClick={() => {setTab('investing'); setDetail(false);}} aria-label="The Monroe Fund home"><img className="brand-logo" src="/monroe-fund-logo.png" alt=""/><p><strong>MONROE</strong><small>INVESTMENT RESEARCH</small></p></a>
      <nav aria-label="Main navigation"><TabList value={tab} onChange={value => {setTab(value); setDetail(false);}}><Tab value="investing" label="Investing"/><Tab value="search" label="Search"/><Tab value="filings" label="SEC filings"/><Tab value="strategies" label="Strategies"/></TabList></nav>
      <form className="access-form" onSubmit={connect}>{!localConnect && <TextInput label="API bearer token" isLabelHidden type="password" value={token} onChange={setToken} placeholder="Operator API token" autoComplete="off"/>}<Button label={connected ? 'Refresh' : 'Connect'} type="submit" variant="primary" isLoading={busy}/></form>
    </header>

    <VStack as="section" gap={4} className="page-content">
      <header className="page-heading"><VStack gap={1}><Text type="label" color="secondary">THE MONROE FUND / {tab.toUpperCase()}</Text><Heading level={1}>{detail ? ticker : tab === 'investing' ? 'Investing' : tab === 'search' ? 'Search stocks & ETFs' : tab === 'filings' ? 'SEC filings' : 'Strategies'}</Heading></VStack><Text type="supporting" color="secondary">{connected ? `Connected · ${portfolio?.account.environment ?? 'API'}${apiHealth ? ` · service ${apiHealth}` : ''}` : 'Connect to view current data'}</Text></header>
      {error && <p role="alert" className="error-message">{error}</p>}
      {!connected && !localConnect && <Card variant="muted" padding={3}><Text>Enter your API token to load your account, current market data, filings, and research tools. The token stays in this browser tab.</Text></Card>}

      {tab === 'investing' && !detail && <VStack gap={4}>
        {portfolio && <>
          <Card padding={4} className="performance-card"><VStack gap={3}>
            <Text type="label" color="secondary">TOTAL ACCOUNT VALUE</Text><Heading level={1}>{money(portfolio.account.equity, portfolio.account.currency)}</Heading>
            <Text className={periodChange == null ? '' : periodChange >= 0 ? 'gain' : 'loss'}>{periodChange == null ? 'Period change —' : `${periodChange >= 0 ? '+' : ''}${money(periodChange, portfolio.account.currency)} (${pct(periodPercent)})`} · {period}</Text>
            <PriceChart bars={performanceBars} pending={historyPending} error={historyError} empty="No account history for this period."/>
            <nav className="period-picker" aria-label="Performance period">{periods.map(value => <button className={period === value ? 'period-active' : ''} key={value} onClick={() => void loadPeriod(value)}>{value}</button>)}</nav>
          </VStack></Card>
          <Grid columns={{minWidth: 220, max: 4, repeat: 'fit'}} gap={3}><Card padding={3}><Text type="label" color="secondary">BUYING POWER</Text><Heading level={2}>{money(portfolio.account.buying_power, portfolio.account.currency)}</Heading></Card><Card padding={3}><Text type="label" color="secondary">CASH</Text><Heading level={2}>{money(portfolio.account.cash, portfolio.account.currency)}</Heading></Card><Card padding={3}><Text type="label" color="secondary">OPEN POSITIONS</Text><Heading level={2}>{portfolio.positions.length}</Heading></Card><Card padding={3}><Text type="label" color="secondary">GROSS EXPOSURE</Text><Heading level={2}>{money(portfolio.exposure?.gross_notional, portfolio.account.currency)}</Heading></Card></Grid>
          <Card padding={4}><VStack gap={2}><Heading level={2}>Your investments</Heading>{portfolio.positions.map(position => <button className="asset-row" key={position.symbol} onClick={() => void openAsset(position.symbol)}><strong className="asset-symbol">{position.symbol}<small>{position.quantity} shares</small></strong><strong>{money(position.market_value, portfolio.account.currency)}<small className={Number(position.unrealized_pl) >= 0 ? 'gain' : 'loss'}>{money(position.unrealized_pl, portfolio.account.currency)}</small></strong><strong className="asset-price">{money(quotes[position.symbol]?.price)}<small>Market price</small></strong></button>)}{portfolio.positions.length === 0 && <Text color="secondary">No open positions yet. Browse stocks and ETFs below.</Text>}</VStack></Card>
          {portfolio.exposure && <Card padding={4}><VStack gap={2}><Heading level={2}>Portfolio exposure</Heading>{Object.entries(portfolio.exposure.name_weights).map(([symbol, weight]) => <article className="position-row" key={symbol}><strong>{symbol}</strong><Text>{pct(weight)} of equity</Text></article>)}</VStack></Card>}
          <Card padding={4}><VStack gap={2}><Heading level={2}>Recent broker orders</Heading>{orders.slice(0, 20).map(order => <article className="filing-row" key={order.external_order_id}><strong>{order.side?.toUpperCase()} {order.symbol}</strong><Text>{order.quantity ?? '—'} shares{order.filled_quantity ? ` · ${order.filled_quantity} filled` : ''}</Text><Text>{order.status.replaceAll('_', ' ')}</Text><Text>{order.filled_avg_price ? `Avg ${money(order.filled_avg_price)}` : order.type ?? 'Order'}</Text></article>)}{orders.length === 0 && <Text color="secondary">No recent broker orders.</Text>}</VStack></Card>
        </>}
        <Card padding={4}><VStack gap={2}><Heading level={2}>Stocks & ETFs</Heading><Text type="supporting" color="secondary">Select an asset to view its chart and place a paper order.</Text>{watchlist.map(symbol => {const quote = quotes[symbol]; return <button className="asset-row" key={symbol} onClick={() => void openAsset(symbol)}><strong className="asset-symbol">{symbol}<small>{['SPY','VOO','QQQ'].includes(symbol) ? 'ETF' : 'Equity'}</small></strong><strong>{quote ? money(quote.price) : '—'}<small className={quote ? quote.change >= 0 ? 'gain' : 'loss' : ''}>{quote ? `${quote.change >= 0 ? '+' : ''}${quote.percent_change.toFixed(2)}%` : 'Quote unavailable'}</small></strong><strong className="asset-price">{quote ? new Date(quote.as_of).toLocaleTimeString() : '—'}<small>Finnhub quote</small></strong></button>;})}</VStack></Card>
        <Text type="supporting" color="secondary">Prices may be delayed. Account performance is provided by Alpaca. Research is informational.</Text>
      </VStack>}

      {tab === 'investing' && detail && <VStack gap={4}>
        <Button label="← Back to investing" variant="secondary" onClick={() => setDetail(false)}/>
        <Card padding={4} className="chart-panel"><VStack gap={3}><header className="instrument-header"><VStack gap={1}><Text type="label" color="secondary">{details.name ?? ticker} · {details.primary_exchange ?? details.market ?? 'MARKET DATA'}</Text><Heading level={2}>{money(activeQuote?.price)}</Heading></VStack><Text className={assetChange == null ? '' : assetChange >= 0 ? 'gain' : 'loss'}>{assetChange == null ? 'Period change —' : `${assetChange >= 0 ? '+' : ''}${money(assetChange)} (${pct(assetChangePercent)})`} · {assetPeriod}</Text></header><nav className="period-picker" aria-label="Price chart period">{periods.map(value => <button className={assetPeriod === value ? 'period-active' : ''} key={value} aria-pressed={assetPeriod === value} onClick={() => void loadAssetPeriod(value)}>{value}</button>)}</nav><PriceChart key={`${ticker}-${assetPeriod}`} bars={bars} pending={assetHistoryPending} error={assetHistoryError}/><footer className="chart-footer"><Text type="supporting" color="secondary">{bars.length > 0 && `${bars[0].date} — ${bars.at(-1)?.date} · Massive ${assetPeriod === '1D' ? '5-minute' : assetPeriod === 'ALL' ? 'weekly' : 'daily'} bars`}</Text><Text type="supporting" color="secondary">Quote · {activeQuote ? new Date(activeQuote.as_of).toLocaleString() : '—'}</Text></footer></VStack></Card>
        <Grid columns={{minWidth: 180, max: 4, repeat: 'fit'}} gap={3}><Card padding={3}><Text type="label" color="secondary">SHARES HELD</Text><Heading level={3}>{activeHolding?.quantity ?? '0'}</Heading></Card><Card padding={3}><Text type="label" color="secondary">MARKET VALUE</Text><Heading level={3}>{money(activeHolding?.market_value)}</Heading></Card><Card padding={3}><Text type="label" color="secondary">AVERAGE COST</Text><Heading level={3}>{activeHolding && Number(activeHolding.quantity) ? money(Number(activeHolding.cost_basis) / Number(activeHolding.quantity)) : '—'}</Heading></Card><Card padding={3}><Text type="label" color="secondary">DAY RANGE</Text><Heading level={3}>{money(activeQuote?.low)} – {money(activeQuote?.high)}</Heading></Card></Grid>
        {details.description && <Card padding={4}><VStack gap={2}><Heading level={3}>About {details.name ?? ticker}</Heading><Text>{details.description}</Text><Text type="supporting" color="secondary">{details.type ?? 'Security'}{details.homepage_url ? ` · ${details.homepage_url}` : ''}</Text></VStack></Card>}
        <Card padding={4}><VStack gap={3}><Heading level={2}>Paper order</Heading><Text type="supporting" color="secondary">Whole-share limit order at the current quote. Submission is paper-only and subject to account risk controls and market hours.</Text><form className="order-form" onSubmit={event => {event.preventDefault(); setOrderSide(orderSide); setOrderKey(crypto.randomUUID()); setOrderReview(true); setOrderResult('');}}><nav className="side-toggle" aria-label="Order side"><button type="button" disabled={orderReview} className={orderSide === 'buy' ? 'period-active' : ''} onClick={() => setOrderSide('buy')}>Buy</button><button type="button" disabled={orderReview} className={orderSide === 'sell' ? 'period-active' : ''} onClick={() => setOrderSide('sell')}>Sell</button></nav><label className="native-field">Whole shares<input type="number" disabled={orderReview} value={quantity} onChange={event => setQuantity(event.target.value)} min="1" step="1" max={orderSide === 'sell' ? activeHolding?.quantity ?? '0' : '1000000'}/></label><Text>Estimated value · {money(Number(quantity) * (activeQuote?.price ?? 0))}</Text><Button label="Review paper order" type="submit" variant="primary" isDisabled={!activeQuote || !connected || !Number.isInteger(Number(quantity)) || Number(quantity) < 1 || Number(quantity) > 1000000 || (orderSide === 'sell' && Number(quantity) > Number(activeHolding?.quantity ?? 0))}/></form>{orderReview && <section className="order-review"><Text>Confirm {orderSide} {quantity} {ticker} at an estimated {money(activeQuote?.price)} per share? The broker rechecks quote freshness, cash, risk limits, and market hours.</Text><Button label="Confirm paper order" onClick={() => void submitOrder()} variant="primary" isLoading={busy}/><Button label="Cancel" variant="secondary" onClick={() => setOrderReview(false)}/></section>}{orderResult && <p role="status" className="order-result">{orderResult}{orderKey && <Button label="Check same order status" variant="secondary" onClick={() => void submitOrder()} isLoading={busy}/>}</p>}</VStack></Card>
      </VStack>}

      {tab === 'search' && <VStack gap={4}><Card padding={4}><VStack gap={3}><Heading level={2}>Find a stock or ETF</Heading><Text type="supporting" color="secondary">Search by ticker or company name across active US listings.</Text><form className="filing-search" onSubmit={searchAssets}><TextInput label="Ticker or company name" value={assetSearch} onChange={setAssetSearch} placeholder="NVDA or NVIDIA"/><Button label="Search" type="submit" variant="primary" isLoading={busy} isDisabled={!connected || !assetSearch.trim()}/></form></VStack></Card><Card padding={4}><VStack gap={2}><Heading level={2}>Results</Heading>{assetResults.map(result => <button className="asset-row" key={result.ticker} onClick={() => {setTab('investing'); void openAsset(result.ticker);}}><strong className="asset-symbol">{result.ticker}<small>{result.type ?? 'Security'}</small></strong><strong>{result.name ?? result.ticker}<small>{result.primary_exchange ?? result.market ?? 'US listing'}</small></strong><strong className="asset-price">View asset<small>Chart and paper order</small></strong></button>)}{connected && assetResults.length === 0 && <Text color="secondary">Enter a ticker or company name to search.</Text>}</VStack></Card></VStack>}

      {tab === 'filings' && <VStack gap={4}><Card padding={4}><VStack gap={3}><Heading level={2}>Search SEC filings</Heading><form className="filing-search" onSubmit={searchFilings}><TextInput label="Ticker" value={ticker} onChange={setTicker} placeholder="NVDA"/><TextInput label="Keyword (optional)" value={search} onChange={setSearch} placeholder="Revenue, risk factors…"/><label className="form-label">Form type<select value={form} onChange={event => setForm(event.target.value)}><option value="">All forms</option><option value="10-K">10-K</option><option value="10-Q">10-Q</option><option value="8-K">8-K</option><option value="4">Form 4</option><option value="13F-HR">13F-HR</option></select></label><Button label="Search filings" type="submit" variant="primary" isLoading={busy} isDisabled={!connected}/></form></VStack></Card><Card padding={4}><VStack gap={2}><Heading level={2}>Filing results</Heading>{filings.map((filing, index) => <article className="filing-row" key={`${filing.form}-${filing.filing_date}-${index}`}><strong>{filing.form}</strong><time>{filing.filing_date}</time><Text color="secondary">{filing.report_date ? `Period ${filing.report_date}` : ''}</Text>{filing.url && <a href={filing.url} target="_blank" rel="noreferrer">Open SEC filing ↗</a>}{filing.snippet && <Text color="secondary">{filing.snippet}</Text>}</article>)}{connected && !filings.length && <Text color="secondary">Search by ticker to load filing history.</Text>}</VStack></Card></VStack>}

      <StrategyReplay visible={tab === 'strategies'} token={token} connected={connected} busy={busy}
        setBusy={setBusy} setError={setError}>
        {tab === 'strategies' && (
        <Card padding={4}><VStack gap={3}>
          <Heading level={2}>Agent portfolio workflow</Heading>
          <Text>Choose proposal-only research or explicitly opt in to one agent-directed paper run. No live trading is available.</Text>
          <nav className="period-picker" aria-label="Agent workflow mode"><button className={agentMode === 'proposal' ? 'period-active' : ''} onClick={() => setAgentMode('proposal')}>Proposal only</button><button className={agentMode === 'execute' ? 'period-active' : ''} onClick={() => setAgentMode('execute')}>Agent paper execution</button></nav>
          {agentMode === 'proposal' ? <>
            <Text type="supporting" color="secondary">The research agent proposes target weights; the API validates them against current account holdings and the limits below. This mode never submits an order.</Text>
            <form className="proposal-form" onSubmit={buildProposal}>
              <TextInput label="Symbols (up to 10)" value={proposalTickers} onChange={setProposalTickers} placeholder="NVDA, AAPL"/>
              <Grid columns={{minWidth: 180, max: 3, repeat: 'fit'}} gap={2}>
                {([['max_name_weight', 'Max name weight'], ['max_sector_weight', 'Max sector weight'], ['max_order_notional', 'Max order value ($)'], ['max_gross_notional', 'Max gross exposure ($)'], ['max_drawdown', 'Max drawdown']] as const).map(([key, label]) => <label className="native-field" key={key}>{label}<input type="number" min="0" step="any" max={key.includes('weight') || key === 'max_drawdown' ? '1' : undefined} value={proposalCaps[key]} onChange={event => setProposalCaps(previous => ({...previous, [key]: event.target.value}))}/></label>)}
              </Grid>
              <Text type="supporting" color="secondary">Fractions use 0–1 (for example 0.25 = 25%). Leave a limit blank to use the configured backend controls.</Text>
              <Button label="Generate validated proposal" type="submit" variant="primary" isLoading={busy} isDisabled={!connected}/>
            </form>
            {proposalResult && <VStack gap={3} className="proposal-results"><Heading level={3}>Portfolio proposal</Heading><Text type="supporting" color="secondary">Validated against account snapshot · {new Date(proposalResult.portfolio_retrieved_at).toLocaleString()}</Text>
              {proposalResult.breaches.length > 0 && <section className="error-message"><strong>Risk limit findings</strong>{proposalResult.breaches.map((item, index) => <p key={`${item.limit}-${index}`}>{item.limit}: {item.actual} exceeds {item.maximum}{item.subject ? ` · ${item.subject}` : ''}</p>)}</section>}
              {proposalResult.proposals.map(target => {return <article className="proposal-row" key={target.symbol}><strong>{target.symbol}</strong><strong>{pct(target.target_weight)} target</strong><Text>Confidence {pct(target.confidence)}</Text><Text>{target.rationale}</Text><Text type="supporting" color="secondary">Evidence {target.evidence.accessions.join(', ')} · quote {proposalResult.quotes.find(item => item.symbol === target.symbol)?.status ?? 'unknown'}</Text><Button label={`Open ${target.symbol} paper ticket`} variant="secondary" onClick={() => {setTicker(target.symbol); setOrderSide('buy'); setQuantity('1'); setTab('investing'); void openAsset(target.symbol);}}/></article>;})}
              {proposalResult.proposals.length === 0 && <Text color="secondary">No target weights were proposed for these symbols.</Text>}
            </VStack>}
          </> : <>
            <Text type="supporting" color="secondary">Phil will research your selected company and may submit at most one paper limit order. The server enforces Alpaca paper endpoint, regular market hours, fresh quote, cash, holdings, risk caps, and a durable idempotency key.</Text>
            <form className="agent-run-form" onSubmit={event => {event.preventDefault(); void runAgentPaper();}}>
              <TextInput label="Selected symbol" value={agentSymbol} onChange={setAgentSymbol} placeholder="NVDA"/>
              <label className="native-field">Research instructions<textarea value={agentPrompt} onChange={event => setAgentPrompt(event.target.value)} maxLength={4000} rows={4}/></label>
              <label className="confirm-paper"><input type="checkbox" checked={agentConfirmed} onChange={event => setAgentConfirmed(event.target.checked)}/> I confirm this one run may submit at most one order to the Alpaca paper account only.</label>
              <Button label={agentIntent ? 'Retry same paper run' : 'Run agent in paper mode'} type="submit" variant="primary" isLoading={busy} isDisabled={!connected || !agentConfirmed || !agentSymbol.trim() || !agentPrompt.trim()}/>
            </form>
            {agentResult && <p role="status" className="order-result">{agentResult}{agentIntent && <Button label="Check same run status" variant="secondary" onClick={() => void runAgentPaper(agentIntent)} isLoading={busy}/>}</p>}
          </>}
        </VStack></Card>
        )}
      </StrategyReplay>
    </VStack>

    <PhilChat phil={phil} connected={connected} busy={busy}/>
    <footer className="site-footer"><Text type="supporting" color="secondary">Investing information is provided for research. Paper orders are subject to backend risk controls. No live order route is available.</Text></footer>
  </VStack>;
}
