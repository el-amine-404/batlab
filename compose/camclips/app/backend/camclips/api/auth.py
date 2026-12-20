"""Who asks, for every route but health and signing in: a person by the
page's session cookie, or an app by its API key (batlab_common/web.py)."""

from batlab_common.web import Gate, RequestLog  # noqa: F401 (the app's too)

from ..accounts import KEY_DEFAULT, PERMISSIONS

gate = Gate("camclips", PERMISSIONS, user_default=["clips"], key_default=KEY_DEFAULT, key_for="a script")
principal = gate.principal
Who = gate.Who
need = gate.need
