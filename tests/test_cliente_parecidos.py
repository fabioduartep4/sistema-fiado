"""Testes da busca de clientes com nome parecido (``cliente_service.buscar_parecidos``),
usada antes de criar um cliente novo pela importação de XML.

A parte de comparar nomes é pura; a busca em si grava clientes no banco de
testes e só roda com ``RODAR_TESTES_INTEGRACAO=1``.
"""

from __future__ import annotations

import uuid

import pytest

from app.services import cliente_service
from app.services.cliente_service import _SEMELHANCA_MINIMA, _semelhanca_de_nomes
from app.utils.text_normalizer import normalizar_texto


def _parecidos(a: str, b: str) -> bool:
    return _semelhanca_de_nomes(normalizar_texto(a), normalizar_texto(b)) >= _SEMELHANCA_MINIMA


@pytest.mark.parametrize(
    ("nome_xml", "cadastrado"),
    [
        ("JOSE CARLOS DA SILVA", "Jose Silva"),  # nome incompleto
        ("SILVA JOSE CARLOS", "José Carlos da Silva"),  # outra ordem, acento
        ("MARIA APARECIDA SOUZA", "Maria Aparesida Souza"),  # erro de digitação
        ("GERALDO E TITA", "Geraldo"),
    ],
)
def test_nomes_da_mesma_pessoa_sao_parecidos(nome_xml: str, cadastrado: str) -> None:
    assert _parecidos(nome_xml, cadastrado)


@pytest.mark.parametrize(
    ("nome_xml", "cadastrado"),
    [
        ("MARIA JOSE", "Maria Aparecida"),  # só o primeiro nome em comum
        ("PEDRO SANTOS", "Maria Santos"),
        ("JOAO PEDRO", "Joao Paulo"),
    ],
)
def test_nomes_de_pessoas_diferentes_nao_sao_parecidos(nome_xml: str, cadastrado: str) -> None:
    assert not _parecidos(nome_xml, cadastrado)


@pytest.mark.integration
def test_busca_acha_pelo_nome_e_pelo_apelido(usuario_admin_teste) -> None:
    sufixo = uuid.uuid4().hex[:6]
    por_nome = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Teste Parecido Rosangela {sufixo}", [], [], []
    )
    por_apelido = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Outro Nome {sufixo}", [f"Teste Parecido Rosangela {sufixo} B"], [], []
    )
    try:
        resultados = cliente_service.buscar_parecidos(f"TESTE PARECIDO ROSANJELA {sufixo}")
        ids = [r.id for r in resultados]
        assert por_nome.id in ids
        assert por_apelido.id in ids
        apelido = next(r for r in resultados if r.id == por_apelido.id)
        assert apelido.nome_alternativo_encontrado == f"Teste Parecido Rosangela {sufixo} B"
    finally:
        cliente_service.excluir_cliente(usuario_admin_teste, por_nome.id)
        cliente_service.excluir_cliente(usuario_admin_teste, por_apelido.id)


@pytest.mark.integration
def test_busca_ignora_cliente_excluido(usuario_admin_teste) -> None:
    sufixo = uuid.uuid4().hex[:6]
    cliente = cliente_service.cadastrar_cliente(
        usuario_admin_teste, f"Teste Parecido Excluido {sufixo}", [], [], []
    )
    cliente_service.excluir_cliente(usuario_admin_teste, cliente.id)
    resultados = cliente_service.buscar_parecidos(f"Teste Parecido Excluido {sufixo}")
    assert cliente.id not in [r.id for r in resultados]
