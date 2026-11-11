// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const mocked=vi.hoisted(()=>({history:vi.fn(),get:vi.fn(),events:vi.fn()}));
vi.mock('./api',()=>({api:{history:mocked.history,get:mocked.get,events:mocked.events}}));
vi.mock('./ChatWorkspace',()=>({ChatWorkspace:()=> <div data-testid="research-chat">聊天工作区</div>}));
import App from './App';

afterEach(()=>{cleanup();vi.clearAllMocks();vi.unstubAllGlobals();sessionStorage.clear();window.location.hash=''});

it('keeps the old start page, feature and factor links, and opens chat only inside research',async()=>{
  mocked.history.mockResolvedValue([{id:'old-research',request:'旧动量研究',createdAt:'2026-01-01T00:00:00Z',asset_type:'stock'}]);
  mocked.get.mockResolvedValue({run_id:'old-research',user_request:'旧动量研究',asset_type:'stock',run_status:'COMPLETED',iteration_number:1,current_stage:'reflection',pending_approval:false,module_details:{}});
  mocked.events.mockResolvedValue({events:[],gap:false});
  vi.stubGlobal('fetch',vi.fn().mockImplementation((url:string)=>Promise.resolve({ok:url==='/api/chat/conversations',json:async()=>({})})));
  render(<App/>);
  expect(screen.getByRole('heading',{name:'开始一项新研究'})).toBeTruthy();
  expect(screen.queryByTestId('research-chat')).toBeNull();
  expect(screen.getByRole('link',{name:/因子沙盒/}).getAttribute('href')).toBe('#factors');
  expect(screen.getByRole('link',{name:/查看可用 Feature/}).getAttribute('href')).toBe('#features');
  fireEvent.click(await screen.findByRole('button',{name:/旧动量研究/}));
  await waitFor(()=>expect(screen.getByTestId('research-chat')).toBeTruthy());
});
