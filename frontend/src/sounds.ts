const cues = {
  round: [392, 523, 659],
  result: [523, 784],
  ready: [588, 440],
  hurry: [440],
  album: [440, 554, 659, 880],
};

export function gameSounds() {
  let context: AudioContext | undefined;
  let output: GainNode | undefined;
  return {
    async enable() {
      if (!window.AudioContext) return;
      if (!context) {
        context = new AudioContext();
        output = context.createGain();
        output.connect(context.destination);
      }
      if (output) output.gain.value = 1;
      if (context.state !== 'running') await context.resume();
    },
    mute() {
      if (output) output.gain.value = 0;
    },
    play(cue: keyof typeof cues) {
      if (!context || context.state !== 'running' || !output) return;
      const audio = context;
      const bus = output;
      cues[cue].forEach((frequency, index) => {
        const start = audio.currentTime + index * .085;
        const tone = audio.createOscillator();
        const volume = audio.createGain();
        tone.type = 'triangle';
        tone.frequency.value = frequency;
        volume.gain.setValueAtTime(.001, start);
        volume.gain.exponentialRampToValueAtTime(.09, start + .018);
        volume.gain.exponentialRampToValueAtTime(.001, start + .15);
        tone.connect(volume);
        volume.connect(bus);
        tone.start(start);
        tone.stop(start + .16);
        tone.onended = () => { tone.disconnect(); volume.disconnect(); };
      });
    },
    close() {
      if (context) return context.close();
    },
  };
}
