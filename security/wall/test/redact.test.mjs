// SEC-010: the model gateway's redaction (security/wall/redact.mjs).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { redact, redactMessages, redactedCount } from '../redact.mjs';

const CANARIES = {
  iban: ['GB82WEST12345698765432', 'GB82 WEST 1234 5698 7654 32', 'DE89370400440532013000'],
  sort_code: ['12-34-56', '20 00 00', 'sort code: 200000'],
  account_number: ['31926819', 'account no 0012345678'],
  ni_number: ['QQ010010C', 'AB 12 34 56 C'],
  ssn: ['123-45-6789'],
  card_number: ['4111 1111 1111 1111', '5555555555554444'],
};

test('every bank and national ID shape is removed and counted, and nothing of it is left', () => {
  for (const [rule, values] of Object.entries(CANARIES)) {
    for (const v of values) {
      const { text, found } = redact(`Please pay ${v} today.`);
      assert.ok(found[rule] >= 1, `${rule}: ${v} -> ${text}`);
      const digits = v.replace(/\D/g, '');
      assert.ok(!text.includes(v) && (digits.length < 6 || !text.replace(/\D/g, '').includes(digits)), `${rule}: ${v} -> ${text}`);
      assert.match(text, /\[[a-z_]+ removed\]/);
    }
  }
});

test('ordinary text, dates, money and ids are left alone', () => {
  for (const s of ['Headcount was 1,234 on 2026-12-03.', 'Pay grade G7, cost center CC-1042, 37.5 hours',
    'GB00WEST12345698765432 has bad check digits', 'Order 1234567 shipped', 'Version 4.1.2', 'Room 12-B']) {
    const r = redact(s);
    assert.equal(r.text, s, s);
    assert.equal(redactedCount(r.found), 0, s);
  }
});

test('a chat request is redacted all the way down, tool results included', () => {
  const req = [
    { role: 'system', content: 'You help HR.' },
    { role: 'user', content: [{ type: 'text', text: 'My IBAN is GB82WEST12345698765432' }] },
    { role: 'assistant', content: [{ type: 'tool_use', id: 't1', name: 'look', input: { q: 'NI QQ010010C' } }] },
    { role: 'user', content: [{ type: 'tool_result', tool_use_id: 't1', content: 'account 31926819, sort code 12-34-56' }] },
  ];
  const { messages, found } = redactMessages(req);
  const flat = JSON.stringify(messages);
  for (const v of ['GB82WEST12345698765432', 'QQ010010C', '31926819', '12-34-56']) assert.ok(!flat.includes(v), v);
  assert.deepEqual(found, { iban: 1, ni_number: 1, account_number: 1, sort_code: 1 });
  assert.equal(messages[0].content, 'You help HR.');
});

test('hidden, folded, re-spaced and split numbers are removed too', () => {
  const iban = 'GB82WEST12345698765432';
  const cases = [
    'GB82-WEST-1234-5698-7654-32',                       // hyphens
    'GB82​WEST​12345698765432',                // zero-width spaces
    'ＧＢ８２ＷＥＳＴ１２３４５６９８７６５４３２',          // full-width
    'QQ.12.34.56.C', 'QQ 12 34 56 C',                    // NI with dots or spaces
    '123 45 6789', '123.45.6789',                         // SSN with spaces or dots
  ];
  for (const c of cases) {
    const r = redact(`see ${c} please`);
    assert.ok(redactedCount(r.found) > 0, c);
    assert.ok(!/\d{4}/.test(r.text.replace(/\[[a-z_]+ removed\]/g, '')), `${c} -> ${r.text}`);
  }
  // A value used as an object key.
  const k = redactMessages([{ role: 'tool', content: { [iban]: 'x' } }]);
  assert.ok(!JSON.stringify(k.messages).includes('98765432'));
  // An IBAN split across two messages at a group boundary.
  const split = redactMessages([{ role: 'user', content: 'GB82 WEST 1234' }, { role: 'user', content: '5698 7654 32' }]);
  assert.ok(redactedCount(split.found) > 0);
  assert.ok(!JSON.stringify(split.messages).includes('7654'));
  assert.equal(split.messages[0].role, 'user');           // the structure stays readable
  // Words in front of an account or sort code, and an IBAN with a space between every character.
  for (const c of ['acct 1234567', 'a/c 1234567', 'sort 123456', 'G B 8 2 W E S T 1 2 3 4 5 6 9 8 7 6 5 4 3 2']) {
    const r = redact(`it is ${c} thanks`);
    assert.ok(redactedCount(r.found) > 0, c);
    assert.ok(r.text.endsWith(' thanks'), `${c} -> ${r.text}`);
    assert.ok(!/\d/.test(r.text), `${c} -> ${r.text}`);
  }
  // Ordinary numbered text across messages is not touched by the joined check.
  const plain = redactMessages([{ role: 'user', content: 'Team 1234' }, { role: 'user', content: 'has 5678 hours' }]);
  assert.equal(redactedCount(plain.found), 0);
});
