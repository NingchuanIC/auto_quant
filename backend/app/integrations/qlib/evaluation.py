import asyncio
import json
import sys
from pathlib import Path
from app.contracts.base import ArtifactReference
from app.contracts.research import EvaluationInput, EvaluationOutput
from app.integrations.qlib.labels import label_expression, label_description
from app.integrations.qlib.experiment import ExperimentCancelled
from app.integrations.qlib.run_protocol import current_protocol
from app.services.worker_job import launch_worker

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
        horizon = settings.get('label_horizon_days', 1)
        expected_label = label_expression(horizon)
        recorded_label = experiment.training_metadata.get('label_expression', label_expression(1))
        if recorded_label != expected_label:
            raise EvaluationError('实验记录中的收益标签与评估目标不一致，请重新核对训练产物。')
        if horizon != 1 and settings.get('asset_type') == 'future':
            raise EvaluationError('期货收益模拟仅支持一日预测标签。')
        payload={'run_id':context.run_id,'iteration_id':context.iteration_id,'settings':settings,'groups':experiment.group_results}
        protocol = current_protocol()
        if protocol:
            payload['portfolio'] = protocol.portfolio.model_dump(mode='json')
        if self.isolate_recorder or inp.evaluation_criteria.get('isolate_recorder') is True:
            payload['isolate_recorder'] = True
        result = await self._run_worker(payload, context)
        artifacts=[ArtifactReference(uri=f"qlib://{g['experiment_id']}/{g['recorder_id']}/{path}",kind='evaluation',availability='existing') for g in result['groups'] for path in g['artifacts']]
        warnings=['示例行情数据、交易约束及费用假设可能影响结果；不代表实盘表现。','相关性与一次回测不能证明因果。']
        if settings.get('asset_type') == 'future':
            warnings = ['期货研究性收益模拟，不是期货交易回测：未模拟保证金、乘数、逐日结算、换月交易、交易成本和到期。', '每个信号日按预测值选择前 20% 合约，等权平均可获得的 t+1 至 t+2 收盘收益；缺失标签被排除，可能产生样本选择偏差。', '收益按信号日排列，未验证实际可成交性；不得解释为实盘收益。']
        if horizon == 5:
            warnings.append('信号 IC 使用五日收益，相邻信号的持有区间会重叠。组合曲线来自逐日换仓策略，不能视为每笔固定持有五日的收益。')
        if settings.get('instrument_limit') and settings['instrument_limit'] <= 50:
            warnings.append('标的数量不超过策略持仓数 50，实验组与对照组可能持有相同股票，回测难以区分因子效果。')
        return EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=artifacts,metadata={'mode':'FUTURE_RESEARCH_SIMULATION' if settings.get('asset_type') == 'future' else 'QLIB','benchmark':result['benchmark'],'strategy':result['config'],'chart_iteration':context.iteration_id,'method':'期货信号日等权收益研究性模拟，未计交易成本。' if settings.get('asset_type') == 'future' else '累计收益使用复利；风险指标来自 Qlib；交易成本已计入。','label':label_description(horizon),'label_expression':expected_label,'label_horizon_days':horizon,'sample_fingerprint':experiment.training_metadata.get('sample_fingerprint'),'label_segments':experiment.training_metadata.get('segments',{}),'test_start':settings['test_start'],'test_end':settings['test_end'],'market':settings['market'],'instrument_limit':settings.get('instrument_limit')},warnings=warnings,evaluation_status='COMPLETED',groups=result['groups'])

    async def execute_official(self, plan, trained, context):
        payload = {'official_workflow': plan, 'trained': trained}
        return await self._run_worker(payload, context)

    async def _run_worker(self, payload, context):
        process=await launch_worker(sys.executable,'-X','utf8','-u','-m','app.integrations.qlib.evaluation_worker',cwd=str(Path(__file__).resolve().parents[3]),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
        self.processes[context.run_id] = process
        try:
            if self.events is not None:
                self.events.emit(context.run_id, 'EVALUATION_WORKER_STARTED', 'Qlib 回测子进程已启动',
                                 payload={'worker_pid': process.pid})
            process.stdin.write((json.dumps(payload,ensure_ascii=False)+'\n').encode('utf-8'))
            await process.stdin.drain(); process.stdin.close()
            result=None; failure=None
            while line:=await process.stdout.readline():
                text=line.decode('utf-8',errors='replace').strip()
                if not text: continue
                try: item=json.loads(text)
                except json.JSONDecodeError:
                    if self.events is not None and 'official_workflow' in payload:
                        self.events.emit(context.run_id, 'EVALUATION_LOG', text[:500],
                                         module_name='evaluation', stage='evaluation')
                    continue
                if item.get('kind')=='result': result=item
                elif item.get('kind')=='error': failure=item.get('message')
                elif item.get('kind')=='progress' and self.events is not None:
                    self.events.emit(context.run_id,'EVALUATION_PROGRESS',item['message'],module_name='evaluation',
                                     stage='evaluation',payload={'group':item.get('group')})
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
        return result
