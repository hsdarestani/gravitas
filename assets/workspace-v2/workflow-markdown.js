// Markdown envelope: the fenced JSON is the single editable source of truth.
export const schema = 'graviquest.workflow/v1';
export const maxBytes = 512000;
export function workflowMarkdown(document) {
  return '# GraviQuest workflow\n\nEdit the JSON block, then import as a new workflow template.\n\n```json\n'+JSON.stringify(document,null,2)+'\n```\n';
}
export function parseWorkflowMarkdown(source) {
  if (typeof source !== 'string' || new TextEncoder().encode(source).length > maxBytes)
    throw new Error('Workflow file is too large.');
  const match=source.replace(/^\uFEFF/,'').match(/^s*(?:# GraviQuest workflow[^\n]*\r?\n)?[\s\S]*?^```json[ \t]*\r?\n([\s\S]*?)^\s*```[ \t]*\r?$(?![\s\S]*^\s*```)/m);
  // Require exactly one fenced block; never execute or interpret Markdown as HTML.
  const fences=source.match(/^\s*```[^\n]*$/gm)||[];
  if (!match || fences.length!==2) throw new Error('Expected one fenced JSON workflow block.');
  let document;
  try { document=JSON.parse(match[1]); } catch { throw new Error('Invalid workflow JSON.'); }
  if (!document || document.schema!==schema || !document.workflow || typeof document.name!=='string')
    throw new Error('Unsupported workflow format.');
  return document;
}
export function downloadWorkflow(source) {
  const href=URL.createObjectURL(new Blob([source],{type:'text/markdown;charset=utf-8'}));
  const link=document.createElement('a');
  link.href=href;link.download='graviquest-workflow.md';
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),1000);
}
