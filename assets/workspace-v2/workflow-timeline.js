import { dayIndex } from './timing.js';
import { isScheduleDate } from './task-schedule.js';
import { offsetScheduleDate } from './workflow-schedule.js';

export function timelineLayout(items, today, workflowDeadline) {
  const dates=[today,workflowDeadline,...items.flatMap(item=>[item.startDate,item.dueDate])]
    .filter(isScheduleDate).sort();
  const first=dates[0];
  const span=Math.max(14,dayIndex(dates.at(-1))-dayIndex(first)+1);
  const step=Math.ceil(span/8);
  const position=date=>(dayIndex(date)-dayIndex(first))/span*100;
  const ticks=Array.from({length:Math.ceil(span/step)},(_,index)=>offsetScheduleDate(first,index*step))
    .filter(Boolean).map(date=>({date,x:position(date)}));
  const rows=items.map(item=>{
    const start=item.startDate||item.dueDate;
    const finish=item.dueDate||start;
    const bar=start ? {x:position(start),width:Math.max(1,dayIndex(finish)-dayIndex(start)+1)/span*100} : null;
    return {item,bar};
  });
  return {first,span,ticks,rows,today:position(today),deadline:workflowDeadline ? position(workflowDeadline) : null};
}

export function bindWorkflowTimeline(timeline, onOpen) {
  if (!timeline) return;
  let drag;
  let handledClick;
  const span=Number(timeline.dataset.timeline);
  timeline.addEventListener('pointerdown',event=>{
    const button=event.target.closest('[data-schedule-bar]');
    if (!button || !event.isPrimary || event.button!==0) return;
    const track=button.parentElement.getBoundingClientRect();
    drag={button, x:event.clientX, width:track.width, left:track.left, pointer:event.pointerId, days:0, moved:false};
    button.setPointerCapture(event.pointerId);
  });
  timeline.addEventListener('pointermove',event=>{
    if (!drag || drag.pointer!==event.pointerId || !drag.width) return;
    const dx=event.clientX-drag.x;
    drag.moved=Math.abs(dx)>=4;
    drag.days=drag.moved?Math.round(dx/drag.width*span):0;
    drag.button.style.setProperty('--shift',drag.days/span*drag.width+'px');
    if (drag.button.hasAttribute('data-undated')&&drag.moved) {
      drag.drop=offsetScheduleDate(timeline.dataset.firstDate,Math.min(span-1,Math.max(0,Math.round((event.clientX-drag.left)/drag.width*span))));
    } else drag.drop='';
  });
  const finish=event=>{
    if (!drag || drag.pointer!==event.pointerId) return;
    const {button,days,drop}=drag;
    drag=undefined;
    button.style.removeProperty('--shift');
    if (event.type==='pointerup' && (days||drop)) {
      handledClick=button;
      onOpen(button.dataset.scheduleBar,drop?0:days,drop);
      setTimeout(()=>{if (handledClick===button) handledClick=undefined;},0);
    }
  };
  timeline.addEventListener('pointerup',finish);
  timeline.addEventListener('pointercancel',finish);
  timeline.addEventListener('lostpointercapture',finish);
  timeline.addEventListener('click',event=>{
    const button=event.target.closest('[data-schedule-bar]');
    if (button && button!==handledClick) onOpen(button.dataset.scheduleBar,0);
  });
}
