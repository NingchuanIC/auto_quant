import {type ResultProps} from '../result';
import {lazy, Suspense} from 'react';
const FactorCards = lazy(() => import('../../FactorCards').then(module => ({default: module.FactorCards})));

export default function Result(props: ResultProps) {
  const {result} = props;
  const description = result?.content.hypothesis_description;
  return result ? <>
    {typeof description === 'string' && <div className="hypothesis-summary"><p>{description}</p></div>}
    <Suspense fallback={<p>正在加载因子方案…</p>}><FactorCards value={result.content} /></Suspense>
  </> : null;
}
