"""Serviço de cliente.

Contém a regra de negócio de cadastro, busca (com ranking), ficha do
cliente, edição e exclusão lógica.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Optional

from app.database.connection import session_scope
from app.models.compra import StatusCompra
from app.repositories import cliente_repository, compra_repository, pagamento_repository
from app.services import historico_service, juros_service, quitacao_service
from app.services.auth_service import UsuarioAutenticado
from app.services.usuario_service import PermissaoNegadaError
from app.utils.error_handler import tratar_erros
from app.utils.text_normalizer import normalizar_telefone, normalizar_texto

_TAMANHO_MAXIMO_NOME = 150
_TAMANHO_MAXIMO_TELEFONE = 30


@dataclass(frozen=True)
class ClienteResumo:
    """Dados básicos de um cliente recém-cadastrado, para exibição."""

    id: str
    id_visivel: int
    nome_principal: str


def _limpar_lista(valores: list[str], tamanho_maximo: int) -> list[str]:
    """Remove espaços extras, entradas vazias e duplicadas de uma lista.

    Args:
        valores: Lista de textos (ex.: nomes alternativos digitados).
        tamanho_maximo: Tamanho máximo aceito por item (mesmo limite da
            coluna no banco), usado para validar cada entrada.

    Returns:
        Lista limpa, sem duplicatas e na ordem original de digitação.

    Raises:
        ValueError: Se algum item exceder o tamanho máximo permitido.
    """
    limpos: list[str] = []
    vistos: set[str] = set()
    for valor in valores:
        item = valor.strip()
        if not item:
            continue
        if len(item) > tamanho_maximo:
            raise ValueError(f"O valor '{item}' excede o tamanho máximo de {tamanho_maximo} caracteres.")
        if item.lower() not in vistos:
            vistos.add(item.lower())
            limpos.append(item)
    return limpos


@tratar_erros
def _validar_limite_fiado(limite_fiado: Optional[Decimal]) -> None:
    if limite_fiado is not None and limite_fiado <= 0:
        raise ValueError("O limite de fiado deve ser maior que zero (ou em branco, para não ter limite).")


def cadastrar_cliente(
    usuario_logado: UsuarioAutenticado,
    nome_principal: str,
    nomes_alternativos: list[str],
    telefones: list[str],
    compradores: list[str],
    limite_fiado: Optional[Decimal] = None,
) -> ClienteResumo:
    """Cadastra um novo cliente.

    Args:
        usuario_logado: Usuário autenticado que está cadastrando o cliente
            (usado para registrar o histórico de auditoria).
        nome_principal: Nome principal do cliente (obrigatório, único por
            cadastro — mas repetições não são bloqueadas pelo sistema, já
            que duas pessoas podem ter o mesmo nome; a distinção fica por
            conta dos nomes alternativos/telefones, se necessário).
        nomes_alternativos: Apelidos/variações do nome (opcional, 0 ou mais).
        telefones: Telefones de contato (opcional, 0 ou mais).
        compradores: Pessoas autorizadas a comprar na conta (opcional, 0 ou mais).
        limite_fiado: Limite de compra no fiado (opcional; None = sem
            limite). Clientes com saldo em aberto acima do limite
            aparecem na tela de Início, com o botão de enviar lembrete.

    Returns:
        Um :class:`ClienteResumo` com os dados do cliente recém-criado.

    Raises:
        ValueError: Se o nome principal estiver vazio, algum campo
            exceder o tamanho máximo permitido, ou o limite de fiado
            informado não for maior que zero.
    """
    nome_principal = nome_principal.strip()
    if not nome_principal:
        raise ValueError("O nome principal é obrigatório.")
    if len(nome_principal) > _TAMANHO_MAXIMO_NOME:
        raise ValueError(f"O nome principal excede o tamanho máximo de {_TAMANHO_MAXIMO_NOME} caracteres.")
    _validar_limite_fiado(limite_fiado)

    nomes_alternativos = _limpar_lista(nomes_alternativos, _TAMANHO_MAXIMO_NOME)
    telefones = _limpar_lista(telefones, _TAMANHO_MAXIMO_TELEFONE)
    compradores = _limpar_lista(compradores, _TAMANHO_MAXIMO_NOME)

    with session_scope() as session:
        cliente = cliente_repository.criar_cliente(
            session,
            nome_principal=nome_principal,
            nomes_alternativos=nomes_alternativos,
            telefones=telefones,
            compradores=compradores,
            limite_fiado=limite_fiado,
        )
        historico_service.registrar_historico(
            session,
            entidade="Cliente",
            entidade_id=cliente.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="criacao",
            valor_novo=f"nome_principal={nome_principal}",
        )
        return ClienteResumo(
            id=str(cliente.id),
            id_visivel=cliente.id_visivel,
            nome_principal=cliente.nome_principal,
        )


@dataclass(frozen=True)
class ClienteBusca:
    """Resultado de uma busca de cliente, pronto para exibição na lista."""

    id: str
    id_visivel: int
    nome_principal: str
    nome_alternativo_encontrado: str | None
    confirmado: bool


@dataclass(frozen=True)
class CompraResumo:
    """Dados de uma compra, para exibição na ficha do cliente."""

    id: str
    valor: Decimal
    data: date
    status: str
    eh_resto: bool
    origem_nfe_xml: str | None
    descricao: str | None = None
    # Emissão da nota (compras de XML) ou momento do lançamento (as demais).
    data_hora: datetime | None = None
    # Juros por atraso de hoje (só compras em aberto; zero sem atraso).
    juros: Decimal = Decimal("0")


@dataclass(frozen=True)
class ClienteFicha:
    """Dados completos de um cliente, para exibição na ficha do cliente."""

    id: str
    id_visivel: int
    nome_principal: str
    nomes_alternativos: list[str]
    telefones: list[str]
    compradores: list[str]
    compras: list[CompraResumo]
    total_em_aberto: Decimal
    confirmado: bool
    limite_fiado: Optional[Decimal]
    # Pago a mais e ainda não usado (abate sozinho as próximas compras).
    credito: Decimal = Decimal("0")
    # Quanto do total_em_aberto é juros por atraso.
    total_juros: Decimal = Decimal("0")


# A partir de quantos dígitos um número digitado também é procurado nos
# telefones (menos que isso casaria com quase todo mundo).
_MINIMO_DIGITOS_BUSCA_TELEFONE = 4


def _codigo_e_telefone_do_termo(termo: str) -> tuple[Optional[int], Optional[str]]:
    """Interpreta um termo de busca numérico: (código do cliente, dígitos de telefone).

    Só vale para termos sem letras ("12", "(35) 99999-8888"); num termo
    como "Bar 24 Horas" os números fazem parte do nome.
    """
    if any(caractere.isalpha() for caractere in termo):
        return None, None
    digitos = normalizar_telefone(termo)
    if not digitos:
        return None, None
    codigo = int(digitos) if termo.strip().isdigit() and len(digitos) <= 9 else None
    telefone = digitos if len(digitos) >= _MINIMO_DIGITOS_BUSCA_TELEFONE else None
    return codigo, telefone


@tratar_erros
def buscar_clientes(termo: str, limite: int = 30) -> list[ClienteBusca]:
    """Busca clientes por nome (principal ou alternativo), código ou telefone.

    A busca ignora acentos, maiúsculas/minúsculas e espaços extras. Os
    resultados são ordenados priorizando, nesta ordem: (1) nome principal
    que começa com o termo, (2) nome alternativo que começa com o termo,
    (3) nome principal que contém o termo, (4) nome alternativo que contém
    o termo — e, dentro de cada grupo, em ordem alfabética pelo nome
    principal. A busca não considera compradores.

    Se o termo for um número, o cliente com esse **código** vem em primeiro
    lugar. Com 4 dígitos ou mais, também entram os clientes com um
    **telefone** que contenha esses dígitos (depois dos encontrados pelo
    nome). Nos dois casos, ``nome_alternativo_encontrado`` diz por onde o
    cliente foi achado (ex.: "código 12", "tel. 35999998888").

    Args:
        termo: Texto digitado pelo usuário.
        limite: Número máximo de resultados retornados.

    Returns:
        Lista de :class:`ClienteBusca`, já ordenada para exibição. Vazia
        se ``termo`` estiver em branco.
    """
    termo = termo.strip()
    if not termo:
        return []

    termo_normalizado = normalizar_texto(termo)

    with session_scope() as session:
        clientes_por_principal = cliente_repository.buscar_por_nome_principal(
            session, termo_normalizado
        )
        pares_por_alternativo = cliente_repository.buscar_por_nome_alternativo(
            session, termo_normalizado
        )

        candidatos: dict[str, tuple[int, str, ClienteBusca]] = {}

        for cliente in clientes_por_principal:
            prioridade = 0 if cliente.nome_principal_normalizado.startswith(termo_normalizado) else 2
            candidatos[str(cliente.id)] = (
                prioridade,
                cliente.nome_principal_normalizado,
                ClienteBusca(
                    id=str(cliente.id),
                    id_visivel=cliente.id_visivel,
                    nome_principal=cliente.nome_principal,
                    nome_alternativo_encontrado=None,
                    confirmado=cliente.confirmado,
                ),
            )

        for cliente, nome_alt in pares_por_alternativo:
            if str(cliente.id) in candidatos:
                continue  # já priorizado por corresponder ao nome principal
            prioridade = 1 if nome_alt.nome_normalizado.startswith(termo_normalizado) else 3
            candidatos[str(cliente.id)] = (
                prioridade,
                cliente.nome_principal_normalizado,
                ClienteBusca(
                    id=str(cliente.id),
                    id_visivel=cliente.id_visivel,
                    nome_principal=cliente.nome_principal,
                    nome_alternativo_encontrado=nome_alt.nome,
                    confirmado=cliente.confirmado,
                ),
            )

        codigo, digitos_telefone = _codigo_e_telefone_do_termo(termo)
        if digitos_telefone:
            for cliente, telefone in cliente_repository.buscar_por_telefone(session, digitos_telefone):
                if str(cliente.id) in candidatos:
                    continue
                candidatos[str(cliente.id)] = (
                    4,
                    cliente.nome_principal_normalizado,
                    ClienteBusca(
                        id=str(cliente.id),
                        id_visivel=cliente.id_visivel,
                        nome_principal=cliente.nome_principal,
                        nome_alternativo_encontrado=f"tel. {telefone.numero}",
                        confirmado=cliente.confirmado,
                    ),
                )
        if codigo is not None:
            cliente = cliente_repository.buscar_por_codigo(session, codigo)
            if cliente is not None:
                # Sempre em primeiro: quem digita o código quer esse cliente.
                candidatos[str(cliente.id)] = (
                    -1,
                    cliente.nome_principal_normalizado,
                    ClienteBusca(
                        id=str(cliente.id),
                        id_visivel=cliente.id_visivel,
                        nome_principal=cliente.nome_principal,
                        nome_alternativo_encontrado=f"código {cliente.id_visivel}",
                        confirmado=cliente.confirmado,
                    ),
                )

        resultados_ordenados = sorted(candidatos.values(), key=lambda item: (item[0], item[1]))
        return [item[2] for item in resultados_ordenados[:limite]]


@dataclass(frozen=True)
class ClienteStatusResumo:
    """Um cliente com saldo/limite/atraso já calculados, para a tela "Clientes"."""

    id: str
    id_visivel: int
    nome_principal: str
    telefone: Optional[str]
    saldo: Decimal
    limite_fiado: Optional[Decimal]
    atrasado: bool
    excedido: bool
    confirmado: bool
    credito: Decimal = Decimal("0")


@tratar_erros
def contar_clientes_ativos() -> int:
    """Conta quantos clientes ativos existem no sistema (card "Clientes" do Início)."""
    with session_scope() as session:
        return cliente_repository.contar_ativos(session)


@tratar_erros
def listar_clientes_com_status(
    usuario_logado: UsuarioAutenticado, termo: str = "", dias_atraso: int = 30
) -> list[ClienteStatusResumo]:
    """Lista todos os clientes ativos com saldo/limite/status já calculados.

    Restrita a Administrador: Funcionário não vê a lista de saldos, só
    busca o cliente (``buscar_clientes``) e vê o saldo dentro da ficha.

    Args:
        usuario_logado: Usuário que está consultando (precisa ser Administrador).
        termo: Filtro opcional por nome (contém, ignora acento/maiúscula),
            código ou telefone. Vazio lista todos.
        dias_atraso: Quantos dias sem pagamento pra uma compra em aberto
            contar como atrasada (mesmo critério de
            ``relatorio_service.listar_saldos_em_atraso``).

    Returns:
        Lista de :class:`ClienteStatusResumo`, ordenada por nome principal.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador.
    """
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores podem ver a lista de saldos dos clientes.")

    termo_normalizado = normalizar_texto(termo.strip()) if termo.strip() else None
    data_limite = date.today() - timedelta(days=dias_atraso)

    with session_scope() as session:
        codigo, digitos_telefone = _codigo_e_telefone_do_termo(termo)
        clientes = cliente_repository.listar_ativos(session, termo_normalizado, codigo, digitos_telefone)
        saldos_por_cliente = compra_repository.listar_saldos_e_atrasos(session, data_limite)
        creditos = pagamento_repository.somar_creditos_por_cliente(session)
        juros = juros_service.juros_por_cliente(session)

        resultado = []
        for cliente in clientes:
            saldo_total, saldo_atrasado = saldos_por_cliente.get(
                cliente.id, (Decimal("0"), Decimal("0"))
            )
            saldo_total += juros.get(cliente.id, Decimal("0"))
            telefone = cliente.telefones[0].numero if cliente.telefones else None
            resultado.append(
                ClienteStatusResumo(
                    id=str(cliente.id),
                    id_visivel=cliente.id_visivel,
                    nome_principal=cliente.nome_principal,
                    telefone=telefone,
                    saldo=saldo_total,
                    limite_fiado=cliente.limite_fiado,
                    atrasado=saldo_atrasado > 0,
                    excedido=cliente.limite_fiado is not None and saldo_total > cliente.limite_fiado,
                    confirmado=cliente.confirmado,
                    credito=creditos.get(cliente.id, Decimal("0")),
                )
            )
        return resultado


def _montar_ficha(cliente_id_str: str, session, ate: date | None = None) -> ClienteFicha:  # type: ignore[no-untyped-def]
    """Monta o DTO de ficha a partir de um cliente já carregado na sessão."""
    cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id_str))
    if cliente is None or not cliente.ativo:
        raise ValueError("Cliente não encontrado.")

    compras = compra_repository.listar_por_cliente(session, cliente.id)
    total_em_aberto = compra_repository.calcular_total_em_aberto(session, cliente.id)

    # Juros por atraso de cada compra em aberto, na data pedida (hoje, se nenhuma).
    configuracao_juros = juros_service.configuracao_atual(session)
    ate = ate or date.today()
    juros_por_compra = {
        c.id: juros_service.juros_da_compra(c, ate, configuracao_juros)
        for c in compras
        if c.status != StatusCompra.QUITADA
    }
    total_juros = sum(juros_por_compra.values(), Decimal("0"))

    return ClienteFicha(
        id=str(cliente.id),
        id_visivel=cliente.id_visivel,
        nome_principal=cliente.nome_principal,
        nomes_alternativos=[n.nome for n in cliente.nomes_alternativos if n.ativo],
        telefones=[t.numero for t in cliente.telefones if t.ativo],
        compradores=[c.nome for c in cliente.compradores if c.ativo],
        compras=[
            CompraResumo(
                id=str(c.id),
                valor=c.valor,
                data=c.data,
                status=c.status.value,
                eh_resto=c.eh_resto,
                origem_nfe_xml=c.origem_nfe_xml,
                descricao=c.descricao,
                data_hora=c.data_hora_emissao or c.criado_em,
                juros=juros_por_compra.get(c.id, Decimal("0")),
            )
            for c in compras
        ],
        total_em_aberto=total_em_aberto + total_juros,
        total_juros=total_juros,
        confirmado=cliente.confirmado,
        limite_fiado=cliente.limite_fiado,
        credito=quitacao_service.credito_do_cliente(session, cliente.id),
    )


@tratar_erros
def obter_ficha(cliente_id: str, ate: date | None = None) -> ClienteFicha:
    """Monta a ficha completa de um cliente (dados + compras + total em aberto).

    Args:
        cliente_id: UUID (como texto) do cliente.
        ate: Data para calcular os juros por atraso (padrão: hoje) — a tela
            de recebimento usa a data do pagamento.

    Returns:
        A :class:`ClienteFicha` do cliente.

    Raises:
        ValueError: Se o cliente não existir ou estiver inativo.
    """
    with session_scope() as session:
        return _montar_ficha(cliente_id, session, ate)


@tratar_erros
def editar_cliente(
    usuario_logado: UsuarioAutenticado,
    cliente_id: str,
    nome_principal: str,
    nomes_alternativos: list[str],
    telefones: list[str],
    compradores: list[str],
    limite_fiado: Optional[Decimal] = None,
) -> ClienteFicha:
    """Edita os dados de um cliente existente.

    Args:
        usuario_logado: Usuário autenticado que está editando (para o
            registro de histórico).
        cliente_id: UUID (como texto) do cliente a ser editado.
        nome_principal: Novo nome principal (obrigatório).
        nomes_alternativos: Nova lista completa de nomes alternativos.
        telefones: Nova lista completa de telefones.
        compradores: Nova lista completa de nomes de compradores.
        limite_fiado: Novo limite de compra no fiado (None = sem limite —
            também remove um limite definido antes).

    Returns:
        A :class:`ClienteFicha` atualizada.

    Raises:
        ValueError: Se o cliente não for encontrado, o nome principal
            estiver vazio, algum campo exceder o tamanho máximo, ou o
            limite de fiado informado não for maior que zero.
    """
    nome_principal = nome_principal.strip()
    if not nome_principal:
        raise ValueError("O nome principal é obrigatório.")
    if len(nome_principal) > _TAMANHO_MAXIMO_NOME:
        raise ValueError(
            f"O nome principal excede o tamanho máximo de {_TAMANHO_MAXIMO_NOME} caracteres."
        )
    _validar_limite_fiado(limite_fiado)

    nomes_alternativos = _limpar_lista(nomes_alternativos, _TAMANHO_MAXIMO_NOME)
    telefones = _limpar_lista(telefones, _TAMANHO_MAXIMO_TELEFONE)
    compradores = _limpar_lista(compradores, _TAMANHO_MAXIMO_NOME)

    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        valor_antigo = f"nome_principal={cliente.nome_principal}"
        cliente_repository.atualizar_cliente(
            session, cliente, nome_principal, nomes_alternativos, telefones, compradores, limite_fiado
        )
        historico_service.registrar_historico(
            session,
            entidade="Cliente",
            entidade_id=cliente.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="edicao",
            valor_antigo=valor_antigo,
            valor_novo=f"nome_principal={nome_principal}",
        )
        return _montar_ficha(cliente_id, session)


@tratar_erros
def excluir_cliente(usuario_logado: UsuarioAutenticado, cliente_id: str) -> None:
    """Exclui logicamente um cliente (o histórico e as compras são preservados).

    Args:
        usuario_logado: Usuário autenticado que está excluindo (para o
            registro de histórico e para a checagem de permissão).
        cliente_id: UUID (como texto) do cliente a ser excluído.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador
            (correção aplicada na etapa 9 — a tabela de permissões original
            já previa isso, mas a checagem não tinha sido implementada).
        ValueError: Se o cliente não for encontrado ou já estiver inativo.
    """
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores podem excluir clientes.")

    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        cliente_repository.definir_ativo(session, cliente, False)
        historico_service.registrar_historico(
            session,
            entidade="Cliente",
            entidade_id=cliente.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="exclusao_logica",
        )


@tratar_erros
def confirmar_cliente(usuario_logado: UsuarioAutenticado, cliente_id: str) -> None:
    """Confirma um cliente criado automaticamente pela importação de XML.

    Disponível para qualquer usuário autenticado (não é uma ação sensível
    como excluir/estornar — é só uma revisão de cadastro).

    Args:
        usuario_logado: Usuário autenticado que está confirmando (para o
            registro de histórico).
        cliente_id: UUID (como texto) do cliente a ser confirmado.

    Raises:
        ValueError: Se o cliente não for encontrado ou já estiver inativo.
    """
    with session_scope() as session:
        cliente = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_id))
        if cliente is None or not cliente.ativo:
            raise ValueError("Cliente não encontrado.")

        cliente_repository.confirmar(session, cliente)
        historico_service.registrar_historico(
            session,
            entidade="Cliente",
            entidade_id=cliente.id,
            usuario_id=uuid.UUID(usuario_logado.id),
            acao="confirmacao_xml",
        )


@dataclass(frozen=True)
class ClienteDuplicadoOpcao:
    """Um cliente candidato dentro de um grupo de possíveis duplicados."""

    id: str
    id_visivel: int
    nome_principal: str


@dataclass(frozen=True)
class GrupoDuplicados:
    """Um grupo de clientes ativos com o mesmo nome principal (normalizado)."""

    nome_normalizado: str
    clientes: list[ClienteDuplicadoOpcao]


def _exigir_administrador(usuario_logado: UsuarioAutenticado) -> None:
    if not usuario_logado.eh_administrador:
        raise PermissaoNegadaError("Apenas administradores podem mesclar clientes duplicados.")


# Palavras que não ajudam a dizer se dois nomes são da mesma pessoa.
_PALAVRAS_IGNORADAS_NOS_NOMES = {"de", "da", "do", "das", "dos", "e"}

# A partir de quanto (0 a 1) um nome conta como "parecido".
_SEMELHANCA_MINIMA = 0.8


def _semelhanca_de_nomes(nome_a: str, nome_b: str) -> float:
    """Quão parecidos são dois nomes já normalizados, de 0 (nada) a 1 (iguais).

    Considera o melhor de dois critérios: o texto inteiro (pega erros de
    digitação, como "Aparecida"/"Aparesida") e as palavras em comum (pega
    nome incompleto ou em outra ordem, como "Jose Silva"/"Jose Carlos da
    Silva"). Para as palavras, cada uma do nome menor é comparada com a mais
    parecida do maior.
    """
    texto = SequenceMatcher(None, nome_a, nome_b).ratio()

    palavras_a = [p for p in nome_a.split() if p not in _PALAVRAS_IGNORADAS_NOS_NOMES]
    palavras_b = [p for p in nome_b.split() if p not in _PALAVRAS_IGNORADAS_NOS_NOMES]
    if not palavras_a or not palavras_b:
        return texto
    menor, maior = sorted((palavras_a, palavras_b), key=len)
    notas = [max(SequenceMatcher(None, p, q).ratio() for q in maior) for p in menor]
    # Só vale pelas palavras se quase todas baterem: um "Maria" sozinho em
    # comum não faz "Maria Jose" parecida com "Maria Aparecida".
    palavras = sum(notas) / len(notas) if min(notas) >= 0.8 else 0.0
    return max(texto, palavras)


@tratar_erros
def buscar_parecidos(nome: str, limite: int = 6) -> list[ClienteBusca]:
    """Clientes ativos com nome principal ou apelido parecido com ``nome``.

    Usada antes de criar um cliente novo pela importação de XML, para não
    criar sem querer uma conta repetida: diferente de :func:`buscar_clientes`
    (que procura o texto contido no nome), aceita erros de digitação,
    palavras faltando e nomes em outra ordem.

    Returns:
        Até ``limite`` clientes, do mais parecido para o menos.
        ``nome_alternativo_encontrado`` traz o apelido, quando foi por ele.
    """
    nome_normalizado = normalizar_texto(nome)
    if not nome_normalizado:
        return []

    with session_scope() as session:
        pontuados = []
        for cliente in cliente_repository.listar_ativos_com_nomes_alternativos(session):
            melhor = (_semelhanca_de_nomes(nome_normalizado, cliente.nome_principal_normalizado), None)
            for alternativo in cliente.nomes_alternativos:
                if alternativo.ativo:
                    nota = _semelhanca_de_nomes(nome_normalizado, alternativo.nome_normalizado)
                    if nota > melhor[0]:
                        melhor = (nota, alternativo.nome)
            if melhor[0] >= _SEMELHANCA_MINIMA:
                pontuados.append((melhor[0], cliente, melhor[1]))

        pontuados.sort(key=lambda item: (-item[0], item[1].nome_principal_normalizado))
        return [
            ClienteBusca(
                id=str(cliente.id),
                id_visivel=cliente.id_visivel,
                nome_principal=cliente.nome_principal,
                nome_alternativo_encontrado=alternativo,
                confirmado=cliente.confirmado,
            )
            for _nota, cliente, alternativo in pontuados[:limite]
        ]


@tratar_erros
def listar_grupos_duplicados(usuario_logado: UsuarioAutenticado) -> list[GrupoDuplicados]:
    """Agrupa os clientes ativos por nome principal (normalizado), para detectar duplicados.

    Só entram na lista grupos com 2 ou mais clientes — ou seja, nomes que
    aparecem uma única vez não são retornados.

    Args:
        usuario_logado: Usuário autenticado que está consultando.

    Returns:
        Lista de :class:`GrupoDuplicados`, ordenada por nome.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador.
    """
    _exigir_administrador(usuario_logado)

    with session_scope() as session:
        clientes = cliente_repository.listar_ativos_agrupaveis(session)

        agrupados: dict[str, list] = {}
        for cliente in clientes:
            agrupados.setdefault(cliente.nome_principal_normalizado, []).append(cliente)

        grupos = [
            GrupoDuplicados(
                nome_normalizado=nome_normalizado,
                clientes=[
                    ClienteDuplicadoOpcao(
                        id=str(c.id), id_visivel=c.id_visivel, nome_principal=c.nome_principal
                    )
                    for c in lista
                ],
            )
            for nome_normalizado, lista in agrupados.items()
            if len(lista) >= 2
        ]
        grupos.sort(key=lambda g: g.nome_normalizado)
        return grupos


@tratar_erros
def mesclar_clientes(
    usuario_logado: UsuarioAutenticado,
    cliente_principal_id: str,
    clientes_duplicados_ids: list[str],
) -> None:
    """Mescla um ou mais clientes duplicados em um cliente principal.

    Move compras, pagamentos, nomes alternativos, telefones e compradores
    dos duplicados para o principal, e inativa os duplicados (exclusão
    lógica — nada é apagado do banco).

    Args:
        usuario_logado: Usuário autenticado que está mesclando (para o
            registro de histórico e para a checagem de permissão).
        cliente_principal_id: UUID (como texto) do cliente que permanece.
        clientes_duplicados_ids: UUIDs (como texto) dos clientes a mesclar
            no principal.

    Raises:
        PermissaoNegadaError: Se ``usuario_logado`` não for Administrador.
        ValueError: Se a lista de duplicados estiver vazia, se o principal
            estiver nela, ou se o cliente principal não for encontrado.
    """
    _exigir_administrador(usuario_logado)

    if not clientes_duplicados_ids:
        raise ValueError("Selecione ao menos um cliente duplicado para mesclar.")
    if cliente_principal_id in clientes_duplicados_ids:
        raise ValueError("O cliente principal não pode estar na lista de duplicados.")

    with session_scope() as session:
        principal = cliente_repository.buscar_por_id(session, uuid.UUID(cliente_principal_id))
        if principal is None or not principal.ativo:
            raise ValueError("Cliente principal não encontrado.")

        for duplicado_id in clientes_duplicados_ids:
            duplicado = cliente_repository.buscar_por_id(session, uuid.UUID(duplicado_id))
            if duplicado is None or not duplicado.ativo:
                continue  # já foi mesclado/inativado antes; ignora silenciosamente

            compra_repository.reatribuir_cliente(session, duplicado.id, principal.id)
            pagamento_repository.reatribuir_cliente(session, duplicado.id, principal.id)
            cliente_repository.mesclar_em(session, principal, duplicado)

            historico_service.registrar_historico(
                session,
                entidade="Cliente",
                entidade_id=duplicado.id,
                usuario_id=uuid.UUID(usuario_logado.id),
                acao="mesclagem",
                valor_antigo=f"nome_principal={duplicado.nome_principal}",
                valor_novo=f"mesclado_em={principal.id}",
            )

        # Crédito de uma conta e dívida da outra se encontram: o crédito já
        # abate as compras em aberto do cliente mesclado.
        quitacao_service.aplicar_credito(session, principal.id)
