# Checkout service

An original demonstration API for repository repair. Run `python src/service.py` and open `http://127.0.0.1:9001/?subtotal=100`. Add `&tax=0.1` for explicit tax.

Guest checkout must succeed with zero tax. Negative subtotals must raise an error. Normal checkout behavior must be preserved. Run `python -m pytest tests -q`.

This repository intentionally provides a controlled educational workload. Its defects are injected for demonstration; they are not discovered production incidents.
