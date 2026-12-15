"""The emails the identity module sends: short, in Spanish, text and HTML.

Links carry their token in the URL fragment (`#token=`), built by the caller. Every
value that goes into the HTML is escaped.
"""

from html import escape

from app.shared.mail import EmailMessage


def _message(
    to: str, subject: str, intro: str, link_label: str, link: str, outro: str
) -> EmailMessage:
    text = f"{intro}\n\n{link_label}\n{link}\n\n{outro}\n"
    html = (
        f"<p>{escape(intro)}</p>"
        f'<p><a href="{escape(link, quote=True)}">{escape(link_label)}</a></p>'
        f"<p>{escape(link)}</p>"
        f"<p>{escape(outro)}</p>"
    )
    return EmailMessage(to=to, subject=subject, text=text, html=html)


def verification_email(to: str, link: str) -> EmailMessage:
    return _message(
        to,
        "Verificá tu email",
        "Gracias por registrarte. Confirmá tu email para poder iniciar sesión.",
        "Verificar mi email",
        link,
        "El enlace vence en 24 horas. Si no creaste una cuenta, ignorá este mensaje.",
    )


def reset_email(to: str, link: str) -> EmailMessage:
    return _message(
        to,
        "Restablecé tu contraseña",
        "Pediste restablecer tu contraseña.",
        "Elegir una contraseña nueva",
        link,
        "El enlace vence en 30 minutos. Si no lo pediste, ignorá este mensaje.",
    )


def already_registered_email(to: str, reset_link: str) -> EmailMessage:
    return _message(
        to,
        "Ya tenés una cuenta",
        "Alguien intentó registrarse con este email, que ya tiene una cuenta.",
        "Si olvidaste tu contraseña, podés restablecerla acá",
        reset_link,
        "Si fuiste vos, no hace falta hacer nada más. Si no, ignorá este mensaje.",
    )
