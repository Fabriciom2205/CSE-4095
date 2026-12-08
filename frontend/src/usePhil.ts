import {useEffect, useRef, useState} from 'react';
import {request} from './apiClient';
import researchCue from './phil-research-cue.wav';
import {requestTranscript} from './philVoice';
import {streamResearch, type Citation, type ResearchVisual} from './researchStream';

export type ChatMessage = {
  id: string;
  role: 'user' | 'phil';
  text: string;
  citations?: Citation[];
  visuals?: ResearchVisual[];
  dataApis?: string[];
};

const maxAudioBytes = 4 * 1024 * 1024;

type Options = {token: string; connected: boolean; busy: boolean; setBusy: (value: boolean) => void};

export function usePhilConversation({token, connected, busy, setBusy}: Options, planFeedback = false) {
  const [question, setQuestion] = useState('');
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const sessionId = useRef<string | undefined>(undefined);
  const [chatError, setChatError] = useState('');
  const [askingPhil, setAskingPhil] = useState(false);
  const sending = useRef(false);

  async function send(prompt: string) {
    if (!prompt || !connected || busy || sending.current) return;
    sending.current = true;
    const id = crypto.randomUUID();
    const promptId = `${id}-user`;
    setQuestion('');
    setAskingPhil(true);
    setBusy(true);
    setChatError('');
    setMessages(previous => [...previous,
      {id: promptId, role: 'user', text: prompt},
      {id, role: 'phil', text: ''},
    ]);
    const update = (fields: Partial<ChatMessage>) => {
      setMessages(previous => previous.map(message => message.id === id ? {...message, ...fields} : message));
    };
    let cue: HTMLAudioElement | undefined;
    try {
      if (!planFeedback) {
        cue = new Audio(researchCue);
        void cue.play().catch(() => {});
      }
      let answer = '';
      const result = await streamResearch(token, prompt, sessionId.current, delta => {
        answer += delta;
        update({text: answer});
      }, planFeedback);
      sessionId.current = result.session_id;
      update({text: result.answer, citations: result.citations, visuals: result.visuals, dataApis: result.data_apis});
    } catch (cause) {
      setMessages(previous => previous.filter(message => message.id !== id && message.id !== promptId));
      setQuestion(prompt);
      setChatError(cause instanceof Error ? cause.message : 'Phil could not complete that request');
    } finally {
      cue?.pause();
      sending.current = false;
      setAskingPhil(false);
      setBusy(false);
    }
  }

  function reset() {
    if (sending.current) return;
    sessionId.current = undefined;
    setMessages([]);
    setQuestion('');
    setChatError('');
  }

  return {question, setQuestion, messages, askingPhil, chatError, setChatError, send, reset};
}

export function usePhil(options: Options) {
  const {token} = options;
  const conversation = usePhilConversation(options);
  const {setQuestion, setChatError} = conversation;
  const [chatOpen, setChatOpen] = useState(false);
  const [chatMinimized, setChatMinimized] = useState(false);
  const [teaser, setTeaser] = useState(() => !sessionStorage.getItem('monroe-phil-seen'));
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [voiceStatus, setVoiceStatus] = useState('');
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const openingMic = useRef(false);

  useEffect(() => {
    if (!teaser) return;
    const timer = window.setTimeout(() => setTeaser(false), 5000);
    sessionStorage.setItem('monroe-phil-seen', '1');
    return () => window.clearTimeout(timer);
  }, [teaser]);

  async function transcribe(audio: Blob, mime: string) {
    setTranscribing(true); setVoiceStatus('Transcribing…'); setChatError('');
    try {
      const transcript = await requestTranscript(audio, mime, init =>
        request<{transcript: string}>('/research/transcribe', token, init));
      setQuestion(transcript); setVoiceStatus('Transcript ready. Review it, then send to Phil.');
    } catch (cause) { setVoiceStatus(''); setChatError(cause instanceof Error ? cause.message : 'Speech transcription failed'); }
    finally { setTranscribing(false); }
  }

  async function startRecording() {
    if (openingMic.current || recorderRef.current || transcribing) return;
    openingMic.current = true;
    setChatError(''); setVoiceStatus('');
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) throw new Error('Microphone recording is not supported in this browser');
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      streamRef.current = stream;
      const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find(type => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, mime ? {mimeType: mime} : undefined);
      recorderRef.current = recorder;
      const chunks: Blob[] = [];
      let bytes = 0;
      const release = () => {
        if (recorderRef.current !== recorder) return false;
        recorderRef.current = null;
        streamRef.current = null;
        stream.getTracks().forEach(track => track.stop());
        setRecording(false); setVoiceStatus('');
        return true;
      };
      recorder.ondataavailable = event => {
        if (!event.data.size) return;
        chunks.push(event.data);
        bytes += event.data.size;
        if (bytes > maxAudioBytes && recorder.state === 'recording') recorder.stop();
      };
      recorder.onerror = () => {
        if (release()) setChatError('Microphone recording failed. Please try again.');
      };
      recorder.onstop = () => {
        if (!release()) return;
        const audio = new Blob(chunks, {type: recorder.mimeType || chunks[0]?.type || mime});
        if (audio.size > maxAudioBytes) { setChatError('Recording exceeds the 4 MiB limit. Try a shorter question.'); return; }
        if (!audio.size) { setChatError('No audio was recorded. Try again.'); return; }
        void transcribe(audio, audio.type.split(';')[0]);
      };
      recorder.start(250);
      setRecording(true); setVoiceStatus('Listening… select stop when you are done.');
    } catch (cause) {
      streamRef.current?.getTracks().forEach(track => track.stop());
      streamRef.current = null;
      recorderRef.current = null;
      setChatError(cause instanceof Error ? cause.message : 'Microphone access is unavailable');
    } finally {
      openingMic.current = false;
    }
  }

  useEffect(() => () => {
    const recorder = recorderRef.current;
    recorderRef.current = null;
    if (recorder?.state === 'recording') recorder.stop();
    streamRef.current?.getTracks().forEach(track => track.stop());
  }, []);

  function open() {
    setChatOpen(true);
    setChatMinimized(false);
    setTeaser(false);
  }

  function close() {
    setChatOpen(false);
    setChatMinimized(false);
  }

  function toggleRecording() {
    if (!recording) void startRecording();
    else if (recorderRef.current?.state === 'recording') recorderRef.current.stop();
  }

  return {
    ...conversation, chatOpen, chatMinimized, teaser, recording, transcribing, voiceStatus,
    send: async (prompt: string) => {
      if (!recording && !transcribing) await conversation.send(prompt);
    },
    reset: () => {
      if (openingMic.current || recorderRef.current || recording || transcribing || conversation.askingPhil) return;
      conversation.reset();
      setVoiceStatus('');
    },
    open, close, toggleRecording,
    toggleMinimized: () => setChatMinimized(value => !value),
  };
}
