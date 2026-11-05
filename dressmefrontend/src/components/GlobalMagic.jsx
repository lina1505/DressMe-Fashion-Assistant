import { useCallback, useEffect, useRef, useState } from 'react';
import { Sparkles, Volume2, VolumeX, WandSparkles, X } from 'lucide-react';
import './GlobalMagic.css';

// Entirely optional, client-side effects. No API requests or changes to DressMe data.
const KEY = 'dressme.magic.v1';

function savedSettings() {
  let stored = {};
  try { stored = JSON.parse(window.localStorage.getItem(KEY) || '{}') || {}; } catch { /* Private mode, blocked storage, etc. */ }
  const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;
  return {
    visuals: typeof stored.visuals === 'boolean' ? stored.visuals : !reduceMotion,
    sounds: typeof stored.sounds === 'boolean' ? stored.sounds : false,
  };
}

function classifyAction(element) {
  const label = [element.getAttribute('aria-label'), element.getAttribute('title'), element.textContent]
    .filter(Boolean).join(' ').toLowerCase();
  if (/save the look|saved look|save outfit|saved successfully/.test(label)) return 'save';
  if (/favorit|like|love this|heart|♡|♥/.test(label)) return 'heart';
  if (/try.on|generate|my mirror|next|previous|change photo/.test(label)) return 'swish';
  return 'tap';
}

