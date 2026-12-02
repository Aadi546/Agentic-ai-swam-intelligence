'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const {stockFor} = require('../src/service');

test('existing SKU preserves inventory', () => assert.equal(stockFor({book: 5}, 'book'), 5));
test('missing SKU has zero available stock', () => assert.equal(stockFor({book: 5}, 'unknown'), 0));
test('zero stock stays zero', () => assert.equal(stockFor({pen: 0}, 'pen'), 0));
test('empty inventory reports zero', () => assert.equal(stockFor({}, 'book'), 0));
