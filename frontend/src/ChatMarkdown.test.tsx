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
