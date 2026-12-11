"""Testes de integração do crédito do cliente (``app.services.quitacao_service``).

Crédito é o que o cliente pagou além do que devia: fica guardado e abate
sozinho as próximas compras. Gravam no banco de testes; só rodam com
``RODAR_TESTES_INTEGRACAO=1``.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services import cliente_service, compra_service, pagamento_service, quitacao_service

pytestmark = pytest.mark.integration

HOJE = date.today()


@pytest.fixture
def cliente(usuario_admin_teste):
    criado = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Teste Credito {uuid.uuid4().hex[:6]}", [], [], []
    )
    yield criado
    cliente_service.excluir_cliente(usuario_admin_teste, criado.id)


def _em_aberto(cliente_id: str) -> list[Decimal]:
    ficha = cliente_service.obter_ficha(cliente_id)
    return sorted(c.valor for c in ficha.compras if c.status != "quitada")


def test_pagamento_sem_divida_vira_credito(usuario_admin_teste, cliente) -> None:
    resultado = pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("50.00"), HOJE)
    assert resultado.valor_credito_gerado == Decimal("50.00")
    assert quitacao_service.obter_credito(cliente.id) == Decimal("50.00")


def test_compra_nova_usa_o_credito_inteira(usuario_admin_teste, cliente) -> None:
    pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("50.00"), HOJE)

    compra = compra_service.registrar_compra(usuario_admin_teste, cliente.id, Decimal("20.00"), HOJE)

    assert compra.credito_usado == Decimal("20.00")
    assert compra.credito_restante == Decimal("30.00")
    assert _em_aberto(cliente.id) == []
    assert quitacao_service.obter_credito(cliente.id) == Decimal("30.00")


def test_compra_maior_que_o_credito_deixa_so_a_diferenca(usuario_admin_teste, cliente) -> None:
    pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("15.00"), HOJE)

    compra = compra_service.registrar_compra(usuario_admin_teste, cliente.id, Decimal("40.00"), HOJE)

    assert compra.credito_usado == Decimal("15.00")
    assert compra.credito_restante == Decimal("0")
    assert _em_aberto(cliente.id) == [Decimal("25.00")]
    assert quitacao_service.obter_credito(cliente.id) == Decimal("0")


def test_estornar_pagamento_que_so_virou_credito(usuario_admin_teste, cliente) -> None:
    pagamento = pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("30.00"), HOJE)

    pagamento_service.estornar_pagamento(usuario_admin_teste, pagamento.id)

    assert quitacao_service.obter_credito(cliente.id) == Decimal("0")


def test_estornar_credito_ja_usado_reabre_a_compra(usuario_admin_teste, cliente) -> None:
    pagamento = pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("30.00"), HOJE)
    compra_service.registrar_compra(usuario_admin_teste, cliente.id, Decimal("30.00"), HOJE)
    assert _em_aberto(cliente.id) == []

    pagamento_service.estornar_pagamento(usuario_admin_teste, pagamento.id)

    assert _em_aberto(cliente.id) == [Decimal("30.00")]


def test_estorno_que_reabre_compra_usa_o_credito_de_outro_pagamento(usuario_admin_teste, cliente) -> None:
    ontem = HOJE - timedelta(days=1)
    compra_service.registrar_compra(usuario_admin_teste, cliente.id, Decimal("20.00"), ontem)
    primeiro = pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("20.00"), ontem)
    pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("50.00"), HOJE)  # tudo crédito

    pagamento_service.estornar_pagamento(usuario_admin_teste, primeiro.id)

    # A compra reaberta já é paga com o crédito: nunca há crédito e dívida juntos.
    assert _em_aberto(cliente.id) == []
    assert quitacao_service.obter_credito(cliente.id) == Decimal("30.00")


def test_mesclar_credito_com_divida(usuario_admin_teste, cliente) -> None:
    devedor = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Teste Credito Devedor {uuid.uuid4().hex[:6]}", [], [], []
    )
    pagamento_service.registrar_pagamento(usuario_admin_teste, cliente.id, Decimal("10.00"), HOJE)
    compra_service.registrar_compra(usuario_admin_teste, devedor.id, Decimal("25.00"), HOJE)

    cliente_service.mesclar_clientes(usuario_admin_teste, cliente.id, [devedor.id])

    assert _em_aberto(cliente.id) == [Decimal("15.00")]
    assert quitacao_service.obter_credito(cliente.id) == Decimal("0")
