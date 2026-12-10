"""Quitação de compras em aberto: pelo recebimento e pelo crédito do cliente.

Uma rotina só (:func:`quitar_compras_em_ordem`) decide como um valor
disponível quita as compras de um cliente, da mais antiga para a mais nova
— usada tanto ao receber um pagamento (``pagamento_service``) quanto ao
usar o crédito do cliente numa compra nova (:func:`aplicar_credito`).

**Crédito** é o dinheiro de pagamentos ainda não usado em compra nenhuma:
quando o cliente paga mais do que deve (ou paga sem dever nada), a sobra
fica no próprio pagamento. Sempre que entra uma compra nova (à mão ou pelo
XML) — ou uma compra volta a ficar em aberto (estorno, mesclagem) — o
crédito é usado nela automaticamente. Assim, um cliente nunca fica com
crédito e dívida ao mesmo tempo.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.database.connection import session_scope
from app.models.compra import Compra, StatusCompra
from app.repositories import compra_repository, pagamento_repository
from app.utils.error_handler import tratar_erros

_CENTAVO = Decimal("0.01")


def _arredondar(valor: Decimal) -> Decimal:
    return valor.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _sem_juros(_compra: Compra) -> Decimal:
    return Decimal("1")


def devido(compra: Compra, fator: Decimal) -> Decimal:
    """Quanto a compra deve com o fator de juros (1 = sem juros)."""
    return _arredondar(compra.valor * fator)


def quitar_compras_em_ordem(
    session: Session,
    pagamento_id: uuid.UUID,
    compras: list[Compra],
    disponivel: Decimal,
    data_do_resto: Callable[[Compra], date],
    fator_juros: Callable[[Compra], Decimal] = _sem_juros,
) -> tuple[Decimal, Decimal]:
    """Usa ``disponivel`` para quitar ``compras`` na ordem dada.

    Cada compra deve ``valor × fator_juros(compra)`` (fator 1 = sem juros).
    Se o dinheiro acaba no meio de uma compra, ela é quitada com o que
    houver e o que falta vira uma compra "Resto". O valor pago numa compra
    abate a compra e os juros na mesma proporção: assim o Resto, que
    continua com os juros contando da data original, nunca cobra duas
    vezes o mesmo juros.

    Args:
        pagamento_id: Pagamento de onde sai o dinheiro (a aplicação fica nele).
        compras: Compras em aberto, já na ordem de quitação.
        disponivel: Quanto há para usar.
        data_do_resto: Data da compra "Resto", se uma for gerada.
        fator_juros: Quanto cada compra deve por real de compra (1 = sem juros).

    Returns:
        ``(sobra, valor_resto_gerado)``: o que não foi usado e o valor da
        compra "Resto" gerada (zero se nenhuma).
    """
    resto_gerado = Decimal("0")
    for compra in compras:
        if disponivel <= 0:
            break
        fator = fator_juros(compra)
        valor_devido = devido(compra, fator)

        if disponivel >= valor_devido:
            pagamento_repository.registrar_aplicacao(
                session, pagamento_id, compra.id, compra.valor, valor_devido - compra.valor
            )
            compra_repository.marcar_status(session, compra, StatusCompra.QUITADA)
            disponivel -= valor_devido
            continue

        parte_da_compra = _arredondar(disponivel / fator)
        restante = compra.valor - parte_da_compra
        pagamento_repository.registrar_aplicacao(
            session, pagamento_id, compra.id, parte_da_compra, disponivel - parte_da_compra
        )
        compra_repository.marcar_status(session, compra, StatusCompra.QUITADA)
        if restante > 0:
            compra_repository.criar_compra_resto(session, compra, restante, data_do_resto(compra))
            resto_gerado = restante
        disponivel = Decimal("0")
    return disponivel, resto_gerado


def credito_do_cliente(session: Session, cliente_id: uuid.UUID) -> Decimal:
    """Crédito disponível do cliente (dentro de uma sessão já aberta)."""
    return sum((sobra for _p, sobra in pagamento_repository.listar_com_credito(session, cliente_id)), Decimal("0"))


def aplicar_credito(session: Session, cliente_id: uuid.UUID) -> Decimal:
    """Usa o crédito do cliente nas compras em aberto dele, da mais antiga
    para a mais nova. Chamar sempre que entra (ou volta) uma compra em
    aberto. Compras quitadas assim não têm juros (o dinheiro já estava lá).

    Returns:
        Quanto de crédito foi usado (zero se o cliente não tinha crédito).
    """
    creditos = pagamento_repository.listar_com_credito(session, cliente_id)
    if not creditos:
        return Decimal("0")

    usado = Decimal("0")
    for pagamento, sobra in creditos:
        compras = compra_repository.listar_em_aberto_por_cliente(session, cliente_id)
        if not compras:
            break
        # O Resto de uma compra paga em parte com crédito fica com a data dela.
        nova_sobra, _resto = quitar_compras_em_ordem(
            session, pagamento.id, compras, sobra, data_do_resto=lambda compra: compra.data
        )
        usado += sobra - nova_sobra
    return usado


@tratar_erros
def obter_credito(cliente_id: str) -> Decimal:
    """Crédito disponível do cliente."""
    with session_scope() as session:
        return credito_do_cliente(session, uuid.UUID(cliente_id))
