// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ChatMarkdown } from './ChatMarkdown';

afterEach(cleanup);

it('renders research math and copies an exact multiline Qlib expression', () => {
  const writeText = vi.fn();
  Object.defineProperty(navigator, 'clipboard', {value:{writeText}, configurable:true});
  const content = '公式 $IC$\n\n```qlib\nRef($close, 5) / $close\nMean($volume, 20)\n```';
  const {container} = render(<ChatMarkdown content={content}/>);
  expect(container.querySelector('.katex')).toBeTruthy();
  fireEvent.click(screen.getByRole('button',{name:'复制'}));
  expect(writeText).toHaveBeenCalledWith('Ref($close, 5) / $close\nMean($volume, 20)\n');
});

it('keeps Qlib field names inside Chinese research prose and lists as ordinary text', () => {
  const message = '当前市场未注册 $close（validate_factor_expression 返回 UNSUPPORTED_FIELD）。请先确认市场数据（含 $close 的 A 股日频数据集）。';
  const expression = 'Ref($close, 5) / $close，比较 $open_interest 与 $turnover_20d。';
  const {container} = render(<ChatMarkdown content={message + '\n\n- ' + expression}/>);
  expect(container.querySelector('p')?.textContent).toBe(message);
  expect(container.querySelector('li')?.textContent).toBe(expression);
  expect(container.querySelector('.katex')).toBeNull();
});

it('renders inline and display formulas alongside unquoted field references', () => {
  const content = [
    '比较 $open、$close，再算 $x^2 + y^2$，并检验 $IC$。',
    '成交量字段 $volume 和公式 $volume + 1$ 均可显示。',
    '字段 $factor 后还可出现公式 $\\frac{1}{2}$。',
    '收益公式 $x_{t}^{2}$+1。',
    '$$\nR_t = \\frac{P_t}{P_{t-1}} - 1\n$$',
  ].join('\n\n');
  const {container} = render(<ChatMarkdown content={content}/>);
  const formulas = Array.from(container.querySelectorAll('annotation'), item => item.textContent);
  expect(formulas).toEqual(['x^2 + y^2', 'IC', 'volume + 1', '\\frac{1}{2}', 'x_{t}^{2}', 'R_t = \\frac{P_t}{P_{t-1}} - 1']);
  expect(container.querySelectorAll('.katex-display')).toHaveLength(1);
  expect(container.querySelector('p')?.textContent).toContain('比较 $open、$close，再算');
});

it('preserves escaped dollars, inline code and Markdown emphasis around fields', () => {
  const content = '字段 **$custom_1** 和 `Ref($close, 1) / $open`，字面量 \\$x\\$，预算 \\$5。';
  const {container} = render(<ChatMarkdown content={content}/>);
  expect(container.querySelector('strong')?.textContent).toBe('$custom_1');
  expect(container.querySelector('code')?.textContent).toBe('Ref($close, 1) / $open');
  expect(container.textContent).toContain('字面量 $x$，预算 $5。');
  expect(container.querySelector('.katex')).toBeNull();
});
