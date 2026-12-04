"""Historical module path for the paper Relay relay_priors helper."""

import sys

from ....decoders.adapters._paper_relay_vendor import relay_priors

sys.modules[__name__] = relay_priors
