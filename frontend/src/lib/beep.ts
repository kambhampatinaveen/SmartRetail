/** Subtle Web Audio feedback for barcode scan errors / successes. */
export function playTone(kind: "success" | "error"): void {
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = kind === "error" ? "square" : "sine";
    osc.frequency.value = kind === "error" ? 220 : 880;
    gain.gain.value = 0.05;
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start();
    window.setTimeout(() => {
      osc.stop();
      void ctx.close();
    }, kind === "error" ? 180 : 90);
  } catch {
    // Ignore browsers blocking AudioContext before interaction
  }
}
