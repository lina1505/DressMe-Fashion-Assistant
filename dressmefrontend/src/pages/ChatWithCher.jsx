import React, { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  ArrowLeft, ArrowRight, Check, ChevronDown, Expand, Heart, Loader2, Mic,
  Minimize2, Paperclip, PhoneOff, Send, Sparkles, Square, ThumbsDown, ThumbsUp, Volume2, VolumeX,
  RefreshCw, Shirt, X, Play
} from 'lucide-react';
import './ChatWithCher.css';
import '../components/ChatVoice.css';
import ChatCard from '../components/ChatCards';
import { useAuth } from '../contexts/AuthContext';
import { MAX_IMAGE_BYTES, chatErrorMessage, loadChat, resetChat, saveChat, sendChatMessage } from '../services/chat';
import { sendFeedback } from '../services/metrics';
import { SILENT_WAV, browserSpeak, fetchSpeech, stopBrowserSpeech, transcribeAudio } from '../services/voice';
import useVoiceRecorder from '../services/useVoiceRecorder';

// Assets are stored in src/assets and bundled by Vite.
import background from '../assets/appel.png';
import VIDEO_INTRO from '../assets/vid1.mp4';
import VIDEO_TALKING from '../assets/vid3.mp4';
import VIDEO_LISTENING from '../assets/vid2.mp4';

const GREETING = {
  id: 'greeting', role: 'cher', time: '',
  text: "Hi darling! ✨ I'm Cher. Ask me what to wear, whether a piece is worth buying, or send me a photo or a link and I'll tell you honestly.",
};
const URL_RE = /https?:\/\/[^\s<>"']+/i;
const nowTime = () => new Date().toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });
// Talking clip is 6s: scale the "speaking" time with the length of the answer (2.5s – 6s).
const speakMs = text => Math.min(6000, Math.max(2500, 1200 + (text || '').length * 30));

