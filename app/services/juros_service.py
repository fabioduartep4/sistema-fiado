"""Juros por atraso das compras em aberto.

Regra (por compra, contando da data da compra):

- até ``dias_para_comecar`` dias (padrão 45) de atraso: sem juros;
- ao completar esse prazo: multa de **5%** sobre o valor da compra;
- a cada **7 dias** depois disso: mais **1%**, sobre o valor já com juros
  (composto).

Exemplo com R$ 100,00 e prazo de 45 dias: R$ 105,00 no 45º dia, R$ 106,05
no 52º, R$ 107,11 no 59º...

Os juros não ficam gravados: são calculados na hora, pela data. Só ficam
registrados quando são pagos (``pagamento_compra.valor_juros``) ou
dispensados (``pagamentos.juros_dispensado``). Uma compra "Resto" conta da
data da compra original (``compras.data_inicio_juros``).

Liga e desliga em Configurações (começa desligado). Ao ligar, nenhuma conta
ganha juros naquele dia: compras mais antigas que a data em que foi ligado
contam o prazo a partir dessa data.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.connection import session_scope
from app.models.cliente import Cliente
from app.models.compra import Compra, StatusCompra
from app.repositories import configuracao_repository
from app.services.auth_service import UsuarioAutenticado
from app.services.usuario_service import PermissaoNegadaError
from app.utils.error_handler import tratar_erros

MULTA = Decimal("0.05")
ACRESCIMO_PERIODICO = Decimal("0.01")
DIAS_ENTRE_ACRESCIMOS = 7
DIAS_PARA_COMECAR_PADRAO = 45

CHAVE_ATIVO = "juros_ativo"
CHAVE_DIAS_PARA_COMECAR = "juros_dias_para_comecar"
CHAVE_LIGADO_EM = "juros_ligado_em"

_CENTAVO = Decimal("0.01")


@dataclass(frozen=True)
class ConfiguracaoJuros:
    """Como os juros estão configurados agora."""

    ativo: bool
    dias_para_comecar: int
    ligado_em: Optional[date]  # desde quando estão ligados (None = nunca)


def _ler(session: Session, chave: str) -> Optional[str]:
    configuracao = configuracao_repository.buscar_por_chave(session, chave)
    return configuracao.valor if configuracao is not None else None


def configuracao_atual(session: Session) -> ConfiguracaoJuros:
    """A configuração dos juros (dentro de uma sessão já aberta)."""
    ativo = _ler(session, CHAVE_ATIVO) == "1"
    try:
        dias = int(_ler(session, CHAVE_DIAS_PARA_COMECAR) or DIAS_PARA_COMECAR_PADRAO)
    except ValueError:
        dias = DIAS_PARA_COMECAR_PADRAO
    ligado_em_texto = _ler(session, CHAVE_LIGADO_EM)
    try:
        ligado_em = date.fromisoformat(ligado_em_texto) if ligado_em_texto else None
    except ValueError:
        ligado_em = None
    return ConfiguracaoJuros(ativo=ativo and ligado_em is not None, dias_para_comecar=dias, ligado_em=ligado_em)


@tratar_erros
def obter_configuracao() -> ConfiguracaoJuros:
    """A configuração dos juros."""
    with session_scope() as session:
        return configuracao_atual(session)


@tratar_erros
def definir_configuracao(usuario_logado: UsuarioAutenticado, ativo: bool, dias_para_comecar: int) -> None:
    """Liga/desliga os juros e define o prazo (só Administrador).

    Ao ligar (estando desligado), guarda a data de hoje: compras mais
    antigas contam o prazo a partir dela, para nenhuma conta ganhar juros
    de uma vez no dia em que os juros forem ligados.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador.
        ValueError: Se o prazo não estiver entre 1 e 365 dias.
    """
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores podem alterar os juros.")
    if not 1 <= dias_para_comecar <= 365:
        raise ValueError("O prazo para começar os juros deve ficar entre 1 e 365 dias.")

    with session_scope() as session:
        estava_ativo = configuracao_atual(session).ativo
        configuracao_repository.definir(session, CHAVE_DIAS_PARA_COMECAR, str(dias_para_comecar))
        configuracao_repository.definir(session, CHAVE_ATIVO, "1" if ativo else "0")
        if ativo and not estava_ativo:
            configuracao_repository.definir(session, CHAVE_LIGADO_EM, date.today().isoformat())


def _arredondar(valor: Decimal) -> Decimal:
    return valor.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def data_de_inicio(compra: Compra) -> date:
    """De quando contam os juros da compra (a original, se for um Resto)."""
    return compra.data_inicio_juros or compra.data


def fator(inicio: date, ate: date, configuracao: ConfiguracaoJuros) -> Decimal:
    """Quanto se deve por real de compra em ``ate`` (1 = sem juros)."""
    if not configuracao.ativo or configuracao.ligado_em is None:
        return Decimal("1")
    inicio = max(inicio, configuracao.ligado_em)
    atraso = (ate - inicio).days
    if atraso < configuracao.dias_para_comecar:
        return Decimal("1")
    acrescimos = (atraso - configuracao.dias_para_comecar) // DIAS_ENTRE_ACRESCIMOS
    return (1 + MULTA) * (1 + ACRESCIMO_PERIODICO) ** acrescimos


def juros(valor: Decimal, inicio: date, ate: date, configuracao: ConfiguracaoJuros) -> Decimal:
    """Juros de uma compra de ``valor`` em ``ate`` (zero se não houver)."""
    return _arredondar(valor * fator(inicio, ate, configuracao)) - valor


def juros_da_compra(compra: Compra, ate: date, configuracao: ConfiguracaoJuros) -> Decimal:
    """Juros de uma compra em aberto em ``ate``."""
    return juros(compra.valor, data_de_inicio(compra), ate, configuracao)


def juros_por_cliente(
    session: Session, ate: Optional[date] = None, cliente_id: Optional[uuid.UUID] = None
) -> dict[uuid.UUID, Decimal]:
    """Juros em aberto de cada cliente ativo que tem algum (``cliente_id -> juros``).

    Com os juros desligados, devolve vazio sem consultar as compras.
    """
    configuracao = configuracao_atual(session)
    if not configuracao.ativo:
        return {}
    ate = ate or date.today()
    stmt = (
        select(Compra.cliente_id, Compra.valor, Compra.data, Compra.data_inicio_juros)
        .join(Cliente, Cliente.id == Compra.cliente_id)
        .where(Compra.ativo.is_(True), Compra.status != StatusCompra.QUITADA, Cliente.ativo.is_(True))
    )
    if cliente_id is not None:
        stmt = stmt.where(Compra.cliente_id == cliente_id)
    totais: dict[uuid.UUID, Decimal] = {}
    for dono, valor, data_compra, inicio_juros in session.execute(stmt).all():
        valor_juros = juros(valor, inicio_juros or data_compra, ate, configuracao)
        if valor_juros > 0:
            totais[dono] = totais.get(dono, Decimal("0")) + valor_juros
    return totais
