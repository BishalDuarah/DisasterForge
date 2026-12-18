import json
import uuid
from typing import Any, Dict, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.template import ApplicationTemplate, TechnologyProfile
from app.repositories.template import (
    ApplicationTemplateRepository,
    TechnologyProfileRepository,
)


class TemplateCodeVersionExistsError(ValueError):
    """Raised when an ApplicationTemplate code+version already exists."""
    pass


class TechnologyProfileCodeVersionExistsError(ValueError):
    """Raised when a TechnologyProfile code+version already exists."""
    pass


class TemplateNotFoundError(ValueError):
    """Raised when an ApplicationTemplate does not exist."""
    pass


class TechnologyProfileNotFoundError(ValueError):
    """Raised when a TechnologyProfile does not exist."""
    pass


class DefinitionUnavailableError(ValueError):
    """Raised when a template/profile is not in an ACTIVE state."""
    pass


class InvalidStatusError(ValueError):
    """Raised when a template/profile status is not a defined value."""
    pass


class InvalidConfigurationError(ValueError):
    """Raised when definition configuration is malformed or unsafe."""
    pass


# Keys whose presence never has a place in inert configuration metadata.
_SECRET_KEY_HINTS = frozenset({
    "apikey",
    "api_key",
    "api_secret",
    "secret",
    "secrets",
    "password",
    "passwd",
    "passphrase",
    "token",
    "access_token",
    "refresh_token",
    "auth_token",
    "credential",
    "credentials",
    "private_key",
    "privatekey",
    "secret_key",
    "secretkey",
})

ALLOWED_STATUSES = ("ACTIVE", "INACTIVE")


def _contains_secret(config: Any) -> bool:
    """Recursively detect secret-like keys in a configuration structure."""
    if isinstance(config, dict):
        for key, value in config.items():
            key_l = str(key).strip().lower().replace("-", "_")
            if key_l in _SECRET_KEY_HINTS:
                return True
            if _contains_secret(value):
                return True
    elif isinstance(config, list):
        for item in config:
            if _contains_secret(item):
                return True
    return False


def validate_definition_configuration(
    config: Optional[Dict[str, Any]],
    *,
    require_sections: bool = False,
) -> None:
    """
    Validate that a template/profile configuration is inert, serializable
    metadata describing technologies/structure -- never code, never secrets.

    Rules:
      - None is allowed unless the definition must describe sections.
      - Provided configuration must be a JSON-serializable JSON object.
      - Secret-like keys (api key, password, token, credential, ...) are
        rejected at any nesting depth.
      - A profile must describe at least one technology section.
    """
    if config is None:
        if require_sections:
            raise InvalidConfigurationError(
                "Technology profile configuration must describe technology "
                "selections; empty configuration is not allowed."
            )
        return

    if not isinstance(config, dict):
        raise InvalidConfigurationError(
            "Definition configuration must be a JSON object."
        )

    if require_sections and not config:
        raise InvalidConfigurationError(
            "Technology profile configuration must describe technology "
            "selections; empty configuration is not allowed."
        )

    try:
        json.dumps(config)
    except (TypeError, ValueError) as exc:
        raise InvalidConfigurationError(
            "Definition configuration must be JSON-serializable."
        ) from exc

    if _contains_secret(config):
        raise InvalidConfigurationError(
            "Definition configuration must not contain secrets such as API "
            "keys, passwords, tokens, or credentials."
        )


def _validate_status(status: str) -> None:
    if status not in ALLOWED_STATUSES:
        raise InvalidStatusError(
            f"Status must be one of {', '.join(ALLOWED_STATUSES)}."
        )


class TemplateProfileService:
    """
    Domain-safe creation entry points for reusable application templates and
    technology profiles.

    The service:
      1. validates code/version uniqueness in the service layer,
      2. validates inert, secret-free configuration,
      3. enforces the template <-> profile (many-to-many) association.

    No LLM, no generation spec, no filesystem, no execution of configuration.
    """

    def __init__(self) -> None:
        self.template_repo = ApplicationTemplateRepository()
        self.profile_repo = TechnologyProfileRepository()

    # =================================================================
    # ApplicationTemplate
    # =================================================================

    async def create_template(
        self,
        db: AsyncSession,
        code: str,
        name: str,
        version: str,
        description: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        status: str = "ACTIVE",
    ) -> ApplicationTemplate:
        _validate_status(status)
        validate_definition_configuration(configuration, require_sections=False)

        code = code.strip()
        existing = await self.template_repo.get_by_code_version(db, code, version)
        if existing is not None:
            raise TemplateCodeVersionExistsError(
                f"Application template '{code}' version {version} already exists."
            )

        template = await self.template_repo.create(
            db=db,
            code=code,
            name=name,
            version=version,
            description=description,
            configuration=configuration,
            status=status,
        )
        await db.commit()
        await db.refresh(template)
        return template

    # =================================================================
    # TechnologyProfile
    # =================================================================

    async def create_technology_profile(
        self,
        db: AsyncSession,
        code: str,
        name: str,
        version: str,
        description: Optional[str] = None,
        configuration: Optional[Dict[str, Any]] = None,
        status: str = "ACTIVE",
    ) -> TechnologyProfile:
        _validate_status(status)
        validate_definition_configuration(configuration, require_sections=True)

        code = code.strip()
        existing = await self.profile_repo.get_by_code_version(db, code, version)
        if existing is not None:
            raise TechnologyProfileCodeVersionExistsError(
                f"Technology profile '{code}' version {version} already exists."
            )

        profile = await self.profile_repo.create(
            db=db,
            code=code,
            name=name,
            version=version,
            description=description,
            configuration=configuration,
            status=status,
        )
        await db.commit()
        await db.refresh(profile)
        return profile

    # =================================================================
    # Template <-> Profile association
    # =================================================================

    async def associate_profile_with_template(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
        profile_id: uuid.UUID,
    ) -> ApplicationTemplate:
        """Link a technology profile to a template (many-to-many)."""
        template = await self.template_repo.get_by_id(db, template_id)
        if template is None:
            raise TemplateNotFoundError("Application template not found.")

        profile = await self.profile_repo.get_by_id(db, profile_id)
        if profile is None:
            raise TechnologyProfileNotFoundError("Technology profile not found.")

        if template.status != "ACTIVE":
            raise DefinitionUnavailableError(
                "Application template is not available for association."
            )
        if profile.status != "ACTIVE":
            raise DefinitionUnavailableError(
                "Technology profile is not available for association."
            )

        await self.template_repo.associate_profile(db, template, profile)
        await db.commit()
        await db.refresh(template)
        return template

    async def list_profiles_for_template(
        self,
        db: AsyncSession,
        template_id: uuid.UUID,
    ) -> list[TechnologyProfile]:
        """List the technology profiles associated with a template."""
        template = await self.template_repo.get_by_id(db, template_id)
        if template is None:
            raise TemplateNotFoundError("Application template not found.")
        return await self.template_repo.list_profiles_for_template(db, template_id)


# =====================================================================
# Module-level singleton
# =====================================================================

template_profile_service = TemplateProfileService()