export default function ChatWithCher() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const initial = user?.name?.slice(0, 1)?.toUpperCase() || '♡';
  const stored = useRef(loadChat()).current;
  const sessionRef = useRef(stored.sessionId);
  const [callState, setCallState] = useState('connecting'); // connecting | connected | ended
  const [mode, setMode] = useState('intro'); // intro | credits | listening | talking
  const [messages, setMessages] = useState(stored.messages.length ? stored.messages : [GREETING]);
  const [draft, setDraft] = useState('');
  // soundOn: Cher reads EVERY reply aloud. Off: she answers aloud only when you spoke to her (and any reply can be replayed with its speaker button).
  const [soundOn, setSoundOn] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);
  const [sttLang, setSttLang] = useState(() => { try { return localStorage.getItem('dressme.cher.sttlang') || ''; } catch { return ''; } });
  const [minimized, setMinimized] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [attachment, setAttachment] = useState(null); // File | null
  const [notice, setNotice] = useState('');
  const [responding, setResponding] = useState(false);
  const [videoFailed, setVideoFailed] = useState(false);
  const [chatExpanded, setChatExpanded] = useState(false);
  const scrollRef = useRef(null);
  const inputRef = useRef(null);
  const introVideoRef = useRef(null);
  const listeningVideoRef = useRef(null);
  const talkingVideoRef = useRef(null);
  const fadeTimerRef = useRef(null);
  const speakingEndTimerRef = useRef(null);
  const modeRef = useRef('intro');
  const [visibleVideo, setVisibleVideo] = useState('intro');
  const [brandTransition, setBrandTransition] = useState(false);
  const [transitionGlow, setTransitionGlow] = useState(false);
  const uploadRef = useRef(null);
  const timers = useRef([]);
  const talkingTimer = useRef(null);
  const audioRef = useRef(null);          // one shared <audio>: unlocked by the first tap so replies can autoplay later (Safari / iOS)
  const speechCache = useRef(new Map());  // message id -> mp3 object URL (replay without a new request)
  const speakToken = useRef(0);
  const warnedFallback = useRef(false);


  const later = (callback, ms) => {
    const id = window.setTimeout(callback, ms);
    timers.current.push(id);
  };

  const changeMode = (next) => {
    modeRef.current = next;
    setMode(next);
  };

  const clearVideoTimers = () => {
    window.clearTimeout(fadeTimerRef.current);
    window.clearTimeout(speakingEndTimerRef.current);
  };

  useEffect(() => {
    later(() => setCallState('connected'), 2400);
    return () => {
      timers.current.forEach(window.clearTimeout);
      window.clearTimeout(talkingTimer.current);
      window.clearTimeout(fadeTimerRef.current);
      window.clearTimeout(speakingEndTimerRef.current);
      stopSpeaking();
      speechCache.current.forEach(url => URL.revokeObjectURL(url));
      speechCache.current.clear();
    };
  }, []);

  useEffect(() => { saveChat(sessionRef.current, messages.filter(m => m.id !== 'greeting')); }, [messages]);

  useEffect(() => {
    if (scrollRef.current) scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
  }, [messages, responding]);

  // The opening sequence plays once. The DressMe credits are NOT used for chat replies.
  useEffect(() => {
    if (callState !== 'connected') return;
    clearVideoTimers();
    setVideoFailed(false);
    setBrandTransition(false);
    setTransitionGlow(false);
    setVisibleVideo('intro');
    changeMode('intro');
    const intro = introVideoRef.current;
    intro?.pause();
    if (intro) {
      intro.currentTime = 0;
      intro.play().catch(() => setVideoFailed(true));
    }
    return clearVideoTimers;
  }, [callState]);

  function startListening({ reset = false } = {}) {
    clearVideoTimers();
    const listening = listeningVideoRef.current;
    const talking = talkingVideoRef.current;
    if (listening) {
      if (reset) listening.currentTime = 0;
      listening.play().catch(() => setVideoFailed(true));
    }
    setVisibleVideo('listening');
    setTransitionGlow(true);
    changeMode('listening');
    fadeTimerRef.current = window.setTimeout(() => {
      talking?.pause();
      setTransitionGlow(false);
    }, 380);
  }

  function finishIntro() {
    if (modeRef.current !== 'intro') return;
    changeMode('credits');
    setBrandTransition(true);
    const listening = listeningVideoRef.current;
    fadeTimerRef.current = window.setTimeout(() => {
      if (listening) {
        listening.currentTime = 0;
        listening.play().catch(() => setVideoFailed(true));
      }
      setVisibleVideo('listening');
    }, 2400);
    speakingEndTimerRef.current = window.setTimeout(() => {
      setBrandTransition(false);
      changeMode('listening');
    }, 6000);
  }

  // Smooth 350ms listening <-> talking crossfade. Talking is a 6s prototype clip.
  // Spoken replies pass a long duration and end through the audio's onended event (see speak()).
  function startTalking(durationMs = 6000) {
    if (callState !== 'connected' || modeRef.current === 'intro' || modeRef.current === 'credits') return;
    clearVideoTimers();
    const talking = talkingVideoRef.current;
    if (!talking) return;
    talking.pause();
    talking.currentTime = 0;
    talking.play().then(() => {
      setVisibleVideo('talking');
      setTransitionGlow(true);
      changeMode('talking');
      fadeTimerRef.current = window.setTimeout(() => setTransitionGlow(false), 380);
      speakingEndTimerRef.current = window.setTimeout(() => {
        if (modeRef.current === 'talking') startListening();
      }, durationMs);
    }).catch(() => setVideoFailed(true));
  }

  // ---------- voice ----------
  function unlockAudio() {
    if (!audioRef.current) audioRef.current = new Audio();
    const audio = audioRef.current;
    if (audio.dataset.unlocked) return;
    audio.dataset.unlocked = '1';
    audio.src = SILENT_WAV;
    audio.play().catch(() => { delete audio.dataset.unlocked; });
  }

  function stopSpeaking() {
    speakToken.current += 1;
    const audio = audioRef.current;
    if (audio) { audio.onended = null; audio.onerror = null; audio.pause(); }
    stopBrowserSpeech();
    setSpeakingId(null);
    if (modeRef.current === 'talking') startListening();
  }

  function whenSpeechEnds(token) {
    return () => { if (token !== speakToken.current) return; setSpeakingId(null); if (modeRef.current === 'talking') startListening(); };
  }

  async function speak(message) {
    if (!message?.text || callState !== 'connected') return;
    unlockAudio();
    const token = speakToken.current + 1;
    stopSpeaking();
    speakToken.current = token;
    setSpeakingId(message.id);
    try {
      let url = speechCache.current.get(message.id);
      if (!url) {
        url = URL.createObjectURL(await fetchSpeech(message.text, message.language || null));
        if (token !== speakToken.current) { URL.revokeObjectURL(url); return; }
        speechCache.current.set(message.id, url);
      }
      const audio = audioRef.current || (audioRef.current = new Audio());
      audio.onended = whenSpeechEnds(token);
      audio.onerror = whenSpeechEnds(token);
      audio.src = url;
      await audio.play();
      if (token === speakToken.current) startTalking(120000);   // the talking clip loops until the audio ends
    } catch (error) {
      if (token !== speakToken.current) return;
      if (browserSpeak(message.text, message.language, { onEnd: whenSpeechEnds(token) })) {
        if (!warnedFallback.current) { warnedFallback.current = true; setNotice('Cher’s voice is unavailable, so I am using your browser’s voice for now.'); }
        startTalking(120000);
      } else {
        setSpeakingId(null);
        setNotice(chatErrorMessage(error));
      }
    }
  }

  async function handleRecording(blob) {
    setTranscribing(true);
    try {
      const { text } = await transcribeAudio(blob, sttLang);
      if (!text) { setNotice('I didn’t catch that. Try again a bit closer to the mic?'); return; }
      const image = attachment;
      setAttachment(null);
      await respondTo(text, image, { viaVoice: true });
    } catch (error) {
      setNotice(chatErrorMessage(error));
    } finally {
      setTranscribing(false);
    }
  }

  const recorder = useVoiceRecorder({
    onRecorded: handleRecording,
    onProblem: kind => setNotice({
      denied: 'Microphone access is blocked. Allow it in your browser settings to talk to Cher.',
      no_mic: 'I can’t find a microphone on this device.',
      no_speech: 'I didn’t hear anything. Tap the mic and try again.',
      unsupported: 'Voice input isn’t supported by this browser. You can still type.',
    }[kind] || 'Voice input failed.'),
  });

  function toggleMic() {
    if (responding || transcribing || callState !== 'connected') return;
    unlockAudio();
    if (!recorder.recording) { stopSpeaking(); startListening(); }
    recorder.toggle();
  }

  function changeSttLang(value) {
    setSttLang(value);
    try { localStorage.setItem('dressme.cher.sttlang', value); } catch { /* ignore */ }
  }

  function appendMessage(role, text, extra = {}) {
    const message = { id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, role, text, time: nowTime(), ...extra };
    setMessages(previous => [...previous, message]);
    return message;
  }

  async function respondTo(text, image = null, { viaVoice = false } = {}) {
    if (responding || callState !== 'connected') return;
    stopSpeaking();
    appendMessage('user', text, image ? { attachName: image.name } : {});
    setResponding(true);
    if (modeRef.current === 'talking') startListening();
    try {
      const res = await sendChatMessage({ text, image, sessionId: sessionRef.current });
      sessionRef.current = res.session_id;
      const reply = appendMessage('cher', res.answer, { cards: res.cards || [], suggestions: res.suggestions || [], assumptions: res.assumptions || [], language: res.language || null, requestId: res.request_id || null });
      if (viaVoice || soundOn) speak(reply); else startTalking(speakMs(res.answer));
    } catch (error) {
      appendMessage('cher', chatErrorMessage(error), { error: true });
    } finally {
      setResponding(false);
    }
  }

  function pickAttachment(file) {
    if (!file) return;
    if (!file.type.startsWith('image/')) { setNotice('For now I can look at photos only (JPG, PNG or WebP).'); return; }
    if (file.size > MAX_IMAGE_BYTES) { setNotice('That photo is too big (8 MB max).'); return; }
    setAttachment(file);
  }

  function sendMessage(event) {
    event?.preventDefault();
    const text = draft.trim();
    if ((!text && !attachment) || responding) return;
    const image = attachment;
    setDraft(''); setAttachment(null);
    respondTo(text || 'What do you think of this piece?', image);
    inputRef.current?.focus();
  }

  async function rate(message, rating) {
    if (!message.requestId || message.rating) return;
    setMessages(previous => previous.map(m => (m.id === message.id ? { ...m, rating } : m)));
    if (!(await sendFeedback(message.requestId, rating))) setMessages(previous => previous.map(m => (m.id === message.id ? { ...m, rating: null } : m)));
  }

  function viewOutfit(card) {
    const ids = (card.mirror_item_ids || []).join(',');
    if (ids) navigate(`/mirror?items=${encodeURIComponent(ids)}`);
  }

  async function newChat() {
    if (responding) return;
    const id = sessionRef.current;
    stopSpeaking(); recorder.cancel();
    sessionRef.current = null;
    setMessages([GREETING]); setAttachment(null); setDraft('');
    await resetChat(id);
  }

  function endCall() {
    timers.current.forEach(window.clearTimeout);
    window.clearTimeout(talkingTimer.current);
    timers.current = [];
    recorder.cancel(); stopSpeaking();
    clearVideoTimers();
    [introVideoRef, listeningVideoRef, talkingVideoRef].forEach(ref => ref.current?.pause());
    setCallState('ended');
    setResponding(false);
    setBrandTransition(false);
    changeMode('listening');
  }

  function restartCall() {
    clearVideoTimers();
    setCallState('connecting');
    changeMode('intro');
    later(() => setCallState('connected'), 2200);
  }


  return (
    <main className={`cher-page ${minimized || chatExpanded ? 'cher-page-wide' : ''}`} style={{ backgroundImage: `url(${background})` }}>
      <nav className="cher-navbar" aria-label="Main navigation">
        <a className="cher-brand" href="/">Dress<span>Me</span><sup>✦</sup></a>
        <div className="cher-nav-links">
          <a href="/"><ArrowLeft size={17} /> Back home</a>
          <a href="/closet"><Shirt size={17} /> My Closet</a>
          <div className="cher-profile-wrap">
            <button className="cher-profile" onClick={() => setProfileOpen(value => !value)} aria-expanded={profileOpen}>
              <span className="cher-profile-avatar">{initial}</span><span>My profile</span><ChevronDown size={15} />
            </button>
            {profileOpen && <div className="cher-profile-menu"><a href="/profile">View profile</a><a href="/closet">My Closet</a></div>}
          </div>
        </div>
      </nav>

      <div className="cher-workspace">
        <section className="cher-chat" aria-label="Conversation with Cher">
          <header className="cher-chat-header">
            <div className="cher-header-identity">
              <div className="cher-mini-avatar"><video src={VIDEO_LISTENING} autoPlay loop muted playsInline preload="auto" aria-hidden="true" /></div>
              <div><h1>Chat with <em>Cher</em><span>✦</span></h1><p>YOUR AI STYLIST, OBVIOUSLY.</p></div>
            </div>
            <button className="cher-header-action" title="New chat" aria-label="New chat" onClick={newChat} disabled={responding}><RefreshCw size={18} /></button>
            <button className="cher-header-action" title={chatExpanded ? 'Restore layout' : 'Expand conversation'} aria-label={chatExpanded ? 'Restore layout' : 'Expand conversation'} onClick={() => { setChatExpanded(value => !value); setMinimized(value => !value); }}>
              {chatExpanded ? <Minimize2 size={19} /> : <Expand size={19} />}
            </button>
          </header>

          <div className="cher-messages" ref={scrollRef} role="log" aria-live="polite">
            {messages.map((message, index) => {
              const isLast = index === messages.length - 1;
              return (
                <div className={`cher-message-row ${message.role === 'user' ? 'cher-message-user' : 'cher-message-assistant'} ${message.error ? 'cher-error' : ''}`} key={message.id}>
                  {message.role === 'cher' && <div className="cher-message-avatar">C</div>}
                  <div className="cher-message-content">
                    <div className="cher-bubble">
                      <p dir="auto">{message.text}</p>
                      {message.attachName && <span className="cher-bubble-attach">📎 {message.attachName}</span>}
                      {message.time && <time>{message.time}</time>}
                      {message.role === 'cher' && message.requestId && !message.error && ['up', 'down'].map(value => (
                        <button key={value} type="button" className={`cher-replay ${message.rating === value ? 'is-playing' : ''}`} title={value === 'up' ? 'Good answer' : 'Bad answer'}
                          aria-label={value === 'up' ? 'Good answer' : 'Bad answer'} aria-pressed={message.rating === value} disabled={!!message.rating} onClick={() => rate(message, value)}>
                          {value === 'up' ? <ThumbsUp size={14} /> : <ThumbsDown size={14} />}
                        </button>
                      ))}
                      {message.role === 'cher' && !message.error && (
                        <button type="button" className={`cher-replay ${speakingId === message.id ? 'is-playing' : ''}`}
                          title={speakingId === message.id ? 'Stop' : 'Listen'} aria-label={speakingId === message.id ? 'Stop speaking' : 'Listen to this reply'}
                          onClick={() => (speakingId === message.id ? stopSpeaking() : speak(message))} disabled={callState !== 'connected'}>
                          {speakingId === message.id ? <Square size={14} /> : <Volume2 size={15} />}
                        </button>
                      )}
                    </div>
                    {message.assumptions?.length > 0 && <p className="cher-assumptions">I assumed: {message.assumptions.join(' · ')}</p>}
                    {message.cards?.map((card, i) => <ChatCard key={i} card={card} onViewOutfit={viewOutfit} />)}
                    {isLast && message.suggestions?.length > 0 && (
                      <div className="cher-suggestions">
                        {message.suggestions.map(label => <button key={label} onClick={() => respondTo(label)} disabled={responding || callState !== 'connected'}><RefreshCw size={14} /> {label}</button>)}
                      </div>
                    )}
                  </div>
                  {message.role === 'user' && <div className="cher-message-avatar cher-user-avatar">{initial}</div>}
                </div>
              );
            })}
            {responding && <div className="cher-typing"><span className="cher-message-avatar">C</span><div><i/><i/><i/></div></div>}
          </div>

          <form className="cher-composer" onSubmit={sendMessage}>
            {attachment && <div className="cher-attachment-chip">{attachment.name}<button type="button" onClick={() => setAttachment(null)} aria-label="Remove attachment"><X size={13}/></button></div>}
            {URL_RE.test(draft) && <div className="cher-link-chip"><Sparkles size={13} /> Link detected — I'll check that product for you.</div>}
            {recorder.recording && <div className="cher-voice-bar" role="status"><i /><span>Listening… I’ll send when you stop talking</span><span className="cher-voice-meter"><span style={{ width: `${Math.round(recorder.level * 100)}%` }} /></span><button type="button" onClick={recorder.cancel}>Cancel</button></div>}
            {transcribing && <div className="cher-voice-bar" role="status"><Loader2 size={14} className="spin" /><span>Understanding your voice…</span></div>}
            <div className="cher-composer-row">
              <input ref={uploadRef} type="file" hidden accept="image/*" onChange={event => { pickAttachment(event.target.files?.[0]); event.target.value = ''; }} />
              <button type="button" className="cher-composer-icon" title="Attach a photo" aria-label="Attach a photo" onClick={() => uploadRef.current?.click()}><Paperclip size={21}/></button>
              <input ref={inputRef} value={draft} onChange={event => setDraft(event.target.value)} dir="auto" placeholder="Message Cher..." aria-label="Message Cher" disabled={callState !== 'connected'} />
              <select className="cher-voice-lang" value={sttLang} onChange={event => changeSttLang(event.target.value)} aria-label="Spoken language" title="Language you speak (Auto detects it)">
                <option value="">Auto</option><option value="fr">FR</option><option value="ar">AR · تونسي</option><option value="en">EN</option>
              </select>
              <button type="button" className={`cher-composer-icon ${recorder.recording ? 'is-recording' : ''} ${transcribing ? 'is-busy' : ''}`} title={recorder.recording ? 'Stop and send' : 'Talk to Cher'} aria-label={recorder.recording ? 'Stop recording' : 'Talk to Cher'} aria-pressed={recorder.recording} disabled={responding || transcribing || callState !== 'connected'} onClick={toggleMic}>{recorder.recording ? <Square size={18}/> : <Mic size={20}/>}</button>
              <button type="submit" className="cher-send" aria-label="Send message" disabled={(!draft.trim() && !attachment) || responding || callState !== 'connected'}><Send size={21}/></button>
            </div>
          <p className="cher-privacy">Cher sees your item names and colours to answer. Your photos and identity are never shared with the AI provider. Voice messages are transcribed by Groq; spoken replies use Microsoft’s text-to-speech (reply text only).</p>
          </form>
        </section>

        <aside className={`cher-video-shell ${minimized ? 'cher-video-minimized' : ''}`} aria-label="Cher video call">
          <div className="cher-video-header">
            <span className="cher-call-status"><i className={callState === 'connected' ? 'is-online' : ''}/>{callState === 'connecting' ? 'Calling Cher...' : callState === 'ended' ? 'Call ended' : mode === 'intro' ? 'Connected · Cher is greeting you' : mode === 'credits' ? 'Connected · DressMe'  : mode === 'talking' ? 'Connected · Cher is speaking' : 'Connected · Cher is listening'}</span>
            <button title={minimized ? 'Restore video' : 'Minimize video'} aria-label={minimized ? 'Restore video' : 'Minimize video'} onClick={() => { setMinimized(value => !value); setChatExpanded(false); }}>{minimized ? <Expand size={16}/> : <Minimize2 size={16}/>}</button>
          </div>
          <div className="cher-video-frame">
            {callState === 'connected' && !videoFailed ? (
              <>
                                 <video ref={listeningVideoRef} className="cher-video-layer cher-listening-layer" style={{ opacity: visibleVideo === 'listening' ? 1 : 0 }} src={VIDEO_LISTENING} playsInline loop muted preload="auto" onError={() => setVideoFailed(true)} />
                 <video ref={talkingVideoRef} className="cher-video-layer cher-speaking-layer" style={{ opacity: visibleVideo === 'talking' ? 1 : 0 }} src={VIDEO_TALKING} playsInline loop muted preload="auto" onError={() => setVideoFailed(true)} />
                 <video ref={introVideoRef} className="cher-video-layer cher-intro-layer" style={{ opacity: visibleVideo === 'intro' ? 1 : 0, pointerEvents: 'none' }} src={VIDEO_INTRO} playsInline muted preload="auto" onEnded={finishIntro} onError={() => setVideoFailed(true)} />
                 <div className={`cher-transition-glow ${transitionGlow ? 'is-visible' : ''}`} aria-hidden="true" />
{brandTransition && <div className="cher-brand-interlude" aria-hidden="true"><div className="cher-brand-interlude-inner"><span className="cher-interlude-topline">THE DRESSME EXPERIENCE · 1995 EDITION</span><span className="cher-interlude-spark">✦</span><strong>Dress<span>Me</span></strong><span className="cher-interlude-rule"/><small>YOUR CLOSET. YOUR RULES.</small><em>As if you’d get dressed alone.</em><span className="cher-interlude-footer">CONNECTED TO YOUR PERSONAL STYLIST <span>✦</span></span></div></div>}
              </>
            ) : <div className="cher-video-poster" style={{ backgroundImage: `linear-gradient(130deg,#b77b58a0,#52352c70), url(${background})` }} />}
            {callState === 'connecting' && <div className="cher-call-overlay"><span className="cher-call-pulse">✦</span><h2>Calling Cher...</h2><p>Connecting to your personal stylist</p><span className="cher-call-dots"><i/><i/><i/></span></div>}
            {callState === 'ended' && <div className="cher-call-overlay"><Heart size={28} fill="currentColor"/><h2>Stay fabulous!</h2><p>Your call with Cher has ended.</p><button onClick={restartCall}><Play size={16}/> Call Cher again</button></div>}
            {callState === 'connected' && <div className="cher-call-controls">
              <button className={recorder.recording ? 'cher-control-off' : ''} title={recorder.recording ? 'Stop and send' : 'Talk to Cher'} aria-label={recorder.recording ? 'Stop recording' : 'Talk to Cher'} disabled={responding || transcribing} onClick={toggleMic}>{recorder.recording ? <Square size={19}/> : <Mic size={19}/>}</button>
              <button className={!soundOn ? 'cher-control-off' : ''} title={soundOn ? 'Cher reads every reply aloud' : 'Cher answers aloud only when you talk to her'} aria-label={soundOn ? 'Turn off spoken replies for typed messages' : 'Read every reply aloud'} onClick={() => { const next = !soundOn; setSoundOn(next); if (!next) stopSpeaking(); setNotice(next ? 'Cher will read every reply aloud.' : 'Cher will answer aloud only when you talk to her.'); }}>{soundOn ? <Volume2 size={19}/> : <VolumeX size={19}/>}</button>
              <button className="cher-end-call" title="End call" aria-label="End call" onClick={endCall}><PhoneOff size={19}/></button>
            </div>}
          </div>
        </aside>
      </div>
      {notice && <div className="cher-toast" role="status"><span>{notice}</span><button aria-label="Dismiss" onClick={() => setNotice('')}><X size={15}/></button></div>}
    </main>
  );
}
