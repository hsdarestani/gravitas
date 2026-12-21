import { dayAt, dayIndex, today } from './timing.js';

export const defaultReminderSettings={reportTime:'18:00',meetingLeadHours:5};
const tehranTime=(date,time)=>Date.parse(date+'T'+time+':00+03:30');

export function meetingStart(meeting) {
  return meeting.startAt || meeting.scheduled_for
    ? Date.parse(meeting.startAt||meeting.scheduled_for)
    : tehranTime(meeting.date,meeting.time);
}

export function meetingParticipant(meeting,actor) {
  return [meeting.owner?.id??meeting.owner,...(meeting.participants||meeting.participant_ids||[])]
    .some(id=>String(id)===String(actor));
}

export function systemReminderPlan(settings,actor,meetings,seen,now=Date.now()) {
  const {reportTime,meetingLeadHours}={...defaultReminderSettings,...settings};
  const date=today(now);
  const reportAt=tehranTime(date,reportTime);
  const alreadySent=key=>Object.hasOwn(seen||{},key);
  const reminders=[{key:'daily-report:'+date,type:'daily-report',target:date,at:reportAt}];
  if (alreadySent(reminders[0].key)) {
    const tomorrow=dayAt(dayIndex(date)+1);
    reminders[0]={key:'daily-report:'+tomorrow,type:'daily-report',target:tomorrow,at:tehranTime(tomorrow,reportTime)};
  }
  for (const meeting of meetings) {
    const start=meetingStart(meeting);
    if (!(start>now)||meeting.completedAt||['done','archived'].includes(meeting.status)||meeting.google?.cancelled||
        !meetingParticipant(meeting,actor)) continue;
    const key='meeting-agenda:'+meeting.id+':'+start;
    if (!alreadySent(key)) reminders.push({key,type:'meeting-agenda',target:String(meeting.id),
      at:start-meetingLeadHours*3600000,title:meeting.title,start});
  }
  return reminders.filter(row=>!alreadySent(row.key)&&Number.isFinite(row.at));
}
