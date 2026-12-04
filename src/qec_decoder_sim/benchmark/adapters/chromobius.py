"""Historical module path for the relocated chromobius adapter."""

import sys

from ...decoders.adapters import chromobius

sys.modules[__name__] = chromobius
