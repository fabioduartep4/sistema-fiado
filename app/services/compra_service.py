"""Serviço de compra.

Nesta etapa, contém o registro de uma nova compra (lançamento de fiado) e a
listagem de compradores de um cliente, usada para a seleção opcional no
formulário de Adicionar Compra.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from app.database.connection import session_scope
from app.repositories import cliente_repository, compra_repository
from app.services import historico_service, quitacao_service
from app.services.auth_service import UsuarioAutenticado
from app.utils.error_handler import tratar_erros


@dataclass(frozen=True)
class CompradorOpcao:
    """Um comprador disponível para seleção no formulário de compra."""

    id: str
    nome: str


@dataclass(frozen=True)
class CompraCriada:
    """Dados de uma compra recém-registrada, para exibição."""

    id: str
    valor: Decimal
    data: date
    # Quanto do crédito do cliente foi usado nesta compra, e quanto sobrou.
    credito_usado: Decimal = Decimal("0")
    credito_restante: Decimal = Decimal("0")


@tratar_erros
def listar_compradores(cliente_id: str) -> list[CompradorOpcao]:
    """Lista os compradores ativos de um cliente, para seleção opcional.

    Args:
        cliente_id: UUID (como texto) do cliente.

    Returns:
        Lista de :class:`CompradorOpcao`.
    """
    with session_scope() as session:
        compradores = compra_repository.listar_compradores_do_cliente(session, uuid.UUID(cliente_id))
        return [CompradorOpcao(id=str(c.id), nome=c.nome) for c in compradores]


# Tamanho da coluna ``compradores.nome``.
_TAMANHO_MAXIMO_NOME_COMPRADOR = 150


@tratar_erros
def criar_comprador(usuario_logado: UsuarioAutenticado, cliente_id: str, nome: str) -> CompradorOpcao:
    """Cadastra um comprador na conta do cliente, na hora de lançar a compra.

    Liberado para todos os perfis: quem lança a compra no caixa é quem fica
    sabendo do comprador novo. Se o cliente já tem um comprador com esse
    nome, devolve o existente (reativando, se tinha sido removido).

    Raises:
        ValueError: Se o nome estiver vazio ou for longo demais, ou se o
            cliente não for encontrado/estiver inativo.
    """
    nome = " ".join(nome.split())
    if not nome:
        raise ValueError("Informe o nome do comprador.")
    if len(nome) > _TAMANHO_MAXIMO_NOME_COMPRADOR:
        raise ValueError(
            f"O nome do comprador pode ter no máximo {_TAMANHO_MAXIMO_NOME_COMPRADOR} caracteres."
        )

    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        comprador, mudou = cliente_repository.adicionar_comprador(session, cliente, nome)
        if mudou:
            historico_service.registrar_historico(
                session,
                entidade="Cliente",
                entidade_id=cliente.id,
                usuario_id=uuid.UUID(usuario_logado.id),
                acao="novo_comprador",
                valor_novo=f"comprador={comprador.nome}",
            )
        return CompradorOpcao(id=str(comprador.id), nome=comprador.nome)


# Tamanho da coluna ``compras.descricao``.
_TAMANHO_MAXIMO_OBSERVACOES = 255


@tratar_erros
def registrar_compra(
    usuario_logado: UsuarioAutenticado,
    cliente_id: str,
    valor: Decimal,
    data_compra: date,
    comprador_id: Optional[str] = None,
    observacoes: Optional[str] = None,
) -> CompraCriada:
    """Registra uma nova compra na conta de um cliente.

    Args:
        usuario_logado: Usuário autenticado que está lançando a compra
            (usado para o registro de histórico).
        cliente_id: UUID (como texto) do cliente.
        valor: Valor da compra (deve ser maior que zero).
        data_compra: Data da compra.
        comprador_id: UUID (como texto) do comprador, se informado.
        observacoes: Observações livres do lançamento (opcional, até
            255 caracteres).

    Returns:
        Um :class:`CompraCriada` com os dados da compra registrada.

    Raises:
        ValueError: Se o cliente não for encontrado/estiver inativo, se
            o valor não for maior que zero, ou se a observação passar de
            255 caracteres.
    """
    if valor <= 0:
        raise ValueError("O valor da compra deve ser maior que zero.")

    observacoes = (observacoes or "").strip() or None
    if observacoes and len(observacoes) > _TAMANHO_MAXIMO_OBSERVACOES:
        raise ValueError(
            f"A observação pode ter no máximo {_TAMANHO_MAXIMO_OBSERVACOES} caracteres "
            f"(tem {len(observacoes)})."
        )

    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        compra = compra_repository.criar_compra(
            session,
            cliente_id=cliente.id,
            valor=valor,
            data=data_compra,
            comprador_id=uuid.UUID(comprador_id) if comprador_id else None,
            descricao=observacoes,
        )
        historico_service.registrar_historico(
            session,
            entidade="Compra",
            entidade_id=compra.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="criacao",
            valor_novo=f"valor={valor}, data={data_compra}",
        )
        # Se o cliente tinha crédito, ele já abate esta compra.
        credito_usado = quitacao_service.aplicar_credito(session, cliente.id)
        return CompraCriada(
            id=str(compra.id),
            valor=compra.valor,
            data=compra.data,
            credito_usado=credito_usado,
            credito_restante=quitacao_service.credito_do_cliente(session, cliente.id) if credito_usado else Decimal("0"),
        )
