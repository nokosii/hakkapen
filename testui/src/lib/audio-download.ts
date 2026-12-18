/** Merge decoded audio, including every long-passage segment, into one playable WAV. */
export async function downloadableAudio(parts: Blob[]): Promise<Blob> {
 if (parts.length === 1) return parts[0];
 if (!parts.length) throw new Error('沒有可下載的音檔。');
 const context = new AudioContext();
 try {
  const buffers: AudioBuffer[] = [];
  for (const part of parts) buffers.push(await context.decodeAudioData(await part.arrayBuffer()));
  const channels = Math.max(...buffers.map(buffer => buffer.numberOfChannels));
  const frames = buffers.reduce((sum, buffer) => sum + buffer.length, 0);
  const dataBytes = frames * channels * 2;
  const output = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(output);
  const ascii = (offset: number, value: string) => { for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i)); };
  ascii(0, 'RIFF'); view.setUint32(4, 36 + dataBytes, true); ascii(8, 'WAVE');
  ascii(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true);
  view.setUint16(22, channels, true); view.setUint32(24, context.sampleRate, true);
  view.setUint32(28, context.sampleRate * channels * 2, true); view.setUint16(32, channels * 2, true);
  view.setUint16(34, 16, true); ascii(36, 'data'); view.setUint32(40, dataBytes, true);
  let offset = 44;
  for (const buffer of buffers) {
   const samples = Array.from({ length: channels }, (_, channel) => buffer.getChannelData(Math.min(channel, buffer.numberOfChannels - 1)));
   for (let frame = 0; frame < buffer.length; frame++) for (const channel of samples) {
    const value = Math.max(-1, Math.min(1, channel[frame]));
    view.setInt16(offset, value < 0 ? value * 0x8000 : value * 0x7fff, true); offset += 2;
   }
  }
  return new Blob([output], { type: 'audio/wav' });
 } finally { await context.close(); }
}
