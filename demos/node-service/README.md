# Inventory service

An original demonstration API for repository repair. Run `npm start` and open `http://127.0.0.1:9002/?sku=book` or `?sku=unknown`.

Missing product identifiers must report zero available stock. Existing and zero-stock products must preserve their inventory values. Run `npm test`.

This repository intentionally provides a controlled educational workload. Its defects are injected for demonstration; they are not discovered production incidents.
