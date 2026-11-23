import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import type { ReactNode } from 'react';
import type { Tokenizer } from 'micromark-util-types';
import type {} from 'remark-parse';
import type { Plugin } from 'unified';

// The field catalog accepts [a-z][a-z0-9_]*. When the next dollar opens
// another field or formula, the first one belongs to the field name.
const remarkQlibFields: Plugin<[string]> = function (markdown) {
  const field = /\$[a-z][a-z0-9_]*/y;
  const tokenize: Tokenizer = function (effects, ok, nok) {
    return (code) => {
      const start = this.now().offset;
      field.lastIndex = start;
      if (!field.test(markdown)) return nok(code);

      const next = markdown.indexOf('$', field.lastIndex);
      if (next === field.lastIndex) return nok(code); // $name$ is explicit math.
      if (next >= 0) {
        const body = markdown.slice(field.lastIndex, next);
        if (/\\[a-zA-Z]+|\^|\{/.test(body)) return nok(code);
        const before = markdown[next - 1];
        const after = markdown[next + 1] || '';
        const opensExpression = /[a-zA-Z0-9\\({+$-]/.test(after)
          && /[\s\p{P}\p{S}\p{Script=Han}]/u.test(before);
        if (!opensExpression) return nok(code);
      }

      effects.enter('data');
      effects.consume(code);
      effects.exit('data');
      return ok;
    };
  };
  // This runs only in Markdown text. Code spans, fences, escapes and display
  // math already own their contents and never invoke this tokenizer there.
  (this.data().micromarkExtensions ??= []).push({text: {36: {tokenize}}});
};

function plainText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(plainText).join('');
  if (node && typeof node === 'object' && 'props' in node)
    return plainText((node as {props:{children?:ReactNode}}).props.children);
  return '';
}

export function ChatMarkdown({content}:{content:string}){
  return <ReactMarkdown remarkPlugins={[remarkGfm,remarkMath,[remarkQlibFields,content]]} rehypePlugins={[rehypeKatex]}
    components={{pre:({children})=><div className="chat-code-block"><button onClick={()=>void navigator.clipboard.writeText(plainText(children))}>复制</button><pre>{children}</pre></div>,
      table:({children})=><div className="chat-table-scroll"><table>{children}</table></div>}}>{content}</ReactMarkdown>;
}
