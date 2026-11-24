// @vitest-environment jsdom
import {render, screen, fireEvent, cleanup} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import {RollingStatus} from './RollingStatus';

afterEach(cleanup);
test('shows progress and exposes a separate retry for a failed check', () => {
  const action = vi.fn();
  const check = {current:2, attempt:1, status:'running' as const};
  const {rerender} = render(<RollingStatus check={check} onAction={action}/>);
  expect(screen.getByText('正在进行滚动验证（第 2/3 个窗口）')).toBeTruthy();
  fireEvent.click(screen.getByText('取消滚动验证'));
  rerender(<RollingStatus check={{...check,status:'failed',reason:'窗口拟合失败'}} onAction={action}/>);
  fireEvent.click(screen.getByText('重试滚动验证'));
  expect(action.mock.calls).toEqual([['cancel'], ['retry']]);
});
test.each([['stopped','研究已停止'],['passed','滚动验证未命中停止规则'],['insufficient','数据不足，无法判定']] as const)(
  'renders stored %s result and reason', (status,title) => {
    render(<RollingStatus check={{status, current:3, attempt:1, reason:'数据库保存的依据'}}/>);
    expect(screen.getByText(title)).toBeTruthy();
    expect(screen.getByText('数据库保存的依据')).toBeTruthy();
    expect(screen.queryByRole('button')).toBeNull();
});

