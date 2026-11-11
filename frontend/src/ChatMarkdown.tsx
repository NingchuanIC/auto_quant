import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import type { ReactNode } from 'react';

function plainText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(plainText).join('');
  if (node && typeof node === 'object' && 'props' in node)
    return plainText((node as {props:{children?:ReactNode}}).props.children);
  return '';
}

export function ChatMarkdown({content}:{content:string}){
  return <ReactMarkdown remarkPlugins={[remarkGfm,remarkMath]} rehypePlugins={[rehypeKatex]}
    components={{pre:({children})=><div className="chat-code-block"><button onClick={()=>void navigator.clipboard.writeText(plainText(children))}>复制</button><pre>{children}</pre></div>,
      table:({children})=><div className="chat-table-scroll"><table>{children}</table></div>}}>{content}</ReactMarkdown>;
}
