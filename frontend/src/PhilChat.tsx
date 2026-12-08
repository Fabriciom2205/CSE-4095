import {lazy, Suspense, useEffect, useState} from 'react';
import {Button} from '@astryxdesign/core/Button';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {VStack} from '@astryxdesign/core/VStack';
import {ResearchVisualCard} from './ResearchVisualCard';
import {safeHttpUrl} from './safeHttpUrl';
import type {ChatMessage, usePhil} from './usePhil';

const RichAnswer = lazy(() => import('./RichAnswer'));

const researchStatuses = [
  'Phil is researching…',
  'Phil is looking for relevant SEC figures…',
  'Phil is reviewing the available sources…',
  'Phil is working through your question…',
];

function ResearchStatus() {
  const [index, setIndex] = useState(0);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setIndex(current => (current + 1) % researchStatuses.length);
    }, 4500);
    return () => window.clearInterval(timer);
  }, []);

  return <Text type="supporting" color="secondary">{researchStatuses[index]}</Text>;
}

export function PhilMessage({message}: {message: ChatMessage}) {
  const visuals = message.visuals ?? [];
  const priceCharts = visuals.filter(visual => visual.statement === 'stock_price');
  const statementVisuals = visuals.filter(visual => visual.statement !== 'stock_price');
  const plainText = <p className="phil-plain-text">{message.text}</p>;

  return <article className={`phil-bubble ${message.role === 'user' ? 'phil-prompt' : 'phil-reply'}`}>
    {priceCharts.map((visual, index) => <ResearchVisualCard key={`${visual.symbol}-${index}`} visual={visual}/>)}
    {message.role === 'user' ? plainText : message.text && (
      <Suspense fallback={plainText}><RichAnswer text={message.text}/></Suspense>
    )}
    {statementVisuals.map((visual, index) => (
      <ResearchVisualCard key={`${visual.symbol}-${visual.statement}-${index}`} visual={visual}/>
    ))}
    {message.citations?.map((citation, index) => {
      const label = [citation.headline, citation.source, citation.as_of, citation.accession].filter(Boolean).join(' · ');
      const url = safeHttpUrl(citation.url);
      return <p key={`${citation.url}-${index}`} className="chat-citation">
        {url ? <a href={url} target="_blank" rel="noreferrer">{label}</a> : label}
      </p>;
    })}
    {message.dataApis && <p className="chat-citation">
      <strong>Data APIs called</strong> · {message.dataApis.length ? message.dataApis.join(', ') : 'None this turn'}
    </p>}
  </article>;
}

export function PhilChat({phil, connected, busy}: {
  phil: ReturnType<typeof usePhil>;
  connected: boolean;
  busy: boolean;
}) {
  if (!phil.chatOpen) {
    return <>
      <button className="phil-launcher" onClick={phil.open} aria-label="Open Phil chat">P</button>
      {phil.teaser && <button className="phil-teaser" onClick={phil.open}>
        Need a hand? Ask Phil <strong aria-hidden="true">×</strong>
      </button>}
    </>;
  }

  const composerDisabled = !connected || busy || phil.transcribing;
  return <aside className={`phil-chat ${phil.chatMinimized ? 'is-minimized' : ''}`} aria-label="Chat with Phil">
    <VStack gap={0} className="phil-shell">
      <header className="phil-header">
        <strong className="phil-avatar" aria-hidden="true">P</strong>
        <VStack gap={0}>
          <strong>Phil</strong>
          <Text type="supporting" color="secondary">Monroe research agent</Text>
        </VStack>
        <i className={connected ? 'phil-online' : 'phil-offline'} aria-label={connected ? 'Connected' : 'Not connected'}/>
        {!phil.chatMinimized && <Button label="New chat" variant="ghost" onClick={phil.reset}
          isDisabled={phil.askingPhil || phil.recording || phil.transcribing
            || !(phil.messages.length || phil.question || phil.chatError)}/>}
        <Button label={phil.chatMinimized ? 'Restore' : 'Minimize'} variant="ghost" onClick={phil.toggleMinimized}/>
        <Button label="Close" variant="ghost" onClick={phil.close}/>
      </header>
      <section className="phil-messages" aria-live="polite" aria-label="Conversation">
        {phil.messages.length === 0 && (
          <article className="phil-bubble phil-reply">Hi, I’m Phil. Ask me about a company, its filings, or what’s moving the market.</article>
        )}
        {phil.messages.map(message => <PhilMessage key={message.id} message={message}/>)}
        {phil.askingPhil && !phil.chatMinimized && <ResearchStatus/>}
        {phil.chatError && <p className="chat-error" role="alert">{phil.chatError}</p>}
      </section>
      <form className="phil-composer" onSubmit={event => {
        event.preventDefault();
        void phil.send(phil.question.trim());
      }}>
        <TextInput label="Message Phil" isLabelHidden value={phil.question} onChange={phil.setQuestion}
          placeholder="Ask Phil anything…" isDisabled={composerDisabled}/>
        <Button label={phil.recording ? 'Stop recording' : 'Record question'}
          variant={phil.recording ? 'destructive' : 'secondary'} isDisabled={composerDisabled}
          onClick={phil.toggleRecording}/>
        <Button label="Send" type="submit" variant="primary" isLoading={phil.askingPhil}
          isDisabled={composerDisabled || phil.recording || !phil.question.trim()}/>
      </form>
      {phil.voiceStatus && <Text type="supporting" color="secondary" className="voice-status">{phil.voiceStatus}</Text>}
      <Text type="supporting" color="secondary" className="phil-disclaimer">Voice transcripts are shown for review before sending.</Text>
    </VStack>
  </aside>;
}
