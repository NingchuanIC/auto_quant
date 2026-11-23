import type {ResearchSession} from './researchApi';

const previewLength = 20;
const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh-CN') : null;

export function sessionTitle(session: Pick<ResearchSession, 'title' | 'brief' | 'active_turn'>): string {
  if (session.title?.trim()) return session.title;
  if (session.active_turn) return '正在拟定标题…';

  const brief = session.brief?.trim().replace(/\s+/g, ' ');
  if (!brief) return '未命名研究';
  if (brief.length <= previewLength) return brief;

  const characters: string[] = [];
  for (const unit of segmenter?.segment(brief) ?? brief) {
    if (characters.length === previewLength) {
      return characters.slice(0, previewLength - 1).join('').trimEnd() + '…';
    }
    characters.push(typeof unit === 'string' ? unit : unit.segment);
  }
  return brief;
}
