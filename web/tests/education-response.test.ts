import test from 'node:test';
import assert from 'node:assert/strict';
import {readEducationResponse} from '../lib/education-response';

test('plain proxy 500 is an observable service error, not a JSON parser exception', async () => {
  await assert.rejects(readEducationResponse(new Response('Internal Server Error', {status:500})),
    error => error instanceof Error && error.message === '服务暂时没有返回结果。请重新载入以确认保存状态。');
});

test('HTML gateway errors never expose proxy details', async () => {
  await assert.rejects(readEducationResponse(new Response('<html>private upstream path</html>', {status:502})),
    error => error instanceof Error && !error.message.includes('private') && !error.message.includes('Unexpected token'));
});

test('successful JSON returns saved submission state intact', async () => {
  const expected={outcome:'submitted',review_translation_pending:true,results:[{is_correct:true}]};
  assert.deepEqual(await readEducationResponse(Response.json(expected)),expected);
});

test('structured authorization and conflict errors keep their messages and parameters', async () => {
  const seen:unknown[]=[];
  const translate=(s:string,v?:Record<string,unknown>)=>{seen.push([s,v]);return s;};
  await assert.rejects(readEducationResponse(Response.json({detail:{message:'Denied {{role}}',values:{role:'parent'}}},{status:403}),translate),/Denied/);
  assert.deepEqual(seen,[['Denied {{role}}',{role:'parent'}]]);
  await assert.rejects(readEducationResponse(Response.json({detail:'Draft conflict'},{status:409})),/Draft conflict/);
});

test('malformed 200 and primitive success bodies fail visibly', async () => {
  for(const value of ['not json','null','42']){
    await assert.rejects(readEducationResponse(new Response(value)),/服务返回了无效响应/);
  }
});
