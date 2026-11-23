import {Button} from 'antd';
import type {Execution, ResearchError, ResearchState} from './researchApi';

type Guidance = {title: string; explanation: string; draft?: string; fields?: boolean};

/** Older saved executions retain the model's explanation without its structured reason. */
function hypothesisReason(error: ResearchError) {
  if (error.reason) return error.reason;
  if (/收益标签|持有期收益|标签.{0,15}(?:不支持|不一致|不匹配)|unsupported.label/i.test(error.message)) return 'unsupported_label';
  if (/算子|不支持函数|不支持的函数|unsupported.operator|unsupported.function/i.test(error.message)) return 'unsupported_operator';
  if (/字段|数据缺失|缺少数据|unsupported.feature|unknown.field/i.test(error.message)) return 'unsupported_feature';
  if (/不清晰|不明确|需澄清|unclear.hypothesis/i.test(error.message)) return 'unclear_hypothesis';
}

export function canRetryExecution(execution: Execution) {
  return execution.status === 'canceled' || (execution.status === 'failed' &&
    execution.error?.retryable === true && execution.error.code !== 'HYPOTHESIS_BLOCKED');
}

export function recoveryFor(state: ResearchState, execution: Execution): Guidance {
  const {error} = execution;
  if (execution.status === 'canceled') {
    return {title: '这次执行已取消', explanation: '如果仍要按原设置运行，可以重新创建提案。'};
  }
  if (canRetryExecution(execution)) {
    const keyError = error?.code === 'MISSING_MODEL_KEY' || error?.code === 'MODEL_AUTH_FAILED';
    return {title: '这一步可以重试', explanation: keyError ? '请先在侧边栏检查 API Key，再用原设置创建重试提案。' :
      '先查看错误原因。处理后，可以按原设置创建新的审批提案。'};
  }

  const node = state.nodes.find(item => item.id === execution.node_id);
  const proposal = state.proposals.find(item => item.id === node?.proposal_id);
  const question = String((!node?.iteration || node.iteration === 1 ? state.session.brief : '') ||
    proposal?.parameters.research_request || proposal?.research_question || '');
  const reason = error?.code === 'HYPOTHESIS_BLOCKED' ? hypothesisReason(error) : undefined;
  const request = '请根据这次失败修改' + (node ? '「' + node.title + '」' : '当前步骤') + '的方案，保留原研究问题。';
  const detail = error?.message ? '上次记录的原因是「' + error.message.slice(0, 350) + '」。' : '';
  const missingData = '如果本地数据不足，请先列出缺少的字段或日期范围，暂停并等我确认。';
  if (reason === 'unsupported_label') {
    const source = question + ' ' + (error?.message ?? '');
    const fiveDayStockMomentum = state.session.market === 'stock' &&
      /(?:过去|回看|最近|此前|近)\s*(?:10|十)\s*(?:个)?\s*(?:交易)?[天日](?:的)?(?:累计)?(?:涨幅|上涨|涨得)/.test(question) &&
      /(?:未来|接下来|随后|之后|持有|下)\s*(?:一周|周|[5五]\s*(?:个)?\s*(?:交易)?[天日])/.test(question) &&
      /靠前|涨得更多|涨得多/.test(question) && /更高|更好|动量延续/.test(question);
    if (fiveDayStockMomentum) {
      const inverse = /Ref\(\$close,10\)\/\$close-1/i.test(source.replace(/\s/g, ''));
      return {title: '把未来收益的比较期定为五个交易日',
        explanation: inverse ? '上次方案按单日收益设计，还把十日涨幅的分子、分母写反了。可以保留原问题，修正这两处后再提交。' :
          '上次方案没有按原问题比较未来五日收益。可以先写清排序方法和比较日期，再提交修订。',
        draft: '我想继续检验，过去 10 个交易日涨幅靠前的股票，随后 5 个交易日的平均收益是否更高？\n' +
          '在信号日 t 收盘后，用 $close / Ref($close, 10) - 1 计算十日涨幅，按涨幅从高到低排序。比较涨幅靠前组和其余股票的等权平均收益，两组使用相同日期。分组比例若尚未约定，请先确认。\n' +
          '实验设置使用 label_horizon_days=5。收益从 t+1 收盘算到 t+6 收盘（卖出收盘价 / 买入收盘价 - 1）。未来价格仅用于检验，不能用于排序。请先检查收盘价字段及两个窗口的历史覆盖。' + missingData};
    }
    return {title: '先确认收益从哪一天算到哪一天', explanation: '原提案里的收益区间无法按当前设置检验。请确认买入日、卖出日和持有期，再生成提案。',
      draft: request + detail + '请列出我要求的买入日、卖出日与当前市场可用的收益区间。如果原区间受支持，请使用相应设置。如果不支持，请解释差异，由我确认是否改用其他区间。' + missingData};
  }
  if (reason === 'unsupported_feature') {
    return {title: '先核对所需字段', explanation: '当前方案用到了缺少或无法验证的字段。可以先查看本市场的可用字段，再决定是否调整方案。', fields: true,
      draft: request + detail + '请列出每个所需字段的含义，与本市场已登记的字段和实际数据逐项核对。若有含义一致的字段，请给出映射。若要用近似指标，请说明差异并等我确认。' + missingData};
  }
  if (reason === 'unsupported_operator') {
    return {title: '这条公式需要换一种写法', explanation: '当前公式用到了系统无法执行的函数。先确认是否可以用支持的算子表达同一种计算。',
      draft: request + detail + '请指出不支持的算子，尝试用已支持的 Qlib 算子等价改写，并核对计算方向、时间窗口和所需字段。若无法等价实现，请解释差异并等我选择。'};
  }
  if (reason === 'unclear_hypothesis') {
    return {title: '先补清研究问题', explanation: '这次描述还不足以确定要做哪种比较。可以请助手指出需要你决定的条件。',
      draft: request + detail + '请用简短问题向我确认缺少的条件，例如比较哪些标的、观察什么指标、在哪段时间检验。收到答复后，再给出可审批的方案。'};
  }
  return {title: error?.code === 'HYPOTHESIS_BLOCKED' ? '需要修订研究假设' : '需要调整这一步的方案',
    explanation: '先查看这次执行的具体原因，再请助手提出修改建议。',
    draft: request + detail + '请指出哪项输入、设置或数据需要调整，说明修改会怎样影响原问题。需要我选择的地方请先询问，再生成新提案。'};
}

export function RecoveryNotice({guidance, error, onDraft, compact = false}: {
  guidance: Guidance; error: ResearchError | null; onDraft?: (draft: string) => void; compact?: boolean;
}) {
  const draft = guidance.draft;
  return <div className={compact ? 'v2-recovery-note' : 'v2-recovery'} aria-label="步骤恢复建议">
    <strong>{guidance.title}</strong>
    {!compact && <p>{guidance.explanation}</p>}
    {(draft && onDraft || !compact && guidance.fields) && <div className="v2-recovery-actions">
      {draft && onDraft && <Button size="small" type={compact ? 'link' : 'primary'} onClick={() => onDraft(draft)}>起草修订方案</Button>}
      {!compact && guidance.fields && <a href="#features">查看可用字段</a>}
    </div>}
    {!compact && error && <details><summary>技术错误详情</summary>
      <p>{error.message}</p><code>{error.code}</code>
    </details>}
  </div>;
}
