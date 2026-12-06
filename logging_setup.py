"""
Call configure_logging() once, at the top of pos_app.py and dashboard_app.py.
Every error anywhere in the project then gets written to pos_errors.log
with the module and function name attached, e.g.:

    2026-09-19 11:04:02 | ERROR | billing.save_order | ...

That's the difference between "something broke" and "billing.py line 88
broke, here's why" the next time you're debugging at 9pm with a queue
at the counter.
"""

import logging
from config import LOG_PATH


def configure_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(module)s.%(funcName)s | %(message)s",
        handlers=[
            logging.FileHandler(LOG_PATH),
            logging.StreamHandler(),
        ],
    )