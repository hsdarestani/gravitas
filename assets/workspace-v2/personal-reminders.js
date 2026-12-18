const dayLength = 86_400_000;
const calendarDay = date => Date.UTC(date.getFullYear(),date.getMonth(),date.getDate()) / dayLength;

export function reminderWindow(reminder, now=Date.now()) {
  const start=new Date(reminder.at);
  if (!Number.isFinite(+start)||reminder.paused) return {};
  const step=reminder.repeat==='daily'?1:reminder.repeat==='weekly'?7:0;
  if (!step) return +start>now?{next:+start}:reminder.deliveredAt?{}:{due:+start};
  if (+start>now) return {next:+start};
  const offset=Math.max(0,Math.floor((calendarDay(new Date(now))-calendarDay(start))/step))*step;
  const occurrence=days=>{
    const date=new Date(start);
    date.setDate(start.getDate()+days);
    return +date;
  };
  const current=occurrence(offset);
  const latest=current>now?occurrence(offset-step):current;
  const next=current>now?current:occurrence(offset+step);
  return {next,due:latest>=+start&&latest>(Date.parse(reminder.deliveredAt)||0)?latest:undefined};
}
