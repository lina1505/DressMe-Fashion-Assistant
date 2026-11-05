// Microphone recorder with automatic end-of-speech detection.
//   const rec = useVoiceRecorder({ onRecorded(blob), onProblem(kind) })
//   rec.recording (bool) · rec.level (0..1, for a meter) · rec.toggle() · rec.cancel() · rec.supported
// Stops by itself ~1.6 s after the user stops talking, after 30 s, or after 8 s of silence (then onProblem('no_speech')).
// onProblem kinds: 'denied' (permission refused) | 'no_mic' | 'no_speech' | 'unsupported'.
import { useCallback, useEffect, useRef, useState } from 'react';
import { MAX_RECORDING_MS } from '../services/voice';

const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];   // webm: Chrome/Firefox/Edge, mp4: Safari
const SILENCE_AFTER_SPEECH_MS = 1600;
const NO_SPEECH_TIMEOUT_MS = 8000;

export default function useVoiceRecorder({ onRecorded, onProblem }) {
  const supported = typeof navigator !== 'undefined' && !!navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== 'undefined';
  const [recording, setRecording] = useState(false);
  const [level, setLevel] = useState(0);
  const session = useRef(null);
  const callbacks = useRef({ onRecorded, onProblem });
  callbacks.current = { onRecorded, onProblem };

  const teardown = useCallback(() => {
    const s = session.current;
    session.current = null;
    if (!s) return;
    clearInterval(s.meter); clearTimeout(s.maxTimer);
    s.stream.getTracks().forEach(track => track.stop());
    s.audioContext?.close().catch(() => {});
    setRecording(false); setLevel(0);
  }, []);

  const finish = useCallback((send) => {
    const s = session.current;
    if (!s || s.finishing) return;
    s.finishing = true; s.send = send;
    if (s.recorder.state !== 'inactive') s.recorder.stop(); else teardown();
  }, [teardown]);

  const start = useCallback(async () => {
    if (!supported) { callbacks.current.onProblem?.('unsupported'); return; }
    if (session.current) return;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    } catch (error) {
      callbacks.current.onProblem?.(error?.name === 'NotFoundError' ? 'no_mic' : 'denied');
      return;
    }
    const mimeType = MIME_CANDIDATES.find(type => MediaRecorder.isTypeSupported?.(type)) || '';
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
    const s = { stream, recorder, chunks: [], finishing: false, send: true, heardSpeech: false, startedAt: Date.now(), lastVoiceAt: Date.now(), floor: 0, samples: 0 };
    session.current = s;
    recorder.ondataavailable = event => { if (event.data?.size) s.chunks.push(event.data); };
    recorder.onstop = () => {
      const blob = new Blob(s.chunks, { type: recorder.mimeType || mimeType || 'audio/webm' });
      const send = s.send, heard = s.heardSpeech;
      teardown();
      if (!send) return;
      if (!heard || blob.size < 1500) callbacks.current.onProblem?.('no_speech'); else callbacks.current.onRecorded?.(blob);
    };

    // Voice-activity detection: RMS of the mic signal against a noise floor learned during the first 400 ms.
    try {
      const audioContext = new (window.AudioContext || window.webkitAudioContext)();
      const analyser = audioContext.createAnalyser();
      analyser.fftSize = 1024;
      audioContext.createMediaStreamSource(stream).connect(analyser);
      s.audioContext = audioContext;
      const buffer = new Float32Array(analyser.fftSize);
      s.meter = setInterval(() => {
        analyser.getFloatTimeDomainData(buffer);
        let sum = 0; for (let i = 0; i < buffer.length; i += 1) sum += buffer[i] * buffer[i];
        const rms = Math.sqrt(sum / buffer.length);
        const now = Date.now();
        setLevel(Math.min(1, rms * 8));
        if (now - s.startedAt < 400) { s.floor = (s.floor * s.samples + rms) / (s.samples + 1); s.samples += 1; return; }
        if (rms > Math.max(0.015, s.floor * 3)) { s.heardSpeech = true; s.lastVoiceAt = now; }
        if (s.heardSpeech && now - s.lastVoiceAt > SILENCE_AFTER_SPEECH_MS) finish(true);
        else if (!s.heardSpeech && now - s.startedAt > NO_SPEECH_TIMEOUT_MS) finish(true);      // -> onProblem('no_speech')
      }, 100);
    } catch {
      s.heardSpeech = true;          // no analyser available: the user must tap to stop, and we cannot tell silence from speech
    }
    s.maxTimer = setTimeout(() => finish(true), MAX_RECORDING_MS);
    recorder.start(250);
    setRecording(true);
  }, [supported, finish, teardown]);

  const toggle = useCallback(() => (session.current ? finish(true) : start()), [start, finish]);
  const cancel = useCallback(() => finish(false), [finish]);
  useEffect(() => () => { const s = session.current; if (s) { s.send = false; s.finishing = true; try { s.recorder.stop(); } catch { /* ignore */ } teardown(); } }, [teardown]);

  return { supported, recording, level, toggle, cancel };
}
