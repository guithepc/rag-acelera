// Synthesized mechanical keyboard (Web Audio, no samples): plastic tick, body thock
// (resonant noise), case resonance and key return. Three switches; Enter plays a bigger
// key with a stabilizer.
const STORAGE_KEY = "sound";

export const PRESETS = {
  creamy: {
    volume: 0.9,
    jitter: 0.06,
    brightness: 6500,
    layers: [
      { noise: true, freq: 2600, q: 1, duration: 0.012, gain: 2.2 },
      { noise: true, freq: 320, q: 3.5, duration: 0.045, gain: 2.3, low: true },
      { noise: true, freq: 1150, q: 5, duration: 0.026, gain: 1.8, low: true },
      { freq: 170, duration: 0.04, gain: 0.28, low: true },
      { noise: true, release: true, delay: 0.07, freq: 2100, q: 1.4, duration: 0.007, gain: 0.3 },
    ],
  },
  thock: {
    volume: 0.9,
    jitter: 0.05,
    brightness: 4200,
    layers: [
      { noise: true, freq: 1900, q: 0.9, duration: 0.012, gain: 1.5 },
      { noise: true, freq: 230, q: 4, duration: 0.06, gain: 3, low: true },
      { noise: true, freq: 620, q: 6, duration: 0.035, gain: 1.3, low: true },
      { freq: 130, duration: 0.05, gain: 0.35, low: true },
      { noise: true, release: true, delay: 0.08, freq: 1500, q: 1.2, duration: 0.008, gain: 0.22 },
    ],
  },
  clicky: {
    volume: 0.8,
    jitter: 0.07,
    brightness: 11000,
    layers: [
      { noise: true, freq: 4000, q: 2.4, duration: 0.006, gain: 1.2 },
      { noise: true, delay: 0.0045, freq: 5600, q: 3, duration: 0.005, gain: 1.2 },
      { noise: true, freq: 420, q: 3, duration: 0.035, gain: 2.8, low: true },
      { noise: true, freq: 1500, q: 7, duration: 0.02, gain: 0.9, low: true },
      { noise: true, release: true, delay: 0.055, freq: 3900, q: 2.2, duration: 0.005, gain: 0.8 },
    ],
  },
};

let context = null;
let whiteNoise = null;
let preset = PRESETS.creamy;
let enabled = readPreference();

function readPreference() {
  try {
    return localStorage.getItem(STORAGE_KEY) !== "off";
  } catch {
    return true;
  }
}

export function soundEnabled() {
  return enabled;
}

export function toggleSound() {
  enabled = !enabled;
  try {
    localStorage.setItem(STORAGE_KEY, enabled ? "on" : "off");
  } catch {}
  return enabled;
}

export function usePreset(name) {
  preset = PRESETS[name] ?? PRESETS.creamy;
}

export function playSend() {
  if (enabled) keystroke(preset, { force: 1.25, pitch: 0.72, length: 1.5, stabilizer: true });
}

export function playTyping() {
  if (enabled) keystroke(preset, { force: 0.45 });
}

export function keystroke(p, { force = 1, pitch = 1, length = 1, stabilizer = false } = {}) {
  const c = audio();
  const t = c.currentTime + 0.003;
  const detune = 1 + (Math.random() * 2 - 1) * p.jitter;

  const output = c.createGain();
  output.gain.value = p.volume * force * (0.88 + Math.random() * 0.24);
  const lowpass = c.createBiquadFilter();
  lowpass.type = "lowpass";
  lowpass.frequency.value = p.brightness;
  lowpass.Q.value = 0.5;
  output.connect(lowpass).connect(c.destination);

  for (const layer of p.layers) {
    const delay = layer.release
      ? layer.delay * length + Math.random() * 0.018
      : (layer.delay ?? 0);
    const tuned = {
      ...layer,
      freq: layer.freq * detune * (layer.low ? pitch : 1),
      duration: layer.duration * (layer.low ? length : 1),
    };
    (layer.noise ? noiseBurst : tone)(c, output, t + delay, tuned);
    if (stabilizer && layer.noise && !layer.release && !layer.low) {
      noiseBurst(c, output, t + 0.012, { ...tuned, freq: tuned.freq * 0.8, gain: tuned.gain * 0.5 });
    }
  }
}

function audio() {
  context ??= new AudioContext();
  if (context.state === "suspended") context.resume();
  if (!whiteNoise) {
    const samples = context.sampleRate;
    whiteNoise = context.createBuffer(1, samples, context.sampleRate);
    const data = whiteNoise.getChannelData(0);
    for (let i = 0; i < samples; i++) data[i] = Math.random() * 2 - 1;
  }
  return context;
}

function noiseBurst(c, destination, start, { freq, q, duration, gain }) {
  const source = c.createBufferSource();
  source.buffer = whiteNoise;
  const band = c.createBiquadFilter();
  band.type = "bandpass";
  band.frequency.value = freq;
  band.Q.value = q;
  const envelope = c.createGain();
  envelope.gain.setValueAtTime(0.0001, start);
  envelope.gain.exponentialRampToValueAtTime(gain, start + 0.0006);
  envelope.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  source.connect(band).connect(envelope).connect(destination);
  source.start(start, Math.random() * 0.9);
  source.stop(start + duration + 0.01);
}

function tone(c, destination, start, { freq, duration, gain }) {
  const oscillator = c.createOscillator();
  oscillator.type = "sine";
  oscillator.frequency.setValueAtTime(freq * 1.12, start);
  oscillator.frequency.exponentialRampToValueAtTime(freq, start + 0.008);
  const envelope = c.createGain();
  envelope.gain.setValueAtTime(0.0001, start);
  envelope.gain.exponentialRampToValueAtTime(gain, start + 0.0015);
  envelope.gain.exponentialRampToValueAtTime(0.0001, start + duration);
  oscillator.connect(envelope).connect(destination);
  oscillator.start(start);
  oscillator.stop(start + duration + 0.01);
}
