"""
Repository for immutable installment confirmation snapshots.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from vestry.ledger.db import session_scope
from vestry.ledger.models import InstallmentConfirmationModel, InstallmentModel
from vestry.ledger.repositories.base import LedgerRepositoryBase


class LedgerInstallmentConfirmationRepository(LedgerRepositoryBase):
    """CRUD operations for installment confirmation snapshots."""

    async def create(
        self,
        *,
        installment_id: str,
        snapshot: dict[str, Any],
        session: AsyncSession | None = None,
    ) -> dict[str, Any]:
        if session is not None:
            return await self._create_with_session(
                session,
                installment_id=installment_id,
                snapshot=snapshot,
            )

        async with session_scope() as managed_session:
            return await self._create_with_session(
                managed_session,
                installment_id=installment_id,
                snapshot=snapshot,
            )

    async def get_by_installment_id(self, installment_id: str) -> dict[str, Any] | None:
        async with session_scope() as session:
            ledger_id = await self._resolve_ledger_id(session)
            row = (
                (
                    await session.execute(
                        select(InstallmentConfirmationModel).where(
                            InstallmentConfirmationModel.ledger_id == ledger_id,
                            InstallmentConfirmationModel.installment_id
                            == self._coerce_uuid(installment_id),
                        )
                    )
                )
                .scalars()
                .first()
            )
            if row is None:
                return None
            return self._to_dict(row)

    async def _create_with_session(
        self,
        session: AsyncSession,
        *,
        installment_id: str,
        snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        ledger_id = await self._resolve_ledger_id(session)
        installment_uuid = self._coerce_uuid(installment_id)
        installment = await session.get(InstallmentModel, installment_uuid)
        if installment is None or installment.ledger_id != ledger_id:
            raise ValueError("Installment not found")
        row = InstallmentConfirmationModel(
            ledger_id=ledger_id,
            installment_id=installment_uuid,
            snapshot=snapshot,
        )
        session.add(row)
        await session.flush()
        return self._to_dict(row)

    def _to_dict(self, row: InstallmentConfirmationModel) -> dict[str, Any]:
        return {
            "id": self._uuid_str(row.id),
            "installment_id": self._uuid_str(row.installment_id),
            "snapshot": row.snapshot,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
