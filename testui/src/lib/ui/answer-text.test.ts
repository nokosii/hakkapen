import { expect, test } from 'bun:test';
import { answerText } from './answer-text';

test('hides source fields and star markers in persisted answers', () => {
 expect(answerText('**火缽添油**\n喻火上加油。[1]\n來源：熟語典，第1255列。')).toBe('火缽添油\n喻火上加油。');
});
test('hides reference sections without removing substantive content', () => {
 expect(answerText('主要用途如下\n一、觀測星系\n\n參考資料\nhttps://example.test')).toBe('主要用途如下\n一、觀測星系');
});
test('hides inline source annotations', () => {
 expect(answerText('火缽添油，形容火上加油。來源：熟語典。')).toBe('火缽添油，形容火上加油。');
});
