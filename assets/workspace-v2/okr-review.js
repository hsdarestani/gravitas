// Project the current Studio state. Pending reports never replace the official value.
export const priorities=['P0','P1','P2','P3','P4'];
export function reviewRows(objectives) {
  return objectives.flatMap(objective=>objective.results.flatMap(result=>result.monthly.map(row=>{
    const history=row.reviews||[];
    const official=history.find(entry=>['review','edit'].includes(entry.kind));
    const pending=history[0]?.kind==='report'?history[0]:null;
    const returned=history[0]?.kind==='changes_requested'?history[0]:null;
    const inherited=(result.priority||'').trim().match(/^P[0-4]\b/i)?.[0].toUpperCase()||'';
    const priority=official?.priority||inherited;
    const progress=row.progress_percent??(row.completed?100:null);
    const status=progress===100?'Complete':official?.blocked?'Blocked':
      progress===null?'Unreported':progress===0?'Not started':'In progress';
    return {objective,result,row,history,official,pending,returned,priority,inherited,progress,status};
  })));
}

export function reviewSummary(rows) {
  const count=rows.length;
  const done=rows.filter(item=>item.status==='Complete').length;
  const blocked=rows.filter(item=>item.status==='Blocked').length;
  const unreported=rows.filter(item=>item.progress===null).length;
  const pending=rows.filter(item=>item.pending).length;
  const average=count?Math.round(rows.reduce((sum,item)=>sum+(item.progress??0),0)/count):null;
  return {count,done,blocked,unreported,pending,average};
}

export function visibleReviews(rows,filters) {
  const {period,month,priority,status,progress,order,owner,query}=filters;
  const filtered=rows.filter(item=>{
    const {row,objective,result}=item;
    return (!period||objective.quarter===period)&&(!month||String(row.month)===month)
      &&(!owner||item.owner===owner)&&(!priority||(item.priority||'None')===priority)
      &&(!status||(status==='Needs review'?item.pending:status==='Changes requested'?item.returned:item.status===status))
      &&(!progress||(progress==='Missing'?item.progress===null:
        item.progress!==null&&(progress==='Below 50%'?item.progress<50:item.progress>=50)))
      &&(!query||[objective.code,objective.title,result.code,result.label,row.title]
        .some(value=>String(value||'').toLowerCase().includes(query.trim().toLowerCase())));
  });
  if (order==='Priority') filtered.sort((a,b)=>(a.priority||'Z').localeCompare(b.priority||'Z'));
  if (order==='Lowest progress') filtered.sort((a,b)=>(a.progress??-1)-(b.progress??-1));
  if (order==='Month') filtered.sort((a,b)=>a.row.month-b.row.month);
  return filtered;
}

export function reviewMode({pending,admin,actor,owns}) {
  if (!pending) return (admin || owns)?'submit':'history';
  return admin&&String(pending.actor)!==String(actor)?'decide':'history';
}
