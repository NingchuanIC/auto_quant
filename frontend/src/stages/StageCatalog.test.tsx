// @vitest-environment jsdom
import {fireEvent, render, screen} from '@testing-library/react';
import {expect, it, vi} from 'vitest';
import {ConfigProvider} from 'antd';
import {researchApi} from '../researchApi';
import StageCatalog from './StageCatalog';

it('previews a real approval template without publishing decisions', async () => {
  const decide = vi.spyOn(researchApi, 'decide');
  const edit = vi.spyOn(researchApi, 'edit');
  vi.spyOn(researchApi, 'stageCatalog').mockResolvedValue([{
    id: 'stage.hypothesis', name: '研究假设', category: '研究设计', when: '提出问题', review: '检查假设', inputs: ['研究问题'],
    description: '首次提案', skill: 'factor-research', artifact_type: 'StageHypothesis',
    input_schema: {}, module_input_schema: {}, output_schema: {}, executor: 'run', preflight: 'check',
    result_card: 'Result.tsx', approval_card: 'Approval.tsx',
  }]);
  render(<ConfigProvider button={{autoInsertSpace: false}}><StageCatalog /></ConfigProvider>);
  fireEvent.click(await screen.findByRole('button', {name: '审批沙盒'}));
  fireEvent.click(screen.getByRole('button', {name: '编辑'}));
  fireEvent.change(screen.getByLabelText('检验假设'), {target: {value: '检查新的因子'}});
  fireEvent.click(screen.getByRole('button', {name: '保存新版本'}));
  expect(screen.getByText('版本 2')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', {name: '批准执行'}));
  expect(screen.getByText('示例提案已批准')).toBeTruthy();
  expect(edit).not.toHaveBeenCalled();
  expect(decide).not.toHaveBeenCalled();
  vi.restoreAllMocks();
});
