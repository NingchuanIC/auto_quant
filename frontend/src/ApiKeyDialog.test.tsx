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
  expect(save).toHaveBeenCalledWith('sample-key');
  expect(screen.queryByText('sample-key')).toBeNull();
  view.rerender(<ApiKeyDialog open value="sample-key" onSave={save} onClear={clear} onClose={close}/>);
  fireEvent.click(screen.getByRole('button',{name:'清除已缓存 Key'}));
  expect(clear).toHaveBeenCalledOnce();
});
