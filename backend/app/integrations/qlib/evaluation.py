import asyncio
import json
import os
import sys
from pathlib import Path
from app.contracts.base import ArtifactReference
from app.contracts.research import EvaluationInput, EvaluationOutput
from app.integrations.qlib.experiment import ExperimentCancelled
from app.services.worker_job import protect

class EvaluationError(Exception): pass
class QlibEvaluationBackend:
    def __init__(self, events, *, isolate_recorder=False):
        self.events=events
        self.isolate_recorder = isolate_recorder
        self.processes={}
        self.cancelled=set()
    def stop(self, run_id):
        process = self.processes.get(run_id)
        if not process or process.returncode is not None: return False
        self.cancelled.add(run_id)
        try: process.kill()
        except ProcessLookupError: return False
        return True
    async def execute(self, inp: EvaluationInput, context) -> EvaluationOutput:
        experiment=inp.experiment
        if experiment.execution_status != 'COMPLETED' or len(experiment.group_results) != 2: raise EvaluationError('缺少两组有效的训练结果，无法回测')
        settings=experiment.training_metadata.get('settings')
        if not settings: raise EvaluationError('缺少实验配置，无法回测')
        payload={'run_id':context.run_id,'iteration_id':context.iteration_id,'settings':settings,'groups':experiment.group_results}
        metadata = experiment.training_metadata
        split = metadata.get('prediction_split', 'test')
        if split == 'validation':
            segments = metadata['segments']
            start, end = segments['test']  # SignalRecord's prediction alias
            if (segments['test'] != segments['valid'] or
                    not settings['valid_start'] <= start <= end <= settings['valid_end'] < settings['test_start']):
                raise EvaluationError('预测产物的验证区间与实验设置不符')
        elif split == 'test':
            start, end = settings['test_start'], settings['test_end']
        else:
            raise EvaluationError('未知预测区间')
        payload['window'] = {'split': split, 'start': start, 'end': end}
        payload['paired_development_check'] = (split == 'validation' and
                                               (metadata.get('daily_rank_ic') or {}).get('status') == 'available')
        if self.isolate_recorder or inp.evaluation_criteria.get('isolate_recorder') is True:
            payload['isolate_recorder'] = True
        # Qlib sums stock positions in set iteration order. Set the hash seed before
        # interpreter startup so independent development runs reproduce the same values.
        worker_env = {**os.environ, 'PYTHONHASHSEED': '42'} if split == 'validation' else None
        process = await asyncio.create_subprocess_exec(
            sys.executable, '-X', 'utf8', '-u', '-m', 'app.integrations.qlib.evaluation_worker',
            cwd=str(Path(__file__).resolve().parents[3]), env=worker_env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        await protect(process)
        self.processes[context.run_id] = process
        try:
            process.stdin.write((json.dumps(payload,ensure_ascii=False)+'\n').encode('utf-8'))
            await process.stdin.drain(); process.stdin.close()
            result=None; failure=None
            while line:=await process.stdout.readline():
                text=line.decode('utf-8',errors='replace').strip()
                if not text: continue
                try: item=json.loads(text)
                except json.JSONDecodeError:
                    continue
                if item.get('kind')=='result': result=item
                elif item.get('kind')=='error': failure=item.get('message')
                elif item.get('kind')=='progress': self.events.emit(context.run_id,'EVALUATION_PROGRESS',item['message'],module_name='evaluation',stage='evaluation',payload={'group':item.get('group')})
            code=await process.wait()
            if context.run_id in self.cancelled: raise ExperimentCancelled('评估已停止')
        except (BrokenPipeError, ConnectionResetError):
            if context.run_id in self.cancelled: raise ExperimentCancelled('评估已停止') from None
            raise EvaluationError('评估进程通信失败') from None
        finally:
            if process.returncode is None:
                try: process.kill()
                except ProcessLookupError: pass
                await process.wait()
            self.processes.pop(context.run_id, None)
            self.cancelled.discard(context.run_id)
        if code or not result: raise EvaluationError(failure or 'Qlib 回测进程异常退出')
        artifacts=[ArtifactReference(uri=f"qlib://{g['experiment_id']}/{g['recorder_id']}/{path}",kind='evaluation',availability='existing') for g in result['groups'] for path in g['artifacts']]
        warnings=['示例行情数据、交易约束及费用假设可能影响结果；不代表实盘表现。','相关性与一次回测不能证明因果。']
        if settings.get('asset_type') == 'future':
            warnings = ['期货研究性收益模拟，不是期货交易回测：未模拟保证金、乘数、逐日结算、换月交易、交易成本和到期。', '每个信号日按预测值选择前 20% 合约，等权平均可获得的 t+1 至 t+2 收盘收益；缺失标签被排除，可能产生样本选择偏差。', '收益按信号日排列，未验证实际可成交性；不得解释为实盘收益。']
        if settings.get('instrument_limit') and settings['instrument_limit'] <= 50:
            warnings.append('标的数量不超过策略持仓数 50，实验组与对照组可能持有相同股票，回测难以区分因子效果。')
        metadata = {
            'mode': 'FUTURE_RESEARCH_SIMULATION' if settings.get('asset_type') == 'future' else 'QLIB',
            'benchmark': result['benchmark'], 'strategy': result['config'], 'chart_iteration': context.iteration_id,
            'method': ('期货信号日等权收益研究性模拟，未计交易成本。' if settings.get('asset_type') == 'future'
                       else '累计收益使用复利；风险指标来自 Qlib；交易成本已计入。'),
            'label': 't+1 收盘至 t+2 收盘的单日收益', 'label_expression': 'Ref($close, -2)/Ref($close, -1)-1',
            'label_segments': experiment.training_metadata.get('segments', {}),
            'evaluation_window': result['evaluation_window'],
            'market': settings['market'], 'instrument_limit': settings.get('instrument_limit'),
        }
        if coverage_issue := result.get('coverage_issue'):
            warnings.append(coverage_issue)
            metadata.update(backtest_status='insufficient_evidence', backtest_reason=coverage_issue,
                            method='本轮仅评估已记录的配对排名证据，回测收益缺失。')
        if worker_env:
            metadata['worker_hash_seed'] = int(worker_env['PYTHONHASHSEED'])
        if split == 'test':
            metadata.update(test_start=start, test_end=end)
        return EvaluationOutput(signal_analysis_results={}, portfolio_analysis_results={}, benchmark_comparison={},
                                evaluation_artifacts=artifacts, metadata=metadata, warnings=warnings,
                                evaluation_status='COMPLETED', groups=result['groups'])
