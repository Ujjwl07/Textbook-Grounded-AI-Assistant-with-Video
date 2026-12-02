import React, { useMemo } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'

// Display maths: $$...$$ or \[...\]. Inline maths: \(...\) or $...$ (an
// escaped \$ is left as text). The AI sometimes writes the backslash forms.
const MATH = /\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]|\\\(([\s\S]+?)\\\)|(?<!\\)\$((?:\\\$|[^$])+?)\$/g

function render(tex, displayMode) {
  // throwOnError: false shows a bad formula in red instead of breaking the page.
  // KaTeX's default trust: false blocks \href, \url and raw HTML.
  return katex.renderToString(tex, { displayMode, throwOnError: false, strict: 'ignore' })
}

function Lines({ text }) {
  const lines = text.split('\n')
  return lines.map((line, i) => (
    <React.Fragment key={i}>{i > 0 && <br />}{line}</React.Fragment>
  ))
}

/**
 * Text that may contain LaTeX between dollar signs, as the previous-year
 * questions do ("The angle of $1'$ in radian is ..."). Plain text is rendered
 * as text; only the maths goes through KaTeX.
 */
export default function MathText({ text }) {
  const parts = useMemo(() => {
    const value = String(text ?? '')
    if (!/\$|\\\(|\\\[/.test(value)) return [{ text: value }]
    const out = []
    let last = 0
    for (const m of value.matchAll(MATH)) {
      if (m.index > last) out.push({ text: value.slice(last, m.index) })
      const display = m[1] !== undefined || m[2] !== undefined
      out.push({ html: render(m[1] ?? m[2] ?? m[3] ?? m[4], display) })
      last = m.index + m[0].length
    }
    if (last < value.length) out.push({ text: value.slice(last) })
    return out
  }, [text])

  return parts.map((part, i) => part.html
    ? <span key={i} className="math" dangerouslySetInnerHTML={{ __html: part.html }} />
    : <Lines key={i} text={part.text.replace(/\\\$/g, '$')} />)
}
