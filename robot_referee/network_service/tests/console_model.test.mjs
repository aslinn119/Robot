import test from 'node:test';
import assert from 'node:assert/strict';
import {pendingText,resultText,controlEvent,resetEvent,allowedControls} from '../web/console/model.mjs';

test('private registration and early result fields never appear in display text', () => {
  assert.equal(pendingText({kind:'register',number:9}),'私密识牌确认中，牌值不公开。');
  assert.equal(resultText({phase:'waiting_question',result:{outcome:'guesser_win',revealed_number:9,lie_count:1}}),'');
});
test('finished results may reveal the final public audit', () => {
  assert.match(resultText({phase:'finished',result:{outcome:'guesser_win',revealed_number:7,lie_count:1}}),/真实数字 7/);
});
test('controls bind the latest game and epoch, while historical views stay read-only', () => {
  const state={game_id:'a'.repeat(32),input_epoch:3,phase:'paused',paused:true};
  const event=controlEvent('resume',state,'b'.repeat(32));
  assert.equal(event.input_epoch,3);assert.equal(event.game_id,state.game_id);
  assert.deepEqual(allowedControls(state,true,true),{create:false,pause:false,resume:false,exit:false});
  assert.equal(allowedControls(state,true).resume,true);
  assert.equal(allowedControls(state,false).resume,false);
});
test('module reset without an active game uses null bindings and explicit idle acknowledgement', () => {
  const event=resetEvent('D','d'.repeat(32),{phase:'finished',game_id:'a'.repeat(32)},'e'.repeat(32));
  assert.equal(event.game_id,null);assert.equal(event.input_epoch,null);
  assert.equal(event.payload.confirmed_idle,true);
  assert.throws(() => resetEvent('C','d'.repeat(32),null,'e'.repeat(32)));
});
