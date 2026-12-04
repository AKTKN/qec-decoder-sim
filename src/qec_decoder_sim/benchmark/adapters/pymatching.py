"""Historical module path for the relocated pymatching adapter."""

import sys

from ...decoders.adapters import pymatching

sys.modules[__name__] = pymatching
