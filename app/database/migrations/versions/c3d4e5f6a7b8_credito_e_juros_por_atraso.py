"""crédito do cliente e juros por atraso

- pagamentos.valor_credito_gerado: quanto do pagamento passou do que o
  cliente devia e virou crédito (para o comprovante e o histórico; o saldo
  de crédito em si é o que ainda não foi aplicado em nenhuma compra).
- pagamentos.juros_dispensado: o Administrador dispensou os juros neste
  recebimento.
- pagamento_compra.valor_juros: parte do que foi pago numa compra que era
  juros (valor_aplicado continua sendo só a parte da compra).
- compras.data_inicio_juros: de quando contam os juros de uma compra
  "Resto" (a data da compra original); vazio = a própria data da compra.

Todas com valor padrão no banco: computadores ainda na versão anterior
continuam gravando normalmente.

Revision ID: c3d4e5f6a7b8
Revises: b7c1e2d4f5a6
Create Date: 2026-12-10 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, None] = 'b7c1e2d4f5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'pagamentos',
        sa.Column('valor_credito_gerado', sa.Numeric(12, 2), nullable=False, server_default='0'),
    )
    op.add_column(
        'pagamentos',
        sa.Column('juros_dispensado', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        'pagamento_compra',
        sa.Column('valor_juros', sa.Numeric(12, 2), nullable=False, server_default='0'),
    )
    op.add_column('compras', sa.Column('data_inicio_juros', sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column('compras', 'data_inicio_juros')
    op.drop_column('pagamento_compra', 'valor_juros')
    op.drop_column('pagamentos', 'juros_dispensado')
    op.drop_column('pagamentos', 'valor_credito_gerado')
