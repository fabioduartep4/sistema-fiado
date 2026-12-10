"""Serviço de pagamento.

Contém a regra de negócio de "Receber Conta": quitação das compras em
aberto de um cliente seguindo FIFO (a compra mais antiga é quitada
primeiro) e geração automática de uma compra "Resto" quando o pagamento
termina no meio de uma compra.

Regra adotada (conforme definido na análise de requisitos): uma compra em
aberto é sempre integralmente devida — nunca fica "parcialmente paga" de
forma persistente. Quando um pagamento cobre parte de uma compra, essa
compra é marcada como quitada e o valor que sobrou vira uma nova compra
("Resto"), que por sua vez poderá ser quitada (total ou parcialmente) em
um pagamento futuro.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from app.database.connection import session_scope
from app.models.compra import StatusCompra
from app.repositories import cliente_repository, compra_repository, pagamento_repository
from app.services import historico_service, juros_service, quitacao_service
from app.services.auth_service import UsuarioAutenticado
from app.services.usuario_service import PermissaoNegadaError
from app.utils.error_handler import tratar_erros
from app.utils.exceptions import ErroDeNegocio
from app.utils.formatacao import formatar_reais


@dataclass(frozen=True)
class PagamentoRegistrado:
    """Resultado do registro de um pagamento, para exibição."""

    id: str
    valor_pago: Decimal
    valor_resto_gerado: Decimal
    valor_credito_gerado: Decimal = Decimal("0")
    valor_juros_pago: Decimal = Decimal("0")
    juros_dispensado: bool = False


@tratar_erros
def registrar_pagamento(
    usuario_logado: UsuarioAutenticado,
    cliente_id: str,
    valor_pago: Decimal,
    data_pagamento: date,
    observacoes: Optional[str] = None,
    compra_ids: Optional[list[str]] = None,
    dispensar_juros: bool = False,
) -> PagamentoRegistrado:
    """Registra o recebimento de um pagamento e quita as compras.

    Sem ``compra_ids``, aplica a quitação FIFO (mais antiga primeiro, com
    "Resto" se o valor acabar no meio de uma compra). Com ``compra_ids``,
    quita integralmente só as compras escolhidas, em qualquer ordem — o
    valor pago precisa ser exatamente a soma delas.

    Compras atrasadas são pagas com os juros por atraso calculados na data do
    pagamento (ver ``app.services.juros_service``), a menos que o
    Administrador dispense os juros (``dispensar_juros``).

    O que passar do total devido (ou o pagamento inteiro, se o cliente não
    deve nada) vira **crédito**, usado automaticamente nas próximas compras
    (ver ``app.services.quitacao_service``).

    Args:
        usuario_logado: Usuário autenticado que está recebendo o pagamento
            (vinculado automaticamente como "quem recebeu", conforme
            definido na análise de requisitos).
        cliente_id: UUID (como texto) do cliente que está pagando.
        valor_pago: Valor total recebido (deve ser maior que zero).
        data_pagamento: Data do pagamento.
        observacoes: Observações livres sobre o pagamento (opcional).
        compra_ids: UUIDs (como texto) das compras em aberto que o cliente
            escolheu pagar. ``None``/vazio = quitação FIFO pelo valor.

    Returns:
        Um :class:`PagamentoRegistrado`, com o valor da compra "Resto"
        gerada e o do crédito gerado (``Decimal("0")`` quando não houve).

    Raises:
        ValueError: Se o cliente não for encontrado/estiver inativo, se o
            valor pago não for maior que zero, se alguma
            compra escolhida não estiver em aberto para este cliente, se o
            valor pago for diferente da soma das compras escolhidas, ou se a
            data do pagamento for anterior à da compra em aberto mais
            antiga (evita que a compra "Resto" gerada saia com uma data
            que a coloque à frente de outras compras na fila FIFO).
    """
    if valor_pago <= 0:
        raise ValueError("O valor pago deve ser maior que zero.")

    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        cliente_repository.travar_conta(session, cliente.id)
        compras_abertas = compra_repository.listar_em_aberto_por_cliente(session, cliente.id)

        if dispensar_juros and not usuario_logado.eh_administrador:
            raise PermissaoNegadaError("Apenas administradores podem dispensar os juros.")
        configuracao_juros = juros_service.configuracao_atual(session)

        def fator_juros(compra) -> Decimal:  # type: ignore[no-untyped-def]
            if dispensar_juros:
                return Decimal("1")
            return juros_service.fator(juros_service.data_de_inicio(compra), data_pagamento, configuracao_juros)

        juros_que_havia = sum(
            (juros_service.juros_da_compra(c, data_pagamento, configuracao_juros) for c in compras_abertas),
            Decimal("0"),
        )

        if compra_ids:
            escolhidas = set(compra_ids)
            selecionadas = [c for c in compras_abertas if str(c.id) in escolhidas]
            if len(selecionadas) != len(escolhidas):
                raise ValueError(
                    "Uma das contas selecionadas não está mais em aberto. Atualize a tela e tente de novo."
                )
            total_selecionado = sum(
                (quitacao_service.devido(c, fator_juros(c)) for c in selecionadas), Decimal("0")
            )
            if valor_pago != total_selecionado:
                raise ValueError(
                    f"O valor pago ({formatar_reais(valor_pago)}) é diferente da soma das contas "
                    f"selecionadas ({formatar_reais(total_selecionado)})."
                )
            # A partir daqui o laço abaixo quita cada uma por inteiro, sem Resto.
            compras_abertas = selecionadas

        compra_mais_antiga = compras_abertas[0] if compras_abertas else None
        if compra_mais_antiga is not None and data_pagamento < compra_mais_antiga.data:
            raise ValueError(
                f"A data do pagamento ({data_pagamento.strftime('%d/%m/%Y')}) não pode ser "
                f"anterior à data da compra em aberto mais antiga "
                f"({compra_mais_antiga.data.strftime('%d/%m/%Y')})."
            )

        pagamento = pagamento_repository.criar_pagamento(
            session,
            cliente_id=cliente.id,
            valor_pago=valor_pago,
            data_pagamento=data_pagamento,
            recebido_por_usuario_id=uuid.UUID(usuario_logado.id),
            observacoes=observacoes,
        )

        # Quita da mais antiga para a mais nova; se o dinheiro acabar no meio
        # de uma compra, o que falta vira uma compra "Resto" (com a data do
        # pagamento). O que sobrar depois de quitar tudo fica como crédito.
        sobra, valor_resto_gerado = quitacao_service.quitar_compras_em_ordem(
            session,
            pagamento.id,
            compras_abertas,
            valor_pago,
            data_do_resto=lambda _compra: data_pagamento,
            fator_juros=fator_juros,
        )
        pagamento.valor_credito_gerado = sobra
        pagamento.juros_dispensado = dispensar_juros and juros_que_havia > 0
        valor_juros_pago = sum(
            (a.valor_juros for a in pagamento_repository.listar_aplicacoes(session, pagamento.id)),
            Decimal("0"),
        )

        historico_service.registrar_historico(
            session,
            entidade="Pagamento",
            entidade_id=pagamento.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="criacao",
            valor_novo=f"valor_pago={valor_pago}, cliente_id={cliente.id}"
            + (", juros_dispensado=sim" if pagamento.juros_dispensado else ""),
        )

        return PagamentoRegistrado(
            id=str(pagamento.id),
            valor_pago=pagamento.valor_pago,
            valor_resto_gerado=valor_resto_gerado,
            valor_credito_gerado=sobra,
            valor_juros_pago=valor_juros_pago,
            juros_dispensado=pagamento.juros_dispensado,
        )


class EstornoNaoPermitidoError(ErroDeNegocio):
    """Lançada quando um pagamento não pode ser estornado com segurança."""


@dataclass(frozen=True)
class CompraQuitadaResumo:
    """Uma compra quitada (total ou parcialmente) por um pagamento específico.

    Exibida no Histórico de Pagamentos, junto do pagamento que a quitou —
    é para lá que uma compra "sai de vista" quando deixa de aparecer na
    lista de compras em aberto da Ficha do Cliente.
    """

    compra_id: str
    valor: Decimal
    data: date
    valor_aplicado: Decimal
    eh_resto: bool
    origem_nfe_xml: Optional[str]
    valor_juros: Decimal = Decimal("0")


@dataclass(frozen=True)
class PagamentoResumo:
    """Dados de um pagamento, para exibição no histórico do cliente."""

    id: str
    valor_pago: Decimal
    data_pagamento: date
    recebido_por_nome: str
    observacoes: Optional[str]
    ativo: bool
    compras_quitadas: list[CompraQuitadaResumo]
    valor_credito_gerado: Decimal = Decimal("0")
    juros_dispensado: bool = False

    @property
    def valor_juros_pago(self) -> Decimal:
        """Juros por atraso pagos neste recebimento."""
        return sum((c.valor_juros for c in self.compras_quitadas), Decimal("0"))

    @property
    def valor_resto_gerado(self) -> Decimal:
        """Valor da conta "Resto" que este pagamento gerou (zero se não gerou).

        O pagamento não guarda esse número: ele sai da diferença entre o
        valor de cada compra e o quanto do pagamento foi aplicado nela.
        Usado para reimprimir o comprovante igual ao original.
        """
        return sum(
            (c.valor - c.valor_aplicado for c in self.compras_quitadas if c.valor_aplicado < c.valor),
            Decimal("0"),
        )


@tratar_erros
def listar_pagamentos_por_cliente(cliente_id: str) -> list[PagamentoResumo]:
    """Lista os pagamentos de um cliente (histórico), incluindo estornados.

    Disponível para qualquer usuário autenticado — é uma consulta, não uma
    ação sensível (diferente do estorno, restrito a Administrador).

    Args:
        cliente_id: UUID (como texto) do cliente.

    Returns:
        Lista de :class:`PagamentoResumo`, mais recente primeiro. Cada um
        traz também as compras que ele quitou (``compras_quitadas``) — um
        pagamento estornado não tem nenhuma, já que o estorno desfaz essas
        aplicações e reabre as compras.
    """
    with session_scope() as session:
        pagamentos = pagamento_repository.listar_por_cliente(session, uuid.UUID(cliente_id))
        return [
            PagamentoResumo(
                id=str(p.id),
                valor_pago=p.valor_pago,
                data_pagamento=p.data_pagamento,
                recebido_por_nome=p.recebido_por.nome,
                observacoes=p.observacoes,
                ativo=p.ativo,
                valor_credito_gerado=p.valor_credito_gerado,
                juros_dispensado=p.juros_dispensado,
                compras_quitadas=[
                    CompraQuitadaResumo(
                        compra_id=str(aplicacao.compra.id),
                        valor=aplicacao.compra.valor,
                        data=aplicacao.compra.data,
                        valor_aplicado=aplicacao.valor_aplicado,
                        eh_resto=aplicacao.compra.eh_resto,
                        origem_nfe_xml=aplicacao.compra.origem_nfe_xml,
                        valor_juros=aplicacao.valor_juros,
                    )
                    for aplicacao in pagamento_repository.listar_aplicacoes(session, p.id)
                ],
            )
            for p in pagamentos
        ]


@tratar_erros
def estornar_pagamento(usuario_logado: UsuarioAutenticado, pagamento_id: str) -> None:
    """Estorna um pagamento, reabrindo as compras que ele havia quitado.

    Só é permitido quando cada compra "Resto" eventualmente gerada por
    este pagamento ainda não tiver sido tocada por um pagamento posterior
    — do contrário, desfazer este pagamento também desfaria, de forma
    inconsistente, o que aconteceu depois dele.

    Args:
        usuario_logado: Usuário autenticado que está solicitando o estorno.
        pagamento_id: UUID (como texto) do pagamento a ser estornado.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador.
        ValueError: Se o pagamento não for encontrado, já estiver
            estornado, ou não possuir aplicações registradas.
        EstornoNaoPermitidoError: Se alguma compra "Resto" gerada por este
            pagamento já tiver sido total ou parcialmente paga.
    """
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores podem estornar pagamentos.")

    with session_scope() as session:
        pagamento = pagamento_repository.buscar_por_id(session, uuid.UUID(pagamento_id))
        if pagamento is None or not pagamento.ativo:
            raise ValueError("Pagamento não encontrado ou já estornado.")

        cliente_repository.travar_conta(session, pagamento.cliente_id)
        session.refresh(pagamento)  # outro computador pode ter estornado enquanto esperávamos a trava
        if not pagamento.ativo:
            raise ValueError("Pagamento não encontrado ou já estornado.")

        # Sem aplicações = pagamento que virou todo crédito (e o crédito não
        # foi usado ainda): estornar só desfaz o pagamento.
        aplicacoes = pagamento_repository.listar_aplicacoes(session, pagamento.id)

        # 1ª passada: valida se é seguro estornar, sem alterar nada ainda.
        restos_para_inativar = []
        for aplicacao in aplicacoes:
            compra = aplicacao.compra
            if aplicacao.valor_aplicado < compra.valor:
                resto = compra_repository.buscar_resto_de(session, compra.id)
                if resto is not None:
                    if not resto.ativo or resto.status != StatusCompra.ABERTA:
                        raise EstornoNaoPermitidoError(
                            "Não é possível estornar: a conta 'Resto' gerada por este "
                            "pagamento já foi total ou parcialmente paga."
                        )
                    restos_para_inativar.append(resto)

        # 2ª passada: reverte de fato (só chega aqui se a validação passou).
        for aplicacao in aplicacoes:
            compra_repository.marcar_status(session, aplicacao.compra, StatusCompra.ABERTA)
            aplicacao.ativo = False

        for resto in restos_para_inativar:
            compra_repository.definir_ativo(session, resto, False)

        pagamento_repository.definir_ativo(session, pagamento, False)
        # Compras que voltaram a ficar em aberto usam o crédito que o cliente
        # ainda tiver de outros pagamentos.
        quitacao_service.aplicar_credito(session, pagamento.cliente_id)

        historico_service.registrar_historico(
            session,
            entidade="Pagamento",
            entidade_id=pagamento.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="estorno",
            valor_antigo=f"valor_pago={pagamento.valor_pago}",
        )
