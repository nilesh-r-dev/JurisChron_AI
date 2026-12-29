import { test } from 'node:test'
import assert from 'node:assert/strict'
import { initialEntranceView, showPublicEntrance } from './entranceState.js'

test('ordinary guests enter through the public home, not protected content', () => {
  assert.equal(initialEntranceView({pathname:'/'}),null)
  assert.equal(showPublicEntrance({session:null}),true)
})
test('OAuth callbacks, signup verification, password recovery and deep links bypass the public home', () => {
  for(const flag of ['callbackRequested','recoveryRequested','pendingRecovery','pendingSignup']){
    assert.equal(initialEntranceView({pathname:'/',[flag]:true}),'login')
  }
  assert.equal(initialEntranceView({pathname:'/settings'}),'login')
})
test('sign-in/register, errors, reset notices, and signed-in accounts bypass the public home', () => {
  for(const value of [
    {authView:'login'}, {authView:'register'}, {authNotice:'Try again'},
    {resetMessage:'Password updated'}, {recovery:true}, {session:{user:{id:'fixture'}}},
  ])assert.equal(showPublicEntrance(value),false)
})
