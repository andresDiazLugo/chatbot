"""Every micro-app's manifest, listed explicitly, like routers in ``main.py``.

The chatbot registry reads this list. Add a micro-app's ``MANIFEST`` here when it is
ready for chatbots to use.
"""

from app.chatbot.manifests import Manifest

MANIFESTS: tuple[Manifest, ...] = ()  # appointments and finance arrive in MVP step 2
