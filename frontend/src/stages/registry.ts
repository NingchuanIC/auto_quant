/// <reference types="vite/client" />
import type {ComponentType} from 'react';
import type {ResultProps} from './result';
import type {ApprovalProps} from './ApprovalFrame';

type Manifest = {name: string; requires_model: boolean; use_proposal_title?: boolean; owns_execution_logs?: boolean};
type StageUI = Manifest & {Result: ComponentType<ResultProps>; Approval: ComponentType<ApprovalProps>};
const manifests = import.meta.glob<Manifest>('../../../backend/app/research_v2/stages/*/stage.json', {eager: true, import: 'default'});
const results = import.meta.glob<ComponentType<ResultProps>>('./*/Result.tsx', {eager: true, import: 'default'});
const approvals = import.meta.glob<ComponentType<ApprovalProps>>('./*/Approval.tsx', {eager: true, import: 'default'});

export type RegisteredStage = string;
export const stageUI: Record<string, StageUI> = Object.create(null);
export const stageTitles: Record<string, string> = Object.create(null);
for (const [path, manifest] of Object.entries(manifests)) {
  const slug = path.split('/').slice(-2)[0];
  const Result = results['./' + slug + '/Result.tsx'];
  const Approval = approvals['./' + slug + '/Approval.tsx'];
  if (!Result || !Approval) throw new Error('阶段缺少展示或审批卡片：' + slug);
  stageUI[slug] = {...manifest, Result, Approval};
  stageTitles[slug] = manifest.name;
}

type Example = {input?: Record<string, unknown>; parameters?: Record<string, unknown>};
const samples = import.meta.glob<Example>('./*/example.ts', {eager: true, import: 'default'});
export const examples = Object.fromEntries(Object.entries(samples).map(([path, value]) => [path.split('/')[1], value]));
