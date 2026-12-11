"""Testes de integração do sininho (``app.services.notificacao_service``).

Gravam de verdade no banco de testes. Só rodam com
``RODAR_TESTES_INTEGRACAO=1`` (ver ``tests/conftest.py``).
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal

import pytest

from app.database.connection import session_scope
from app.models.usuario import PerfilUsuario
from app.repositories import usuario_repository
from app.services import cliente_service, compra_service, notificacao_service, pagamento_service
from app.services.auth_service import UsuarioAutenticado, gerar_hash_senha
from app.services.usuario_service import PermissaoNegadaError

pytestmark = pytest.mark.integration


@pytest.fixture
def funcionario_teste():
    login = f"teste_func_{uuid.uuid4().hex[:10]}"
    with session_scope() as session:
        usuario = usuario_repository.criar_usuario(
            session, nome="Funcionária de Teste", login=login,
            senha_hash=gerar_hash_senha("x123456"), perfil=PerfilUsuario.FUNCIONARIO,
        )
        usuario_id = usuario.id
    yield UsuarioAutenticado(id=str(usuario_id), nome="Funcionária de Teste", login=login,
                             perfil=PerfilUsuario.FUNCIONARIO)
    with session_scope() as session:
        usuario_repository.buscar_por_id(session, usuario_id).ativo = False


def _minhas(admin, nome_cliente: str) -> list[str]:
    """Descrições das notificações que falam do cliente deste teste."""
    return [n.descricao for n in notificacao_service.listar(admin) if nome_cliente in n.descricao]


def test_acoes_manuais_do_funcionario_viram_notificacao(usuario_admin_teste, funcionario_teste) -> None:
    admin = usuario_admin_teste
    notificacao_service.contar_nao_lidas(admin)  # primeira vez: começa a contar daqui
    nome = f"Teste Sininho {uuid.uuid4().hex[:6]}"

    cliente = cliente_service.cadastrar_cliente(funcionario_teste, nome, [], [], [])
    compra_service.registrar_compra(funcionario_teste, cliente.id, Decimal("25.00"), date.today())
    pagamento_service.registrar_pagamento(funcionario_teste, cliente.id, Decimal("10.00"), date.today())
    try:
        descricoes = _minhas(admin, nome)
        assert f'Lançou uma compra de R$ 25,00 para o cliente "{nome}".' in descricoes
        assert f'Recebeu R$ 10,00 do cliente "{nome}".' in descricoes
        assert any("Cadastrou o cliente" in d for d in descricoes)
        assert notificacao_service.contar_nao_lidas(admin) >= 3
    finally:
        cliente_service.excluir_cliente(admin, cliente.id)


def test_acoes_do_administrador_nao_viram_notificacao(usuario_admin_teste) -> None:
    admin = usuario_admin_teste
    nome = f"Teste Sininho Admin {uuid.uuid4().hex[:6]}"
    cliente = cliente_service.cadastrar_cliente(admin, nome, [], [], [])
    compra_service.registrar_compra(admin, cliente.id, Decimal("5.00"), date.today())
    try:
        assert _minhas(admin, nome) == []
    finally:
        cliente_service.excluir_cliente(admin, cliente.id)


def test_marcar_como_lidas_zera_ate_a_mais_nova_vista(usuario_admin_teste, funcionario_teste) -> None:
    admin = usuario_admin_teste
    notificacao_service.contar_nao_lidas(admin)
    cliente = cliente_service.cadastrar_cliente(
        funcionario_teste, f"Teste Sininho Lido {uuid.uuid4().hex[:6]}", [], [], []
    )
    try:
        vistas = notificacao_service.listar(admin)
        assert any(not n.lida for n in vistas)
        notificacao_service.marcar_como_lidas(admin, max(n.data_hora for n in vistas))
        assert notificacao_service.contar_nao_lidas(admin) == 0
        assert all(n.lida for n in notificacao_service.listar(admin))
    finally:
        cliente_service.excluir_cliente(admin, cliente.id)


def test_funcionario_nao_ve_notificacoes(funcionario_teste) -> None:
    with pytest.raises(PermissaoNegadaError):
        notificacao_service.contar_nao_lidas(funcionario_teste)
