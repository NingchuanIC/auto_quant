import {expect, it} from 'vitest';
import {sessionTitle} from './researchTitle';

it('uses a complete saved title, including during subsequent agent turns', () => {
  const title = '上涨成交量与未来五日收益的关系以及在不同市场状态下的差异';
  expect(sessionTitle({title, brief: '原始提问', active_turn: 'turn-2'})).toBe(title);
});

it('shows naming progress before falling back to a single-line brief', () => {
  const session = {title: null, brief: '  成交量\n\t和   收益  ', active_turn: 'turn-1'};
  expect(sessionTitle(session)).toBe('正在拟定标题…');
  expect(sessionTitle({...session, active_turn: null})).toBe('成交量 和 收益');
  expect(sessionTitle({title: null, active_turn: null, brief: ' \n '})).toBe('未命名研究');
});

it('fits the fallback and its ellipsis in 20 characters without splitting an emoji', () => {
  const start = '甲'.repeat(18) + '👩🏽‍🔬';
  expect(sessionTitle({title: null, active_turn: null, brief: start + '乙'})).toBe(start + '乙');
  expect(sessionTitle({title: null, active_turn: null, brief: start + '乙丙'})).toBe(start + '…');
});
