"""Historical module path for the relocated relay_matrix adapter."""

import sys

from ...decoders.adapters import relay_matrix

sys.modules[__name__] = relay_matrix
