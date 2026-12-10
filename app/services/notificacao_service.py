"""Notificações do sininho: o que os Funcionários fizeram à mão.

Avisa o Administrador das ações manuais dos Funcionários — compras
lançadas à mão, recebimentos e estornos, e cadastro, edição ou exclusão de
clientes. Importações de XML e ações dos próprios Administradores não
entram.

Não há tabela própria: as notificações são lidas do histórico de
alterações, que já registra essas ações. Por Administrador, guarda-se só
até quando ele já leu (configuração ``notificacoes_lidas_ate:<id>``,
carimbada com o relógio do banco).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.database.connection import session_scope
from app.repositories import configuracao_repository, historico_repository
from app.services import relatorio_service
from app.services.auth_service import UsuarioAutenticado
from app.services.usuario_service import PermissaoNegadaError
from app.utils.error_handler import tratar_erros

# (entidade, ação) do histórico que viram notificação.
ACOES_NOTIFICADAS: set[tuple[str, str]] = {
    ("Compra", "criacao"),  # compra lançada à mão (a do XML é "criacao_via_xml")
    ("Pagamento", "criacao"),
    ("Pagamento", "estorno"),
    ("Cliente", "criacao"),
    ("Cliente", "edicao"),
    ("Cliente", "exclusao_logica"),
    ("Cliente", "novo_comprador"),
    ("Cliente", "confirmacao_xml"),
}

_LIMITE_LISTADO = 100


@dataclass(frozen=True)
class Notificacao:
    """Uma ação manual de um Funcionário, pronta para exibição."""

    data_hora: datetime
    funcionario: str
    descricao: str
    lida: bool


def _exigir_administrador(usuario_logado: UsuarioAutenticado) -> None:
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores recebem notificações.")


def _chave_lidas_ate(usuario_logado: UsuarioAutenticado) -> str:
    return f"notificacoes_lidas_ate:{usuario_logado.id}"


def _lidas_ate(session, usuario_logado: UsuarioAutenticado) -> datetime:  # type: ignore[no-untyped-def]
    """Até quando o Administrador já leu. Na primeira vez, começa de agora:
    ações de antes desta funcionalidade existir não viram aviso."""
    configuracao = configuracao_repository.buscar_por_chave(session, _chave_lidas_ate(usuario_logado))
    if configuracao is not None:
        try:
            return datetime.fromisoformat(configuracao.valor)
        except ValueError:
            pass
    agora = historico_repository.agora_no_banco(session)
    configuracao_repository.definir(session, _chave_lidas_ate(usuario_logado), agora.isoformat())
    return agora


@tratar_erros
def contar_nao_lidas(usuario_logado: UsuarioAutenticado) -> int:
    """Quantas notificações o Administrador ainda não viu."""
    _exigir_administrador(usuario_logado)
    with session_scope() as session:
        desde = _lidas_ate(session, usuario_logado)
        return historico_repository.contar_notificacoes_desde(session, ACOES_NOTIFICADAS, desde)


@tratar_erros
def listar(usuario_logado: UsuarioAutenticado) -> list[Notificacao]:
    """As notificações mais recentes, da mais nova para a mais antiga."""
    _exigir_administrador(usuario_logado)
    with session_scope() as session:
        desde = _lidas_ate(session, usuario_logado)
        registros = historico_repository.listar_notificacoes(session, ACOES_NOTIFICADAS, _LIMITE_LISTADO)
        return [
            Notificacao(
                data_hora=r.data_hora,
                funcionario=r.usuario.nome,
                descricao=relatorio_service._descrever_acao(
                    session, r.entidade, r.entidade_id, r.acao, r.valor_antigo, r.valor_novo
                ),
                lida=r.data_hora <= desde,
            )
            for r in registros
        ]


@tratar_erros
def marcar_como_lidas(usuario_logado: UsuarioAutenticado, ate: datetime) -> None:
    """Marca como lidas as notificações até ``ate`` (a mais nova que o
    Administrador viu): uma ação que chegue enquanto ele olha a lista
    continua como nova."""
    _exigir_administrador(usuario_logado)
    with session_scope() as session:
        if ate > _lidas_ate(session, usuario_logado):
            configuracao_repository.definir(session, _chave_lidas_ate(usuario_logado), ate.isoformat())
