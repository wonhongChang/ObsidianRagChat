import { ChevronDown, FileText } from 'lucide-react';
import type { Language, Source } from '../types';

interface Props {
  sources: Source[];
  sourceId: string;
  language: Language;
}

export function SourceList({ sources, sourceId, language }: Props) {
  const title = { ko: '출처', en: sources.length === 1 ? 'Source' : 'Sources', ja: '出典' }[language];
  return (
    <section className="answer-sources">
      <h3>{title} <span>{sources.length}</span></h3>
      {sources.map((src, index) => (
        <details key={index} id={`${sourceId}-${index + 1}`} className="source-row">
          <summary>
            <span className="source-number">[{index + 1}]</span>
            <FileText size={17} aria-hidden="true" />
            <span className="source-filename">{src.filename}</span>
            {src.section && <span className="source-section">{src.section}</span>}
            <ChevronDown size={16} aria-hidden="true" />
          </summary>
          {src.tags?.length > 0 && (
            <div className="source-tags">{src.tags.map(tag => <span key={tag}>#{tag}</span>)}</div>
          )}
          {src.text && <p>{src.text}</p>}
        </details>
      ))}
    </section>
  );
}
