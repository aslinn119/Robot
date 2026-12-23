import {test} from 'node:test';
import assert from 'node:assert/strict';
import {optionsFrom,sessionView} from '../web/console/v2.mjs';

test('manual rule boundary and zero questions',()=>{
  const base={mode:'player_hides',runtime_mode:'robot',rule_source:'manual',max_questions:'0',max_lies:'0',voice_next:true};
  assert.equal(optionsFrom(base).max_questions,0);
  for(const pair of [[33,0],[7,8],[-1,0],[3.2,0]]) assert.throws(()=>optionsFrom({...base,max_questions:pair[0],max_lies:pair[1]}));
});
test('no action without enabled authenticated service',()=>{
  assert.equal(sessionView(null,true).canStart,false);
  assert.equal(sessionView({enabled:false,phase:'idle'},true).canStart,false);
  assert.equal(sessionView({enabled:true,phase:'idle'},false).canStart,false);
});
test('active negotiation, review and voice-next prevent duplicate games',()=>{
  for(const phase of ['starting','negotiating','playing','reviewing','confirming_next']) {
    const view=sessionView({enabled:true,phase},true);
    assert.equal(view.canStart,false);assert.equal(view.canNext,false);
  }
});
test('next buttons require completed review and current permission',()=>{
  const s={enabled:true,phase:'awaiting_next',review:{},rules:{max_questions:6,max_lies:1}};
  assert.equal(sessionView(s,true).canNext,true);
  assert.equal(sessionView(s,false).canNext,false);
  assert.equal(sessionView(s,true).rules,'6 问 / 最多 1 次说谎');
});
