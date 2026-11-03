import katex from 'katex';
import 'katex/dist/katex.min.css';

type Factor = {factor_id: string; factor_name: string; description: string};
type Formula = {factor_id?: string | null; expression: string; variables: Record<string,string>};
type Output = {factor_specifications?: Factor[]; formulas?: Formula[]};

function MathFormula({ expression }: { expression: string }) {
  if (expression.startsWith('Qlib: ')) return <div className="formula-fallback"><span>Qlib 表达式</span><code>{expression.slice(6)}</code></div>;
  const formula = expression.trim().replace(/^\$\$([\s\S]*)\$\$$/, '$1').replace(/^\$([^$]*)\$$/, '$1').replace(/^\\\[([\s\S]*)\\\]$/, '$1').trim();
  try {
    const html = katex.renderToString(formula, { displayMode: true, throwOnError: true, trust: false, maxExpand: 100 });
    return <div className="formula-rendered" dangerouslySetInnerHTML={{ __html: html }} />;
  } catch {
    return <div className="formula-fallback"><span>公式无法排版，显示原始表达式</span><code>{expression}</code></div>;
  }
}

export function FactorCards({ value }: { value: unknown }) {
  const output = value as Output;
  const factors = Array.isArray(output?.factor_specifications) ? output.factor_specifications : [];
  const formulas = Array.isArray(output?.formulas) ? output.formulas : [];
  const formulaFor = (factor: Factor) => formulas.find(f => f.factor_id === factor.factor_id) ?? (factors.length === 1 && formulas.length === 1 && !formulas[0].factor_id ? formulas[0] : undefined);
  return <div className="factor-results">
    <div className="factor-heading"><div><h2>因子方案</h2><p>以下内容由模型生成，尚未验证。</p></div><span>{factors.length} 个因子</span></div>
    {factors.map((factor, index) => {
      const formula = formulaFor(factor);
      return <article className="factor-card" key={factor.factor_id || index}>
        <div className="factor-card-head"><h3>{factor.factor_name}</h3></div>
        <div className="factor-content"><section><h4>描述 <small>Description</small></h4><p>{factor.description || '暂无描述'}</p></section>
          <section><h4>公式 <small>Formulation</small></h4>{formula?.expression ? <div className="formula-box"><MathFormula expression={formula.expression} /></div> : <p className="empty-value">暂无对应公式</p>}</section>
          <section><h4>变量 <small>Variables</small></h4>{formula && Object.keys(formula.variables || {}).length ? <dl className="variable-list">{Object.entries(formula.variables).map(([name, description]) => <div key={name}><dt>{name}</dt><dd>{description}</dd></div>)}</dl> : <p className="empty-value">暂无变量说明</p>}</section>
        </div>
      </article>;
    })}
    {!factors.length && <div className="factor-empty">暂无因子规格，请查看下方详细信息。</div>}
  </div>;
}
