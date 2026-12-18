const escape = value => String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[char]);
const formats = {
  bold:{label:'Bold',key:'**',sample:'bold text'},
  italic:{label:'Italic',key:'_',sample:'italic text'},
  highlight:{label:'Highlight',key:'==',sample:'highlighted text'},
  code:{label:'Inline code',key:'`',sample:'reference'},
  list:{label:'Bullet list',key:'- ',sample:'list item'},
  quote:{label:'Quote',key:'> ',sample:'quotation'},
};
const formatIcons={bold:'<b>B</b>',italic:'<i>I</i>',highlight:'<mark>A</mark>',code:'&lt;/&gt;',list:'≡',quote:'❝'};

export function markupButtons(attribute='data-note-format') {
  return `<div class="note-format-tools" role="group" aria-label="Note formatting">${Object.entries(formats).map(([id,{label}])=>
    `<button type="button" ${attribute}="${id}" title="${label}" aria-label="${label}">${formatIcons[id]}</button>`).join('')}</div>`;
}

export function applyMarkup(field,format) {
  if (!field||!Object.hasOwn(formats,format)) return;
  const {key,sample}=formats[format];
  const {selectionStart:start,selectionEnd:end,value}=field;
  const selected=value.slice(start,end)||sample;
  const block=format==='list'||format==='quote';
  const offset=block?value.slice(0,start).lastIndexOf('\n')+1:start;
  const content=block&&start!==end?value.slice(offset,end):selected;
  const changed=block?content.split('\n').map(line=>key+line).join('\n'):key+selected+key;
  if (field.maxLength>=0&&value.length-(end-offset)+changed.length>field.maxLength) return;
  field.setRangeText(changed,offset,end,'end');
  field.focus();
  if (start===end) field.setSelectionRange(offset+key.length,offset+key.length+sample.length);
  field.dispatchEvent(new Event('input',{bubbles:true}));
}

export function renderNoteMarkup(value,plain=escape) {
  const tokens=/\*\*([^*\n]+)\*\*|_([^_\n]+)_|==([^=\n]+)==|`([^`\n]+)`/g;
  const inline=line=>{
    let html='', last=0;
    for (const match of line.matchAll(tokens)) {
      const tags=['strong','em','mark','code'];
      const index=match.slice(1).findIndex(part=>part!==undefined);
      const tag=tags[index];
      html+=plain(line.slice(last,match.index))+`<${tag}>${escape(match[index+1])}</${tag}>`;
      last=match.index+match[0].length;
    }
    return html+plain(line.slice(last));
  };
  let list=false;
  const lines=String(value??'').split(/\r?\n/);
  let html='';
  for (const line of lines) {
    if (/^\s*[-*] /.test(line)) {
      if (!list) {html+='<ul>';list=true;}
      html+='<li>'+inline(line.replace(/^\s*[-*] /,''))+'</li>';
      continue;
    }
    if (list) {html+='</ul>';list=false;}
    const heading=line.match(/^#{1,6} (.+)$/);
    if (heading) html+='<div class="note-markup-heading" role="heading" aria-level="4">'+inline(heading[1])+'</div>';
    else if (/^> /.test(line)) html+='<blockquote>'+inline(line.slice(2))+'</blockquote>';
    else html+=line?'<div>'+inline(line)+'</div>':'<div class="note-paragraph-gap"></div>';
  }
  return html+(list?'</ul>':'');
}
