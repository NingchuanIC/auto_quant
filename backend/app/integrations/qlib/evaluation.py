import asyncio
import json
import sys
from pathlib import Path
from app.contracts.base import ArtifactReference
from app.contracts.research import EvaluationInput, EvaluationOutput

class EvaluationError(Exception): pass
class QlibEvaluationBackend:
    def __init__(self, events): self.events=events
    async def execute(self, inp: EvaluationInput, context) -> EvaluationOutput:
        experiment=inp.experiment
        if experiment.execution_status != 'COMPLETED' or len(experiment.group_results) != 2: raise EvaluationError('缺少两组有效的训练结果，无法回测')
        settings=experiment.training_metadata.get('settings')
        if not settings: raise EvaluationError('缺少实验配置，无法回测')
        payload={'run_id':context.run_id,'iteration_id':context.iteration_id,'settings':settings,'groups':experiment.group_results}
        process=await asyncio.create_subprocess_exec(sys.executable,'-u','-m','app.integrations.qlib.evaluation_worker',cwd=str(Path(__file__).resolve().parents[3]),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.STDOUT)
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
        if code or not result: raise EvaluationError(failure or 'Qlib 回测进程异常退出')
        artifacts=[ArtifactReference(uri=f"qlib://{g['experiment_id']}/{g['recorder_id']}/{path}",kind='evaluation',availability='existing') for g in result['groups'] for path in g['artifacts']]
        warnings=['示例行情数据、交易约束及费用假设可能影响结果；不代表实盘表现。','相关性与一次回测不能证明因果。']
        if settings.get('instrument_limit') and settings['instrument_limit'] <= 50:
            warnings.append('标的数量不超过策略持仓数 50，实验组与对照组可能持有相同股票，回测难以区分因子效果。')
        return EvaluationOutput(signal_analysis_results={},portfolio_analysis_results={},benchmark_comparison={},evaluation_artifacts=artifacts,metadata={'mode':'QLIB','benchmark':result['benchmark'],'strategy':result['config'],'chart_iteration':context.iteration_id,'method':'累计收益使用复利；风险指标来自 Qlib；交易成本已计入。','label':'t+1 收盘至 t+2 收盘的单日收益','label_expression':'Ref($close, -2)/Ref($close, -1)-1','label_segments':experiment.training_metadata.get('segments',{}),'test_start':settings['test_start'],'test_end':settings['test_end'],'market':settings['market'],'instrument_limit':settings.get('instrument_limit')},warnings=warnings,evaluation_status='COMPLETED',groups=result['groups'])
