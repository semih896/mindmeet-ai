/* MindMeet AI AudioWorkletProcessor — mono PCM 16-bit paket üretici */
class MindMeetPcmProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this._buffer = [];
    this._targetSamples = 16000; // ~1 sn @16kHz (veya örnekleme hızına göre paket)
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;
    const channel = input[0];
    let sumSq = 0;
    for (let i = 0; i < channel.length; i++) {
      const s = Math.max(-1, Math.min(1, channel[i]));
      sumSq += s * s;
      this._buffer.push(s < 0 ? s * 0x8000 : s * 0x7fff);
    }
    const rms = Math.sqrt(sumSq / channel.length);
    if (this._buffer.length >= this._targetSamples) {
      const pcm16 = new Int16Array(this._buffer.splice(0, this._targetSamples));
      this.port.postMessage({ type: 'pcm', pcm16, rms }, [pcm16.buffer]);
    } else {
      this.port.postMessage({ type: 'level', rms });
    }
    return true;
  }
}

registerProcessor('mindmeet-pcm-processor', MindMeetPcmProcessor);
