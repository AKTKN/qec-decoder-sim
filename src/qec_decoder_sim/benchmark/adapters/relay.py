"""Historical module path for the relocated relay adapter."""

import sys

from ...decoders.adapters import relay

sys.modules[__name__] = relay
