/** Accept the model's common LaTeX delimiters while keeping code examples literal. */
export function normalizePhilMarkdown(text: string): string {
  return text.replace(
    /^ {0,3}(`{3,}|~{3,})[^\n]*\n[\s\S]*?(?:^ {0,3}\1[`~]*[ \t]*$|(?![\s\S]))|(`+)[\s\S]*?\2(?!`)|\\\[([\s\S]*?)\\\]|\\\(([^\n]*?)\\\)|^([ \t]*)\$\$([^\n]+?)\$\$[ \t]*$|(?<![\\$])\$(?=\d[\d,.]*(?:[KMBT]|\s+(?:million|billion|trillion))?(?:[,.!?;:]?(?:$|\s+(?![+*/=−-]))))/gm,
    (match, fence, code, display, inline, indent, sameLineDisplay) => {
      if (fence || code) return match;
      if (display !== undefined) return `\n\n$$\n${display.trim()}\n$$\n\n`;
      if (inline !== undefined) return `$${inline}$`;
      if (sameLineDisplay !== undefined) return `${indent}$$\n${sameLineDisplay.trim()}\n${indent}$$`;
      return '\\$';
    },
  );
}
