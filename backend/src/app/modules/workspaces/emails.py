"""The invitation email: short, in Spanish, text and HTML. Every value in the HTML is escaped."""

import re
from html import escape

from app.modules.workspaces.contract import WorkspaceRole
from app.shared.mail import EmailMessage

_ROLE_NAMES = {
    WorkspaceRole.OWNER: "propietario",
    WorkspaceRole.ADMIN: "administrador",
    WorkspaceRole.ADVISOR: "asesor",
    WorkspaceRole.TESTER: "tester",
    WorkspaceRole.VIEWER: "solo lectura",
}


_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")


def _one_line(value: str) -> str:
    """A name safe for a header and a single line of text: control characters become a space."""
    return _CONTROL.sub(" ", value).strip()


def invitation_email(
    to: str, workspace_name: str, inviter_name: str, role: WorkspaceRole, link: str
) -> EmailMessage:
    workspace_name, inviter_name = _one_line(workspace_name), _one_line(inviter_name)
    intro = f"{inviter_name} te invitó a unirte a {workspace_name} como {_ROLE_NAMES[role]}."
    label = "Aceptar la invitación"
    outro = (
        "El enlace vence en 7 días y sirve una sola vez. Para aceptarlo tenés que iniciar sesión "
        "con este mismo email. Si no esperabas esta invitación, ignorá este mensaje."
    )
    text = f"{intro}\n\n{label}\n{link}\n\n{outro}\n"
    html = (
        f"<p>{escape(intro)}</p>"
        f'<p><a href="{escape(link, quote=True)}">{escape(label)}</a></p>'
        f"<p>{escape(link)}</p>"
        f"<p>{escape(outro)}</p>"
    )
    return EmailMessage(to=to, subject=f"Te invitaron a {workspace_name}", text=text, html=html)
