// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { ApiKeyDialog } from './ApiKeyDialog';

afterEach(()=>cleanup());

it('sets, changes, and clears a tab-scoped API key without displaying it in page text',()=>{
  const save=vi.fn(),clear=vi.fn(),close=vi.fn();
  const view=render(<ApiKeyDialog open value="" onSave={save} onClear={clear} onClose={close}/>);
  fireEvent.change(screen.getByLabelText('API Key'),{target:{value:'sample-key'}});
  fireEvent.click(screen.getByRole('button',{name:'保存到当前标签页'}));
  expect(save).toHaveBeenCalledWith({
    provider: 'deepseek', api_key: 'sample-key', model: 'deepseek-flash', reasoning_effort: 'none',
  });
  expect(screen.queryByText('sample-key')).toBeNull();
  view.rerender(<ApiKeyDialog open value="sample-key" onSave={save} onClear={clear} onClose={close}/>);
  fireEvent.click(screen.getByRole('button',{name:'清除已缓存 Key'}));
  expect(clear).toHaveBeenCalledOnce();
});

it('uses separate provider options and never pre-fills the DeepSeek key for OpenAI', () => {
  const save = vi.fn();
  render(<ApiKeyDialog open value="deepseek-test-key" onSave={save} onClear={vi.fn()} onClose={vi.fn()}/>);
  fireEvent.change(screen.getByLabelText('提供商'), {target: {value: 'openai'}});
  const key = screen.getByLabelText('API Key') as HTMLInputElement;
  expect(key.value).toBe('');
  fireEvent.change(screen.getByLabelText('模型'), {target: {value: 'gpt-5.4-mini'}});
  fireEvent.change(screen.getByLabelText('推理强度'), {target: {value: 'medium'}});
  fireEvent.change(key, {target: {value: 'openai-test-key'}});
  fireEvent.click(screen.getByRole('button', {name: '保存到当前标签页'}));
  expect(save).toHaveBeenCalledWith({
    provider: 'openai', api_key: 'openai-test-key', model: 'gpt-5.4-mini', reasoning_effort: 'medium',
  });
});
