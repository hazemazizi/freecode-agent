Prices are always shown with `$`. Add a `"currency"` setting to `SETTINGS` in `config.py` (default `"USD"`) and
use it everywhere prices are shown (`money.py` and `invoice.py`): USD → `$12.50`, EUR → `12.50 €`,
GBP → `£12.50`. `python invoice.py` must keep working.
