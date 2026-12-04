"""Historical module path for the relocated chromobius_stock adapter."""

import sys

from ...decoders.adapters import chromobius_stock

sys.modules[__name__] = chromobius_stock
