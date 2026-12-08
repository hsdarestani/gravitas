// Markdown envelope: the fenced JSON is the single editable source of truth.
export const schema = 'graviquest.workflow/v1';
export const maxBytes = 512256;
export const emptyWorkflowMessage = 'Add at least one task to the workflow before exporting.';
export function workflowMarkdown(document) {
  const envelope = json => '# GraviQuest workflow\n\nEdit the JSON block, then import as a new workflow template.\n\n```json\n'+json+'\n```\n';
  const formatted=envelope(JSON.stringify(document,null,2));
  if (new TextEncoder().encode(formatted).length<=maxBytes) return formatted;
  return envelope(JSON.stringify(document));
}
export function parseWorkflowMarkdown(source) {
  if (typeof source !== 'string' || new TextEncoder().encode(source).length > maxBytes)
    throw new Error('Workflow file is too large.');
  const lines=source.replace(/^\uFEFF/,'').split(/\r?\n/);
  const fences=lines.map((line,index)=>/^ {0,3}\x60{3}/.test(line)?index:-1).filter(index=>index>=0);
  if (fences.length!==2 || lines[fences[0]].trim()!=='```json' || lines[fences[1]].trim()!=='```')
    throw new Error('Expected one fenced JSON workflow block.');
  let document;
  try { document=JSON.parse(lines.slice(fences[0]+1,fences[1]).join('\n')); }
  catch { throw new Error('Invalid workflow JSON.'); }
  if (!document || document.schema!==schema || !document.workflow || typeof document.name!=='string')
    throw new Error('Unsupported workflow format.');
  if (!Array.isArray(document.workflow.tasks)) throw new Error('The workflow must include a task list.');
  if (!document.workflow.tasks.length) throw new Error(emptyWorkflowMessage);
  return document;
}
export function downloadWorkflow(source) {
  const href=URL.createObjectURL(new Blob([source],{type:'text/markdown;charset=utf-8'}));
  const link=document.createElement('a');
  link.href=href;link.download='graviquest-workflow.md';
  document.body.append(link);link.click();link.remove();
  setTimeout(()=>URL.revokeObjectURL(href),1000);
}
