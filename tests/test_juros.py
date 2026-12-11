"""Testes dos juros por atraso (``app.services.juros_service``).

O cálculo é puro. Os de recebimento gravam no banco de testes (com os
juros ligados só durante o teste) e só rodam com ``RODAR_TESTES_INTEGRACAO=1``.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.services.juros_service import ConfiguracaoJuros, fator, juros

HOJE = date(2026, 12, 10)
LIGADO = ConfiguracaoJuros(ativo=True, dias_para_comecar=45, ligado_em=date(2026, 1, 1))


def _juros_com_atraso(dias: int, configuracao: ConfiguracaoJuros = LIGADO) -> Decimal:
    return juros(Decimal("100.00"), HOJE - timedelta(days=dias), HOJE, configuracao)


@pytest.mark.parametrize(
    ("dias", "esperado"),
    [
        (0, "0.00"),
        (44, "0.00"),  # ainda no prazo
        (45, "5.00"),  # multa de 5% ao completar o prazo
        (51, "5.00"),
        (52, "6.05"),  # +1% sobre 105,00 a cada 7 dias
        (59, "7.11"),
        (66, "8.18"),
    ],
)
def test_juros_por_dias_de_atraso(dias: int, esperado: str) -> None:
    assert _juros_com_atraso(dias) == Decimal(esperado)


def test_juros_desligados_nao_cobram_nada() -> None:
    desligado = ConfiguracaoJuros(ativo=False, dias_para_comecar=45, ligado_em=date(2026, 1, 1))
    assert _juros_com_atraso(200, desligado) == Decimal("0")


def test_prazo_configuravel() -> None:
    trinta = ConfiguracaoJuros(ativo=True, dias_para_comecar=30, ligado_em=date(2026, 1, 1))
    assert _juros_com_atraso(29, trinta) == Decimal("0")
    assert _juros_com_atraso(30, trinta) == Decimal("5.00")


def test_ligado_hoje_ja_cobra_desde_a_data_da_compra() -> None:
    ligado_hoje = ConfiguracaoJuros(ativo=True, dias_para_comecar=45, ligado_em=HOJE)
    assert _juros_com_atraso(52, ligado_hoje) == Decimal("6.05")


def test_porcentagens_alteraveis() -> None:
    configuracao = ConfiguracaoJuros(
        ativo=True, dias_para_comecar=45, ligado_em=None,
        multa_percentual=Decimal("10"), acrescimo_percentual=Decimal("2"),
    )
    assert _juros_com_atraso(45, configuracao) == Decimal("10.00")
    assert _juros_com_atraso(52, configuracao) == Decimal("12.20")  # 110,00 + 2%
    assert fator(HOJE - timedelta(days=44), HOJE, configuracao) == Decimal("1")


def test_porcentagem_zero_nao_cobra() -> None:
    sem_taxas = ConfiguracaoJuros(
        ativo=True, dias_para_comecar=45, ligado_em=None,
        multa_percentual=Decimal("0"), acrescimo_percentual=Decimal("0"),
    )
    assert _juros_com_atraso(200, sem_taxas) == Decimal("0")


# ---------------------------------------------------------------- integração


@pytest.fixture
def juros_ligados():
    """Liga os juros (prazo 45, ligados há 1 ano) só durante o teste."""
    from app.database.connection import session_scope
    from app.repositories import configuracao_repository
    from app.services import juros_service

    chaves = (
        juros_service.CHAVE_ATIVO, juros_service.CHAVE_DIAS_PARA_COMECAR, juros_service.CHAVE_LIGADO_EM,
        juros_service.CHAVE_MULTA, juros_service.CHAVE_ACRESCIMO,
    )
    with session_scope() as session:
        antes = {c: getattr(configuracao_repository.buscar_por_chave(session, c), "valor", None) for c in chaves}
        configuracao_repository.definir(session, juros_service.CHAVE_ATIVO, "1")
        configuracao_repository.definir(session, juros_service.CHAVE_DIAS_PARA_COMECAR, "45")
        configuracao_repository.definir(session, juros_service.CHAVE_MULTA, "5")
        configuracao_repository.definir(session, juros_service.CHAVE_ACRESCIMO, "1")
        configuracao_repository.definir(
            session, juros_service.CHAVE_LIGADO_EM, (date.today() - timedelta(days=365)).isoformat()
        )
    yield
    with session_scope() as session:
        for chave, valor in antes.items():
            configuracao_repository.definir(session, chave, valor if valor is not None else ("0" if chave == juros_service.CHAVE_ATIVO else ""))


@pytest.fixture
def cliente_com_compra_atrasada(usuario_admin_teste, juros_ligados):
    """Cliente com uma compra de R$ 100,00 de 60 dias atrás: deve R$ 107,11."""
    from app.services import cliente_service, compra_service

    cliente = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Teste Juros {uuid.uuid4().hex[:6]}", [], [], []
    )
    compra_service.registrar_compra(
        usuario_admin_teste, cliente.id, Decimal("100.00"), date.today() - timedelta(days=60)
    )
    yield cliente
    cliente_service.excluir_cliente(usuario_admin_teste, cliente.id)


@pytest.mark.integration
def test_ficha_mostra_o_total_com_juros(cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service

    ficha = cliente_service.obter_ficha(cliente_com_compra_atrasada.id)
    assert ficha.total_juros == Decimal("7.11")
    assert ficha.total_em_aberto == Decimal("107.11")
    assert [c.juros for c in ficha.compras] == [Decimal("7.11")]


@pytest.mark.integration
def test_pagar_tudo_quita_com_juros(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service, pagamento_service

    resultado = pagamento_service.registrar_pagamento(
        usuario_admin_teste, cliente_com_compra_atrasada.id, Decimal("107.11"), date.today()
    )
    assert resultado.valor_juros_pago == Decimal("7.11")
    assert resultado.valor_credito_gerado == Decimal("0")
    assert cliente_service.obter_ficha(cliente_com_compra_atrasada.id).total_em_aberto == Decimal("0")


@pytest.mark.integration
def test_pagamento_parcial_abate_compra_e_juros_na_mesma_proporcao(
    usuario_admin_teste, cliente_com_compra_atrasada
) -> None:
    from app.services import cliente_service, pagamento_service

    resultado = pagamento_service.registrar_pagamento(
        usuario_admin_teste, cliente_com_compra_atrasada.id, Decimal("53.56"), date.today()
    )
    # 53,56 / 1,071105 = 50,00 da compra: sobra um Resto de 50,00, que
    # continua com os juros da data original (50,00 x 1,071105 = 53,56).
    assert resultado.valor_resto_gerado == Decimal("50.00")
    ficha = cliente_service.obter_ficha(cliente_com_compra_atrasada.id)
    assert ficha.total_em_aberto == Decimal("53.56")


@pytest.mark.integration
def test_escolher_a_conta_exige_o_valor_com_juros(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service, pagamento_service

    compra_id = cliente_service.obter_ficha(cliente_com_compra_atrasada.id).compras[0].id
    with pytest.raises(ValueError):
        pagamento_service.registrar_pagamento(
            usuario_admin_teste, cliente_com_compra_atrasada.id, Decimal("100.00"), date.today(), None, [compra_id]
        )
    pagamento_service.registrar_pagamento(
        usuario_admin_teste, cliente_com_compra_atrasada.id, Decimal("107.11"), date.today(), None, [compra_id]
    )


@pytest.mark.integration
def test_administrador_dispensa_os_juros(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service, pagamento_service

    resultado = pagamento_service.registrar_pagamento(
        usuario_admin_teste, cliente_com_compra_atrasada.id, Decimal("100.00"), date.today(),
        dispensar_juros=True,
    )
    assert resultado.juros_dispensado is True
    assert resultado.valor_juros_pago == Decimal("0")
    assert cliente_service.obter_ficha(cliente_com_compra_atrasada.id).total_em_aberto == Decimal("0")
    historico = pagamento_service.listar_pagamentos_por_cliente(cliente_com_compra_atrasada.id)
    assert historico[0].juros_dispensado is True


@pytest.mark.integration
def test_funcionario_nao_dispensa_juros(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from dataclasses import replace

    from app.models.usuario import PerfilUsuario
    from app.services import pagamento_service
    from app.services.usuario_service import PermissaoNegadaError

    funcionario = replace(usuario_admin_teste, perfil=PerfilUsuario.FUNCIONARIO)
    with pytest.raises(PermissaoNegadaError):
        pagamento_service.registrar_pagamento(
            funcionario, cliente_com_compra_atrasada.id, Decimal("100.00"), date.today(), dispensar_juros=True
        )


@pytest.mark.integration
def test_ligar_os_juros_cobra_as_dividas_antigas_na_hora(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service, juros_service

    juros_service.definir_configuracao(usuario_admin_teste, False, 45)
    assert cliente_service.obter_ficha(cliente_com_compra_atrasada.id).total_juros == Decimal("0")
    juros_service.definir_configuracao(usuario_admin_teste, True, 45)  # liga hoje
    assert cliente_service.obter_ficha(cliente_com_compra_atrasada.id).total_juros == Decimal("7.11")


@pytest.mark.integration
def test_porcentagens_salvas_valem_na_ficha(usuario_admin_teste, cliente_com_compra_atrasada) -> None:
    from app.services import cliente_service, juros_service

    juros_service.definir_configuracao(usuario_admin_teste, True, 45, Decimal("10"), Decimal("2"))
    # 60 dias: 100 x 1,10 x 1,02^2 = 114,44
    assert cliente_service.obter_ficha(cliente_com_compra_atrasada.id).total_juros == Decimal("14.44")
    with pytest.raises(ValueError):
        juros_service.definir_configuracao(usuario_admin_teste, True, 45, Decimal("150"), Decimal("1"))
