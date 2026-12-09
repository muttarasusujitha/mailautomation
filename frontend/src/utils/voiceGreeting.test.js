import test from 'node:test'
import assert from 'node:assert/strict'
import { addressUser, firstName } from './voiceGreeting.js'

test('the voice assistant addresses the signed-in user by first name', () => {
  assert.equal(addressUser('Done', { name: 'Suji Muttarasu' }), 'Done, Suji.')
  assert.equal(addressUser('Sorry', { name: '  Murali   Mohan M ' }), 'Sorry, Murali.')
})

test('an account without a name gets no name, never someone else\'s', () => {
  assert.equal(addressUser('Done', { name: '' }), 'Done.')
  assert.equal(addressUser('Done', null), 'Done.')
  assert.equal(firstName(undefined), '')
})