export default function GlobalMagic() {
  const [settings, setSettings] = useState(savedSettings);
  const [open, setOpen] = useState(false);
  const audioRef = useRef(null);
  const particlesRef = useRef(new Set());
  const lastMoveRef = useRef({ x: 0, y: 0, time: 0 });
  const [reducedMotion, setReducedMotion] = useState(() =>
    window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  );

  useEffect(() => {
    try { window.localStorage.setItem(KEY, JSON.stringify(settings)); } catch { /* harmless */ }
  }, [settings]);

  useEffect(() => {
    const media = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!media) return undefined;
    const update = () => setReducedMotion(media.matches);
    media.addEventListener?.('change', update);
    return () => media.removeEventListener?.('change', update);
  }, []);

  // All sound effects are synthesized locally. No audio files, no copyrighted music.
  const sound = useCallback((kind) => {
    if (!settings.sounds) return;
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!AudioContext) return;
      let ctx = audioRef.current;
      if (!ctx) { ctx = new AudioContext(); audioRef.current = ctx; }
      if (ctx.state === 'suspended') void ctx.resume().catch(() => {});
      const notes = kind === 'heart' ? [[659, 0, .12], [880, .085, .17]]
        : kind === 'save' ? [[523, 0, .15], [659, .08, .18], [784, .16, .25]]
          : kind === 'swish' ? [[430, 0, .095], [600, .055, .11]]
            : [[630, 0, .085]];
      const now = ctx.currentTime;
      for (const [frequency, delay, duration] of notes) {
        const oscillator = ctx.createOscillator();
        const envelope = ctx.createGain();
        oscillator.type = kind === 'tap' ? 'triangle' : 'sine';
        oscillator.frequency.setValueAtTime(frequency, now + delay);
        if (kind === 'swish') oscillator.frequency.exponentialRampToValueAtTime(frequency * 1.28, now + delay + duration);
        const peak = kind === 'tap' ? 0.025 : 0.032;
        envelope.gain.setValueAtTime(0.0001, now + delay);
        envelope.gain.exponentialRampToValueAtTime(peak, now + delay + .012);
        envelope.gain.exponentialRampToValueAtTime(0.0001, now + delay + duration);
        oscillator.connect(envelope);
        envelope.connect(ctx.destination);
        oscillator.start(now + delay);
        oscillator.stop(now + delay + duration + .025);
        oscillator.onended = () => { oscillator.disconnect(); envelope.disconnect(); };
      }
    } catch { /* Audio is an enhancement: never block the interface. */ }
  }, [settings.sounds]);

  const particle = useCallback((x, y, kind = 'star', dx = 0, dy = -25) => {
    const node = document.createElement('span');
    node.className = `dm-magic-particle dm-magic-particle--${kind}`;
    node.textContent = kind === 'heart' ? '♡' : kind === 'tiny' ? '✧' : '✦';
    node.style.left = `${x}px`;
    node.style.top = `${y}px`;
    node.style.setProperty('--dm-magic-dx', `${dx}px`);
    node.style.setProperty('--dm-magic-dy', `${dy}px`);
    node.style.setProperty('--dm-magic-rotate', `${(Math.random() * 100 - 50).toFixed(0)}deg`);
    document.body.appendChild(node);
    particlesRef.current.add(node);
    const remove = () => { node.remove(); particlesRef.current.delete(node); };
    node.addEventListener('animationend', remove, { once: true });
    window.setTimeout(remove, 1000);
  }, []);

  const burst = useCallback((x, y, kind = 'tap') => {
    for (let i = 0; i < (kind === 'save' ? 10 : 7); i += 1) {
      const angle = (2 * Math.PI * i) / (kind === 'save' ? 10 : 7) - Math.PI / 2;
      const distance = 20 + Math.random() * 37;
      const type = kind === 'heart' && i % 2 === 0 ? 'heart' : i % 3 === 0 ? 'tiny' : 'star';
      particle(x, y, type, Math.cos(angle) * distance, Math.sin(angle) * distance);
    }
  }, [particle]);

  useEffect(() => {
    function onMove(event) {
      if (!settings.visuals || reducedMotion || event.pointerType !== 'mouse') return;
      if (event.target instanceof Element && event.target.closest('.dm-magic-dock, input, textarea, [contenteditable="true"]')) return;
      const { x, y, time } = lastMoveRef.current;
      const now = performance.now();
      if (now - time < 95 || Math.hypot(event.clientX - x, event.clientY - y) < 24) return;
      lastMoveRef.current = { x: event.clientX, y: event.clientY, time: now };
      particle(event.clientX + 7, event.clientY + 6, Math.random() < .24 ? 'heart' : 'tiny', (Math.random() - .5) * 24, -20 - Math.random() * 19);
    }
    function onClick(event) {
      if (!(event.target instanceof Element)) return;
      if (event.target.closest('.dm-magic-dock, input, textarea, select, [contenteditable="true"]')) return;
      const action = event.target.closest('button, a, [role="button"]');
      if (action?.matches(':disabled, [aria-disabled="true"]')) return;
      const type = action ? classifyAction(action) : 'tap';
      if (settings.visuals && !reducedMotion) burst(event.clientX, event.clientY, type);
      if (action) sound(type);
    }
    document.addEventListener('pointermove', onMove, { passive: true });
    document.addEventListener('click', onClick);
    return () => {
      document.removeEventListener('pointermove', onMove);
      document.removeEventListener('click', onClick);
    };
  }, [settings.visuals, reducedMotion, particle, burst, sound]);

  // Other modules may optionally trigger a celebratory reveal after a successful API call.
  useEffect(() => {
    const onMagic = event => {
      const detail = event.detail || {};
      const type = detail.kind || 'save';
      if (settings.visuals && !reducedMotion) burst(detail.x ?? window.innerWidth / 2, detail.y ?? window.innerHeight / 2, type);
      sound(type);
    };
    window.addEventListener('dressme:magic', onMagic);
    return () => window.removeEventListener('dressme:magic', onMagic);
  }, [settings.visuals, reducedMotion, burst, sound]);

  useEffect(() => () => {
    particlesRef.current.forEach(element => element.remove());
    particlesRef.current.clear();
    if (audioRef.current) void audioRef.current.close().catch(() => {});
  }, []);

  const update = (key, value) => setSettings(prev => ({ ...prev, [key]: value }));
  const toggleSound = () => {
    const next = !settings.sounds;
    update('sounds', next);
    // The next ordinary click will play a sound. No surprise autoplay.
  };

  return <div className="dm-magic-dock">
    {open && <section className="dm-magic-panel" aria-label="DressMe Magic preferences">
      <div className="dm-magic-panel-header">
        <span><WandSparkles size={17}/> DressMe Magic ♡</span>
        <button type="button" onClick={() => setOpen(false)} aria-label="Close magic settings"><X size={17}/></button>
      </div>
      <p>Little sparkles and gentle game sounds.</p>
      <label className="dm-magic-switch-row">
        <span><Sparkles size={17}/> Magic cursor & clicks</span>
        <input type="checkbox" checked={settings.visuals} onChange={e => update('visuals', e.target.checked)}/>
      </label>
      <label className="dm-magic-switch-row">
        <span>{settings.sounds ? <Volume2 size={17}/> : <VolumeX size={17}/>} Click sounds</span>
        <input type="checkbox" checked={settings.sounds} onChange={toggleSound}/>
      </label>
      {reducedMotion && <small>Reduced-motion preference detected: visual effects are paused.</small>}
      <small>No soundtrack plays automatically.</small>
    </section>}
    <button type="button" className="dm-magic-open" onClick={() => setOpen(value => !value)}
      title="DressMe Magic" aria-label="DressMe Magic settings" aria-expanded={open}>
      <Sparkles size={17} strokeWidth={1.8}/><span>Magic</span>
    </button>
  </div>;
}
