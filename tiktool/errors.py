"""Exceptions de l'application, avec un message lisible pour l'utilisateur."""


class TiktoolError(Exception):
    """Erreur prévue : `message` est affiché tel quel dans l'interface."""

    def __init__(self, message: str, detail: str | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail  # détail technique, écrit seulement dans le journal


class InvalidInput(TiktoolError):
    """Saisie invalide (lien, profil, réglage)."""


class NetworkError(TiktoolError):
    """TikTok injoignable, délai dépassé, etc."""


class ApiError(TiktoolError):
    """Réponse d'erreur renvoyée par une API TikTok."""


class NotConnected(TiktoolError):
    """Action qui nécessite un compte TikTok connecté via OAuth."""
