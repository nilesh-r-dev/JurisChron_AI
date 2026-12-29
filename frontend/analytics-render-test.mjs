import assert from 'node:assert/strict';
import { createServer } from 'vite';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

const mock = {
  name: 'analytics-api-test', enforce: 'pre',
  resolveId(id) { if (id.endsWith('/useWorkspaceApi')) return '\0analytics-api'; },
  load(id) { if (id === '\0analytics-api') return 'export function useWorkspaceApi(){return async()=>({})}'; },
};
const server=await createServer({configFile:false,server:{middlewareMode:true},plugins:[mock,(await import('@vitejs/plugin-react')).default()]});
try {
  const { AnalyticsContent } = await server.ssrLoadModule('/src/pages/Analytics.jsx');
  const render = props => renderToStaticMarkup(React.createElement(AnalyticsContent,props));
  const metrics = {saved_chat_statuses:{report_ready:2,ok:12,retrieved:5,draft:3,partial:1,not_found:2,unavailable:4,clarification_required:1,needs_review:1},
    feedback_counts:{down:2,up:3},http_metrics:[],saved_verification_statuses:{},limitation:'Private saved activity only. No independent factual verification, HTTP timing or duration model is available.'};
  const cloud = render({metrics,duration:{status:'unavailable',limitation:'Duration prediction is not available.'}});
  assert.match(cloud, /Saved responses.*?<strong>31<\/strong>/);
  assert.match(cloud, /Completed answers.*?<strong>12<\/strong>/);
  assert.match(cloud, /Feedback submitted.*?<strong>5<\/strong>/);
  assert.match(cloud, /Source search results.*?<strong>5<\/strong>/);
  assert.match(cloud, /Helpful.*?<strong>3<\/strong>/);
  assert.match(cloud, /Unhelpful.*?<strong>2<\/strong>/);
  assert.doesNotMatch(cloud,/Saved turns:|No HTTP metrics|HTTP performance|Answer verification|Historical duration model|Duration prediction is not available|No independent factual verification/);
  const empty = render({metrics:{saved_chat_statuses:{},feedback_counts:{},http_metrics:[],saved_verification_statuses:{}}});
  assert.match(empty,/after you start a conversation/);
  assert.doesNotMatch(empty,/stat-card|dashboard-panel|Historical duration model/);
  const unavailable = render({metrics:null,error:'Could not refresh analytics.'});
  assert.match(unavailable,/role="alert"/);
  assert.doesNotMatch(unavailable,/stat-card|after you start a conversation/);
  assert.match(render({metrics:null,busy:true}),/Loading analytics/);
  const live = render({metrics:{...metrics,http_metrics:[{route:'/test',requests:5,mean_ms:123,max_ms:456,http_errors:1}],saved_verification_statuses:{verified:4}},duration:{status:'ready',evaluation:{mae_days:10,rmse_days:12,r2:.8},quality_warning:'Model evaluation warning'}});
  assert.match(live,/HTTP performance/);
  assert.match(live,/123/);
  assert.match(live,/Answer verification/);
  assert.match(live,/Historical duration model/);
  assert.match(live,/Mean absolute error/);
  assert.match(live,/Model evaluation warning/);
  const invalid = render({metrics:{saved_chat_statuses:{ok:-3,draft:'abc'},feedback_counts:{up:0},http_metrics:[{route:'/test',requests:0}],saved_verification_statuses:{verified:0}},duration:{status:'unavailable',evaluation:{mae_days:1}}});
  assert.doesNotMatch(invalid,/stat-card|dashboard-panel/);
  console.log('PASS: real totals, readable labels, feedback, zero activity, refresh errors, loading, optional measured panels, invalid metrics and unavailable model.');
} finally {await server.close();}
