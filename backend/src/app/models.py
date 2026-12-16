"""Registry of every module's models.

SQLAlchemy resolves a foreign key only if the target table's model has been imported.
Services import their models lazily, so the entry points (``main.py``, ``cli.py``) and
Alembic import this file to load every model up front. Add each new ``models.py`` here.
"""

import app.chatbot.knowledge.models
import app.chatbot.models
import app.modules.contacts.models
import app.modules.conversations.models
import app.modules.executions.models
import app.modules.identity.models
import app.modules.plans.models
import app.modules.workspaces.models
import app.shared.ratelimit  # noqa: F401
