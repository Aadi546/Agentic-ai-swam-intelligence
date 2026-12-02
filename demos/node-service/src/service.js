'use strict';
const http = require('node:http');
const {randomUUID} = require('node:crypto');

function stockFor(stock, sku) {
  return stock[sku] ?? 0;
}

function createServer() {
  return http.createServer((req, res) => {
    const url = new URL(req.url, 'http://localhost');
    const sku = url.searchParams.get('sku') || 'book';
    try {
      const available = stockFor({book: 5, pen: 0}, sku);
      if (!Number.isFinite(available) || available < 0) throw new TypeError('Inventory response must contain nonnegative numeric stock');
      res.writeHead(200, {'Content-Type': 'application/json'});
      res.end(JSON.stringify({sku, available}));
    } catch (error) {
      if (process.env.DEPLOYMENT_ID) console.log(JSON.stringify({kind: 'runtime_event', event_id: randomUUID(),
        deployment_id: process.env.DEPLOYMENT_ID, commit: process.env.SOURCE_COMMIT, error_type: error.name,
        message: error.message, stack_trace: error.stack, location: 'src/service.js:stockFor', timestamp: new Date().toISOString()}));
      res.writeHead(500, {'Content-Type': 'application/json'});
      res.end(JSON.stringify({error: error.message}));
    }
  });
}

module.exports = {stockFor, createServer};
if (require.main === module) {
  createServer().listen(9002, process.env.BIND_HOST || '127.0.0.1', () => console.log('Inventory: http://127.0.0.1:9002/?sku=book'));
}
