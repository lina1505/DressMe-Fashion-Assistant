/**
 * DressMe original dress-up sound effects, made with Web Audio.
 * No sound files, external services, libraries or commercial audio samples.
 * An AudioContext is created only after a user gesture, and closed on teardown.
 */
export function createMagicAudio() {
  let ctx = null;
  let bus = null;
  let master = null;
  let noiseBuffer = null;
  let previousAt = 0;
  let previousKind = '';

  function setup() {
    if (ctx && ctx.state !== 'closed') return;
    const AudioContext = window.AudioContext || window.webkitAudioContext;
    if (!AudioContext) return;
    ctx = new AudioContext();

    bus = ctx.createGain();
    const compressor = ctx.createDynamicsCompressor();
    compressor.threshold.value = -20;
    compressor.knee.value = 16;
    compressor.ratio.value = 3;
    compressor.attack.value = 0.004;
    compressor.release.value = 0.14;
    master = ctx.createGain();
    bus.connect(compressor);
    compressor.connect(master);
    master.connect(ctx.destination);

    // Short, quiet sparkle echo; no long reverb or background loop.
    const echo = ctx.createDelay(0.4);
    echo.delayTime.value = 0.13;
    const feedback = ctx.createGain();
    feedback.gain.value = 0.12;
    const wet = ctx.createGain();
    wet.gain.value = 0.14;
    bus.connect(echo);
    echo.connect(wet);
    wet.connect(compressor);
    echo.connect(feedback);
    feedback.connect(echo);

    const sampleCount = Math.ceil(ctx.sampleRate * 0.65);
    noiseBuffer = ctx.createBuffer(1, sampleCount, ctx.sampleRate);
    const samples = noiseBuffer.getChannelData(0);
    let seed = 0x4d455353; // deterministic white-noise texture
    for (let i = 0; i < samples.length; i++) {
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      samples[i] = ((seed / 4294967296) * 2 - 1) * 0.8;
    }
  }

  function tone(at, frequency, duration, {
    type = 'sine', peak = 0.12, attack = 0.008,
    endFrequency, bendAt = 0.18,
  } = {}) {
    const oscillator = ctx.createOscillator();
    const volume = ctx.createGain();
    oscillator.type = type;
    oscillator.frequency.setValueAtTime(Math.max(40, frequency), at);
    if (endFrequency) oscillator.frequency.exponentialRampToValueAtTime(Math.max(40, endFrequency), at + duration * bendAt);
    volume.gain.setValueAtTime(0.00001, at);
    volume.gain.exponentialRampToValueAtTime(Math.max(0.0001, peak), at + Math.min(attack, duration * 0.3));
    volume.gain.exponentialRampToValueAtTime(0.00001, at + duration);
    oscillator.connect(volume);
    volume.connect(bus);
    oscillator.start(at);
    oscillator.stop(at + duration + 0.015);
    oscillator.onended = () => { oscillator.disconnect(); volume.disconnect(); };
  }

  // A tiny bell is more charming than a single sine-wave beep.
  function bell(at, pitch, duration, strength = 1, softness = false) {
    const gain = softness ? 0.77 : 1;
    tone(at, pitch, duration, { peak: 0.15 * strength * gain, attack: 0.004 });
    tone(at, pitch * 2.01, duration * 0.50, { peak: 0.035 * strength * gain, attack: 0.002 });
    tone(at, pitch * 3.93, duration * 0.31, { peak: 0.012 * strength * gain, attack: 0.002 });
  }

  function airy(at, duration, fromHz, toHz, strength = 0.045, softness = false) {
    if (!noiseBuffer) return;
    const source = ctx.createBufferSource();
    const filter = ctx.createBiquadFilter();
    const envelope = ctx.createGain();
    source.buffer = noiseBuffer;
    filter.type = 'bandpass';
    filter.Q.value = 0.82;
    filter.frequency.setValueAtTime(fromHz, at);
    filter.frequency.exponentialRampToValueAtTime(Math.max(60, toHz), at + duration);
    envelope.gain.setValueAtTime(0.00001, at);
    envelope.gain.linearRampToValueAtTime(strength * (softness ? 0.45 : 1), at + Math.min(0.034, duration / 3));
    envelope.gain.exponentialRampToValueAtTime(0.00001, at + duration);
    source.connect(filter);
    filter.connect(envelope);
    envelope.connect(bus);
    source.start(at, 0, Math.min(duration + 0.02, 0.65));
    source.onended = () => { source.disconnect(); filter.disconnect(); envelope.disconnect(); };
  }

  function play(kind = 'tap', options = {}) {
    try {
      setup();
      if (!ctx) return;
      if (ctx.state === 'suspended') void ctx.resume().catch(() => {});
      const soft = options.style === 'soft';
      const level = Math.max(0, Math.min(1, Number(options.volume ?? 0.55)));
      if (!level) return;
      master.gain.setTargetAtTime(0.48 * level, ctx.currentTime, 0.012);

      // Prevent overwhelming the user with rapid repeated sounds.
      const stamp = performance.now();
      if (kind === previousKind && stamp - previousAt < (kind === 'tap' ? 80 : 145)) return;
      previousKind = kind;
      previousAt = stamp;
      const t = ctx.currentTime + 0.009;
      const pitch = soft ? 0.94 : 1;

      switch (kind) {
        case 'win': // Favorite: a tiny win, bright like a dress-up-game reward.
        case 'heart':
          tone(t, 540 * pitch, 0.11, { type: 'triangle', peak: 0.07, endFrequency: 750 * pitch });
          bell(t + 0.045, 880 * pitch, 0.34, 0.72, soft);
          bell(t + 0.155, 1174.7 * pitch, 0.42, 0.92, soft);
          bell(t + 0.262, 1568 * pitch, 0.39, 0.52, soft);
          airy(t + 0.13, 0.17, 2400, 5200, 0.022, soft);
          break;
        case 'navigate': // Page-to-page: flowing magic/swoosh, not an ordinary button click.
          airy(t, 0.44, 480, 4700, 0.13, soft);
          tone(t, 330 * pitch, 0.30, { type: 'triangle', peak: 0.060, endFrequency: 730 * pitch, bendAt: .78 });
          bell(t + 0.15, 784 * pitch, 0.36, 0.43, soft);
          bell(t + 0.265, 1174.7 * pitch, 0.42, 0.50, soft);
          break;
        case 'generate': // User starts VTO: an ascending magical charging sound.
          airy(t, 0.47, 750, 6900, 0.085, soft);
          tone(t, 300 * pitch, 0.38, { type: 'sine', peak: 0.065, endFrequency: 780 * pitch, bendAt: .9 });
          bell(t + 0.16, 659.25 * pitch, 0.41, .56, soft);
          bell(t + 0.305, 987.77 * pitch, 0.43, .51, soft);
          break;
        case 'polaroid': // Carousel: short paper glide and tiny mechanical photo-click.
        case 'swish':
          airy(t, 0.23, 3800, 760, 0.16, soft);
          tone(t + 0.02, 245 * pitch, 0.10, {type: 'triangle', peak: 0.055, endFrequency: 165 * pitch});
          tone(t + 0.13, 1260 * pitch, 0.055, {type: 'square', peak: 0.025, endFrequency: 810 * pitch});
          airy(t + 0.125, .075, 2400, 640, .035, soft);
          break;
        case 'wear': // A satisfying wardrobe-stamp with a soft sparkle.
          airy(t, 0.085, 2400, 530, 0.12, soft);
          tone(t, 270 * pitch, 0.16, { type: 'triangle', peak: 0.13, endFrequency: 150 * pitch });
          bell(t + 0.09, 659 * pitch, 0.29, 0.53, soft);
          break;
        case 'select': // The Save dialog opened; NOT a successful-save sound.
          tone(t, 500 * pitch, 0.11, { peak: 0.08, endFrequency: 710 * pitch });
          bell(t + 0.065, 880 * pitch, 0.25, 0.47, soft);
          break;
        case 'save': // Success-only: magical four-note dress-up sparkle.
          airy(t, 0.39, 1300, 7100, 0.07, soft);
          [[659, 0, .45, .76], [831, .095, .48, .72],
            [988, .205, .55, .85], [1318, .34, .72, 1.0]].forEach(([f, d, len, amp]) =>
            bell(t + d, f * pitch, len, amp, soft));
          break;
        case 'reveal': // Finished VTO: a little whoosh and a soft tada.
          airy(t, 0.32, 900, 6100, 0.085, soft);
          bell(t + 0.10, 659 * pitch, 0.40, .65, soft);
          bell(t + 0.24, 988 * pitch, 0.56, .92, soft);
          bell(t + 0.36, 1318 * pitch, 0.65, .64, soft);
          break;
        case 'discard':
          airy(t, 0.18, 1700, 440, 0.075, soft);
          tone(t, 450 * pitch, .13, { peak: .055, endFrequency: 290 * pitch });
          break;
        case 'click':
        case 'tap':
        default: // Quick tactile candy-click: very short, not a musical beep.
          tone(t, 900 * pitch, .050, { type: 'triangle', peak: .11, endFrequency: 480 * pitch, bendAt: .6 });
          tone(t + .006, 260 * pitch, .050, { type: 'sine', peak: .05, endFrequency: 175 * pitch });
          airy(t, .028, 2700, 1150, .035, soft);
          break;
      }
    } catch {
      // Decorative audio should never interrupt the app or its API requests.
    }
  }

  async function close() {
    const old = ctx;
    ctx = null;
    bus = null;
    master = null;
    noiseBuffer = null;
    if (old && old.state !== 'closed') {
      try { await old.close(); } catch { /* Browser may already have closed it. */ }
    }
  }

  return { play, close };
}
