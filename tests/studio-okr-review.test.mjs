import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const source=readFileSync(new URL('../assets/workspace-v2/okr-review.js',import.meta.url));
const {reviewRows,visibleReviews,reviewSummary,reviewMode}=await import('data:text/javascript;base64,'+source.toString('base64'));
const result={label:'Adoption',priority:'p2',monthly:[
  {month:1,title:'Pilot',progress_percent:null},
  {month:2,title:'Launch',progress_percent:0},
  {month:3,title:'Measure',completed:true},
  {month:4,title:'Follow-up',progress_percent:40,reviews:[
    {kind:'report',progress:90,priority:'P4'},{kind:'review',progress:40,priority:'P0',blocked:true},
  ]},
]};
const rows=reviewRows([{quarter:'Q1',title:'Retention',results:[result]}]);

test('official values distinguish missing from zero and average all planned months',()=>{
  assert.deepEqual(rows.map(item=>item.status),['Unreported','Not started','Complete','Blocked']);
  assert.deepEqual(reviewSummary(rows),{count:4,done:1,blocked:1,unreported:1,pending:1,average:35});
  assert.equal(reviewSummary([]).average,null);
  assert.equal(rows[3].pending.progress,90);
  assert.equal(rows[3].progress,40);
});
test('filters compose across the hierarchy and never mutate board order',()=>{
  const matches=visibleReviews(rows,{period:'Q1',month:'4',status:'Needs review',priority:'P0',progress:'Below 50%',query:'adoption'});
  assert.deepEqual(matches,[rows[3]]);
  assert.equal(visibleReviews(rows,{priority:'P2',progress:'Missing'}).length,1);
  assert.equal(visibleReviews(rows,{period:'Q2'}).length,0);
  assert.equal(visibleReviews(rows,{order:'Priority'})[0].row.month,4);
  assert.equal(rows[0].row.month,1);
});
test('a correction request never becomes official and is filterable',()=>{
  const returned={kind:'changes_requested',progress:90,priority:'P4',blocked:false};
  const item={...result.monthly[3],reviews:[returned,...result.monthly[3].reviews]};
  const entries=reviewRows([{results:[{monthly:[item]}]}]);
  assert.equal(entries[0].pending,null);
  assert.equal(entries[0].returned,returned);
  assert.equal(entries[0].priority,'P0');
  assert.equal(entries[0].status,'Blocked');
  assert.equal(reviewSummary(entries).average,40);
  assert.deepEqual(visibleReviews(entries,{status:'Changes requested'}),entries);
  assert.deepEqual(visibleReviews(entries,{status:'Needs review'}),[]);
});
test('administrators may report without reassignment but cannot decide their own reports',()=>{
  const actor='12',pending={actor:12};
  assert.equal(reviewMode({admin:true,owns:true,actor}),'submit');
  assert.equal(reviewMode({admin:true,owns:false,actor}),'submit');
  assert.equal(reviewMode({admin:false,owns:false,actor}),'history');
  assert.equal(reviewMode({admin:false,owns:true,actor}),'submit');
  assert.equal(reviewMode({admin:true,owns:false,actor,pending}),'history');
  assert.equal(reviewMode({admin:true,owns:true,actor,pending}),'history');
  assert.equal(reviewMode({admin:true,owns:false,actor:'25',pending}),'decide');
  assert.equal(reviewMode({admin:false,owns:true,actor:'25',pending}),'history');
});
