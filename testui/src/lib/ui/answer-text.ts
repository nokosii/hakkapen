/** Hide source annotations in old and new answers without changing stored evidence. */
export function answerText(text: string): string {
 const lines: string[] = []; let references = false;
 for (let line of text.replace(/\*/g, '').split('\n')) {
  if (/^\s*#{0,6}\s*(參考資料|參考來源|資料來源|資料出處|References)\s*[:：]?\s*$/i.test(line)) { references = true; continue; }
  if (references || /^\s*(來源|出處|資料來源|參考來源|參考資料|Source)\s*[:：]/i.test(line)) continue;
  if (/^\s*([-\d.]+\s*)?https?:\/\/\S+\s*$/.test(line)) continue;
  line = line.replace(/\[([^\]]+)\]\(https?:\/\/[^)]+\)/g, '$1').replace(/\[\d+\]|【(?:來源|出處|\d+)[^】]*】/g, '');
  line = line.replace(/(?:\s+|(?<=[。；])|[（(])(?:來源|出處|參考資料|參考來源)\s*[:：].*$/, '');
  lines.push(line);
 }
 return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}
