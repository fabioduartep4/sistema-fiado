"""Formulário de cliente (PySide6), o mesmo no cadastro e na edição.

Usado por :class:`app.views.cadastrar_cliente_view.CadastrarClienteDialog`
(cliente novo) e :class:`app.views.editar_cliente_dialog.EditarClienteDialog`
(cliente existente): nome principal e limite de fiado lado a lado, e
telefones, apelidos e compradores como listas de etiquetas.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional

from PySide6.QtWidgets import QGridLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from app.services.cliente_service import ClienteFicha
from app.views.componentes import ListaDinamicaWidget


def _rotulo_secao(texto: str) -> QLabel:
    rotulo = QLabel(texto)
    rotulo.setStyleSheet("font-size: 15px; font-weight: 700; margin-top: 6px;")
    return rotulo


class FormularioClienteWidget(QWidget):
    """Campos do cadastro de um cliente, já preenchidos se ``ficha`` vier."""

    def __init__(self, ficha: ClienteFicha | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.campo_nome_principal = QLineEdit()
        self.campo_nome_principal.setPlaceholderText("Ex.: Maria Aparecida Souza")
        self.campo_nome_principal.setMinimumHeight(38)

        self._campo_limite_fiado = QLineEdit()
        self._campo_limite_fiado.setPlaceholderText("Sem limite")
        self._campo_limite_fiado.setMinimumHeight(38)
        self._campo_limite_fiado.setMaximumWidth(150)

        dica_limite = QLabel("Limite em branco = sem limite.")
        dica_limite.setProperty("papel", "secundario")

        self._lista_telefones = ListaDinamicaWidget(
            "Telefones", "Ex.: 35 99999-8888 — Enter adiciona"
        )
        self._lista_nomes_alternativos = ListaDinamicaWidget(
            "Apelidos",
            "Ex.: Cida — Enter adiciona",
            dica="(como o cliente também é chamado; ajuda na busca e na importação de XML)",
        )
        self._lista_compradores = ListaDinamicaWidget(
            "Compradores", "Ex.: João (filho) — Enter adiciona", dica="(quem pode comprar na conta)"
        )

        if ficha is not None:
            self.campo_nome_principal.setText(ficha.nome_principal)
            if ficha.limite_fiado is not None:
                self._campo_limite_fiado.setText(f"{ficha.limite_fiado:.2f}".replace(".", ","))
            self._lista_telefones.definir_itens(ficha.telefones)
            self._lista_nomes_alternativos.definir_itens(ficha.nomes_alternativos)
            self._lista_compradores.definir_itens(ficha.compradores)

        grade = QGridLayout()
        grade.setHorizontalSpacing(12)
        grade.addWidget(QLabel("Nome principal *"), 0, 0)
        grade.addWidget(QLabel("Limite de fiado"), 0, 1)
        grade.addWidget(self.campo_nome_principal, 1, 0)
        grade.addWidget(self._campo_limite_fiado, 1, 1)
        grade.setColumnStretch(0, 1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(_rotulo_secao("Dados principais"))
        layout.addLayout(grade)
        layout.addWidget(dica_limite)
        layout.addWidget(_rotulo_secao("Contato e quem compra"))
        layout.addWidget(self._lista_telefones)
        layout.addWidget(self._lista_nomes_alternativos)
        layout.addWidget(self._lista_compradores)

    def _limite_fiado(self) -> Optional[Decimal]:
        texto = self._campo_limite_fiado.text().strip()
        if not texto:
            return None
        valor = texto.replace("R$", "").strip()
        if "," in valor:  # formato brasileiro: 1.200,50
            valor = valor.replace(".", "").replace(",", ".")
        return Decimal(valor)

    def dados(self) -> tuple[str, list[str], list[str], list[str], Optional[Decimal]]:
        """(nome_principal, apelidos, telefones, compradores, limite_fiado) prontos para salvar.

        Raises:
            ValueError: Com a mensagem para o usuário, se o nome estiver em
                branco ou o limite não for um valor válido.
        """
        nome = self.campo_nome_principal.text().strip()
        if not nome:
            raise ValueError("O nome principal é obrigatório.")
        try:
            limite = self._limite_fiado()
        except (InvalidOperation, ValueError):
            raise ValueError("Limite de fiado inválido: use um valor como 200,00, ou deixe em branco.") from None
        return (
            nome,
            self._lista_nomes_alternativos.itens(),
            self._lista_telefones.itens(),
            self._lista_compradores.itens(),
            limite,
        )
