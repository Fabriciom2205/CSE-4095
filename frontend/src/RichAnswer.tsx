import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import {normalizePhilMarkdown} from './philMarkdown';

export default function RichAnswer({text}: {text: string}) {
  return <section className="rich-answer">
    <Markdown skipHtml remarkPlugins={[remarkGfm, remarkMath]} rehypePlugins={[rehypeKatex]}
      components={{a: ({href, children}) => <a href={href} target="_blank" rel="noreferrer">{children}</a>}}>
      {normalizePhilMarkdown(text)}
    </Markdown>
  </section>;
}
