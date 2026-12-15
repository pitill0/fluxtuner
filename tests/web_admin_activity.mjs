/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
import assert from 'node:assert/strict';
import { createAdminController } from './js/admin.js';

let admin = {id: 1, username: 'admin', is_admin: true};
let click;
let requests = [];
let mode = 'enabled';
let deferred;
const users = [
  {id: 1, username: 'admin', is_admin: true, is_active: true, approval_status: 'approved'},
  {id: 2, username: '<alice>', is_active: true, approval_status: 'approved'},
  {id: 3, username: 'unknown', is_active: true, approval_status: 'approved'},
];
const activity = {enabled: true, registered: 3, active_15m: 1, active_24h: 2,
  active_7d: 2, active_30d: 2, new_24h: 0, new_7d: 1, new_30d: 3,
  as_of: '2026-12-15T12:00:00Z', users: [
    {user_id: 1, last_seen_at: '2026-12-14T12:00:00Z', last_login_at: null, recent: false},
    {user_id: 2, last_seen_at: '2026-12-15T11:59:00Z', last_login_at: '2026-12-15T11:00:00Z', recent: true},
    {user_id: 3, last_seen_at: '<img src=x>', recent: false},
  ]};
const node = {innerHTML: '', addEventListener(type, cb) {click = cb;}, querySelector() {return null;}};
const reply = data => ({ok: true, json: async () => data});
const controller = createAdminController({usersNode: node, getCurrentUser: () => admin,
  apiFetch: async url => {
    requests.push(url);
    if (url === '/api/admin/users') return reply({users, count: users.length});
    if (mode === 'fail') throw new Error('offline');
    if (mode === 'pending') return new Promise(resolve => {deferred = resolve;});
    if (mode === 'disabled') return reply({...activity, enabled: false, users: [], active_15m: null});
    return reply(activity);
  }});
await controller.loadUsers();
assert.deepEqual(requests, ['/api/admin/users', '/api/admin/activity']);
assert.match(node.innerHTML, /Recently active/);
assert.match(node.innerHTML, /Web accounts with password/);
assert.match(node.innerHTML, /hidden tabs send heartbeats only during playback/);
assert.match(node.innerHTML, /Dates older than 24 hours are rounded down to the hour/);
assert.match(node.innerHTML, /data-render-number="0"/);
assert.match(node.innerHTML, /Not recorded/);
assert.ok(!node.innerHTML.includes('<img src=x>'));
assert.ok(node.innerHTML.indexOf('&lt;alice&gt;') < node.innerHTML.indexOf('<strong>admin</strong>'));
click({target: {closest: () => true}});
assert.ok(node.innerHTML.indexOf('&lt;alice&gt;') > node.innerHTML.indexOf('<strong>admin</strong>'));
assert.equal(requests.length, 2);
await controller.loadUsersIfNeeded();
assert.equal(requests.length, 2);
mode = 'disabled';
await controller.loadUsers();
assert.match(node.innerHTML, /Activity tracking is disabled/);
assert.ok(!node.innerHTML.includes('Recently active'));
assert.ok(!node.innerHTML.includes('data-admin-activity-sort'));
mode = 'fail';
await controller.loadUsers();
assert.match(node.innerHTML, /Activity statistics unavailable/);
assert.match(node.innerHTML, /data-admin-user-action/);
mode = 'pending';
const pending = controller.loadUsers();
while (!deferred) await Promise.resolve();
admin = null;
controller.reset();
deferred(reply(activity));
await pending;
assert.ok(!node.innerHTML.includes('Recently active'));
assert.match(node.innerHTML, /Admin users will appear here/);
const before = requests.length;
await controller.loadUsers();
assert.equal(requests.length, before);
console.log('ADMIN_ACTIVITY_GATE=PASS');
