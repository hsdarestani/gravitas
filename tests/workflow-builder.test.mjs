import assert from 'node:assert/strict';
import test from 'node:test';
import { canvasHistory, moveSelection, sameCanvas } from '../assets/workspace-v2/workflow-builder.js';

test('moving a selection uses the same snapped delta for each node', () => {
  const first={item:{id:'10'},x:100,y:100};
  const second={item:{id:'11'},x:150,y:170};
  assert.deepEqual(moveSelection([first,second],first,18,8,true),[
    {item:first.item,x:112,y:112},{item:second.item,x:162,y:182},
  ]);
  assert.deepEqual(moveSelection([first,second],first,-600,-600,false),[
    {item:first.item,x:50,y:56},{item:second.item,x:100,y:126},
  ]);
});

test('history follows acknowledged revisions and rejects concurrent changes', () => {
  const history=canvasHistory();
  const first={positions:{task:{x:1,y:2}}};
  const second={positions:{task:{x:3,y:4}}};
  history.saved(0,1,first);
  assert.deepEqual(history.previous('undo',1),first);
  assert.equal(history.previous('undo',2),undefined);
  history.restored('undo',1,2,second);
  assert.deepEqual(history.previous('redo',2),second);
  history.restored('redo',2,3,first);
  assert.deepEqual(history.previous('undo',3),first);
  history.saved(8,9,second);
  assert.deepEqual(history.previous('undo',9),second);
  assert.equal(history.previous('redo',9),undefined);
});

test('retry confirmation compares JSON values independent of key order', () => {
  assert.equal(sameCanvas({positions:{task:{x:1,y:2}},groups:[]},{groups:[],positions:{task:{y:2,x:1}}}),true);
  assert.equal(sameCanvas({edges:[['1','2']]},{edges:[['2','1']]}),false);
});
